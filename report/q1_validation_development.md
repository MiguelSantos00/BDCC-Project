# Q1: source validation

Before computing any amounts, the Docker validator checked the 9 source files of both releases.

**Result:** no file is broken or incomplete in either release. Every delivery has the number of rows the manifest declares (829 deliveries in development, 830 in full). The bad rows the validator found are removed or quarantined by the pipeline before the reconciliation.

| Problem | Where | Development | Full | What we do |
|---|---|--:|--:|---|
| Same row delivered twice (replay) | gateway, processor, mappings, refunds, settlement | 433 | 107 102 | Keep one copy |
| Same event and version, different amount (conflict) | processor_events | 40 | 9 523 | Quarantine → HOLD |
| Amount is `not_recorded` | processor_events (captures) | 39 | 9 553 | Quarantine → HOLD |
| Date is `2026-99-99` | processor_events (captures) | 46 | 9 712 | Quarantine → HOLD |
| **Total bad rows** | | **558** | **135 890** | |
| Rows checked | all 9 files | 109 089 | 16 211 021 | |

The full release confirms D = 2026-01-31: 308 455 payment requests on that day, compared with about 122 700 on each of the previous days.

The totals are in `run_record.json` and examples of each problem in `issues.csv` (`BDCC_GROUP_N/validation_output/development/` and `.../full/`). For the full release, `issues.csv` keeps up to 5 000 example rows per check; the counts in `run_record.json` are complete.
