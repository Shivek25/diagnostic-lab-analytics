"""
metrics.py
----------
Pure helper functions for computing the core KPIs displayed across all
dashboard sections. Every function accepts a (possibly filtered) sample
journey DataFrame and returns a scalar or aggregated DataFrame.

All definitions and denominators are aligned 1:1 with the dbt mart layer
(`fct_sample_journey.sql`, `agg_courier_sla.sql`,
`agg_lab_daily_performance.sql`, `agg_test_tat.sql`):
  - SLA Breaches (Delayed Samples): non-rejected samples where
    total_tat_hours > promised_tat_hours (or status == 'Delayed').
  - Expected TAT Overruns: non-rejected samples where
    total_tat_hours > expected_tat_hours.
  - Critical Delays: non-rejected samples where
    total_tat_hours > 2 * expected_tat_hours.
  - Avg Total TAT: computed across ALL non-rejected released journeys
    (both on-time Completed and Delayed), never Completed-only.
  - SLA Breach Rate / Expected TAT Overrun Rate: denominator is
    non-rejected released journeys (never includes Rejected samples).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from utils.data_loader import CRITICAL_TAT_MULTIPLIER, PICKUP_SLA_MINUTES


# ---------------------------------------------------------------------------
# Internal helpers (single source of truth for row-level eligibility)
# ---------------------------------------------------------------------------

def _is_rejected_mask(df: pd.DataFrame) -> pd.Series:
    if df.empty:
        return pd.Series(dtype=bool)
    if "rejection_flag" in df.columns:
        return df["rejection_flag"].fillna(False).astype(bool)
    if "sample_status" in df.columns:
        return (df["sample_status"] == "Rejected").fillna(False)
    return pd.Series(False, index=df.index, dtype=bool)


def _released_non_rejected_mask(df: pd.DataFrame) -> pd.Series:
    """Non-rejected journeys that completed with a valid total TAT (Completed + Delayed)."""
    if df.empty:
        return pd.Series(dtype=bool)
    non_rej = ~_is_rejected_mask(df)
    if "total_tat_hours" in df.columns and df["total_tat_hours"].notna().any():
        return non_rej & df["total_tat_hours"].notna()
    if "sample_status" in df.columns:
        return non_rej & df["sample_status"].isin(["Completed", "Delayed"])
    return non_rej


def _sla_breach_mask(df: pd.DataFrame) -> pd.Series:
    """Non-rejected samples that breached their promised TAT (SLA breach / Delayed)."""
    if df.empty:
        return pd.Series(dtype=bool)
    non_rej = ~_is_rejected_mask(df)
    if "sla_breach" in df.columns:
        breached = df["sla_breach"].fillna(False).astype(bool)
        if "sample_status" in df.columns:
            # Also honour explicit Delayed status if promised_tat_hours was absent in Upload Mode
            no_promised = (
                df["promised_tat_hours"].isna()
                if "promised_tat_hours" in df.columns
                else pd.Series(True, index=df.index)
            )
            breached = breached | (no_promised & (df["sample_status"] == "Delayed"))
        return non_rej & breached
    if "sample_status" in df.columns:
        return non_rej & (df["sample_status"] == "Delayed").fillna(False)
    return pd.Series(False, index=df.index, dtype=bool)


def _expected_tat_overrun_mask(df: pd.DataFrame) -> pd.Series:
    """Non-rejected samples whose actual total TAT exceeded test expected_tat_hours."""
    if df.empty:
        return pd.Series(dtype=bool)
    non_rej = ~_is_rejected_mask(df)
    if "expected_tat_overrun" in df.columns:
        return non_rej & df["expected_tat_overrun"].fillna(False).astype(bool)
    if "total_tat_hours" in df.columns and "expected_tat_hours" in df.columns:
        return (
            non_rej
            & df["total_tat_hours"].notna()
            & df["expected_tat_hours"].notna()
            & (df["total_tat_hours"] > df["expected_tat_hours"])
        )
    return pd.Series(False, index=df.index, dtype=bool)


def _critical_delay_mask(df: pd.DataFrame) -> pd.Series:
    """Non-rejected samples whose actual total TAT exceeded 2x expected_tat_hours."""
    if df.empty:
        return pd.Series(dtype=bool)
    non_rej = ~_is_rejected_mask(df)
    if "critical_delay" in df.columns:
        return non_rej & df["critical_delay"].fillna(False).astype(bool)
    if "total_tat_hours" in df.columns and "expected_tat_hours" in df.columns:
        return (
            non_rej
            & df["total_tat_hours"].notna()
            & df["expected_tat_hours"].notna()
            & (df["total_tat_hours"] > (CRITICAL_TAT_MULTIPLIER * df["expected_tat_hours"]))
        )
    return pd.Series(False, index=df.index, dtype=bool)


def _courier_delay_mask(df: pd.DataFrame) -> pd.Series:
    """Deliveries whose courier transit time exceeded courier sla_hours."""
    if df.empty:
        return pd.Series(dtype=bool)
    if "courier_delay_flag" in df.columns:
        return df["courier_delay_flag"].fillna(False).astype(bool)
    if "courier_transit_hours" in df.columns and "sla_hours" in df.columns:
        return (
            df["courier_transit_hours"].notna()
            & df["sla_hours"].notna()
            & (df["courier_transit_hours"] > df["sla_hours"])
        )
    return pd.Series(False, index=df.index, dtype=bool)


def _pickup_delay_mask(df: pd.DataFrame) -> pd.Series:
    """Pickups whose wait time exceeded PICKUP_SLA_MINUTES (default 60 min)."""
    if df.empty:
        return pd.Series(dtype=bool)
    if "pickup_delay_flag" in df.columns:
        return df["pickup_delay_flag"].fillna(False).astype(bool)
    if "pickup_delay_minutes" in df.columns:
        return (
            df["pickup_delay_minutes"].notna()
            & (df["pickup_delay_minutes"] > PICKUP_SLA_MINUTES)
        )
    return pd.Series(False, index=df.index, dtype=bool)


# ---------------------------------------------------------------------------
# Scalar KPIs
# ---------------------------------------------------------------------------

def total_samples(df: pd.DataFrame) -> int:
    return int(len(df))


def completed_samples(df: pd.DataFrame) -> int:
    """On-time completed samples (sample_status == 'Completed')."""
    if df.empty or "sample_status" not in df.columns:
        return 0
    return int((df["sample_status"] == "Completed").sum())


def released_samples(df: pd.DataFrame) -> int:
    """All non-rejected completed journeys (both on-time Completed and Delayed)."""
    if df.empty:
        return 0
    return int(_released_non_rejected_mask(df).sum())


def rejected_samples(df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    return int(_is_rejected_mask(df).sum())


def sla_breach_count(df: pd.DataFrame) -> int:
    """Count of non-rejected samples that breached their promised TAT."""
    if df.empty:
        return 0
    return int(_sla_breach_mask(df).sum())


def delayed_samples(df: pd.DataFrame) -> int:
    """
    Count of SLA-breached (Delayed) samples.
    Strictly reconciled with `sla_breach_count(df)` and `len(get_delayed_samples_df(df))`.
    """
    return sla_breach_count(df)


def expected_tat_overrun_count(df: pd.DataFrame) -> int:
    """Count of non-rejected samples exceeding test benchmark expected_tat_hours."""
    if df.empty:
        return 0
    return int(_expected_tat_overrun_mask(df).sum())


def critical_delay_count(df: pd.DataFrame) -> int:
    """Count of non-rejected samples exceeding 2x test expected_tat_hours."""
    if df.empty:
        return 0
    return int(_critical_delay_mask(df).sum())


def rejection_rate(df: pd.DataFrame) -> float:
    """Rejection rate as a percentage (0 to 100) across all samples."""
    n = len(df)
    if n == 0:
        return 0.0
    return round(rejected_samples(df) / n * 100, 2)


def sla_breach_rate(df: pd.DataFrame) -> float:
    """
    Percentage of non-rejected released samples that breached their promised TAT.
    Denominator excludes Rejected (and unevaluated In-Progress) samples.
    """
    if df.empty:
        return 0.0
    denom = int(_released_non_rejected_mask(df).sum())
    if denom == 0:
        return 0.0
    breached = int((_sla_breach_mask(df) & _released_non_rejected_mask(df)).sum())
    return round(breached / denom * 100, 2)


def expected_tat_overrun_rate(df: pd.DataFrame) -> float:
    """
    Percentage of non-rejected released samples that exceeded test expected TAT.
    """
    if df.empty:
        return 0.0
    denom = int(_released_non_rejected_mask(df).sum())
    if denom == 0:
        return 0.0
    overruns = int((_expected_tat_overrun_mask(df) & _released_non_rejected_mask(df)).sum())
    return round(overruns / denom * 100, 2)


def courier_delay_rate(df: pd.DataFrame) -> float:
    """Percentage of evaluated deliveries whose transit exceeded courier SLA."""
    if df.empty or "courier_transit_hours" not in df.columns:
        return 0.0
    valid = df["courier_transit_hours"].notna()
    denom = int(valid.sum())
    if denom == 0:
        return 0.0
    delayed = int((_courier_delay_mask(df) & valid).sum())
    return round(delayed / denom * 100, 2)


def pickup_delay_rate(df: pd.DataFrame) -> float:
    """Percentage of evaluated pickups exceeding PICKUP_SLA_MINUTES (60 min)."""
    if df.empty or "pickup_delay_minutes" not in df.columns:
        return 0.0
    valid = df["pickup_delay_minutes"].notna()
    denom = int(valid.sum())
    if denom == 0:
        return 0.0
    delayed = int((_pickup_delay_mask(df) & valid).sum())
    return round(delayed / denom * 100, 2)


def avg_tat_hours(df: pd.DataFrame) -> float:
    """
    Average end-to-end TAT (collection to report release, in hours)
    across ALL non-rejected released journeys (both on-time Completed and Delayed).
    """
    if df.empty or "total_tat_hours" not in df.columns:
        return 0.0
    eligible = df[_released_non_rejected_mask(df)]
    vals = eligible["total_tat_hours"].dropna()
    return round(float(vals.mean()), 2) if len(vals) > 0 else 0.0


def avg_courier_transit_hours(df: pd.DataFrame) -> float:
    """Average courier transit time (pickup to delivery) in hours."""
    if df.empty or "courier_transit_hours" not in df.columns:
        return 0.0
    vals = df["courier_transit_hours"].dropna()
    return round(float(vals.mean()), 2) if len(vals) > 0 else 0.0


def avg_pickup_delay_minutes(df: pd.DataFrame) -> float:
    """Average pickup wait time (collection to courier pickup) in minutes."""
    if df.empty or "pickup_delay_minutes" not in df.columns:
        return 0.0
    vals = df["pickup_delay_minutes"].dropna()
    return round(float(vals.mean()), 2) if len(vals) > 0 else 0.0


def avg_delivery_to_lab_minutes(df: pd.DataFrame) -> float:
    """Average handoff time (courier delivery to lab accessioning) in minutes."""
    if df.empty or "delivery_to_lab_minutes" not in df.columns:
        return 0.0
    vals = df["delivery_to_lab_minutes"].dropna()
    return round(float(vals.mean()), 2) if len(vals) > 0 else 0.0


def avg_lab_processing_hours(df: pd.DataFrame) -> float:
    """Average lab processing time (lab receipt to test completion) in hours, excl. rejected."""
    if df.empty or "lab_processing_hours" not in df.columns:
        return 0.0
    eligible = df[~_is_rejected_mask(df)]
    vals = eligible["lab_processing_hours"].dropna()
    return round(float(vals.mean()), 2) if len(vals) > 0 else 0.0


def avg_test_processing_hours(df: pd.DataFrame) -> float:
    """Average active bench test time (test started to test completed) in hours, excl. rejected."""
    if df.empty or "test_processing_hours" not in df.columns:
        return 0.0
    eligible = df[~_is_rejected_mask(df)]
    vals = eligible["test_processing_hours"].dropna()
    return round(float(vals.mean()), 2) if len(vals) > 0 else 0.0


# ---------------------------------------------------------------------------
# Filtered subsets for Alerts & Drilldowns (reconciled 1:1 with scalar counts)
# ---------------------------------------------------------------------------

def get_sla_breaches_df(df: pd.DataFrame) -> pd.DataFrame:
    """Returns non-rejected samples that breached their promised SLA TAT."""
    if df.empty:
        return df.iloc[0:0]
    return df[_sla_breach_mask(df)]


def get_delayed_samples_df(df: pd.DataFrame) -> pd.DataFrame:
    """
    Returns SLA-breached (Delayed) samples.
    Reconciled 1:1 with `delayed_samples(df)` and `get_sla_breaches_df(df)`.
    For benchmark TAT overruns (past expected_tat_hours), use
    `get_expected_tat_overruns_df(df)`.
    """
    return get_sla_breaches_df(df)


def get_expected_tat_overruns_df(df: pd.DataFrame) -> pd.DataFrame:
    """Returns non-rejected samples whose total TAT exceeded test expected_tat_hours."""
    if df.empty:
        return df.iloc[0:0]
    return df[_expected_tat_overrun_mask(df)]


def get_critical_delays_df(df: pd.DataFrame) -> pd.DataFrame:
    """Returns non-rejected samples delayed beyond 2x their expected TAT."""
    if df.empty:
        return df.iloc[0:0]
    return df[_critical_delay_mask(df)]


# ---------------------------------------------------------------------------
# Lab-level aggregations
# ---------------------------------------------------------------------------

def lab_summary(df: pd.DataFrame) -> pd.DataFrame:
    """
    One row per lab with:
      - sample_count
      - released_count
      - avg_tat_hours (all non-rejected released journeys)
      - rejection_rate_pct
      - sla_breach_rate_pct (denom: non-rejected released journeys)
      - expected_tat_overrun_rate_pct (denom: non-rejected released journeys)
    """
    if df.empty or "lab_name" not in df.columns or df["lab_name"].isnull().all():
        return pd.DataFrame()

    work = df.dropna(subset=["lab_name"]).copy()
    work["_is_rej"] = _is_rejected_mask(work).astype(int)
    work["_is_rel"] = _released_non_rejected_mask(work).astype(int)
    work["_is_breach"] = (_sla_breach_mask(work) & _released_non_rejected_mask(work)).astype(int)
    work["_is_overrun"] = (
        _expected_tat_overrun_mask(work) & _released_non_rejected_mask(work)
    ).astype(int)
    work["_tat_eligible"] = (
        work["total_tat_hours"].where(_released_non_rejected_mask(work), np.nan)
        if "total_tat_hours" in work.columns
        else np.nan
    )

    agg = work.groupby("lab_name", as_index=False).agg(
        sample_count=("sample_id", "count"),
        released_count=("_is_rel", "sum"),
        rejected_count=("_is_rej", "sum"),
        sla_breach_count=("_is_breach", "sum"),
        overrun_count=("_is_overrun", "sum"),
        avg_tat_hours=("_tat_eligible", "mean"),
    )

    agg["avg_tat_hours"] = agg["avg_tat_hours"].round(2)
    agg["rejection_rate_pct"] = np.where(
        agg["sample_count"] > 0,
        np.round(agg["rejected_count"] / agg["sample_count"] * 100, 2),
        0.0,
    )
    agg["sla_breach_rate_pct"] = np.where(
        agg["released_count"] > 0,
        np.round(agg["sla_breach_count"] / agg["released_count"] * 100, 2),
        0.0,
    )
    agg["expected_tat_overrun_rate_pct"] = np.where(
        agg["released_count"] > 0,
        np.round(agg["overrun_count"] / agg["released_count"] * 100, 2),
        0.0,
    )

    cols = [
        "lab_name",
        "sample_count",
        "released_count",
        "avg_tat_hours",
        "rejection_rate_pct",
        "sla_breach_rate_pct",
        "expected_tat_overrun_rate_pct",
    ]
    return agg[cols].sort_values("sample_count", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Courier-level aggregations
# ---------------------------------------------------------------------------

def courier_summary(df: pd.DataFrame) -> pd.DataFrame:
    """
    One row per courier with:
      - sample_count
      - evaluated_deliveries
      - sla_hours (if present)
      - avg_transit_hours
      - avg_pickup_delay_minutes
      - delayed_deliveries (transit > courier sla_hours)
      - delay_rate_pct (courier SLA breach rate)
      - on_time_rate_pct (100 - delay_rate_pct)
      - pickup_delay_rate_pct (pickup wait > 60 min)
    """
    if df.empty or "courier_name" not in df.columns or df["courier_name"].isnull().all():
        return pd.DataFrame()

    work = df.dropna(subset=["courier_name"]).copy()
    has_transit = (
        work["courier_transit_hours"].notna()
        if "courier_transit_hours" in work.columns
        else pd.Series(False, index=work.index)
    )
    has_pickup = (
        work["pickup_delay_minutes"].notna()
        if "pickup_delay_minutes" in work.columns
        else pd.Series(False, index=work.index)
    )

    work["_valid_deliv"] = has_transit.astype(int)
    work["_courier_delayed"] = (_courier_delay_mask(work) & has_transit).astype(int)
    work["_valid_pickup"] = has_pickup.astype(int)
    work["_pickup_delayed"] = (_pickup_delay_mask(work) & has_pickup).astype(int)

    if "courier_transit_hours" not in work.columns:
        work["courier_transit_hours"] = np.nan
    if "pickup_delay_minutes" not in work.columns:
        work["pickup_delay_minutes"] = np.nan

    agg_spec: dict = {
        "sample_count": ("sample_id", "count"),
        "evaluated_deliveries": ("_valid_deliv", "sum"),
        "avg_transit_hours": ("courier_transit_hours", "mean"),
        "avg_pickup_delay_minutes": ("pickup_delay_minutes", "mean"),
        "delayed_deliveries": ("_courier_delayed", "sum"),
        "_valid_pickup_sum": ("_valid_pickup", "sum"),
        "_pickup_delayed_sum": ("_pickup_delayed", "sum"),
    }
    if "sla_hours" in work.columns:
        agg_spec["sla_hours"] = ("sla_hours", "first")

    agg = work.groupby("courier_name", as_index=False).agg(**agg_spec)

    agg["avg_transit_hours"] = agg["avg_transit_hours"].round(2)
    agg["avg_pickup_delay_minutes"] = agg["avg_pickup_delay_minutes"].round(2)
    agg["delay_rate_pct"] = np.where(
        agg["evaluated_deliveries"] > 0,
        np.round(agg["delayed_deliveries"] / agg["evaluated_deliveries"] * 100, 2),
        0.0,
    )
    agg["on_time_rate_pct"] = np.where(
        agg["evaluated_deliveries"] > 0,
        np.round(100.0 - agg["delay_rate_pct"], 2),
        0.0,
    )
    agg["pickup_delay_rate_pct"] = np.where(
        agg["_valid_pickup_sum"] > 0,
        np.round(agg["_pickup_delayed_sum"] / agg["_valid_pickup_sum"] * 100, 2),
        0.0,
    )

    cols = [
        "courier_name",
        "sample_count",
        "evaluated_deliveries",
    ]
    if "sla_hours" in agg.columns:
        cols.append("sla_hours")
    cols.extend(
        [
            "avg_transit_hours",
            "avg_pickup_delay_minutes",
            "delayed_deliveries",
            "delay_rate_pct",
            "on_time_rate_pct",
            "pickup_delay_rate_pct",
        ]
    )
    return agg[cols].sort_values("sample_count", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Test type aggregations
# ---------------------------------------------------------------------------

def test_type_summary(df: pd.DataFrame) -> pd.DataFrame:
    """
    One row per test with:
      - sample_count
      - released_count
      - avg_tat_hours (all non-rejected released journeys)
      - expected_tat_hours (if present)
      - sla_breach_rate_pct (denom: non-rejected released journeys)
      - expected_tat_overrun_rate_pct (denom: non-rejected released journeys)
      - rejection_rate_pct
      - is_critical_test
    """
    if df.empty or "test_name" not in df.columns or df["test_name"].isnull().all():
        return pd.DataFrame()

    work = df.dropna(subset=["test_name"]).copy()
    work["_is_rej"] = _is_rejected_mask(work).astype(int)
    work["_is_rel"] = _released_non_rejected_mask(work).astype(int)
    work["_is_breach"] = (_sla_breach_mask(work) & _released_non_rejected_mask(work)).astype(int)
    work["_is_overrun"] = (
        _expected_tat_overrun_mask(work) & _released_non_rejected_mask(work)
    ).astype(int)
    work["_tat_eligible"] = (
        work["total_tat_hours"].where(_released_non_rejected_mask(work), np.nan)
        if "total_tat_hours" in work.columns
        else np.nan
    )

    agg_spec: dict = {
        "sample_count": ("sample_id", "count"),
        "released_count": ("_is_rel", "sum"),
        "rejected_count": ("_is_rej", "sum"),
        "sla_breach_count": ("_is_breach", "sum"),
        "overrun_count": ("_is_overrun", "sum"),
        "avg_tat_hours": ("_tat_eligible", "mean"),
    }
    if "expected_tat_hours" in work.columns:
        agg_spec["expected_tat_hours"] = ("expected_tat_hours", "first")
    if "is_critical_test" in work.columns:
        agg_spec["is_critical_test"] = ("is_critical_test", "first")

    agg = work.groupby("test_name", as_index=False).agg(**agg_spec)

    if "is_critical_test" not in agg.columns:
        agg["is_critical_test"] = False

    agg["avg_tat_hours"] = agg["avg_tat_hours"].round(2)
    agg["rejection_rate_pct"] = np.where(
        agg["sample_count"] > 0,
        np.round(agg["rejected_count"] / agg["sample_count"] * 100, 2),
        0.0,
    )
    agg["sla_breach_rate_pct"] = np.where(
        agg["released_count"] > 0,
        np.round(agg["sla_breach_count"] / agg["released_count"] * 100, 2),
        0.0,
    )
    agg["expected_tat_overrun_rate_pct"] = np.where(
        agg["released_count"] > 0,
        np.round(agg["overrun_count"] / agg["released_count"] * 100, 2),
        0.0,
    )

    cols = ["test_name", "sample_count", "released_count", "avg_tat_hours"]
    if "expected_tat_hours" in agg.columns:
        cols.append("expected_tat_hours")
    cols.extend(
        [
            "sla_breach_rate_pct",
            "expected_tat_overrun_rate_pct",
            "rejection_rate_pct",
            "is_critical_test",
        ]
    )
    return agg[cols].sort_values("sample_count", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Daily trend
# ---------------------------------------------------------------------------

def daily_volume(df: pd.DataFrame) -> pd.DataFrame:
    """Daily sample volume with status breakdown."""
    if (
        df.empty
        or "collection_date" not in df.columns
        or df["collection_date"].isna().all()
    ):
        return pd.DataFrame(columns=["collection_date", "sample_status", "count"])

    work = df.dropna(subset=["collection_date"]).copy()
    work["collection_date"] = pd.to_datetime(work["collection_date"]).dt.date
    daily = (
        work.groupby(["collection_date", "sample_status"], as_index=False)["sample_id"]
        .count()
        .rename(columns={"sample_id": "count"})
    )
    return daily.sort_values("collection_date").reset_index(drop=True)
