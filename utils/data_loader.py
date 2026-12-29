"""
data_loader.py
--------------
Loads all synthetic CSV files from the project data directory and
merges them into a single `fct_sample_journey` DataFrame used throughout
the Streamlit dashboard.

All duration, status, and SLA flag calculations are aligned 1:1 with
`dbt/diagnostic_lab_ops/models/marts/fct_sample_journey.sql`.

Supports two modes:
  - Demo Mode   : get_journey_df()              (uses synthetic local CSVs)
  - Upload Mode : get_journey_df_from_uploads() (uses user-uploaded DataFrames)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Shared SLA threshold constants (must match dbt_project.yml vars 1:1)
# ---------------------------------------------------------------------------
PICKUP_SLA_MINUTES: float = 60.0
CRITICAL_TAT_MULTIPLIER: float = 2.0

# ---------------------------------------------------------------------------
# Path resolution (works regardless of where the user runs Streamlit from)
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_BASE = (
    PROJECT_ROOT
    / "Diagnostic Lab Operational Analytics Sample Logistics Project"
    / "data"
)

RAW_DIR = DATA_BASE / "raw"
REF_DIR = DATA_BASE / "reference"

_FILES = {
    # raw
    "sample_manifest": RAW_DIR / "sample_manifest.csv",
    "courier_events": RAW_DIR / "courier_events.csv",
    "lab_processing": RAW_DIR / "lab_processing.csv",
    # reference / dimensions
    "dim_lab": REF_DIR / "dim_lab.csv",
    "dim_courier": REF_DIR / "dim_courier.csv",
    "dim_test_type": REF_DIR / "dim_test_type.csv",
    "dim_zone": REF_DIR / "dim_zone.csv",
}

_DATETIME_COLS = [
    "sample_collected_at",
    "pickup_time",
    "delivery_time",
    "lab_received_at",
    "test_started_at",
    "test_completed_at",
    "report_released_at",
]

_NUMERIC_COLS = [
    "promised_tat_hours",
    "expected_tat_hours",
    "sla_hours",
    "capacity_per_day",
    "cost",
    "distance_km",
    "transit_minutes",
]


def _ensure_data() -> None:
    """Run generate_lab_data.py if any required CSV is missing.

    On Streamlit Cloud or any environment where the generator script is
    not available, this function exits gracefully instead of crashing.
    """
    missing = [k for k, p in _FILES.items() if not p.exists()]
    if not missing:
        return

    gen_script = PROJECT_ROOT / "generate_lab_data.py"
    if not gen_script.exists():
        try:
            import streamlit as st  # noqa: PLC0415

            st.error(
                "**Demo data not found.**\n\n"
                "Run `python generate_lab_data.py` locally to generate the synthetic "
                "CSV files, then re-deploy.\n\n"
                "Alternatively, switch to **Upload Mode** in the sidebar to use your own data."
            )
            st.stop()
        except Exception:
            raise FileNotFoundError(
                "Demo data CSV files are missing and generate_lab_data.py was not found. "
                "Please run the data generator script before launching the dashboard."
            )

    print(f"[data_loader] Missing files: {missing}. Running generate_lab_data.py ...")
    try:
        subprocess.run(
            [sys.executable, str(gen_script)],
            check=True,
            cwd=str(PROJECT_ROOT),
        )
    except subprocess.CalledProcessError as exc:
        try:
            import streamlit as st  # noqa: PLC0415

            st.error(
                f"**Data generation failed** (exit code {exc.returncode}).\n\n"
                "Please run `python generate_lab_data.py` manually and restart the app."
            )
            st.stop()
        except Exception:
            raise


def _parse_dt(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Parse datetime columns coercively."""
    for col in cols:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    return df


def _safe_cols(df: pd.DataFrame, wanted: list[str]) -> list[str]:
    """Return only the columns from *wanted* that actually exist in *df*."""
    return [c for c in wanted if c in df.columns]


def enrich_journey_metrics(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute canonical duration columns, SLA/delay flags, unified sample_status,
    and collection_date on any sample-level journey DataFrame.

    Mirrors `dbt/diagnostic_lab_ops/models/marts/fct_sample_journey.sql` 1:1.
    Used by both Demo Mode (`build_sample_journey`) and Upload Mode
    (`schema_mapper.merge_normalized_dfs`) so metrics never drift.
    """
    out = df.copy()
    n = len(out)
    if n == 0:
        for col in [
            "pickup_delay_minutes",
            "courier_transit_minutes",
            "courier_transit_hours",
            "delivery_to_lab_minutes",
            "lab_processing_minutes",
            "lab_processing_hours",
            "test_processing_minutes",
            "test_processing_hours",
            "total_tat_minutes",
            "total_tat_hours",
            "rejection_flag",
            "pickup_delay_flag",
            "courier_delay_flag",
            "courier_delayed",
            "sla_breach",
            "expected_tat_overrun",
            "critical_delay",
            "sample_status",
            "collection_date",
        ]:
            if col not in out.columns:
                out[col] = pd.Series(dtype="object")
        return out

    # Normalize timestamps & numerics
    out = _parse_dt(out, _DATETIME_COLS)
    for col in _NUMERIC_COLS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")

    # Identify rejected rows
    result_status_s = (
        out["result_status"].astype("string").str.strip()
        if "result_status" in out.columns
        else pd.Series(pd.NA, index=out.index, dtype="string")
    )
    existing_status_s = (
        out["sample_status"].astype("string").str.strip()
        if "sample_status" in out.columns
        else pd.Series(pd.NA, index=out.index, dtype="string")
    )
    is_rejected = (result_status_s == "Rejected").fillna(False) | (
        existing_status_s == "Rejected"
    ).fillna(False)

    # Helper to compute elapsed seconds safely
    def _diff_seconds(end_col: str, start_col: str) -> pd.Series:
        if end_col in out.columns and start_col in out.columns:
            return (out[end_col] - out[start_col]).dt.total_seconds()
        return pd.Series(np.nan, index=out.index, dtype="float64")

    # ---- Durations (exact seconds-based math) ----
    pickup_sec = _diff_seconds("pickup_time", "sample_collected_at")
    out["pickup_delay_minutes"] = pickup_sec / 60.0

    transit_sec = _diff_seconds("delivery_time", "pickup_time")
    out["courier_transit_minutes"] = transit_sec / 60.0
    out["courier_transit_hours"] = transit_sec / 3600.0
    if "transit_minutes" in out.columns:
        out["transit_minutes"] = out["courier_transit_minutes"].combine_first(
            out["transit_minutes"]
        )
    else:
        out["transit_minutes"] = out["courier_transit_minutes"]

    deliv_lab_sec = _diff_seconds("lab_received_at", "delivery_time")
    out["delivery_to_lab_minutes"] = deliv_lab_sec / 60.0

    lab_proc_sec = _diff_seconds("test_completed_at", "lab_received_at").where(
        ~is_rejected, np.nan
    )
    out["lab_processing_minutes"] = lab_proc_sec / 60.0
    out["lab_processing_hours"] = lab_proc_sec / 3600.0

    test_proc_sec = _diff_seconds("test_completed_at", "test_started_at").where(
        ~is_rejected, np.nan
    )
    out["test_processing_minutes"] = test_proc_sec / 60.0
    out["test_processing_hours"] = test_proc_sec / 3600.0

    total_tat_sec = _diff_seconds("report_released_at", "sample_collected_at").where(
        ~is_rejected, np.nan
    )
    out["total_tat_minutes"] = total_tat_sec / 60.0
    out["total_tat_hours"] = total_tat_sec / 3600.0

    # ---- Operational Flags (strictly 1:1 with fct_sample_journey.sql) ----
    out["rejection_flag"] = is_rejected.astype(bool)

    out["pickup_delay_flag"] = (
        out["pickup_delay_minutes"].notna()
        & (out["pickup_delay_minutes"] > PICKUP_SLA_MINUTES)
    ).astype(bool)

    if "sla_hours" in out.columns:
        out["courier_delay_flag"] = (
            out["courier_transit_hours"].notna()
            & out["sla_hours"].notna()
            & (out["courier_transit_hours"] > out["sla_hours"])
        ).astype(bool)
    else:
        out["courier_delay_flag"] = False
    # Alias kept for backward compatibility
    out["courier_delayed"] = out["courier_delay_flag"]

    if "promised_tat_hours" in out.columns:
        out["sla_breach"] = (
            (~is_rejected)
            & out["total_tat_hours"].notna()
            & out["promised_tat_hours"].notna()
            & (out["total_tat_hours"] > out["promised_tat_hours"])
        ).astype(bool)
    else:
        out["sla_breach"] = False

    if "expected_tat_hours" in out.columns:
        out["expected_tat_overrun"] = (
            (~is_rejected)
            & out["total_tat_hours"].notna()
            & out["expected_tat_hours"].notna()
            & (out["total_tat_hours"] > out["expected_tat_hours"])
        ).astype(bool)
        out["critical_delay"] = (
            (~is_rejected)
            & out["total_tat_hours"].notna()
            & out["expected_tat_hours"].notna()
            & (
                out["total_tat_hours"]
                > (CRITICAL_TAT_MULTIPLIER * out["expected_tat_hours"])
            )
        ).astype(bool)
    else:
        out["expected_tat_overrun"] = False
        out["critical_delay"] = False

    # ---- Unified sample_status (1:1 with fct_sample_journey.sql) ----
    has_release = (
        out["report_released_at"].notna()
        if "report_released_at" in out.columns
        else pd.Series(False, index=out.index)
    )
    has_any_source_status = (
        result_status_s.notna().any()
        or has_release.any()
        or out["sla_breach"].any()
    )

    if has_any_source_status or existing_status_s.isna().all():
        is_delayed = (
            (~is_rejected)
            & ((result_status_s == "Delayed").fillna(False) | out["sla_breach"])
        )
        out["sample_status"] = np.select(
            [is_rejected, is_delayed, has_release],
            ["Rejected", "Delayed", "Completed"],
            default="In Progress",
        )
    else:
        out["sample_status"] = existing_status_s.fillna("In Progress").astype(str)

    # ---- Collection date for daily time series ----
    if "sample_collected_at" in out.columns and out["sample_collected_at"].notna().any():
        out["collection_date"] = out["sample_collected_at"].dt.date
    elif "collection_date" not in out.columns:
        out["collection_date"] = None

    return out


def load_raw_tables() -> dict[str, pd.DataFrame]:
    """
    Load all raw and reference CSV files.

    Returns
    -------
    dict[str, pd.DataFrame]
        Keys match _FILES keys.
    """
    _ensure_data()
    tables: dict[str, pd.DataFrame] = {}
    for key, path in _FILES.items():
        tables[key] = pd.read_csv(path)

    tables["sample_manifest"] = _parse_dt(
        tables["sample_manifest"], ["sample_collected_at"]
    )
    tables["courier_events"] = _parse_dt(tables["courier_events"], ["event_time"])
    tables["lab_processing"] = _parse_dt(
        tables["lab_processing"],
        [
            "lab_received_at",
            "test_started_at",
            "test_completed_at",
            "report_released_at",
        ],
    )
    return tables


def build_sample_journey(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """
    Merge raw tables into one flat fact table that mirrors the dbt
    `fct_sample_journey` model 1:1. Includes all timestamps, durations,
    and operational SLA flags.

    Returns
    -------
    pd.DataFrame
        One row per sample, with full journey, courier, lab, and test info.
    """
    sm = tables["sample_manifest"].copy()
    lp = tables["lab_processing"].copy()
    ce = tables["courier_events"].copy()

    # ---- Courier events: split PickedUp vs Delivered (min timestamps, Delivered metrics only) ----
    pickup = (
        ce[ce["event_type"] == "PickedUp"]
        .groupby("sample_id", as_index=False)
        .agg(
            pickup_time=("event_time", "min"),
            courier_id=("courier_id", "first"),
        )
    )

    delivery_agg: dict = {
        "delivery_time": ("event_time", "min"),
        "courier_delivery_status": ("status", "first"),
    }
    if "transit_minutes" in ce.columns:
        delivery_agg["transit_minutes"] = ("transit_minutes", "max")
    if "distance_km" in ce.columns:
        delivery_agg["distance_km"] = ("distance_km", "max")

    delivery = (
        ce[ce["event_type"] == "Delivered"]
        .groupby("sample_id", as_index=False)
        .agg(**delivery_agg)
    )

    # ---- Join: sample + courier + lab processing (1:1 with fct_sample_journey.sql) ----
    lp_dedup = lp.drop_duplicates(subset=["sample_id"], keep="first")
    if "lab_id" in lp_dedup.columns and "lab_id" in sm.columns:
        lp_join = lp_dedup.drop(columns=["lab_id"])
    else:
        lp_join = lp_dedup

    df = (
        sm.merge(pickup, on="sample_id", how="left")
        .merge(delivery, on="sample_id", how="left")
        .merge(lp_join, on="sample_id", how="left")
    )

    # ---- Dimension enrichment ----
    dim_lab_want = ["lab_id", "lab_name", "lab_type", "city", "capacity_per_day"]
    dim_lab = tables["dim_lab"][_safe_cols(tables["dim_lab"], dim_lab_want)]

    dim_courier_want = ["courier_id", "courier_name", "courier_type", "sla_hours"]
    dim_courier = tables["dim_courier"][
        _safe_cols(tables["dim_courier"], dim_courier_want)
    ]

    dim_test_want = [
        "test_type_id",
        "test_name",
        "test_category",
        "sample_type",
        "expected_tat_hours",
        "cost",
        "is_critical_test",
    ]
    dim_test = tables["dim_test_type"][
        _safe_cols(tables["dim_test_type"], dim_test_want)
    ]

    df = df.merge(dim_lab, on="lab_id", how="left", suffixes=("", "_lab"))
    df = df.merge(dim_courier, on="courier_id", how="left")
    df = df.merge(dim_test, on="test_type_id", how="left")

    if "dim_zone" in tables and not tables["dim_zone"].empty:
        dim_zone_want = ["zone_id", "zone_name", "city"]
        dim_zone = tables["dim_zone"][_safe_cols(tables["dim_zone"], dim_zone_want)]
        df = df.merge(dim_zone, on="zone_id", how="left", suffixes=("", "_zone"))

    # ---- Clean up city column ambiguity (matches coalesce(ld.lab_city, m.city)) ----
    if "city_lab" in df.columns:
        df["city"] = df["city_lab"].combine_first(df["city"])
        df = df.drop(columns=["city_lab"], errors="ignore")

    # ---- Compute canonical durations, flags, and status ----
    return enrich_journey_metrics(df)


# ---------------------------------------------------------------------------
# Public API: Demo Mode (cached in memory)
# ---------------------------------------------------------------------------
_DEMO_CACHE: pd.DataFrame | None = None


def get_journey_df(force_reload: bool = False) -> pd.DataFrame:
    """
    Return the merged sample journey DataFrame from synthetic demo data.
    Caches the result in memory across Streamlit reruns.
    """
    global _DEMO_CACHE
    if _DEMO_CACHE is None or force_reload:
        tables = load_raw_tables()
        _DEMO_CACHE = build_sample_journey(tables)
    return _DEMO_CACHE


# ---------------------------------------------------------------------------
# Public API: Upload Mode (always fresh; no caching)
# ---------------------------------------------------------------------------
def get_journey_df_from_uploads(
    sample_manifest: pd.DataFrame,
    courier_events: pd.DataFrame,
    lab_processing: pd.DataFrame,
    dim_lab: pd.DataFrame | None = None,
    dim_courier: pd.DataFrame | None = None,
    dim_test_type: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Build the journey DataFrame from user-uploaded CSVs.

    The three core files are required. Dimension tables are optional;
    if not provided, the function falls back to the synthetic reference
    tables already on disk.
    """
    _ensure_data()

    sm = _parse_dt(sample_manifest.copy(), ["sample_collected_at"])
    ce = _parse_dt(courier_events.copy(), ["event_time"])
    lp = _parse_dt(
        lab_processing.copy(),
        [
            "lab_received_at",
            "test_started_at",
            "test_completed_at",
            "report_released_at",
        ],
    )

    def _load_ref(key: str) -> pd.DataFrame:
        return pd.read_csv(_FILES[key])

    tables: dict[str, pd.DataFrame] = {
        "sample_manifest": sm,
        "courier_events": ce,
        "lab_processing": lp,
        "dim_lab": dim_lab if dim_lab is not None else _load_ref("dim_lab"),
        "dim_courier": (
            dim_courier if dim_courier is not None else _load_ref("dim_courier")
        ),
        "dim_test_type": (
            dim_test_type if dim_test_type is not None else _load_ref("dim_test_type")
        ),
        "dim_zone": _load_ref("dim_zone"),
    }

    return build_sample_journey(tables)
