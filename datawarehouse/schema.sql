PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS stg_health_raw (
    iso3 TEXT NOT NULL,
    country_name TEXT NOT NULL,
    region TEXT NOT NULL,
    income_group TEXT NOT NULL,
    calendar_year INTEGER NOT NULL,
    life_expectancy REAL,
    infant_mortality_per_1000 REAL,
    birth_rate_per_1000 REAL,
    death_rate_per_1000 REAL,
    health_expenditure_pct_gdp REAL,
    health_expenditure_per_capita_usd REAL,
    physicians_per_1000 REAL,
    hospital_beds_per_1000 REAL,
    basic_sanitation_pct REAL,
    basic_drinking_water_pct REAL,
    population REAL,
    gdp_per_capita_usd REAL,
    urban_population_pct REAL,
    unemployment_pct REAL,
    measles_immunization_pct REAL,
    PRIMARY KEY (iso3, calendar_year)
);

CREATE TABLE IF NOT EXISTS dim_country (
    country_key INTEGER PRIMARY KEY,
    iso3 TEXT NOT NULL UNIQUE,
    country_name TEXT NOT NULL,
    region TEXT NOT NULL,
    income_group TEXT NOT NULL,
    country_source_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_year (
    year_key INTEGER PRIMARY KEY,
    calendar_year INTEGER NOT NULL UNIQUE,
    decade INTEGER NOT NULL,
    year_start_date TEXT NOT NULL,
    year_end_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_indicator (
    indicator_key INTEGER PRIMARY KEY,
    indicator_code TEXT NOT NULL UNIQUE,
    indicator_name TEXT NOT NULL,
    unit TEXT NOT NULL,
    category TEXT NOT NULL,
    aggregation_rule TEXT NOT NULL,
    higher_is_better INTEGER CHECK (higher_is_better IN (0, 1) OR higher_is_better IS NULL)
);

CREATE TABLE IF NOT EXISTS dim_source (
    source_key INTEGER PRIMARY KEY,
    source_name TEXT NOT NULL UNIQUE,
    source_url TEXT NOT NULL,
    source_file TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_health_indicator (
    country_key INTEGER NOT NULL,
    year_key INTEGER NOT NULL,
    indicator_key INTEGER NOT NULL,
    source_key INTEGER NOT NULL,
    measure_value REAL,
    observation_status TEXT NOT NULL CHECK (observation_status IN ('observed', 'missing')),
    loaded_at TEXT NOT NULL,
    PRIMARY KEY (country_key, year_key, indicator_key, source_key),
    FOREIGN KEY (country_key) REFERENCES dim_country(country_key),
    FOREIGN KEY (year_key) REFERENCES dim_year(year_key),
    FOREIGN KEY (indicator_key) REFERENCES dim_indicator(indicator_key),
    FOREIGN KEY (source_key) REFERENCES dim_source(source_key),
    CHECK (
        (observation_status = 'observed' AND measure_value IS NOT NULL)
        OR (observation_status = 'missing' AND measure_value IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_fact_indicator_year_country
    ON fact_health_indicator (indicator_key, year_key, country_key);

CREATE INDEX IF NOT EXISTS idx_fact_country_indicator_year
    ON fact_health_indicator (country_key, indicator_key, year_key);

CREATE INDEX IF NOT EXISTS idx_stg_country_year
    ON stg_health_raw (country_name, calendar_year);
