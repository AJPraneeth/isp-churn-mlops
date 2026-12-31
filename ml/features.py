"""Input contract shared by training, evaluation, serving and the application.

Standard library only, so the Lambda function can validate a request with the
same rules as the model container without shipping scikit-learn.
"""

CONTRACTS = ("month_to_month", "one_year", "two_year")

# name: (type, minimum, maximum)
NUMERIC = {
    "tenure_months": (int, 0, 240),
    "monthly_charge_lkr": (float, 500, 50000),
    "support_calls_90d": (int, 0, 60),
    "downtime_hours_30d": (float, 0, 720),
    "late_payments_6m": (int, 0, 6),
    "usage_change_pct": (float, -100, 500),
}
FEATURES = (*NUMERIC, "contract")

# One entry per model input column. The labels are what a retention agent reads.
COLUMN_LABELS = {
    "tenure_months": "short time as a customer",
    "monthly_charge_lkr": "high monthly charge",
    "support_calls_90d": "frequent support calls",
    "downtime_hours_30d": "recent service downtime",
    "late_payments_6m": "late payments",
    "usage_change_pct": "falling data usage",
    "contract=one_year": "one-year contract",
    "contract=two_year": "two-year contract",
}
COLUMNS = tuple(COLUMN_LABELS)


def validate(row):
    """Return a clean copy of the row, or raise ValueError naming the problem."""
    if not isinstance(row, dict):
        raise ValueError("features must be a JSON object")
    missing = sorted(set(FEATURES) - set(row))
    unknown = sorted(set(row) - set(FEATURES))
    if missing:
        raise ValueError(f"missing features: {', '.join(missing)}")
    if unknown:
        # Names are not echoed: an unexpected key could itself carry personal data.
        raise ValueError(f"{len(unknown)} unexpected feature(s)")
    clean = {}
    for name, (kind, low, high) in NUMERIC.items():
        value = row[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a number")
        if not low <= value <= high:  # also rejects NaN and infinity
            raise ValueError(f"{name} must be between {low} and {high}")
        if kind is int and value != int(value):
            raise ValueError(f"{name} must be a whole number")
        clean[name] = kind(value)
    if row["contract"] not in CONTRACTS:
        raise ValueError(f"contract must be one of {', '.join(CONTRACTS)}")
    clean["contract"] = row["contract"]
    return clean


def to_vector(row):
    """Column order follows COLUMNS. month_to_month is the reference category."""
    return [float(row[name]) for name in NUMERIC] + [
        float(row["contract"] == "one_year"),
        float(row["contract"] == "two_year"),
    ]
