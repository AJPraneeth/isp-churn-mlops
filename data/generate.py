"""Create the synthetic churn dataset. No real customer is represented.

Churn is drawn from a probability that depends on the features plus noise, so
the problem is learnable but not perfectly separable.
"""

import csv
import math
from pathlib import Path

import numpy as np

SEED = 20261231
SIZES = {"train": 3200, "test": 800}
HEADER = [
    "tenure_months", "monthly_charge_lkr", "support_calls_90d", "downtime_hours_30d",
    "late_payments_6m", "usage_change_pct", "contract", "churned",
]


def customer(rng):
    contract = str(rng.choice(["month_to_month", "one_year", "two_year"], p=[0.55, 0.28, 0.17]))
    tenure = int(min(120, rng.gamma(2.0, 14.0)))
    charge = round(float(np.clip(rng.normal(4200, 1500), 990, 12000)), 2)
    downtime = round(float(min(120, rng.exponential(5.0))), 1)
    calls = int(min(20, rng.poisson(0.8 + 0.12 * downtime)))
    late = int(rng.binomial(6, 0.12))
    usage = round(float(np.clip(rng.normal(0, 25), -95, 150)), 1)
    logit = (
        -1.75
        - 0.035 * (tenure - 28)
        + 0.00022 * (charge - 4200)
        + 0.42 * (calls - 1.4)
        + 0.06 * (downtime - 5)
        + 0.30 * late
        - 0.020 * usage
        + {"month_to_month": 0.75, "one_year": -0.55, "two_year": -1.3}[contract]
        + rng.normal(0, 0.7)
    )
    churned = int(rng.random() < 1 / (1 + math.exp(-logit)))
    return [tenure, charge, calls, downtime, late, usage, contract, churned]


def main():
    rng = np.random.default_rng(SEED)
    folder = Path(__file__).resolve().parent
    for split, size in SIZES.items():
        with (folder / f"{split}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(HEADER)
            writer.writerows(customer(rng) for _ in range(size))


if __name__ == "__main__":
    main()
