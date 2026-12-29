"""
schema_mapper.py
----------------
Provides utilities for the schema-agnostic Upload Mode.
Detects column mappings using exact and token-aware synonym matching,
standardises field names, merges multiple custom files into the canonical
journey DataFrame format, and computes all operational metrics via
`enrich_journey_metrics` so Upload Mode matches Demo Mode and dbt 1:1.
"""

from __future__ import annotations

import re

import pandas as pd

from utils.data_loader import enrich_journey_metrics

CANONICAL_SCHEMA = {
    "sample_id": {"required": True, "type": "string", "label": "Sample ID / Order ID", "group": "Identity"},
    "patient_id": {"required": False, "type": "string", "label": "Patient ID", "group": "Identity"},
    "test_name": {"required": False, "type": "string", "label": "Test Name", "group": "Operational"},
    "lab_name": {"required": False, "type": "string", "label": "Lab Name", "group": "Operational"},
    "courier_name": {"required": False, "type": "string", "label": "Courier Name", "group": "Operational"},
    "city": {"required": False, "type": "string", "label": "City", "group": "Operational"},
    "priority_flag": {"required": False, "type": "string", "label": "Priority", "group": "Operational"},
    "promised_tat_hours": {"required": False, "type": "numeric", "label": "Promised TAT (hrs)", "group": "Operational"},
    "expected_tat_hours": {"required": False, "type": "numeric", "label": "Expected Benchmark TAT (hrs)", "group": "Operational"},
    "sla_hours": {"required": False, "type": "numeric", "label": "Courier SLA (hrs)", "group": "Operational"},
    "capacity_per_day": {"required": False, "type": "numeric", "label": "Lab Capacity/Day", "group": "Operational"},
    "is_critical_test": {"required": False, "type": "boolean", "label": "Critical Test Flag", "group": "Operational"},
    "sample_status": {"required": False, "type": "string", "label": "Final Status", "group": "Operational"},
    "result_status": {"required": False, "type": "string", "label": "Result Status", "group": "Operational"},
    "rejection_reason": {"required": False, "type": "string", "label": "Rejection Reason", "group": "Operational"},
    "sample_collected_at": {"required": False, "type": "datetime", "label": "Collection Time", "group": "Timestamps"},
    "pickup_time": {"required": False, "type": "datetime", "label": "Courier Pickup Time", "group": "Timestamps"},
    "delivery_time": {"required": False, "type": "datetime", "label": "Courier Delivery Time", "group": "Timestamps"},
    "lab_received_at": {"required": False, "type": "datetime", "label": "Lab Receipt / Accession Time", "group": "Timestamps"},
    "test_started_at": {"required": False, "type": "datetime", "label": "Testing Started Time", "group": "Timestamps"},
    "test_completed_at": {"required": False, "type": "datetime", "label": "Testing Completed Time", "group": "Timestamps"},
    "report_released_at": {"required": False, "type": "datetime", "label": "Report Released Time", "group": "Timestamps"},
}

COLUMN_SYNONYMS = {
    "sample_id": ["sample_id", "specimen_id", "accession_no", "accession_id", "barcode", "case_id", "order_no", "order_id"],
    "patient_id": ["patient_id", "patient_id_hash", "mrn", "patient_no", "pid"],
    "test_name": ["test_name", "test", "analyte", "assay", "procedure", "test_code", "test_type"],
    "lab_name": ["lab_name", "lab", "facility", "center", "laboratory", "lab_id"],
    "courier_name": ["courier_name", "courier", "logistics_vendor", "transporter", "courier_id"],
    "city": ["city", "location", "region", "zone_name"],
    "priority_flag": ["priority_flag", "priority", "urgency", "stat_flag"],
    "promised_tat_hours": ["promised_tat_hours", "promised_tat", "tat_target", "sla_tat_hours"],
    "expected_tat_hours": ["expected_tat_hours", "expected_tat", "benchmark_tat_hours"],
    "sla_hours": ["sla_hours", "courier_sla_hours", "transit_sla_hours"],
    "capacity_per_day": ["capacity_per_day", "daily_capacity", "lab_capacity"],
    "is_critical_test": ["is_critical_test", "critical_test", "is_critical"],
    "sample_status": ["sample_status", "status", "state", "current_status"],
    "result_status": ["result_status", "outcome", "result"],
    "rejection_reason": ["rejection_reason", "reject_reason", "failure_reason"],
    "sample_collected_at": ["sample_collected_at", "collection_time", "collected_at", "draw_time", "collection_date"],
    "pickup_time": ["pickup_time", "picked_up_at", "courier_pickup", "pickup_ts", "courier_pickup_time"],
    "delivery_time": ["delivery_time", "delivered_at", "lab_receipt_time", "delivery_ts"],
    "lab_received_at": ["lab_received_at", "accessioned_at", "registration_time", "received_at"],
    "test_started_at": ["test_started_at", "started_at", "analysis_start_time"],
    "test_completed_at": ["test_completed_at", "completed_at", "result_time", "analyzed_at"],
    "report_released_at": ["report_released_at", "released_at", "report_time", "published_at", "auth_time", "signoff_time"],
}


def _normalize_col_name(col: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(col).lower().strip())
    return cleaned.strip("_")


def _token_match(syn: str, src_clean: str) -> bool:
    """Match synonym on full string or underscore token boundary (avoids 'city' matching 'capacity')."""
    if syn == src_clean:
        return True
    pattern = rf"(?:^|_){re.escape(syn)}(?:$|_)"
    return re.search(pattern, src_clean) is not None


def infer_mapping(source_columns: list[str]) -> dict[str, str | None]:
    """
    Given a list of column names from an uploaded file, infer matching canonical fields.
    Uses exact match first, then exact synonym match, then token-boundary synonym match.
    """
    mapping: dict[str, str | None] = {col: None for col in source_columns}
    assigned_canonical: set[str] = set()
    cleaned_map = {col: _normalize_col_name(col) for col in source_columns}

    # Pass 1: exact canonical name match
    for src_col in source_columns:
        src_clean = cleaned_map[src_col]
        if src_clean in CANONICAL_SCHEMA and src_clean not in assigned_canonical:
            mapping[src_col] = src_clean
            assigned_canonical.add(src_clean)

    # Pass 2: exact synonym match
    for src_col in source_columns:
        if mapping[src_col] is not None:
            continue
        src_clean = cleaned_map[src_col]
        for canonical, synonyms in COLUMN_SYNONYMS.items():
            if canonical in assigned_canonical:
                continue
            if src_clean in synonyms:
                mapping[src_col] = canonical
                assigned_canonical.add(canonical)
                break

    # Pass 3: token-boundary synonym match
    for src_col in source_columns:
        if mapping[src_col] is not None:
            continue
        src_clean = cleaned_map[src_col]
        for canonical, synonyms in COLUMN_SYNONYMS.items():
            if canonical in assigned_canonical:
                continue
            if any(_token_match(syn, src_clean) for syn in synonyms):
                mapping[src_col] = canonical
                assigned_canonical.add(canonical)
                break

    return mapping


def normalize_dataframe(df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    """
    Apply a mapping dict {source_col: canonical_field} to a DataFrame.
    Unmapped source columns are dropped and types are coerced cleanly.
    """
    norm_df = df.copy()

    rename_dict = {src: can for src, can in mapping.items() if can is not None}
    norm_df = norm_df.rename(columns=rename_dict)

    # Deduplicate column names if user mapped two source columns to the same canonical target
    norm_df = norm_df.loc[:, ~norm_df.columns.duplicated(keep="first")]

    canonical_cols_present = [c for c in norm_df.columns if c in CANONICAL_SCHEMA]
    norm_df = norm_df[canonical_cols_present].copy()

    for col in canonical_cols_present:
        ctype = CANONICAL_SCHEMA[col]["type"]
        if ctype == "datetime":
            norm_df[col] = pd.to_datetime(norm_df[col], errors="coerce")
        elif ctype == "numeric":
            norm_df[col] = pd.to_numeric(norm_df[col], errors="coerce")
        elif ctype == "boolean":
            norm_df[col] = norm_df[col].map(
                lambda x: str(x).strip().lower() in {"true", "1", "yes", "y"}
                if pd.notna(x)
                else False
            )

    return norm_df


def merge_normalized_dfs(dfs: list[pd.DataFrame]) -> pd.DataFrame:
    """
    Merge multiple normalized DataFrames on `sample_id` (outer join),
    coalesce overlapping columns, ensure all canonical fields exist, and
    compute all operational durations, flags, and statuses via
    `enrich_journey_metrics()`.
    """
    if not dfs:
        return pd.DataFrame()

    master_df = dfs[0].copy()

    for df in dfs[1:]:
        if "sample_id" not in master_df.columns or "sample_id" not in df.columns:
            master_df = pd.concat([master_df, df], ignore_index=True)
        else:
            right = (
                df.dropna(subset=["sample_id"])
                .drop_duplicates(subset=["sample_id"], keep="last")
            )
            master_df = (
                master_df.dropna(subset=["sample_id"])
                .drop_duplicates(subset=["sample_id"], keep="last")
            )
            overlap = [
                c for c in master_df.columns if c in right.columns and c != "sample_id"
            ]
            master_df = pd.merge(
                master_df, right, on="sample_id", how="outer", suffixes=("", "_y")
            )
            for col in overlap:
                master_df[col] = master_df[col].combine_first(master_df[f"{col}_y"])
                master_df = master_df.drop(columns=[f"{col}_y"])

    # Ensure all canonical columns exist so downstream widgets never KeyError
    for col in CANONICAL_SCHEMA:
        if col not in master_df.columns:
            master_df[col] = None

    return enrich_journey_metrics(master_df)
