"""Serve a local browser dashboard for the standalone SQLite warehouse."""

import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


PROJECT_ROOT = Path(__file__).resolve().parent
DATABASE = PROJECT_ROOT / "datawarehouse" / "health_data_warehouse.sqlite"
PAGE = PROJECT_ROOT / "dashboard.html"
HOST = "127.0.0.1"
PORT = int(os.environ.get("WAREHOUSE_PORT", "8765"))


class DashboardHandler(BaseHTTPRequestHandler):
    def _send(self, status, content_type, body):
        body = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, payload):
        self._send(status, "application/json; charset=utf-8", json.dumps(payload))

    def _database(self):
        if not DATABASE.exists():
            return None, {"error": "Warehouse database not found. Run run.bat first."}
        connection = sqlite3.connect(str(DATABASE))
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection, None

    def do_GET(self):
        request = urlsplit(self.path)
        if request.path == "/":
            if not PAGE.exists():
                self._send(500, "text/plain; charset=utf-8", "dashboard.html is missing.")
                return
            self._send(200, "text/html; charset=utf-8", PAGE.read_bytes())
            return

        connection, error = self._database()
        if error:
            self._json(503, error)
            return

        try:
            if request.path == "/api/summary":
                self._summary(connection)
            elif request.path == "/api/filters":
                self._filters(connection)
            elif request.path == "/api/observations":
                self._observations(connection, parse_qs(request.query))
            elif request.path == "/api/trend":
                self._trend(connection, parse_qs(request.query))
            else:
                self._json(404, {"error": "Not found"})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except sqlite3.Error:
            self._json(500, {"error": "The warehouse query failed."})
        finally:
            connection.close()

    def _summary(self, connection):
        result = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM dim_country) AS countries,
                (SELECT COUNT(*) FROM dim_year) AS years,
                (SELECT MIN(calendar_year) FROM dim_year) AS year_min,
                (SELECT MAX(calendar_year) FROM dim_year) AS year_max,
                (SELECT COUNT(*) FROM dim_indicator) AS indicators,
                COUNT(*) AS fact_rows,
                SUM(CASE WHEN observation_status = 'observed' THEN 1 ELSE 0 END) AS observed,
                SUM(CASE WHEN observation_status = 'missing' THEN 1 ELSE 0 END) AS missing,
                MAX(loaded_at) AS loaded_at
            FROM fact_health_indicator
            """
        ).fetchone()
        source = connection.execute(
            "SELECT source_name, source_file FROM dim_source ORDER BY source_key LIMIT 1"
        ).fetchone()
        self._json(
            200,
            {
                **dict(result),
                "source_name": source["source_name"] if source else None,
                "source_file": source["source_file"] if source else None,
            },
        )

    def _filters(self, connection):
        indicators = connection.execute(
            """
            SELECT indicator_code, indicator_name, unit, category, aggregation_rule
            FROM dim_indicator
            ORDER BY category, indicator_name
            """
        ).fetchall()
        years = connection.execute(
            "SELECT calendar_year FROM dim_year ORDER BY calendar_year DESC"
        ).fetchall()
        regions = connection.execute(
            "SELECT DISTINCT region FROM dim_country ORDER BY region"
        ).fetchall()
        income_groups = connection.execute(
            "SELECT DISTINCT income_group FROM dim_country ORDER BY income_group"
        ).fetchall()
        self._json(
            200,
            {
                "indicators": [dict(row) for row in indicators],
                "years": [row["calendar_year"] for row in years],
                "regions": [row["region"] for row in regions],
                "income_groups": [row["income_group"] for row in income_groups],
            },
        )

    @staticmethod
    def _required(query, name):
        values = query.get(name)
        if not values or not values[0].strip():
            raise ValueError(f"Missing required parameter: {name}")
        return values[0].strip()

    def _observations(self, connection, query):
        indicator_code = self._required(query, "indicator_code")
        indicator = connection.execute(
            "SELECT indicator_key, unit FROM dim_indicator WHERE indicator_code = ?",
            (indicator_code,),
        ).fetchone()
        if not indicator:
            raise ValueError("Unknown indicator code.")

        year_value = query.get("year", [""])[0].strip()
        if year_value:
            try:
                year = int(year_value)
            except ValueError as exc:
                raise ValueError("Year must be an integer.") from exc
        else:
            latest = connection.execute(
                """
                SELECT MAX(y.calendar_year)
                FROM fact_health_indicator AS f
                JOIN dim_year AS y USING (year_key)
                WHERE f.indicator_key = ? AND f.observation_status = 'observed'
                """,
                (indicator["indicator_key"],),
            ).fetchone()[0]
            year = latest

        if year is None or not connection.execute(
            "SELECT 1 FROM dim_year WHERE calendar_year = ?", (year,)
        ).fetchone():
            raise ValueError("Year is not available in the warehouse.")

        where = ["f.indicator_key = ?", "y.calendar_year = ?"]
        params = [indicator["indicator_key"], year]
        for parameter, column in (
            ("region", "c.region"),
            ("income_group", "c.income_group"),
        ):
            value = query.get(parameter, [""])[0].strip()
            if value:
                where.append(f"{column} = ?")
                params.append(value)
        include_missing = query.get("include_missing", ["0"])[0] == "1"
        if not include_missing:
            where.append("f.observation_status = 'observed'")

        rows = connection.execute(
            f"""
            SELECT c.iso3, c.country_name, c.region, c.income_group,
                   y.calendar_year, f.measure_value, f.observation_status
            FROM fact_health_indicator AS f
            JOIN dim_country AS c USING (country_key)
            JOIN dim_year AS y USING (year_key)
            WHERE {" AND ".join(where)}
            ORDER BY f.measure_value IS NULL, f.measure_value DESC, c.country_name
            LIMIT 500
            """,
            params,
        ).fetchall()
        self._json(
            200,
            {
                "indicator_code": indicator_code,
                "unit": indicator["unit"],
                "year": year,
                "include_missing": include_missing,
                "rows": [dict(row) for row in rows],
            },
        )

    def _trend(self, connection, query):
        iso3 = self._required(query, "iso3").upper()
        indicator_code = self._required(query, "indicator_code")
        rows = connection.execute(
            """
            SELECT c.country_name, c.iso3, i.indicator_name, i.unit,
                   y.calendar_year, f.measure_value, f.observation_status
            FROM dim_country AS c
            CROSS JOIN dim_year AS y
            CROSS JOIN dim_indicator AS i
            LEFT JOIN fact_health_indicator AS f
              ON f.country_key = c.country_key
             AND f.year_key = y.year_key
             AND f.indicator_key = i.indicator_key
            WHERE c.iso3 = ? AND i.indicator_code = ?
            ORDER BY y.calendar_year
            """,
            (iso3, indicator_code),
        ).fetchall()
        if not rows:
            raise ValueError("Country or indicator not found.")
        self._json(200, {"rows": [dict(row) for row in rows]})

    def log_message(self, format_string, *args):
        print(f"{self.address_string()} - {format_string % args}")


def main():
    if not DATABASE.exists():
        raise SystemExit("Warehouse database not found. Run run.bat from the project folder.")
    server = ThreadingHTTPServer((HOST, PORT), DashboardHandler)
    server.daemon_threads = True
    print(f"SDG-3 Data Warehouse dashboard: http://{HOST}:{PORT}")
    print("Press Ctrl+C to stop the local dashboard.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
