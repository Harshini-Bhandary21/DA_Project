# SDG-3 Data Warehouse Project

This is a standalone Traditional Data Warehouse project for the SDG-3 health
dataset. It is independent of the Flask website and the other project folder:
it includes its own input CSV and creates its own SQLite database.

## Requirements

- Windows
- Python 3.10 or later
- No third-party Python packages are needed

## Run it

From File Explorer, double-click `run.bat`, or open PowerShell in this folder
and run:

```powershell
.\run.bat
```

The launcher reads `data\sdg3_health_raw.csv`, creates or fully refreshes
`datawarehouse\health_data_warehouse.sqlite`, then opens the local dashboard at
http://127.0.0.1:8765. Keep the console window open while using the dashboard;
press Ctrl+C there to stop the local server. Refresh is transactional; a failed
load rolls back instead of leaving partially refreshed tables.

You can also run only the loader to build the database without opening the
dashboard:

```powershell
py -3 datawarehouse\load_warehouse.py
```

To load another CSV or use a different database:

```powershell
py -3 datawarehouse\load_warehouse.py --csv data\sdg3_health_raw.csv --db datawarehouse\another.sqlite
```

`dashboard.py` uses only Python's standard-library HTTP server and binds to
127.0.0.1, so it is available only on your own computer. It supports indicator,
year, region and income-group filters; missing-value display; country-year
trends; and warehouse coverage totals.

## Warehouse design

### Star schema

The central fact table is `fact_health_indicator`, joined to four dimensions:

- `dim_country`: country name, ISO3 code, region and income group.
- `dim_year`: year, decade, and beginning/end dates.
- `dim_indicator`: indicator name, source code, unit, category and aggregation
  guidance.
- `dim_source`: data source URL and input filename.

`stg_health_raw` is the staging table. It retains the original wide CSV shape
before the ETL turns indicator columns into rows in the fact table.

### Fact grain

One fact row represents **one country, one calendar year, and one indicator**.
For example, India + 2020 + life expectancy is one row. The fact table has
dimension surrogate keys and a composite primary key that enforces this grain.

### Measures

`fact_health_indicator.measure_value` is the numeric measure. Its unit and
meaning are looked up using `indicator_key` in `dim_indicator`. The
`observation_status` column is a data-quality flag (`observed` or `missing`),
not a measure.

The ETL keeps source-missing values as NULL; it does not impute values. Never
sum values across different indicators or units. Most rates, percentages,
life-expectancy and per-capita indicators are non-additive and require a
carefully selected weighted average or ratio recalculation. Population can be
summed across countries for a single year, but not across years. Indicator-level
guidance is stored in `dim_indicator.aggregation_rule`.

### Other warehouse concepts

- **ETL:** extract from CSV; validate source fields; load the staging table;
  populate dimensions; transform each indicator into a fact row.
- **Surrogate keys:** integer dimension keys used by the fact table.
- **Natural keys:** source ISO3, year, indicator code and source name retained
  for traceability.
- **SCD policy:** country attributes use Type 1 (latest value replaces the
  old value); this source does not provide historical dimension versions.
- **OLAP:** `datawarehouse\olap_queries.sql` demonstrates slice, dice, roll-up,
  drill-down, pivot, ranking and missing-data checks.

## Project files

```text
SDG3_Data_Warehouse\
  README.md
  requirements.txt
  run.bat
  dashboard.py
  dashboard.html
  data\
    sdg3_health_raw.csv
  datawarehouse\
    load_warehouse.py
    schema.sql
    olap_queries.sql
    health_data_warehouse.sqlite   (created when run)
```
