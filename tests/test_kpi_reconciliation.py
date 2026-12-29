"""
test_kpi_reconciliation.py
--------------------------
Automated cross-layer KPI reconciliation and regression test suite.

Executes the actual dbt mart SQL models (transpiled cleanly from BigQuery SQL
to in-memory SQLite) directly against the repository CSVs and asserts 1:1
parity against `utils/data_loader.py`, `utils/metrics.py`, `utils/insights.py`,
and `utils/schema_mapper.py`.

If any KPI definition, flag, duration, or denominator drifts between the dbt
SQL layer and the Python layer, this suite fails immediately.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from utils import metrics as m
from utils.data_loader import (
    CRITICAL_TAT_MULTIPLIER,
    PICKUP_SLA_MINUTES,
    enrich_journey_metrics,
    get_journey_df,
    load_raw_tables,
)
from utils.insights import generate_executive_summary, generate_insights
from utils.schema_mapper import infer_mapping, merge_normalized_dfs, normalize_dataframe
from utils.templates import flat_file_template

ROOT = Path(__file__).resolve().parent.parent
DBT_DIR = ROOT / "dbt" / "diagnostic_lab_ops"
MARTS_DIR = DBT_DIR / "models" / "marts"


# ---------------------------------------------------------------------------
# BigQuery-dbt SQL -> SQLite executable helper (runs the actual repo SQL files)
# ---------------------------------------------------------------------------

def _load_dbt_vars() -> dict[str, float]:
    """Parse key: value pairs under `vars:` in dbt_project.yml without requiring PyYAML."""
    text = (DBT_DIR / "dbt_project.yml").read_text(encoding="utf-8")
    result: dict[str, float] = {}
    in_vars = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            in_vars = stripped == "vars:"
            continue
        if in_vars and ":" in stripped:
            k, v = stripped.split(":", 1)
            result[k.strip()] = float(v.strip())
    return result


def _render_dbt_sql_to_sqlite(sql_path: Path, dbt_vars: dict) -> str:
    """Render dbt Jinja config/ref/var tags and transpile BigQuery helpers to SQLite."""
    sql = sql_path.read_text(encoding="utf-8")

    # Strip {{ config(...) }} block
    sql = re.sub(r"\{\{\s*config\(.*?\)\s*\}\}", "", sql, flags=re.DOTALL)

    # Replace {{ ref('model_name') }} with table name
    sql = re.sub(r"\{\{\s*ref\(['\"]([^'\"]+)['\"]\)\s*\}\}", r"\1", sql)

    # Replace {{ var('name', default) }} with value from dbt_project.yml
    def _replace_var(match: re.Match) -> str:
        var_name = match.group(1)
        default_val = match.group(2).strip()
        return str(dbt_vars.get(var_name, default_val))

    sql = re.sub(
        r"\{\{\s*var\(['\"]([^'\"]+)['\"]\s*,\s*([^)]+)\)\s*\}\}",
        _replace_var,
        sql,
    )

    # Transpile BigQuery functions to SQLite equivalents
    # 1. timestamp_diff(end_ts, start_ts, second) -> exact integer seconds via unixepoch/strftime
    sql = re.sub(
        r"timestamp_diff\(\s*([^,]+?)\s*,\s*([^,]+?)\s*,\s*second\s*\)",
        r"(cast(strftime('%s', \1) as real) - cast(strftime('%s', \2) as real))",
        sql,
        flags=re.IGNORECASE,
    )

    # 2. any_value(col) -> min(col)
    sql = re.sub(r"\bany_value\(", "min(", sql, flags=re.IGNORECASE)

    # 3. countif(cond) -> sum(case when cond then 1 else 0 end)
    # Match balanced parentheses inside countif(...)
    while True:
        match = re.search(r"\bcountif\(", sql, flags=re.IGNORECASE)
        if not match:
            break
        start = match.start()
        idx = match.end()
        depth = 1
        while idx < len(sql) and depth > 0:
            if sql[idx] == "(":
                depth += 1
            elif sql[idx] == ")":
                depth -= 1
            idx += 1
        inner = sql[match.end() : idx - 1]
        replacement = f"sum(case when {inner} then 1 else 0 end)"
        sql = sql[:start] + replacement + sql[idx:]

    # 4. safe_divide(num, denom) -> case when (denom) = 0 then null else cast((num) as real) / (denom) end
    while True:
        match = re.search(r"\bsafe_divide\(", sql, flags=re.IGNORECASE)
        if not match:
            break
        start = match.start()
        idx = match.end()
        depth = 1
        comma_pos = None
        while idx < len(sql) and depth > 0:
            ch = sql[idx]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 1 and comma_pos is None:
                comma_pos = idx
            idx += 1
        num = sql[match.end() : comma_pos].strip()
        denom = sql[comma_pos + 1 : idx - 1].strip()
        replacement = f"(case when ({denom}) = 0 then null else (cast(({num}) as real) / ({denom})) end)"
        sql = sql[:start] + replacement + sql[idx:]

    return sql.strip()


@pytest.fixture(scope="module")
def dbt_sqlite_conn():
    """Load raw CSV tables into SQLite and materialize all 4 dbt mart SQL models."""
    tables = load_raw_tables()
    dbt_vars = _load_dbt_vars()

    conn = sqlite3.connect(":memory:")

    # Staging views correspond 1:1 with raw/reference CSVs
    staging_map = {
        "stg_sample_manifest": tables["sample_manifest"],
        "stg_courier_events": tables["courier_events"],
        "stg_lab_processing": tables["lab_processing"],
        "stg_dim_courier": tables["dim_courier"],
        "stg_dim_lab": tables["dim_lab"],
        "stg_dim_test_type": tables["dim_test_type"],
        "stg_dim_zone": tables["dim_zone"],
    }
    for name, raw_df in staging_map.items():
        df_copy = raw_df.copy()
        for col in df_copy.columns:
            if pd.api.types.is_datetime64_any_dtype(df_copy[col]):
                df_copy[col] = df_copy[col].dt.strftime("%Y-%m-%d %H:%M:%S")
        df_copy.to_sql(name, conn, index=False, if_exists="replace")

    # Materialize marts in DAG order using the actual SQL files
    for model in [
        "fct_sample_journey",
        "agg_courier_sla",
        "agg_lab_daily_performance",
        "agg_test_tat",
    ]:
        sql = _render_dbt_sql_to_sqlite(MARTS_DIR / f"{model}.sql", dbt_vars)
        conn.execute(f"CREATE TABLE {model} AS {sql}")

    yield conn
    conn.close()


@pytest.fixture(scope="module")
def py_journey_df() -> pd.DataFrame:
    return get_journey_df(force_reload=True)


# ---------------------------------------------------------------------------
# 1. dbt <-> Python 1:1 Reconciliation Tests
# ---------------------------------------------------------------------------

def test_dbt_vars_match_python_constants():
    dbt_vars = _load_dbt_vars()
    assert float(dbt_vars["pickup_sla_minutes"]) == PICKUP_SLA_MINUTES
    assert float(dbt_vars["critical_tat_multiplier"]) == CRITICAL_TAT_MULTIPLIER


def test_fct_sample_journey_row_level_parity(dbt_sqlite_conn, py_journey_df):
    """Every single row and flag in dbt fct_sample_journey.sql must match Python 1:1."""
    sql_df = pd.read_sql_query("SELECT * FROM fct_sample_journey", dbt_sqlite_conn)
    assert len(sql_df) == len(py_journey_df) == 1000

    merged = py_journey_df.merge(sql_df, on="sample_id", suffixes=("_py", "_sql"))
    assert len(merged) == 1000

    # Status exact equality across all 1,000 samples
    assert (merged["sample_status_py"] == merged["sample_status_sql"]).all()

    # Binary operational flags exact equality across all 1,000 samples
    flag_pairs = [
        ("rejection_flag_py", "rejection_flag_sql"),
        ("pickup_delay_flag_py", "pickup_delay_flag_sql"),
        ("courier_delay_flag_py", "courier_delay_flag_sql"),
        ("sla_breach", "sla_breach_flag"),
        ("expected_tat_overrun", "expected_tat_overrun_flag"),
        ("critical_delay", "critical_delay_flag"),
    ]
    for py_col, sql_col in flag_pairs:
        assert (merged[py_col].astype(int) == merged[sql_col].astype(int)).all(), (
            f"Flag mismatch between Python `{py_col}` and dbt `{sql_col}`"
        )

    # Duration columns exact numeric parity (within 1e-4 tolerance for floating point)
    duration_cols = [
        "pickup_delay_minutes",
        "courier_transit_hours",
        "delivery_to_lab_minutes",
        "lab_processing_hours",
        "test_processing_minutes",
        "total_tat_hours",
        "total_tat_minutes",
    ]
    for col in duration_cols:
        py_vals = merged[f"{col}_py"]
        sql_vals = merged[f"{col}_sql"]
        assert (py_vals.isna() == sql_vals.isna()).all(), f"Nullity mismatch on {col}"
        valid = py_vals.notna()
        np.testing.assert_allclose(
            py_vals[valid].to_numpy(dtype=float),
            sql_vals[valid].to_numpy(dtype=float),
            atol=1e-4,
            err_msg=f"Duration mismatch on {col}",
        )


def test_scalar_kpis_reconcile_between_dbt_and_python(dbt_sqlite_conn, py_journey_df):
    """All top-level KPI scalars from dbt fct_sample_journey must match utils/metrics.py."""
    row = pd.read_sql_query(
        """
        SELECT
            count(*) as total_samples,
            sum(case when sample_status = 'Completed' then 1 else 0 end) as completed_samples,
            sum(case when sample_status in ('Completed', 'Delayed') then 1 else 0 end) as released_samples,
            sum(rejection_flag) as rejected_samples,
            sum(sla_breach_flag) as sla_breaches,
            sum(expected_tat_overrun_flag) as expected_tat_overruns,
            sum(critical_delay_flag) as critical_delays,
            sum(courier_delay_flag) as courier_delays,
            sum(pickup_delay_flag) as pickup_delays,
            round(avg(total_tat_hours), 2) as avg_tat_hours,
            round(avg(courier_transit_hours), 2) as avg_courier_transit_hours,
            round(avg(pickup_delay_minutes), 2) as avg_pickup_delay_minutes,
            round(avg(delivery_to_lab_minutes), 2) as avg_delivery_to_lab_minutes,
            round(avg(lab_processing_hours), 2) as avg_lab_processing_hours,
            round(avg(test_processing_minutes) / 60.0, 2) as avg_test_processing_hours,
            round(cast(sum(rejection_flag) as real) / count(*) * 100.0, 2) as rejection_rate,
            round(cast(sum(sla_breach_flag) as real) / sum(case when rejection_flag = 0 and total_tat_hours is not null then 1 else 0 end) * 100.0, 2) as sla_breach_rate,
            round(cast(sum(expected_tat_overrun_flag) as real) / sum(case when rejection_flag = 0 and total_tat_hours is not null then 1 else 0 end) * 100.0, 2) as expected_tat_overrun_rate,
            round(cast(sum(courier_delay_flag) as real) / count(courier_transit_hours) * 100.0, 2) as courier_delay_rate,
            round(cast(sum(pickup_delay_flag) as real) / count(pickup_delay_minutes) * 100.0, 2) as pickup_delay_rate
        FROM fct_sample_journey
        """,
        dbt_sqlite_conn,
    ).iloc[0]

    assert m.total_samples(py_journey_df) == int(row["total_samples"]) == 1000
    assert m.completed_samples(py_journey_df) == int(row["completed_samples"]) == 513
    assert m.released_samples(py_journey_df) == int(row["released_samples"]) == 919
    assert m.rejected_samples(py_journey_df) == int(row["rejected_samples"]) == 81
    assert m.sla_breach_count(py_journey_df) == int(row["sla_breaches"]) == 406
    assert m.delayed_samples(py_journey_df) == int(row["sla_breaches"]) == 406
    assert m.expected_tat_overrun_count(py_journey_df) == int(row["expected_tat_overruns"]) == 650
    assert m.critical_delay_count(py_journey_df) == int(row["critical_delays"]) == 42
    assert m.avg_tat_hours(py_journey_df) == float(row["avg_tat_hours"]) == 11.42
    assert m.avg_courier_transit_hours(py_journey_df) == float(row["avg_courier_transit_hours"]) == 2.45
    assert m.avg_pickup_delay_minutes(py_journey_df) == float(row["avg_pickup_delay_minutes"]) == 63.69
    assert m.avg_delivery_to_lab_minutes(py_journey_df) == float(row["avg_delivery_to_lab_minutes"]) == 35.04
    assert m.avg_lab_processing_hours(py_journey_df) == float(row["avg_lab_processing_hours"]) == 6.85
    assert m.avg_test_processing_hours(py_journey_df) == float(row["avg_test_processing_hours"]) == 6.06
    assert m.rejection_rate(py_journey_df) == float(row["rejection_rate"]) == 8.10
    assert m.sla_breach_rate(py_journey_df) == float(row["sla_breach_rate"]) == 44.18
    assert m.expected_tat_overrun_rate(py_journey_df) == float(row["expected_tat_overrun_rate"]) == 70.73
    assert m.courier_delay_rate(py_journey_df) == float(row["courier_delay_rate"]) == 0.40
    assert m.pickup_delay_rate(py_journey_df) == float(row["pickup_delay_rate"]) == 50.80


def test_agg_lab_daily_performance_reconciles_with_lab_summary(dbt_sqlite_conn, py_journey_df):
    """Weighted roll-up of dbt agg_lab_daily_performance must match Python lab_summary()."""
    sql_lab = pd.read_sql_query(
        """
        SELECT
            lab_name,
            sum(total_samples) as sample_count,
            sum(released_samples) as released_count,
            round(cast(sum(rejected_samples) as real) / sum(total_samples) * 100.0, 2) as rejection_rate_pct,
            round(cast(sum(sla_breaches) as real) / sum(released_samples) * 100.0, 2) as sla_breach_rate_pct,
            round(cast(sum(expected_tat_overruns) as real) / sum(released_samples) * 100.0, 2) as expected_tat_overrun_rate_pct
        FROM agg_lab_daily_performance
        GROUP BY lab_name
        """,
        dbt_sqlite_conn,
    )
    sql_lab_tat = pd.read_sql_query(
        """
        SELECT lab_name, round(avg(total_tat_hours), 2) as avg_tat_hours
        FROM fct_sample_journey
        GROUP BY lab_name
        """,
        dbt_sqlite_conn,
    )
    sql_lab = sql_lab.merge(sql_lab_tat, on="lab_name")

    py_lab = m.lab_summary(py_journey_df)
    merged = py_lab.merge(sql_lab, on="lab_name", suffixes=("_py", "_sql"))
    assert len(merged) == 4

    for col in [
        "sample_count",
        "released_count",
        "avg_tat_hours",
        "rejection_rate_pct",
        "sla_breach_rate_pct",
        "expected_tat_overrun_rate_pct",
    ]:
        np.testing.assert_allclose(
            merged[f"{col}_py"], merged[f"{col}_sql"], atol=1e-2, err_msg=f"Lab mismatch: {col}"
        )


def test_agg_courier_sla_reconciles_with_courier_summary(dbt_sqlite_conn, py_journey_df):
    """Weighted roll-up of dbt agg_courier_sla must match Python courier_summary()."""
    sql_cou = pd.read_sql_query(
        """
        SELECT
            courier_name,
            sum(total_deliveries) as sample_count,
            sum(evaluated_deliveries) as evaluated_deliveries,
            sum(delayed_deliveries) as delayed_deliveries,
            round(cast(sum(delayed_deliveries) as real) / sum(evaluated_deliveries) * 100.0, 2) as delay_rate_pct,
            round((1.0 - cast(sum(delayed_deliveries) as real) / sum(evaluated_deliveries)) * 100.0, 2) as on_time_rate_pct,
            round(cast(sum(pickup_delayed_deliveries) as real) / sum(total_deliveries) * 100.0, 2) as pickup_delay_rate_pct
        FROM agg_courier_sla
        GROUP BY courier_name
        """,
        dbt_sqlite_conn,
    )
    sql_cou_avg = pd.read_sql_query(
        """
        SELECT
            courier_name,
            round(avg(courier_transit_hours), 2) as avg_transit_hours,
            round(avg(pickup_delay_minutes), 2) as avg_pickup_delay_minutes
        FROM fct_sample_journey
        GROUP BY courier_name
        """,
        dbt_sqlite_conn,
    )
    sql_cou = sql_cou.merge(sql_cou_avg, on="courier_name")

    py_cou = m.courier_summary(py_journey_df)
    merged = py_cou.merge(sql_cou, on="courier_name", suffixes=("_py", "_sql"))
    assert len(merged) == 5

    for col in [
        "sample_count",
        "evaluated_deliveries",
        "delayed_deliveries",
        "avg_transit_hours",
        "avg_pickup_delay_minutes",
        "delay_rate_pct",
        "on_time_rate_pct",
        "pickup_delay_rate_pct",
    ]:
        np.testing.assert_allclose(
            merged[f"{col}_py"], merged[f"{col}_sql"], atol=1e-2, err_msg=f"Courier mismatch: {col}"
        )


def test_agg_test_tat_reconciles_with_test_type_summary(dbt_sqlite_conn, py_journey_df):
    """Weighted roll-up of dbt agg_test_tat must match Python test_type_summary()."""
    sql_test = pd.read_sql_query(
        """
        SELECT
            test_name,
            sum(total_samples) as sample_count,
            sum(released_samples) as released_count,
            round(cast(sum(rejected_samples) as real) / sum(total_samples) * 100.0, 2) as rejection_rate_pct,
            round(cast(sum(sla_breaches) as real) / sum(released_samples) * 100.0, 2) as sla_breach_rate_pct,
            round(cast(sum(expected_tat_overruns) as real) / sum(released_samples) * 100.0, 2) as expected_tat_overrun_rate_pct
        FROM agg_test_tat
        GROUP BY test_name
        """,
        dbt_sqlite_conn,
    )
    sql_test_tat = pd.read_sql_query(
        """
        SELECT test_name, round(avg(total_tat_hours), 2) as avg_tat_hours
        FROM fct_sample_journey
        GROUP BY test_name
        """,
        dbt_sqlite_conn,
    )
    sql_test = sql_test.merge(sql_test_tat, on="test_name")

    py_test = m.test_type_summary(py_journey_df)
    merged = py_test.merge(sql_test, on="test_name", suffixes=("_py", "_sql"))
    assert len(merged) == 10

    for col in [
        "sample_count",
        "released_count",
        "avg_tat_hours",
        "rejection_rate_pct",
        "sla_breach_rate_pct",
        "expected_tat_overrun_rate_pct",
    ]:
        np.testing.assert_allclose(
            merged[f"{col}_py"], merged[f"{col}_sql"], atol=1e-2, err_msg=f"Test mismatch: {col}"
        )


# ---------------------------------------------------------------------------
# 2. Regression Guards for the 4 Verified Bugs
# ---------------------------------------------------------------------------

def test_no_406_vs_650_metric_card_collision(py_journey_df):
    """SLA Breaches (406) and Expected TAT Overruns (650) must be strictly separated and internally consistent."""
    assert m.delayed_samples(py_journey_df) == 406
    assert m.sla_breach_count(py_journey_df) == 406
    assert len(m.get_delayed_samples_df(py_journey_df)) == 406
    assert len(m.get_sla_breaches_df(py_journey_df)) == 406

    assert m.expected_tat_overrun_count(py_journey_df) == 650
    assert len(m.get_expected_tat_overruns_df(py_journey_df)) == 650

    assert m.critical_delay_count(py_journey_df) == 42
    assert len(m.get_critical_delays_df(py_journey_df)) == 42

    # Partition check
    assert (
        m.completed_samples(py_journey_df)
        + m.delayed_samples(py_journey_df)
        + m.rejected_samples(py_journey_df)
        == m.total_samples(py_journey_df)
    )


def test_avg_tat_includes_both_on_time_and_delayed_journeys(py_journey_df):
    """Avg TAT must include all 919 released journeys (11.42h), not Completed-only (12.29h)."""
    assert m.avg_tat_hours(py_journey_df) == 11.42

    # Per-test check: Blood Sugar Fasting was 5.76h Completed-only vs 7.74h all-released
    test_df = m.test_type_summary(py_journey_df).set_index("test_name")
    assert test_df.loc["Blood Sugar Fasting", "avg_tat_hours"] == 7.74
    assert test_df.loc["CBC", "avg_tat_hours"] == 8.92
    assert test_df.loc["Vitamin D", "avg_tat_hours"] == 18.77


def test_dbt_sql_static_invariants():
    """Ensure fixed SQL patterns never regress in dbt mart models."""
    fct_sql = (MARTS_DIR / "fct_sample_journey.sql").read_text(encoding="utf-8").lower()
    assert "stg_dim_courier" in fct_sql
    assert "courier_sla_hours" in fct_sql
    assert "pickup_sla_minutes" in fct_sql
    assert "event_type = 'delivered' then transit_minutes" in fct_sql
    assert "interval cast(t.expected_tat_hours" not in fct_sql
    assert "c.pickup_time > m.sample_collected_at" not in fct_sql

    lab_sql = (MARTS_DIR / "agg_lab_daily_performance.sql").read_text(encoding="utf-8").lower()
    assert "rejection_flag = 0" in lab_sql

    test_sql = (MARTS_DIR / "agg_test_tat.sql").read_text(encoding="utf-8").lower()
    assert "rejection_flag = 0" in test_sql


def test_insights_reconcile_with_metrics(py_journey_df):
    """Insights and executive summary must cite reconciled numbers (406 SLA breaches, 11.42 hrs, 44.18%)."""
    insights = generate_insights(py_journey_df)
    joined = "\n".join(insights)
    assert "courier transit SLA breach rate" in joined
    assert "205" in joined  # Noida SLA breaches (out of 406), NOT 326 expected overruns
    assert "406" in joined
    assert "326" not in joined

    summary = generate_executive_summary(py_journey_df)
    assert "11.42 hrs" in summary["avg_tat"]
    assert "44.18%" in summary["sla_breach_rate"]
    assert "70.73%" in summary["expected_tat_overrun_rate"]
    assert "205 SLA breaches" in summary["top_sla_breach_city"]


# ---------------------------------------------------------------------------
# 3. Edge Cases, Null Safety & Upload Mode Schema Mapper
# ---------------------------------------------------------------------------

def test_empty_and_all_rejected_dataframes_have_no_divide_by_zero():
    empty = enrich_journey_metrics(pd.DataFrame())
    assert m.total_samples(empty) == 0
    assert m.rejection_rate(empty) == 0.0
    assert m.sla_breach_rate(empty) == 0.0
    assert m.expected_tat_overrun_rate(empty) == 0.0
    assert m.courier_delay_rate(empty) == 0.0
    assert m.pickup_delay_rate(empty) == 0.0
    assert m.avg_tat_hours(empty) == 0.0
    assert m.lab_summary(empty).empty
    assert m.courier_summary(empty).empty
    assert m.test_type_summary(empty).empty
    assert m.daily_volume(empty).empty

    all_rej = enrich_journey_metrics(
        pd.DataFrame(
            {
                "sample_id": ["S1", "S2"],
                "lab_name": ["Lab A", "Lab A"],
                "test_name": ["CBC", "CBC"],
                "courier_name": ["Courier X", "Courier X"],
                "result_status": ["Rejected", "Rejected"],
                "sample_collected_at": ["2026-03-01 08:00:00", "2026-03-01 09:00:00"],
                "promised_tat_hours": [6.0, 6.0],
                "expected_tat_hours": [4.0, 4.0],
            }
        )
    )
    assert m.rejection_rate(all_rej) == 100.0
    assert m.sla_breach_rate(all_rej) == 0.0
    assert m.avg_tat_hours(all_rej) == 0.0
    assert m.sla_breach_count(all_rej) == 0
    lab_s = m.lab_summary(all_rej)
    assert lab_s.loc[0, "rejection_rate_pct"] == 100.0
    assert lab_s.loc[0, "sla_breach_rate_pct"] == 0.0
    assert pd.isna(lab_s.loc[0, "avg_tat_hours"])


def test_schema_mapper_avoids_city_capacity_collision_and_computes_sla():
    cols = [
        "sample_id",
        "lab_capacity",
        "city",
        "promised_tat_hours",
        "expected_tat_hours",
        "sla_hours",
        "sample_collected_at",
        "report_released_at",
    ]
    inferred = infer_mapping(cols)
    assert inferred["lab_capacity"] == "capacity_per_day"
    assert inferred["city"] == "city"
    assert inferred["promised_tat_hours"] == "promised_tat_hours"
    assert inferred["expected_tat_hours"] == "expected_tat_hours"
    assert inferred["sla_hours"] == "sla_hours"

    # End-to-end Upload Mode check on the flat_file_template
    import io

    raw = pd.read_csv(io.BytesIO(flat_file_template()))
    mapped = infer_mapping(raw.columns.tolist())
    norm = normalize_dataframe(raw, mapped)
    merged = merge_normalized_dfs([norm])
    assert len(merged) == 3
    assert "sla_breach" in merged.columns
    assert "pickup_delay_flag" in merged.columns
    assert merged["total_tat_hours"].notna().all()
    # SMP002: 09:00 -> 21:00 = 12.0h vs 12h promised, result_status=Delayed -> sample_status=Delayed
    smp2 = merged.loc[merged["sample_id"] == "SMP002"].iloc[0]
    assert smp2["sample_status"] == "Delayed"
