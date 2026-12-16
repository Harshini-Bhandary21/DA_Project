# SDG-3 Health Data Warehouse

This folder contains a small, traditional relational data warehouse built from
the project's World Bank health-indicator CSV. It is separate from the Flask
application and does not change the app's data or behavior.

## Architecture

```text
CSV source
   |
   v
stg_health_raw (staging; source-shaped, wide rows)
   |
   +--> dim_country
   +--> dim_year
   +--> dim_indicator
   +--> dim_source
   |
   v
fact_health_indicator (star schema)
   |
   v
OLAP queries in olap_queries.sql
```

The starter implementation uses SQLite so it can be run locally without a
database server. The same logical model can be ported to PostgreSQL, SQL Server,
MySQL or a cloud warehouse.

## Star schema and grain

**Fact table:** `fact_health_indicator`

**Grain:** one row per source country, calendar year and health indicator.
For example, Afghanistan + 1970 + life expectancy is one fact row. The ETL
creates a row even when the source indicator is missing; the measure is then
`NULL` and `observation_status` is `missing`. It does not impute or invent
measurements.

**Dimensions:**

- `dim_country`: country name, ISO3 code, region and income group.
- `dim_year`: calendar year, decade and date boundaries.
- `dim_indicator`: World Bank indicator code, name, unit, category and
  aggregation guidance.
- `dim_source`: source system, source URL and source filename.

Dimension surrogate keys connect the fact table to descriptive attributes.
Natural source keys (ISO3, year, indicator code and source name) are retained in
the dimensions for traceability. The country dimension currently uses **SCD
Type 1** behavior: the latest attributes replace older attributes; historical
region or income-group changes are not tracked.

## Measure and aggregation

`fact_health_indicator.measure_value` is the numeric measure. Its meaning and
unit are determined by `dim_indicator`. The observation status is a data-quality
flag, not a measure.

Health indicators have different units, so never add values across different
indicators. Most rates, percentages, life expectancy, GDP per capita and
expenditure-per-capita measures are non-additive. Use a weighted average or
recalculate the ratio from its numerator and denominator when combining
countries. Population can be summed across countries for a single year, but
should not be summed across years.

See `dim_indicator.aggregation_rule` for indicator-specific guidance. This
metadata is a reminder, not an automatic aggregation engine.

## Build or refresh the warehouse

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe datawarehouse\load_warehouse.py
```

By default, the loader reads `data\sdg3_health_raw.csv` and creates or fully
refreshes `datawarehouse\health_data_warehouse.sqlite`.

To load a different CSV or choose another database path:

```powershell
.\.venv\Scripts\python.exe datawarehouse\load_warehouse.py --csv data\live_raw.csv --db datawarehouse\health_live.sqlite
```

The refresh is transactional: a failed load is rolled back rather than leaving
a partially refreshed warehouse. The loader uses only Python's standard
library.

## OLAP examples

Open `olap_queries.sql` in a SQLite client, or run a query with Python:

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect(r'datawarehouse\health_data_warehouse.sqlite'); print(c.execute('SELECT i.indicator_name, AVG(f.measure_value) FROM fact_health_indicator f JOIN dim_indicator i USING(indicator_key) JOIN dim_year y USING(year_key) WHERE y.calendar_year=2024 AND i.indicator_code=? GROUP BY i.indicator_name', ('SP.DYN.LE00.IN',)).fetchall())"
```

Included query patterns demonstrate filtering, roll-up, drill-down, pivoting,
ranking and completeness checks.

## Data-warehouse concepts demonstrated

- **Staging:** source-shaped records in `stg_health_raw`.
- **ETL:** extract from CSV, validate required fields, load dimensions, then
  transform indicator columns into fact rows.
- **Star schema:** one central fact table connected to descriptive dimensions.
- **Fact grain:** explicitly defined country-year-indicator observation.
- **Measures:** numeric indicator values with indicator-specific units and
  aggregation behavior.
- **Surrogate keys:** integer warehouse keys in dimensions and facts.
- **Natural keys:** source identifiers retained for traceability and
  idempotent full refresh.
- **Data quality:** source-missing values are retained as NULL with a status
  flag; no model imputation is applied.
- **OLAP:** roll-up, drill-down, slice, dice, pivot and ranking query examples.
- **Refresh strategy:** full replacement inside a database transaction.
- **History policy:** Type 1 country attributes; the project does not supply
  historical versions of those attributes.
