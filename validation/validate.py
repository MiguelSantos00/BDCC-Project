"""Source validation for the BDCC payment-reconciliation project.

Reads the nine CSV files of a release as plain text (no type inference, so leading
zeros survive), checks them against validation/schemas.py and the delivery manifest,
and writes:

  <output-dir>/<run>/run_record.json   counts, checks, profiles and SHA-256 of every input file
  <output-dir>/<run>/issues.csv        one row per problem found, with source_row_id / delivery_id

Structural errors (missing file, wrong header, unknown delivery, row count different
from the manifest) make the exit code 2. Data-quality findings (invalid values,
replays, same-version conflicts, blanks) are expected in this data: they are reported
for the pipeline to quarantine, and the exit code stays 0.

Usage:
  python validate.py --input DIR --output-dir DIR --run NAME [--cutoffs TS [TS ...]] [--max-issues N]
"""
import argparse
import collections
import csv
import datetime as dt
import hashlib
import json
import os
import platform
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schemas import CURRENCIES, ORDER, SCHEMAS  # noqa: E402

VALIDATOR_VERSION = "1.0.0"
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INT_RE = re.compile(r"^-?\d+$")
SEP = "\x1f"

csv.field_size_limit(10 * 1024 * 1024)


def valid_ts(v):
    if not TS_RE.match(v):
        return False
    try:
        dt.datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
        return True
    except ValueError:
        return False


def valid_date(v):
    if not DATE_RE.match(v):
        return False
    try:
        dt.date.fromisoformat(v)
        return True
    except ValueError:
        return False


def h64(text):
    """8-byte hash as int: keeps the duplicate sets small enough for the full release."""
    return int.from_bytes(hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest(), "big")


def sha256(path):
    d = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            d.update(block)
    return d.hexdigest()


class Issues:
    """Collects row-level problems; counts all, writes at most `cap` rows per (table, check)."""

    def __init__(self, path, cap):
        self.f = open(path, "w", newline="", encoding="utf-8")
        self.w = csv.writer(self.f)
        self.w.writerow(["table", "check", "severity", "source_row_id", "delivery_id", "column", "value", "detail"])
        self.cap = cap
        self.counts = collections.Counter()

    def add(self, table, check, severity, row_id="", delivery="", column="", value="", detail=""):
        self.counts[(table, check, severity)] += 1
        if self.counts[(table, check, severity)] <= self.cap:
            self.w.writerow([table, check, severity, row_id, delivery, column, value, detail])

    def close(self):
        self.f.close()


def check_file(table, path, manifest, cutoffs, issues):
    s = SCHEMAS[table]
    rec = {"file": os.path.basename(path), "bytes": os.path.getsize(path), "sha256": sha256(path)}
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        rec["header_ok"] = header == s["columns"]
        if not rec["header_ok"]:
            missing = [c for c in s["columns"] if c not in header]
            extra = [c for c in header if c not in s["columns"]]
            rec["header_problem"] = {"missing": missing, "unexpected": extra,
                                     "order_differs": not missing and not extra}
            issues.add(table, "header_mismatch", "error", detail=json.dumps(rec["header_problem"]))
            if missing:
                return rec  # cannot check rows without the expected columns
        idx = {c: header.index(c) for c in s["columns"]}
        has_row_id = "source_row_id" in idx

        rows = 0
        per_delivery = collections.Counter()
        versions = collections.Counter()
        enum_values = {c: collections.Counter() for c in s["enums"]}
        currency_values = collections.Counter()
        blanks = collections.Counter()
        leading_zero_refs = 0
        row_ids, contents = set(), set()
        exact_dupes = 0
        latest = {}             # key+version hash -> (content hash, source_row_id)
        conflicts = 0
        visible = collections.Counter()
        intervals = collections.defaultdict(list)
        width = len(header)
        key_cols = s["key"] + (["version"] if s["versioned"] else [])
        content_cols = [c for c in s["columns"] if c not in ("source_row_id", "delivery_id")]
        ref_cols = [c for c in s["columns"] if c.endswith("_reference")]

        for line in reader:
            rows += 1
            if rows % 1_000_000 == 0:
                print(f"  {table}: {rows:,} rows", flush=True)
            if len(line) != width:
                issues.add(table, "wrong_field_count", "error", value=str(len(line)), detail=f"expected {width}")
                continue
            g = lambda c: line[idx[c]]
            rid = g("source_row_id") if has_row_id else ""
            did = g("delivery_id")

            # delivery checks
            if table != "delivery_manifests":
                per_delivery[did] += 1
                m = manifest.get(did)
                if m is None:
                    issues.add(table, "unknown_delivery_id", "error", rid, did)
                else:
                    if m["source_table"] != table:
                        issues.add(table, "delivery_for_other_table", "error", rid, did, value=m["source_table"])
                    for name, cut in cutoffs.items():
                        if m["delivered_at"] and m["delivered_at"] <= cut:
                            visible[name] += 1

            # field checks
            for c in s["required"]:
                if g(c) == "":
                    issues.add(table, "required_blank", "data_quality", rid, did, c)
            for c in s["columns"]:
                if g(c) == "":
                    blanks[c] += 1
            for c in s["ints"]:
                v = g(c)
                if v != "" and not INT_RE.match(v):
                    issues.add(table, "not_an_integer", "data_quality", rid, did, c, v)
            for c in s["timestamps"]:
                v = g(c)
                if v != "" and not valid_ts(v):
                    issues.add(table, "bad_timestamp", "data_quality", rid, did, c, v)
            for c in s["dates"]:
                v = g(c)
                if v != "" and not valid_date(v):
                    issues.add(table, "bad_date", "data_quality", rid, did, c, v)
            for c in s["currency"]:
                v = g(c)
                currency_values[v] += 1
                if v not in CURRENCIES:
                    issues.add(table, "bad_currency", "data_quality", rid, did, c, v)
            for c, allowed in s["enums"].items():
                v = g(c)
                enum_values[c][v] += 1
                if v not in allowed:
                    issues.add(table, "unexpected_code", "warning", rid, did, c, v)
            for c in ref_cols:
                if g(c).startswith("0"):
                    leading_zero_refs += 1
            if s["versioned"]:
                versions[g("version")] += 1

            # uniqueness, replays and same-version conflicts
            if has_row_id:
                rh = h64(rid)
                if rh in row_ids:
                    issues.add(table, "duplicate_source_row_id", "error", rid, did)
                row_ids.add(rh)
            content = SEP.join(g(c) for c in content_cols)
            ch = h64(content)
            if ch in contents:
                exact_dupes += 1
                issues.add(table, "exact_duplicate_replay", "data_quality", rid, did)
                continue  # a replay contributes once; it cannot also be a conflict
            contents.add(ch)
            kh = h64(SEP.join(g(c) for c in key_cols))
            if kh in latest:
                conflicts += 1
                first_rid = latest[kh][1]
                issues.add(table, "same_version_conflict", "data_quality", rid, did,
                           ",".join(key_cols), SEP.join(g(c) for c in key_cols).replace(SEP, "|"),
                           f"conflicts with {first_rid}")
            else:
                latest[kh] = (ch, rid)

            if table == "terminal_assignments":
                intervals[(g("terminal_system"), g("terminal_id"))].append((g("valid_from"), g("valid_to"), rid))

    # delivery row counts against the manifest
    if table != "delivery_manifests":
        declared = {d: m["declared_row_count"] for d, m in manifest.items() if m["source_table"] == table}
        mismatches = 0
        for d, n in declared.items():
            if per_delivery.get(d, 0) != n:
                mismatches += 1
                issues.add(table, "row_count_vs_manifest", "error", delivery=d,
                           value=str(per_delivery.get(d, 0)), detail=f"declared {n}")
        rec["deliveries"] = len(per_delivery)
        rec["deliveries_declared"] = len(declared)
        rec["row_count_mismatches"] = mismatches
        if cutoffs:
            rec["rows_delivered_by_cutoff"] = dict(visible)

    if table == "terminal_assignments":
        bad, overlaps = 0, 0
        for term, ivs in intervals.items():
            ivs.sort()
            for a, b in zip(ivs, ivs[1:]):
                if b[0] < a[1]:
                    overlaps += 1
                    issues.add(table, "overlapping_assignment", "data_quality", b[2], column="valid_from",
                               value=b[0], detail=f"overlaps {a[2]} for {term[0]}/{term[1]}")
            for frm, to, rid in ivs:
                if not frm < to:
                    bad += 1
                    issues.add(table, "valid_from_not_before_valid_to", "data_quality", rid, value=f"{frm}..{to}")
        rec["terminals"] = len(intervals)
        rec["overlapping_assignments"] = overlaps

    rec.update({
        "rows": rows,
        "distinct_keys": len(latest),
        "exact_duplicates": exact_dupes,
        "same_version_conflicts": conflicts,
        "blank_values": dict(blanks),
        "reference_values_with_leading_zero": leading_zero_refs,
    })
    if s["versioned"]:
        rec["versions"] = dict(sorted(versions.items()))
    if s["currency"]:
        rec["currencies"] = dict(currency_values)
    if s["enums"]:
        rec["codes"] = {c: dict(v) for c, v in enum_values.items()}
    return rec


def load_manifest(path, issues):
    manifest = {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            n = r.get("declared_row_count", "")
            if r["delivery_id"] in manifest:
                issues.add("delivery_manifests", "duplicate_delivery_id", "error", delivery=r["delivery_id"])
            manifest[r["delivery_id"]] = {
                "source_table": r.get("source_table", ""),
                "delivered_at": r.get("delivered_at", "") if valid_ts(r.get("delivered_at", "")) else "",
                "declared_row_count": int(n) if INT_RE.match(n) else -1,
            }
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="folder with the nine CSV files (development_N or full_N)")
    ap.add_argument("--output-dir", required=True, help="results go to <output-dir>/<run>/")
    ap.add_argument("--run", required=True, help="name of this run, e.g. development or full")
    ap.add_argument("--cutoffs", nargs="*", default=["2026-02-01T08:00:00Z", "2026-02-02T08:00:00Z"],
                    help="reporting cutoffs (C1 C2); rows delivered by each are counted")
    ap.add_argument("--max-issues", type=int, default=5000, help="rows written to issues.csv per table and check")
    a = ap.parse_args()
    if not os.path.isdir(a.input):
        sys.exit(f"--input must be a folder with the nine CSV files: {a.input!r} not found")
    a.output = os.path.join(a.output_dir, a.run)
    a.input_dir = a.input

    os.makedirs(a.output, exist_ok=True)
    started = time.time()
    started_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cutoffs = {f"C{i + 1}": c for i, c in enumerate(a.cutoffs)}
    for c in cutoffs.values():
        if not valid_ts(c):
            sys.exit(f"bad cutoff {c!r}: use 2026-02-01T08:00:00Z")

    issues = Issues(os.path.join(a.output, "issues.csv"), a.max_issues)
    files, missing = {}, []
    manifest = {}
    for table in ORDER:
        path = os.path.join(a.input_dir, f"{table}.csv")
        if not os.path.exists(path):
            missing.append(table)
            issues.add(table, "file_missing", "error", detail=path)
            continue
        print(f"checking {table} ...", flush=True)
        if table == "delivery_manifests":
            manifest = load_manifest(path, issues)
        files[table] = check_file(table, path, manifest, cutoffs, issues)
    issues.close()

    by_severity = collections.Counter()
    checks = collections.defaultdict(dict)
    for (table, check, severity), n in sorted(issues.counts.items()):
        by_severity[severity] += n
        checks[table][check] = {"severity": severity, "count": n}
    status = "FAIL" if by_severity["error"] else ("PASS_WITH_FINDINGS" if by_severity else "PASS")

    record = {
        "run": a.run,
        "validator_version": VALIDATOR_VERSION,
        "started_at": started_at,
        "duration_seconds": round(time.time() - started, 1),
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "input_dir": os.path.abspath(a.input_dir),
        "output_dir": os.path.abspath(a.output),
        "cutoffs": cutoffs,
        "status": status,
        "issue_totals": dict(by_severity),
        "missing_files": missing,
        "checks": checks,
        "files": files,
    }
    with open(os.path.join(a.output, "run_record.json"), "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)

    print(f"\nstatus: {status}  {dict(by_severity)}")
    for table, cs in checks.items():
        for check, v in cs.items():
            print(f"  {table:26} {check:32} {v['severity']:13} {v['count']:>8,}")
    print(f"wrote {os.path.join(a.output, 'run_record.json')} and issues.csv")
    sys.exit(2 if by_severity["error"] else 0)


if __name__ == "__main__":
    main()
