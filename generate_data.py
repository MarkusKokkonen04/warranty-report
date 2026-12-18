"""Generate simulated warranty data for the Power BI warranty report.

All companies, installations and amounts are fictional. A fixed random seed
makes every run produce the same numbers.

Simulation rules
----------------
* Each installation is delivered in one month of 2024-2025. The warranty
  starts on the delivery date and lasts 24 months.
* A warranty provision of 2 % of the contract value is booked in the
  delivery month (movement type "Addition", positive amount).
* Warranty costs use the provision ("Usage", negative amount). Costs that
  exceed the remaining provision are expensed directly and create no
  provision movement.
* When the warranty ends, any unused provision is released ("Release",
  negative amount). The sum of all movements is therefore the balance.
* The data covers 2024-01-01 to 2026-12-31.
* Three kinds of data quality errors are planted in warranty_costs, 8 rows
  each: costs without an installation, costs posted to the wrong WBS element
  and duplicated rows. Duplicates and costs without an installation do not
  use the provision.
"""

from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
N_INSTALLATIONS = 80
N_ERRORS = 8  # rows per error type
PROVISION_RATE = 0.02
WARRANTY_MONTHS = 24
COST_PROBABILITY = 0.23  # chance of a cost in a given warranty month
DATA_START = pd.Timestamp("2024-01-01")
DATA_END = pd.Timestamp("2026-12-31")

COMPANIES = [
    ("C01", "Northbay Marine Oy", "Finland"),
    ("C02", "Skagen Propulsion AB", "Sweden"),
    ("C03", "Fjordline Power AS", "Norway"),
]
PRODUCT_LINES = ["Engines", "Propulsion", "Gas Systems", "Automation"]
COST_TYPES = ["Labour", "Spare parts", "Travel", "Subcontracting"]


def month_start(ts):
    return pd.Timestamp(ts.year, ts.month, 1)


def make_installations(rng):
    rows = []
    months = pd.date_range("2024-01-01", "2025-12-01", freq="MS")
    for i in range(1, N_INSTALLATIONS + 1):
        company_id = COMPANIES[rng.integers(len(COMPANIES))][0]
        delivery = months[rng.integers(len(months))] + pd.Timedelta(days=int(rng.integers(0, 28)))
        rows.append({
            "installation_id": f"INS{i:03d}",
            "company_id": company_id,
            "product_line": PRODUCT_LINES[rng.integers(len(PRODUCT_LINES))],
            "delivery_date": delivery,
            "warranty_start": delivery,
            "warranty_end": delivery + pd.DateOffset(months=WARRANTY_MONTHS) - pd.Timedelta(days=1),
            "contract_value_eur": round(float(rng.uniform(1_000_000, 6_000_000)), -3),
            "wbs_element": f"W-{company_id}-{i:04d}",
        })
    return pd.DataFrame(rows)


def make_clean_costs(rng, installations):
    rows = []
    for inst in installations.itertuples():
        severity = rng.lognormal(0, 0.6)  # some installations are more troublesome
        for m in pd.date_range(month_start(inst.warranty_start), month_start(inst.warranty_end), freq="MS"):
            if m > DATA_END or rng.random() > COST_PROBABILITY:
                continue
            day = m + pd.Timedelta(days=int(rng.integers(0, 28)))
            day = min(max(day, inst.warranty_start), inst.warranty_end, DATA_END)
            rows.append({
                "posting_date": day,
                "company_id": inst.company_id,
                "installation_id": inst.installation_id,
                "wbs_element": inst.wbs_element,
                "cost_type": COST_TYPES[rng.integers(len(COST_TYPES))],
                "cost_eur": round(float(rng.lognormal(np.log(6000), 0.8) * severity), 2),
            })
    costs = pd.DataFrame(rows).sort_values(["posting_date", "installation_id"], ignore_index=True)
    costs.insert(0, "cost_id", [f"WC{i:05d}" for i in range(1, len(costs) + 1)])
    costs["error"] = ""
    return costs


def plant_errors(rng, costs, installations):
    """Add the three data quality error types, N_ERRORS rows each."""
    costs = costs.copy()
    next_id = len(costs) + 1

    # 1. Wrong WBS: real cost, but posted to another installation's WBS element.
    wrong_idx = rng.choice(costs.index, N_ERRORS, replace=False)
    for idx in wrong_idx:
        own = costs.at[idx, "wbs_element"]
        same_company = installations[(installations.company_id == costs.at[idx, "company_id"])
                                     & (installations.wbs_element != own)]
        costs.at[idx, "wbs_element"] = same_company.wbs_element.iloc[rng.integers(len(same_company))]
        costs.at[idx, "error"] = "wrong_wbs"

    extra = []
    # 2. Missing installation: cost posted to a WBS element no installation owns.
    days = pd.date_range(DATA_START, DATA_END, freq="D")
    for k in range(N_ERRORS):
        company_id = COMPANIES[rng.integers(len(COMPANIES))][0]
        extra.append({
            "cost_id": f"WC{next_id:05d}",
            "posting_date": days[rng.integers(len(days))],
            "company_id": company_id,
            "installation_id": "",
            "wbs_element": f"W-{company_id}-9{k:03d}",
            "cost_type": COST_TYPES[rng.integers(len(COST_TYPES))],
            "cost_eur": round(float(rng.lognormal(np.log(9000), 0.6)), 2),
            "error": "missing_installation",
        })
        next_id += 1

    # 3. Duplicates: an exact copy of a clean row with a new cost_id.
    clean_idx = costs.index[costs.error == ""]
    for idx in rng.choice(clean_idx, N_ERRORS, replace=False):
        row = costs.loc[idx].to_dict()
        row.update({"cost_id": f"WC{next_id:05d}", "error": "duplicate"})
        extra.append(row)
        next_id += 1

    return pd.concat([costs, pd.DataFrame(extra)], ignore_index=True)


def make_provision_movements(installations, costs):
    """Additions, usage and releases per installation and month."""
    usable = costs[costs.error.isin(["", "wrong_wbs"])].copy()
    usable["month"] = usable.posting_date.map(month_start)
    monthly_costs = usable.groupby(["installation_id", "month"]).cost_eur.sum()

    rows = []
    for inst in installations.itertuples():
        balance = round(inst.contract_value_eur * PROVISION_RATE, 2)
        rows.append((month_start(inst.delivery_date), inst, "Addition", balance))
        if inst.installation_id in monthly_costs.index.get_level_values(0):
            for month, cost in monthly_costs.loc[inst.installation_id].items():
                used = round(min(cost, balance), 2)
                if used > 0:
                    rows.append((month, inst, "Usage", -used))
                    balance = round(balance - used, 2)
        if inst.warranty_end <= DATA_END and balance > 0:
            rows.append((month_start(inst.warranty_end), inst, "Release", -balance))

    movements = pd.DataFrame([{
        "month": month,
        "company_id": inst.company_id,
        "installation_id": inst.installation_id,
        "movement_type": kind,
        "amount_eur": amount,
    } for month, inst, kind, amount in rows])
    order = {"Addition": 0, "Usage": 1, "Release": 2}
    movements = movements.sort_values(["month", "installation_id", "movement_type"],
                                      key=lambda s: s.map(order) if s.name == "movement_type" else s,
                                      ignore_index=True)
    movements.insert(0, "movement_id", [f"PM{i:05d}" for i in range(1, len(movements) + 1)])
    return movements


def make_budget(rng, installations, costs):
    """Monthly budget per company: active installations x average cost per installation-month."""
    months = pd.date_range(DATA_START, "2026-12-01", freq="MS")
    active = {}
    for inst in installations.itertuples():
        for m in months:
            if month_start(inst.warranty_start) <= m <= month_start(inst.warranty_end):
                active[(inst.company_id, m)] = active.get((inst.company_id, m), 0) + 1
    # every real cost: wrong WBS and missing installation rows are real costs, duplicates are not
    real = costs[costs.error != "duplicate"].cost_eur.sum()
    rate = real / sum(active.values())

    rows = []
    for (company_id, m), n in sorted(active.items()):
        rows.append({
            "company_id": company_id,
            "month": m,
            "budget_eur": round(n * rate * rng.uniform(0.85, 1.15), -2),
        })
    return pd.DataFrame(rows)


def generate(seed=SEED):
    rng = np.random.default_rng(seed)
    companies = pd.DataFrame(COMPANIES, columns=["company_id", "company_name", "country"])
    installations = make_installations(rng)
    costs = plant_errors(rng, make_clean_costs(rng, installations), installations)
    movements = make_provision_movements(installations, costs)
    budget = make_budget(rng, installations, costs)
    costs = costs.sort_values("cost_id", ignore_index=True)
    return {
        "companies": companies,
        "installations": installations,
        "warranty_costs": costs,
        "provision_movements": movements,
        "budget": budget,
    }


def check_figures(tables):
    """Numbers to compare against the Power BI report."""
    costs, mov = tables["warranty_costs"], tables["provision_movements"]
    by_error = costs.groupby("error").cost_eur.agg(["count", "sum"])
    return {
        "Warranty costs total": costs.cost_eur.sum(),
        # the report's YTD measure leaves duplicates out
        "Warranty costs YTD Dec 2025 excl. duplicates":
            costs[(costs.posting_date.dt.year == 2025) & (costs.error != "duplicate")].cost_eur.sum(),
        "Closing balance Dec 2025": mov[mov.month <= "2025-12-01"].amount_eur.sum(),
        "Closing balance Dec 2026": mov.amount_eur.sum(),
        "Missing installation rows / EUR": tuple(by_error.loc["missing_installation"]),
        "Wrong WBS rows / EUR": tuple(by_error.loc["wrong_wbs"]),
        "Duplicate rows / EUR": tuple(by_error.loc["duplicate"]),
    }


def main():
    out = Path(__file__).parent / "data"
    out.mkdir(exist_ok=True)
    tables = generate()
    for name, df in tables.items():
        df = df.drop(columns="error", errors="ignore")  # the answer key is not part of the data
        df.to_csv(out / f"{name}.csv", index=False, date_format="%Y-%m-%d")
        print(f"{name}.csv: {len(df)} rows")
    print()
    for label, value in check_figures(tables).items():
        if isinstance(value, tuple):
            print(f"{label}: {int(value[0])} rows, {value[1]:,.2f} EUR")
        else:
            print(f"{label}: {value:,.2f} EUR")


if __name__ == "__main__":
    main()
