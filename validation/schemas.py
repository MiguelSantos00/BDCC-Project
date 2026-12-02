"""Expected layout of the nine source files.

Each entry lists:
  columns    exact header, in order
  key        business key (identifiers are scoped to their issuing system)
  versioned  True when the key has a `version` column (highest valid version wins)
  required   columns that must never be blank
  ints       integer columns (amounts are integer minor units)
  timestamps ISO-8601 UTC columns, e.g. 2026-01-31T17:15:21Z
  dates      ISO dates, e.g. 2026-02-01
  enums      columns with a known set of values (unknown values are reported)
  currency   columns that must be EUR or GBP
"""

CURRENCIES = {"EUR", "GBP"}

SCHEMAS = {
    "delivery_manifests": {
        "columns": ["delivery_id", "source_table", "source_file", "delivered_at", "logical_batch", "declared_row_count"],
        "key": ["delivery_id"],
        "versioned": False,
        "required": ["delivery_id", "source_table", "source_file", "delivered_at", "declared_row_count"],
        "ints": ["declared_row_count"],
        "timestamps": ["delivered_at"],
        "dates": [],
        "enums": {},
        "currency": [],
    },
    "gateway_requests": {
        "columns": ["source_row_id", "delivery_id", "gateway_system", "gateway_reference", "request_timestamp",
                    "customer_id", "card_token", "issuer_bank_id", "terminal_system", "terminal_id", "operation_cd",
                    "payment_method_cd", "service_id", "channel_cd", "terminal_country_cd", "card_country_cd",
                    "currency_cd", "requested_amount_minor", "response_cd", "entry_mode_cd", "authentication_cd",
                    "device_id"],
        "key": ["gateway_system", "gateway_reference"],
        "versioned": False,
        "required": ["source_row_id", "delivery_id", "gateway_system", "gateway_reference", "request_timestamp",
                     "terminal_system", "terminal_id", "currency_cd", "requested_amount_minor"],
        "ints": ["requested_amount_minor"],
        "timestamps": ["request_timestamp"],
        "dates": [],
        "enums": {"operation_cd": {"PURCHASE"}, "response_cd": {"APPROVED"}, "channel_cd": {"WEB", "APP", "POS"}},
        "currency": ["currency_cd"],
    },
    "processor_events": {
        "columns": ["source_row_id", "delivery_id", "processor_system", "event_id", "version", "processor_reference",
                    "event_type", "effective_at", "amount_minor", "currency_cd", "settlement_due_at",
                    "related_event_id"],
        "key": ["processor_system", "event_id"],
        "versioned": True,
        "required": ["source_row_id", "delivery_id", "processor_system", "event_id", "version",
                     "processor_reference", "event_type", "effective_at", "amount_minor", "currency_cd",
                     "settlement_due_at"],
        "ints": ["version", "amount_minor"],
        "timestamps": ["effective_at", "settlement_due_at"],
        "dates": [],
        "enums": {"event_type": {"AUTHORISATION", "CAPTURE", "REVERSAL"}},
        "currency": ["currency_cd"],
    },
    "refund_events": {
        "columns": ["source_row_id", "delivery_id", "processor_system", "refund_id", "version", "processor_reference",
                    "capture_event_id", "refund_status", "effective_at", "amount_minor", "currency_cd"],
        "key": ["processor_system", "refund_id"],
        "versioned": True,
        "required": ["source_row_id", "delivery_id", "processor_system", "refund_id", "version",
                     "processor_reference", "capture_event_id", "refund_status", "effective_at", "amount_minor",
                     "currency_cd"],
        "ints": ["version", "amount_minor"],
        "timestamps": ["effective_at"],
        "dates": [],
        "enums": {"refund_status": {"REQUESTED", "COMPLETED"}},
        "currency": ["currency_cd"],
    },
    "settlement_lines": {
        "columns": ["source_row_id", "delivery_id", "provider_system", "posting_id", "version", "provider_reference",
                    "posting_type", "effective_at", "booking_date", "bank_id", "currency_cd", "signed_amount_minor"],
        "key": ["provider_system", "posting_id"],
        "versioned": True,
        # bank_id is deliberately optional: a missing bank becomes UNKNOWN in the close
        "required": ["source_row_id", "delivery_id", "provider_system", "posting_id", "version",
                     "provider_reference", "posting_type", "effective_at", "booking_date", "currency_cd",
                     "signed_amount_minor"],
        "ints": ["version", "signed_amount_minor"],
        "timestamps": ["effective_at"],
        "dates": ["booking_date"],
        "enums": {"posting_type": {"CAPTURE", "REFUND", "REVERSAL"}},
        "currency": ["currency_cd"],
    },
    "reference_mappings": {
        "columns": ["source_row_id", "delivery_id", "mapping_system", "mapping_id", "version", "from_system",
                    "from_reference", "gateway_system", "gateway_reference", "effective_at"],
        "key": ["mapping_system", "mapping_id"],
        "versioned": True,
        "required": ["source_row_id", "delivery_id", "mapping_system", "mapping_id", "version", "from_system",
                     "from_reference", "gateway_system", "gateway_reference", "effective_at"],
        "ints": ["version"],
        "timestamps": ["effective_at"],
        "dates": [],
        "enums": {},
        "currency": [],
    },
    "terminal_assignments": {
        "columns": ["source_row_id", "delivery_id", "terminal_system", "assignment_id", "terminal_id", "merchant_id",
                    "acquiring_bank_id", "country_cd", "valid_from", "valid_to"],
        "key": ["terminal_system", "assignment_id"],
        "versioned": False,
        "required": ["source_row_id", "delivery_id", "terminal_system", "assignment_id", "terminal_id",
                     "merchant_id", "acquiring_bank_id", "valid_from", "valid_to"],
        "ints": [],
        "timestamps": ["valid_from", "valid_to"],
        "dates": [],
        "enums": {},
        "currency": [],
    },
    "merchant_campaigns": {
        "columns": ["source_row_id", "delivery_id", "merchant_system", "campaign_id", "merchant_id", "campaign_start",
                    "campaign_end", "channel_cd", "offer_type", "discount_basis_points"],
        "key": ["merchant_system", "campaign_id"],
        "versioned": False,
        "required": ["source_row_id", "delivery_id", "merchant_system", "campaign_id", "merchant_id"],
        "ints": ["discount_basis_points"],
        "timestamps": [],
        "dates": ["campaign_start", "campaign_end"],
        "enums": {},
        "currency": [],
    },
    "terminal_service_tickets": {
        "columns": ["source_row_id", "delivery_id", "terminal_system", "ticket_id", "terminal_id", "opened_at",
                    "closed_at", "issue_category", "priority", "ticket_status"],
        "key": ["terminal_system", "ticket_id"],
        "versioned": False,
        # closed_at is blank while a ticket is OPEN
        "required": ["source_row_id", "delivery_id", "terminal_system", "ticket_id", "terminal_id", "opened_at"],
        "ints": [],
        "timestamps": ["opened_at", "closed_at"],
        "dates": [],
        "enums": {"ticket_status": {"OPEN", "CLOSED"}},
        "currency": [],
    },
}

# The manifest must be read first: every other file is checked against it.
ORDER = ["delivery_manifests"] + [t for t in SCHEMAS if t != "delivery_manifests"]
