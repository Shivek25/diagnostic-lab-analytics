# Architecture: Diagnostic Lab Operational Analytics Platform

---

## Overview

The platform implements a dual-layer analytics architecture with a **single-source-of-truth KPI contract** enforced by automated reconciliation tests (`tests/test_kpi_reconciliation.py`):

1. **Cloud Warehouse Layer (`BigQuery` + `dbt` + `Power BI`):** Star-schema staging views (`7` models) feeding `fct_sample_journey` and `3` daily aggregate marts (`agg_lab_daily_performance`, `agg_courier_sla`, `agg_test_tat`).
2. **Interactive Operations App (`Streamlit` + `Pandas` + `Plotly`):** Runs locally or on Streamlit Community Cloud with zero database requirement, supporting both Demo Mode and schema-agnostic LIS Upload Mode.

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                             Data Sources                                │
│   [LIS CSV/XLSX/TSV Exports]          [Synthetic Demo Dataset (1,000)]  │
└───────────────┬─────────────────────────────────────────┬───────────────┘
                │                                         │
                ▼                                         ▼
┌───────────────────────────────┐         ┌───────────────────────────────┐
│   Upload Mode Ingestion       │         │   Warehouse & Demo Pipeline   │
│   utils/schema_mapper.py      │         │   BigQuery + dbt (marts/)     │
│   • 22 canonical fields       │         │   utils/data_loader.py        │
│   • Token-aware infer_mapping │         │   • fct_sample_journey        │
│   • Type coercion & outer join│         │   • agg_lab_daily_performance │
│   • enrich_journey_metrics()  │         │   • agg_courier_sla           │
└───────────────┬───────────────┘         │   • agg_test_tat              │
                │                         └───────────────┬───────────────┘
                └────────────────────┬────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                     Reconciled Metrics & Insights                       │
│   utils/metrics.py  +  utils/insights.py                                │
│   • Verified 1:1 against dbt SQL via tests/test_kpi_reconciliation.py   │
│   • Separates SLA Breaches (406), Expected Overruns (650), Critical (42)│
│   • Unbiased TAT across all non-rejected released journeys (11.42 hrs)  │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                    Presentation & BI Layer                              │
│   app.py (Streamlit 6-tab UI)     |     Power BI Desktop (.pbix)        │
│   • Overview, Alerts, Lab, Courier, Test Type, Sample Journey           │
│   • Global filters, semantic charts, CSV exports                        │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## Single-Source-of-Truth KPI Contract (dbt <-> Python)

To prevent dual-truth drift between SQL warehouse models and Python dashboard helpers, both layers share identical threshold constants and mathematical definitions:

| Rule | `dbt` Implementation (`fct_sample_journey.sql`) | Python Implementation (`utils/data_loader.py` & `utils/metrics.py`) |
| --- | --- | --- |
| **Duration Math** | Exact seconds via `timestamp_diff(..., second) / 3600.0` (eliminates minute-truncation drift) | Exact seconds via `(end - start).dt.total_seconds() / 3600.0` |
| **Courier Transit** | Filtered strictly to `event_type = 'Delivered'` (never mixes `PickedUp` wait into transit) | `(delivery_time - pickup_time)` from `PickedUp` / `Delivered` events |
| **Pickup SLA Flag** | `pickup_delay_minutes > var('pickup_sla_minutes', 60)` | `pickup_delay_minutes > PICKUP_SLA_MINUTES` (`60.0`) |
| **Courier SLA Flag** | Joins `stg_dim_courier`; `courier_transit_hours > courier_sla_hours` | `courier_transit_hours > sla_hours` |
| **SLA Breach Flag** | Non-rejected, released, `total_tat_hours > promised_tat_hours` | Non-rejected, released, `total_tat_hours > promised_tat_hours` |
| **Expected Overrun** | Non-rejected, released, `total_tat_hours > expected_tat_hours` | Non-rejected, released, `total_tat_hours > expected_tat_hours` |
| **Critical Delay** | Non-rejected, released, `total_tat_hours > 2.0 * expected_tat_hours` | Non-rejected, released, `total_tat_hours > 2.0 * expected_tat_hours` |
| **Avg Total TAT** | `avg(total_tat_hours)` across all non-rejected released journeys (`Completed` + `Delayed`) | Mean of `total_tat_hours` across all non-rejected released journeys |
| **SLA Breach Rate** | `safe_divide(sla_breaches, released_non_rejected)` | `sla_breaches / released_non_rejected * 100` |

`tests/test_kpi_reconciliation.py` materializes all 4 `dbt` mart SQL files in memory against the repository CSVs and asserts exact row-level and aggregate parity on every test run.

---

## Upload Mode: Schema Mapping Pipeline

```text
User uploads CSV / XLSX / TSV
          │
          ▼
    Read file (pandas / openpyxl)
          │
          ▼
    infer_mapping()
    • Pass 1: Exact canonical field match
    • Pass 2: Exact synonym match
    • Pass 3: Token-boundary synonym match (prevents false substring collisions)
          │
          ▼
    Interactive Schema Mapping Wizard (Streamlit UI)
    User confirms or overrides mappings; persisted in st.session_state
          │
          ▼
    normalize_dataframe() -> merge_normalized_dfs() -> enrich_journey_metrics()
    • Coerces timestamps, numerics, booleans
    • Outer-joins multi-file exports on sample_id
    • Computes all durations, SLA flags, and unified sample_status
          │
          ▼
    Full 6-tab Dashboard renders with active filters
```

---

## Canonical Schema (22 Fields)

All uploaded and demo datasets normalize into 22 canonical fields before `enrich_journey_metrics()` computes derived durations and flags:

- **Identity:** `sample_id` (required), `patient_id`
- **Operational:** `test_name`, `lab_name`, `courier_name`, `city`, `priority_flag`, `promised_tat_hours`, `expected_tat_hours`, `sla_hours`, `capacity_per_day`, `is_critical_test`, `sample_status`, `result_status`, `rejection_reason`
- **Timestamps:** `sample_collected_at`, `pickup_time`, `delivery_time`, `lab_received_at`, `test_started_at`, `test_completed_at`, `report_released_at`

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| Warehouse & Modeling | Google BigQuery, dbt (`dbt_utils`, custom `column_gte_column` test) |
| BI & Reporting | Streamlit, Plotly, Power BI Desktop |
| Data Processing | Pandas, NumPy, OpenPyXL |
| Automated Testing | Pytest + SQLite SQL reconciliation harness |
| Synthetic Data | Python Faker |
| Deployment | Streamlit Community Cloud, GitHub Actions |
