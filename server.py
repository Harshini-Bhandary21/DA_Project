"""SDG-3 AIML Studio - HTML front-end server.   Run:  python server.py   ->  http://localhost:5050"""
import json
import os
import threading
import time
import warnings
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
from flask import Flask, request, send_from_directory
from sklearn.ensemble import GradientBoostingClassifier, HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import accuracy_score, f1_score, mean_squared_error, r2_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import datalib as core
from impact import gain_model, scenario
from live_routes import bp as live_bp
from ml_routes import bp as ml_bp
from paypal_routes import bp as paypal_bp
from research_routes import bp as research_bp
from util import J, df_now, fnum, inum, snum

warnings.filterwarnings("ignore")
STATIC = Path(__file__).resolve().parent / "static"
AUTO_SYNC_HOURS = float(os.environ.get("AUTO_SYNC_HOURS", "24"))   # 0 disables; data older than this is re-downloaded automatically
app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
app.register_blueprint(ml_bp)
app.register_blueprint(live_bp)
app.register_blueprint(paypal_bp)
app.register_blueprint(research_bp)


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


# ======================================================================== meta / overview
def _est_year_max(df):
    est = core.load_estimates()
    return int(max(est.year.max(), df.year.max())) if est is not None and len(est) else int(df.year.max())


@app.get("/api/meta")
def meta():
    df = df_now()
    last = df[df.year == df.year.max()]
    prev = df[df.year == df.year.max() - 10]
    return J({"source": core.data_source_info(), "rows": len(df), "countries": df.country.nunique(), "year_min": int(df.year.min()), "year_max": int(df.year.max()), "est_year_max": _est_year_max(df), "est_indicators": list(core.EST_MAP.values()),
              "mean_le": last.life_expectancy.mean(), "mean_le_delta": last.life_expectancy.mean() - prev.life_expectancy.mean(),
              "country_list": sorted(df.country.unique()), "iso": dict(zip(df.country, df.iso3)), "regions": sorted(df.region.unique()), "features": core.NICE, "feature_keys": core.FEATURES,
              "indicators": [c for c in core.NICE if c in df.columns], "last_run": json.loads(core.LAST_RUN.read_text()) if core.LAST_RUN.exists() else None,
              "live": core.RAW_LIVE.exists(), "live_age_h": core.live_age_hours(), "auto_sync": AUTO_SYNC_HOURS})


import psycopg2
from psycopg2.extras import RealDictCursor

DW_PG = dict(host="localhost", port=5434, dbname="postgres", user="postgres", password="dw123", connect_timeout=3)
SRC_PG = dict(host="localhost", port=5433, dbname="postgres", user="postgres", password="source123", connect_timeout=3)


def warehouse_db():
    return psycopg2.connect(**DW_PG)


def source_db_conn():
    return psycopg2.connect(**SRC_PG)


def _clean_rows(rows):
    out = []
    for r in rows:
        d = {}
        for k, v in dict(r).items():
            d[k] = float(v) if hasattr(v, "as_tuple") else v
        out.append(d)
    return out


@app.get("/api/warehouse/summary")
def warehouse_summary():
    try:
        connection = warehouse_db()
    except Exception as e:
        return J({"error": f"Docker warehouse_db (port 5434) unavailable: {e}"}, 503)
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT
                    (SELECT COUNT(*) FROM dim_country) AS countries,
                    (SELECT COUNT(*) FROM dim_year) AS years,
                    (SELECT MIN(year) FROM dim_year) AS year_min,
                    (SELECT MAX(year) FROM dim_year) AS year_max,
                    (SELECT COUNT(*) FROM dim_region) AS regions,
                    (SELECT COUNT(*) FROM dim_income_group) AS income_groups,
                    (SELECT COUNT(*) FROM fact_health_metrics) AS facts,
                    (SELECT COUNT(*) FROM fact_health_metrics WHERE life_expectancy IS NOT NULL) AS observed
            """)
            summary = dict(cur.fetchone())
    finally:
        connection.close()

    summary["source_rows"] = None
    try:
        sc = source_db_conn()
        with sc.cursor() as scur:
            scur.execute("SELECT COUNT(*) FROM raw_health_reports")
            summary["source_rows"] = scur.fetchone()[0]
        sc.close()
    except Exception:
        pass
    summary["engine"] = "PostgreSQL 16 (Docker)"
    return J(summary)


@app.get("/api/warehouse/tables")
def warehouse_tables():
    table_name = request.args.get("table", "fact_health_metrics")
    dw_allowed = {"fact_health_metrics", "dim_country", "dim_region", "dim_income_group", "dim_year"}
    src_allowed = {"raw_health_reports"}
    if table_name not in dw_allowed and table_name not in src_allowed:
        return J({"error": "Unknown table"}, 400)
    try:
        connection = source_db_conn() if table_name in src_allowed else warehouse_db()
    except Exception as e:
        return J({"error": f"Docker PostgreSQL unavailable: {e}"}, 503)
    try:
        limit = min(max(inum(request.args, "limit", 25), 1), 200)
        offset = max(inum(request.args, "offset", 0), 0)
        with connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
                (table_name,),
            )
            columns = [r["column_name"] for r in cur.fetchall()]
            cur.execute(f'SELECT * FROM "{table_name}" LIMIT %s OFFSET %s', (limit, offset))
            rows = _clean_rows(cur.fetchall())
            cur.execute(f'SELECT COUNT(*) AS cnt FROM "{table_name}"')
            count = cur.fetchone()["cnt"]
        return J({"table": table_name, "columns": columns, "rows": rows, "count": count})
    finally:
        connection.close()


@app.get("/api/warehouse/olap")
def warehouse_olap():
    try:
        connection = warehouse_db()
    except Exception as e:
        return J({"error": f"Docker warehouse_db (port 5434) unavailable: {e}"}, 503)
    operation = request.args.get("operation", "slice")
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cur:
            if operation == "slice":
                year = inum(request.args, "year", 2023)
                cur.execute("""
                    SELECT c.country_name, r.region_name, i.income_group,
                           ROUND(f.life_expectancy::numeric, 2) AS life_expectancy,
                           ROUND(f.infant_mortality_per_1000::numeric, 2) AS infant_mortality,
                           ROUND(f.health_expenditure_per_capita_usd::numeric, 2) AS health_spend_usd
                    FROM fact_health_metrics f
                    JOIN dim_country c ON f.country_key = c.country_key
                    JOIN dim_region r ON f.region_key = r.region_key
                    JOIN dim_income_group i ON f.income_key = i.income_key
                    JOIN dim_year y ON f.year_key = y.year_key
                    WHERE y.year = %s AND f.life_expectancy IS NOT NULL
                    ORDER BY f.life_expectancy DESC LIMIT 50
                """, (year,))
                return J({"operation": "Slice", "title": f"Life expectancy & health spend by country, {year}", "rows": _clean_rows(cur.fetchall())})

            if operation == "rollup":
                cur.execute("""
                    SELECT r.region_name, i.income_group,
                           ROUND(AVG(f.life_expectancy)::numeric, 2) AS avg_life_expectancy,
                           ROUND(AVG(f.infant_mortality_per_1000)::numeric, 2) AS avg_infant_mortality,
                           ROUND(AVG(f.health_expenditure_per_capita_usd)::numeric, 2) AS avg_health_spend_usd
                    FROM fact_health_metrics f
                    JOIN dim_region r ON f.region_key = r.region_key
                    JOIN dim_income_group i ON f.income_key = i.income_key
                    WHERE f.life_expectancy IS NOT NULL
                    GROUP BY r.region_name, i.income_group
                    ORDER BY r.region_name, avg_life_expectancy DESC
                """)
                return J({"operation": "Roll-up", "title": "Average health metrics by region and income group", "rows": _clean_rows(cur.fetchall())})

            if operation == "drilldown":
                iso3 = request.args.get("iso3", "IND").upper()
                cur.execute("""
                    SELECT c.country_name, y.decade, y.year,
                           ROUND(f.life_expectancy::numeric, 2) AS life_expectancy,
                           ROUND(f.infant_mortality_per_1000::numeric, 2) AS infant_mortality,
                           ROUND(f.gdp_per_capita_usd::numeric, 2) AS gdp_per_capita_usd
                    FROM fact_health_metrics f
                    JOIN dim_country c ON f.country_key = c.country_key
                    JOIN dim_year y ON f.year_key = y.year_key
                    WHERE c.iso3 = %s AND f.life_expectancy IS NOT NULL
                    ORDER BY y.year DESC
                """, (iso3,))
                rows = _clean_rows(cur.fetchall())
                return J({"operation": "Drill-down", "title": f"Yearly trend for {rows[0]['country_name'] if rows else iso3}", "rows": rows})

            if operation == "dice":
                iso3 = request.args.get("iso3", "IND").upper()
                cur.execute("""
                    SELECT c.country_name, r.region_name, i.income_group, y.year,
                           ROUND(f.life_expectancy::numeric, 2) AS life_expectancy,
                           ROUND(f.infant_mortality_per_1000::numeric, 2) AS infant_mortality,
                           ROUND(f.basic_sanitation_pct::numeric, 1) AS basic_sanitation_pct,
                           ROUND(f.measles_immunization_pct::numeric, 1) AS measles_immunization_pct
                    FROM fact_health_metrics f
                    JOIN dim_country c ON f.country_key = c.country_key
                    JOIN dim_region r ON f.region_key = r.region_key
                    JOIN dim_income_group i ON f.income_key = i.income_key
                    JOIN dim_year y ON f.year_key = y.year_key
                    WHERE c.iso3 = %s AND y.year >= 2015
                    ORDER BY y.year DESC
                """, (iso3,))
                return J({"operation": "Dice", "title": f"Recent multi-indicator slice (2015+) for {iso3}", "rows": _clean_rows(cur.fetchall())})

        return J({"error": "Unknown OLAP operation"}, 400)
    finally:
        connection.close()


@app.get("/api/map")
def map_api():
    df, q = df_now(), request.args
    ind, year = snum(q, "indicator", "life_expectancy"), inum(q, "year", int(df.year.max()))
    if year > int(df.year.max()):          # after the last observation: UN WPP estimates, labelled as such
        return J(_estimate_map(df, ind, year))
    s = df[df.year == year]
    return J({"iso3": s.iso3, "country": s.country, "value": s[ind], "income": s.income_group, "region": s.region, "gdp": s.gdp_per_capita_usd,
              "pop": s.population, "le": s.life_expectancy, "estimate": False})


def _estimate_map(df, ind, year):
    """Map data for a year beyond the observed data. Only the four UN outcome indicators exist; wealth and population come from each
    country's latest observed row so the wealth-vs-life-expectancy bubbles still draw."""
    est = core.load_estimates()
    base = df[df.year == df.year.max()].set_index("iso3")
    e = est[est.year == year].set_index("iso3") if est is not None else None
    if e is None or e.empty or ind not in e.columns:
        return {"iso3": [], "country": [], "value": [], "income": [], "region": [], "gdp": [], "pop": [], "le": [], "estimate": True, "available": False}
    e = e[e.index.isin(base.index)]
    b = base.loc[e.index]
    return {"iso3": e.index, "country": b.country, "value": e[ind], "income": b.income_group, "region": b.region, "gdp": b.gdp_per_capita_usd,
            "pop": b.population, "le": e.life_expectancy, "estimate": True, "available": True}


@app.get("/api/trend")
def trend_api():
    df, q = df_now(), request.args
    ind = snum(q, "indicator", "life_expectancy")
    cs = [c for c in q.get("countries", "").split("|") if c]
    s = df[df.country.isin(cs)]
    return J({c: {"year": g.year, "value": g[ind]} for c, g in s.groupby("country")})


@app.get("/api/group")
def group_api():
    df, q = df_now(), request.args
    ind = snum(q, "indicator", "life_expectancy")
    g = df.groupby(["income_group", "year"])[ind].mean().reset_index()
    g["estimate"] = False
    est = core.load_estimates()
    if est is not None and ind in est.columns:      # UN estimates after the last observation, averaged over the same countries
        base = df[df.year == df.year.max()].set_index("iso3").income_group
        e = est[est.year > df.year.max()].assign(income_group=lambda t: t.iso3.map(base)).dropna(subset=["income_group", ind])
        ge = e.groupby(["income_group", "year"])[ind].mean().reset_index()
        ge["estimate"] = True
        g = pd.concat([g, ge], ignore_index=True)
    return J({k: {"year": v.year, "value": v[ind], "estimate": v.estimate} for k, v in g.groupby("income_group")})


@app.get("/api/focus")
def focus_api():
    """Low- vs high-income averages of four headline indicators, from REAL observations only (each country's latest observed value in the last
    7 years) - used by the photo cards on the Overview page so every number shown beside a photo is a measured value, never an imputed one."""
    df = df_now()
    out = {}
    for col in ["measles_immunization_pct", "infant_mortality_per_1000", "basic_sanitation_pct", "physicians_per_1000"]:
        d = df[df["obs_" + col]].sort_values("year").groupby("country").tail(1)
        d = d[d.year >= df.year.max() - 6]
        g = d.groupby("income_group")[col].agg(["mean", "count"])
        if "Low income" in g.index and "High income" in g.index:
            out[col] = {"year": int(d.year.max()), "low": g.loc["Low income", "mean"], "high": g.loc["High income", "mean"],
                        "n_low": int(g.loc["Low income", "count"]), "n_high": int(g.loc["High income", "count"])}
    return J(out)


# ======================================================================== live refresh (background job)
JOB = {"running": False, "progress": 0.0, "msg": "idle", "error": None, "done": False, "finished_at": None, "auto": False}


def _refresh_worker():
    try:
        def prog(p, m):
            JOB.update(progress=float(p), msg=m)
        grid = core.fetch_world_bank(progress=prog)
        if grid.life_expectancy.notna().sum() < 5000:
            raise RuntimeError("API returned too little data - keeping the old dataset.")
        core.save_live(grid)
        JOB.update(progress=1.0, msg="Saved", done=True, error=None, finished_at=time.time())
    except Exception as e:
        JOB.update(error=str(e), msg="failed", done=False)
    finally:
        JOB["running"] = False


def start_refresh(auto=False):
    if JOB["running"]:
        return False
    JOB.update(running=True, progress=0.0, msg="Starting...", error=None, done=False, auto=auto)
    threading.Thread(target=_refresh_worker, daemon=True).start()
    return True


@app.post("/api/refresh/start")
def refresh_start():
    return J({"ok": start_refresh(False), "msg": "" if not JOB["running"] else "running"})


@app.get("/api/refresh/status")
def refresh_status():
    return J(JOB)


@app.post("/api/refresh/reset")
def refresh_reset():
    core.reset_live()
    return J({"ok": True})


def _benchmark(d):
    Xtr, Xte, ytr, yte, dtr, dte = core.split(d, "life_expectancy")
    out = {}
    for name, m in {"Ridge regression": Ridge(1.0), "Random Forest regressor": RandomForestRegressor(150, max_depth=14, n_jobs=-1, random_state=0)}.items():
        p = make_pipeline(StandardScaler(), m).fit(Xtr, ytr).predict(Xte)
        out[name] = {"R2": r2_score(yte, p), "RMSE": mean_squared_error(yte, p) ** .5}
    ytc, yec = (dtr.life_expectancy >= 70).astype(int), (dte.life_expectancy >= 70).astype(int)
    for name, m in {"Logistic regression": LogisticRegression(max_iter=1000), "Gradient Boosting clf": GradientBoostingClassifier(random_state=0)}.items():
        p = make_pipeline(StandardScaler(), m).fit(Xtr, ytc).predict(Xte)
        out[name] = {"Accuracy": accuracy_score(yec, p), "F1": f1_score(yec, p)}
    return out


@app.post("/api/benchmark")
def benchmark():
    df = df_now()
    prev = json.loads(core.LAST_RUN.read_text()) if core.LAST_RUN.exists() else None
    res = _benchmark(df)
    core.LAST_RUN.write_text(json.dumps({"data": core.data_version(), "rows": len(df), "when": time.strftime("%Y-%m-%d %H:%M:%S"), "results": res}))
    rows = []
    for k, v in res.items():
        for m, val in v.items():
            old = prev["results"].get(k, {}).get(m) if prev else None
            rows.append({"model": k, "metric": m, "now": val, "prev": old, "delta": None if old is None else val - old})
    return J({"rows": rows, "rows_used": len(df), "when": time.strftime("%Y-%m-%d %H:%M:%S")})


def auto_sync():
    """Real-time data: on start-up, if the live copy is missing or stale, pull fresh data from the World Bank in the background."""
    if AUTO_SYNC_HOURS <= 0:
        return
    age = core.live_age_hours()
    if age is None or age > AUTO_SYNC_HOURS:
        def later():
            time.sleep(3)
            start_refresh(auto=True)
        threading.Thread(target=later, daemon=True).start()


if __name__ == "__main__":
    print("SDG-3 AIML Studio  ->  http://localhost:5050")
    auto_sync()
    app.run(host="127.0.0.1", port=5050, debug=False, threaded=True)
