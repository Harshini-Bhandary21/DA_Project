-- 1) Slice: average life expectancy by country for one year.
SELECT c.country_name, f.measure_value AS life_expectancy_years
FROM fact_health_indicator AS f
JOIN dim_country AS c USING (country_key)
JOIN dim_year AS y USING (year_key)
JOIN dim_indicator AS i USING (indicator_key)
WHERE y.calendar_year = 2024
  AND i.indicator_code = 'SP.DYN.LE00.IN'
  AND f.observation_status = 'observed'
ORDER BY life_expectancy_years DESC;

-- 2) Roll-up: average sanitation coverage by income group and decade.
-- Percentages are not additive; use a population-weighted average for
-- defensible cross-country aggregation when population weights are available.
SELECT c.income_group, y.decade, AVG(f.measure_value) AS unweighted_country_average_pct
FROM fact_health_indicator AS f
JOIN dim_country AS c USING (country_key)
JOIN dim_year AS y USING (year_key)
JOIN dim_indicator AS i USING (indicator_key)
WHERE i.indicator_code = 'SH.STA.BASS.ZS'
  AND f.observation_status = 'observed'
GROUP BY c.income_group, y.decade
ORDER BY y.decade, c.income_group;

-- 3) Drill-down: life expectancy trend for one country.
SELECT c.country_name, y.calendar_year, f.measure_value AS life_expectancy_years
FROM fact_health_indicator AS f
JOIN dim_country AS c USING (country_key)
JOIN dim_year AS y USING (year_key)
JOIN dim_indicator AS i USING (indicator_key)
WHERE c.iso3 = 'IND'
  AND i.indicator_code = 'SP.DYN.LE00.IN'
  AND f.observation_status = 'observed'
ORDER BY y.calendar_year;

-- 4) Pivot: show selected indicators as columns for a country-year.
SELECT
    c.country_name,
    y.calendar_year,
    MAX(CASE WHEN i.indicator_code = 'SP.DYN.LE00.IN' THEN f.measure_value END) AS life_expectancy_years,
    MAX(CASE WHEN i.indicator_code = 'SP.DYN.IMRT.IN' THEN f.measure_value END) AS infant_mortality_per_1000,
    MAX(CASE WHEN i.indicator_code = 'SP.POP.TOTL' THEN f.measure_value END) AS population
FROM fact_health_indicator AS f
JOIN dim_country AS c USING (country_key)
JOIN dim_year AS y USING (year_key)
JOIN dim_indicator AS i USING (indicator_key)
WHERE c.iso3 = 'IND'
  AND y.calendar_year = 2024
GROUP BY c.country_name, y.calendar_year;

-- 5) Data quality: missing-measure share by indicator.
SELECT
    i.indicator_name,
    COUNT(*) AS expected_country_year_rows,
    SUM(CASE WHEN f.observation_status = 'observed' THEN 1 ELSE 0 END) AS observed_rows,
    SUM(CASE WHEN f.observation_status = 'missing' THEN 1 ELSE 0 END) AS missing_rows,
    ROUND(100.0 * SUM(CASE WHEN f.observation_status = 'missing' THEN 1 ELSE 0 END) / COUNT(*), 2)
        AS missing_percent
FROM fact_health_indicator AS f
JOIN dim_indicator AS i USING (indicator_key)
GROUP BY i.indicator_key, i.indicator_name
ORDER BY missing_percent DESC;

-- 6) Dice: latest available values for selected countries and indicators.
WITH latest AS (
    SELECT i.indicator_code, MAX(y.calendar_year) AS calendar_year
    FROM fact_health_indicator AS f
    JOIN dim_year AS y USING (year_key)
    JOIN dim_indicator AS i USING (indicator_key)
    WHERE f.observation_status = 'observed'
      AND i.indicator_code IN ('SP.DYN.LE00.IN', 'SH.STA.BASS.ZS')
    GROUP BY i.indicator_code
)
SELECT c.country_name, i.indicator_name, y.calendar_year, f.measure_value, i.unit
FROM fact_health_indicator AS f
JOIN dim_country AS c USING (country_key)
JOIN dim_year AS y USING (year_key)
JOIN dim_indicator AS i USING (indicator_key)
JOIN latest AS l
  ON l.indicator_code = i.indicator_code
 AND l.calendar_year = y.calendar_year
WHERE c.iso3 IN ('IND', 'BGD', 'NPL')
  AND f.observation_status = 'observed'
ORDER BY i.indicator_name, f.measure_value DESC;
