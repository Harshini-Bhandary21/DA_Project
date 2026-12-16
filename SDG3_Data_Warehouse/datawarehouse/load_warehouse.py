"""Load the bundled SDG-3 CSV into a standalone SQLite star-schema warehouse."""

import argparse
import csv
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = PROJECT_ROOT / "data" / "sdg3_health_raw.csv"
DEFAULT_DB = Path(__file__).resolve().parent / "health_data_warehouse.sqlite"
SCHEMA_FILE = Path(__file__).resolve().parent / "schema.sql"
SOURCE_URL = "https://data.worldbank.org/"

INDICATORS = [
    ("SP.DYN.LE00.IN", "life_expectancy", "Life expectancy at birth", "years", "Health outcome", "weighted_average_not_sum", 1),
    ("SP.DYN.IMRT.IN", "infant_mortality_per_1000", "Infant mortality rate", "per 1,000 live births", "Health outcome", "rate_not_additive", 0),
    ("SP.DYN.CBRT.IN", "birth_rate_per_1000", "Crude birth rate", "per 1,000 people", "Demography", "rate_not_additive", None),
    ("SP.DYN.CDRT.IN", "death_rate_per_1000", "Crude death rate", "per 1,000 people", "Demography", "rate_not_additive", 0),
    ("SH.XPD.CHEX.GD.ZS", "health_expenditure_pct_gdp", "Current health expenditure", "% of GDP", "Health resources", "ratio_not_additive", None),
    ("SH.XPD.CHEX.PC.CD", "health_expenditure_per_capita_usd", "Health expenditure per capita", "current US$", "Health resources", "weighted_average_not_sum", None),
    ("SH.MED.PHYS.ZS", "physicians_per_1000", "Physicians", "per 1,000 people", "Health resources", "rate_not_additive", None),
    ("SH.MED.BEDS.ZS", "hospital_beds_per_1000", "Hospital beds", "per 1,000 people", "Health resources", "rate_not_additive", None),
    ("SH.STA.BASS.ZS", "basic_sanitation_pct", "People using at least basic sanitation", "% of population", "Health determinant", "weighted_average_not_sum", 1),
    ("SH.H2O.BASW.ZS", "basic_drinking_water_pct", "People using at least basic drinking water", "% of population", "Health determinant", "weighted_average_not_sum", 1),
    ("SP.POP.TOTL", "population", "Total population", "people", "Demography", "sum_across_countries_not_time", None),
    ("NY.GDP.PCAP.CD", "gdp_per_capita_usd", "GDP per capita", "current US$", "Economy", "weighted_average_not_sum", None),
    ("SP.URB.TOTL.IN.ZS", "urban_population_pct", "Urban population", "% of population", "Demography", "weighted_average_not_sum", None),
    ("SL.UEM.TOTL.ZS", "unemployment_pct", "Unemployment (ILO estimate)", "% of labour force", "Economy", "weighted_average_not_sum", None),
    ("SH.IMM.MEAS", "measles_immunization_pct", "Immunisation, measles", "% of children aged 12-23 months", "Health determinant", "weighted_average_not_sum", 1),
]

STAGE_COLUMNS = [
    "iso3",
    "country_name",
    "region",
    "income_group",
    "calendar_year",
] + [item[1] for item in INDICATORS]

STAGE_INSERT = (
    "INSERT INTO stg_health_raw ("
    + ", ".join(STAGE_COLUMNS)
    + ") VALUES ("
    + ", ".join("?" for _ in STAGE_COLUMNS)
    + ")"
)

FACT_INSERT = """
    INSERT INTO fact_health_indicator (
        country_key, year_key, indicator_key, source_key, measure_value,
        observation_status, loaded_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?)
"""


def parse_measure(value, row_number, column):
    if value is None or value.strip().lower() in ("", "nan", "null", "none"):
        return None
    try:
        result = float(value)
    except ValueError as exc:
        raise ValueError(
            f"Invalid number in CSV row {row_number}, column {column}: {value!r}"
        ) from exc
    if not math.isfinite(result):
        return None
    return result


def read_source(csv_path):
    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        source_columns = set(STAGE_COLUMNS) - {"country_name", "calendar_year"}
        source_columns.update(("country", "year"))
        missing = sorted(source_columns - set(reader.fieldnames or []))
        if missing:
            raise ValueError("CSV is missing required columns: " + ", ".join(missing))

        rows = []
        seen = set()
        for row_number, row in enumerate(reader, start=2):
            iso3 = (row["iso3"] or "").strip().upper()
            country = (row["country"] or "").strip()
            region = (row["region"] or "").strip()
            income_group = (row["income_group"] or "").strip()
            if not iso3 or not country or not region or not income_group:
                raise ValueError(
                    f"CSV row {row_number} has a missing country dimension value"
                )
            try:
                year = int(row["year"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid year in CSV row {row_number}") from exc

            natural_key = (iso3, year)
            if natural_key in seen:
                raise ValueError(
                    f"Duplicate country-year in CSV at row {row_number}: {natural_key}"
                )
            seen.add(natural_key)
            rows.append(
                (
                    iso3,
                    country,
                    region,
                    income_group,
                    year,
                    *(
                        parse_measure(row[item[1]], row_number, item[1])
                        for item in INDICATORS
                    ),
                )
            )
    if not rows:
        raise ValueError(f"CSV has no data rows: {csv_path}")
    return rows


def load_warehouse(csv_path, db_path):
    source_rows = read_source(csv_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        connection.execute("BEGIN")

        connection.execute("DELETE FROM fact_health_indicator")
        connection.execute("DELETE FROM stg_health_raw")
        connection.execute("DELETE FROM dim_country")
        connection.execute("DELETE FROM dim_year")
        connection.execute("DELETE FROM dim_indicator")
        connection.execute("DELETE FROM dim_source")
        connection.executemany(STAGE_INSERT, source_rows)

        country_rows = {}
        years = set()
        for row in source_rows:
            iso3, country, region, income_group, year = row[:5]
            current = country_rows.get(iso3)
            if current is None or year > current[0]:
                country_rows[iso3] = (year, country, region, income_group)
            years.add(year)

        connection.executemany(
            """
            INSERT INTO dim_country (iso3, country_name, region, income_group, country_source_code)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (iso3, country, region, income_group, iso3)
                for iso3, (_, country, region, income_group) in sorted(country_rows.items())
            ],
        )
        connection.executemany(
            """
            INSERT INTO dim_year (
                calendar_year, decade, year_start_date, year_end_date
            ) VALUES (?, ?, ?, ?)
            """,
            [
                (year, (year // 10) * 10, f"{year:04d}-01-01", f"{year:04d}-12-31")
                for year in sorted(years)
            ],
        )
        connection.executemany(
            """
            INSERT INTO dim_indicator (
                indicator_code, indicator_name, unit, category,
                aggregation_rule, higher_is_better
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (code, label, unit, category, agg, better)
                for code, _, label, unit, category, agg, better in INDICATORS
            ],
        )
        connection.execute(
            """
            INSERT INTO dim_source (source_name, source_url, source_file)
            VALUES (?, ?, ?)
            """,
            ("World Bank Open Data", SOURCE_URL, csv_path.name),
        )

        country_keys = dict(
            connection.execute("SELECT iso3, country_key FROM dim_country")
        )
        year_keys = dict(
            connection.execute("SELECT calendar_year, year_key FROM dim_year")
        )
        indicator_keys = dict(
            connection.execute("SELECT indicator_code, indicator_key FROM dim_indicator")
        )
        source_key = connection.execute(
            "SELECT source_key FROM dim_source WHERE source_name = ?",
            ("World Bank Open Data",),
        ).fetchone()[0]
        loaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

        facts = []
        for row in source_rows:
            iso3, _, _, _, year = row[:5]
            for index, indicator in enumerate(INDICATORS):
                value = row[5 + index]
                facts.append(
                    (
                        country_keys[iso3],
                        year_keys[year],
                        indicator_keys[indicator[0]],
                        source_key,
                        value,
                        "observed" if value is not None else "missing",
                        loaded_at,
                    )
                )
        connection.executemany(FACT_INSERT, facts)
        connection.commit()

        observed = sum(row[4] is not None for row in facts)
        return {
            "database": str(db_path),
            "source": str(csv_path),
            "staging_rows": len(source_rows),
            "fact_rows": len(facts),
            "observed_measures": observed,
            "missing_measures": len(facts) - observed,
            "countries": len(country_rows),
            "years": len(years),
            "indicators": len(INDICATORS),
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="Source health CSV")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite warehouse file")
    args = parser.parse_args()
    result = load_warehouse(args.csv.resolve(), args.db.resolve())
    for key, value in result.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
