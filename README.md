# Warranty provision report (Power BI)

A Power BI report that follows warranty costs, the warranty provision and cost data quality for three fictional companies. It shows monthly warranty costs against budget, a month-by-month provision roll-forward (opening balance, additions, usage, releases, closing balance) and a data quality page. The data quality page finds 24 cost rows with errors: 8 without an installation, 8 posted to the wrong WBS element and 8 duplicates, together 238,107 EUR.

![Provision roll-forward](images/provision.png)

## Data

All data is simulated with `generate_data.py`; the companies and installations are fictional. The script uses a fixed random seed, so every run gives the same numbers.

Simulation rules:

- 80 installations are delivered in 2024 and 2025. The warranty starts on delivery and lasts 24 months.
- A provision of 2 % of the contract value is booked in the delivery month.
- Warranty costs use the provision. Costs above the remaining provision are expensed directly.
- Unused provision is released when the warranty ends.
- Additions are positive and usage and releases negative, so the sum of movements is the balance.
- Three kinds of errors are planted in the cost data, 8 rows each.

| File | One row is | Rows |
| --- | --- | --- |
| `companies.csv` | a company | 3 |
| `installations.csv` | an installation: company, product line, warranty period, contract value, WBS element | 80 |
| `warranty_costs.csv` | a cost posting | 417 |
| `provision_movements.csv` | a provision movement for one installation and month | 475 |
| `budget.csv` | a company's warranty cost budget for a month | 108 |

## Data model

A star schema: three fact tables (`warranty_costs`, `provision_movements`, `budget`) and three dimensions (`Dates`, `companies`, `installations`). All relationships are one-to-many with single-direction filtering. `installations` is not related to `companies`, so company filters reach the facts by one path only.

The budget is set per company and month, not per product line. When a product line is selected in the slicer or by clicking a bar, the budget and the variance are left blank, because there is no budget to compare that product line with:

```dax
Budget =
IF (
    ISFILTERED ( installations[product_line] )
        || ISFILTERED ( warranty_costs[Product line] ),
    BLANK (),
    SUM ( budget[budget_eur] )
)
```

A duplicate is not a real cost, so the comparison with budget leaves the duplicate rows out, and the budget is built on the same basis. Wrong WBS and missing installation rows stay in: those costs happened, they were only posted to the wrong place.

```dax
Warranty costs (clean) = CALCULATE ( [Warranty costs], warranty_costs[Duplicate] = FALSE () )
```

The calendar table covers whole years from the first to the last date in any of the three fact tables, so a year with budget but no costs still shows.

![Model view](images/model.png)

## Main DAX measures

```dax
Closing balance =
CALCULATE (
    [Provision movement],
    FILTER ( ALL ( Dates ), Dates[Date] <= MAX ( Dates[Date] ) )
)
```

Sums every provision movement up to the end of the selected month. Opening balance is the closing balance minus the period's movement. In the total row of the roll-forward it is therefore the balance before the first month shown. With no year selected that is 0 €, because the data starts in January 2024. With 2025 selected it is the closing balance of 2024.

```dax
Warranty expense (P&L) = [Warranty costs] + [Provision movement]
```

What warranty costs the income statement in a period: the costs paid plus the net change in the provision. It is the last column of the roll-forward.

```dax
Duplicate =
VAR thisId = warranty_costs[cost_id]
...
RETURN
    COUNTROWS ( FILTER ( ALL ( <key columns> ), <same installation, date, type and amount> && warranty_costs[cost_id] < thisId ) ) > 0
```

Flags only the later of two identical rows, so a duplicated amount is not counted twice. The rows are flagged, not deleted, so the totals still reconcile with the ledger.

## Other pages

![Overview](images/overview.png)

![Data quality](images/dataquality.png)

## How to run

1. `pip install -r requirements.txt`
2. `python generate_data.py` writes the five CSV files to `data/`.
3. `python -m pytest` runs the tests. One of them checks the totals the report should show: warranty costs 3,600,969.35 EUR and provision balance 1,502,464.38 EUR at the end of 2026. The package versions are pinned, because NumPy does not promise the same random numbers across versions.
4. Open `WarrantyReport.pbip` in Power BI Desktop (Windows). The report reads the CSV files from `C:\warranty-report\data`. Clone the repository there, or change the `DataFolder` parameter (Transform data → Manage parameters) and refresh.

The report is saved as a Power BI project (`.pbip`), so the model (TMDL) and report pages are text files that can be read and compared in Git.
