# `diagnostic_lab_ops` dbt Project

SQL transformation layer for the **Diagnostic Lab Operational Analytics & Sample Logistics Platform** targeting Google BigQuery (`lab_ops_raw` -> staging views -> analytical mart tables).

## Models

### Staging Views (`models/staging/`)
- `stg_sample_manifest`: Sample collection orders, promised TAT, and priority flags
- `stg_courier_events`: Pickup and delivery events with timestamps, distance, and transit durations
- `stg_lab_processing`: Lab receipt, test start/completion, report release, and rejection details
- `stg_dim_lab`, `stg_dim_courier`, `stg_dim_test_type`, `stg_dim_zone`: Reference dimensions

### Analytical Marts (`models/marts/`)
- `fct_sample_journey`: Sample-level operational fact table (1 row per `sample_id`) with exact seconds-based durations, unified `sample_status`, and SLA flags reconciled 1:1 with `utils/data_loader.py` and `utils/metrics.py`
- `agg_lab_daily_performance`: Daily lab throughput, unbiased TAT (all released journeys), non-rejected SLA breach rate, expected TAT overrun rate, and rejection rate
- `agg_courier_sla`: Daily courier transit times, pickup wait delays (`> pickup_sla_minutes`), courier transit SLA breach rate (`courier_delay_flag`), and on-time compliance
- `agg_test_tat`: Daily test-type turnaround times, expected TAT benchmarks, non-rejected SLA breach rate, and rejection rate

## Shared SLA Variables (`dbt_project.yml`)
- `pickup_sla_minutes`: `60` (matches `utils.data_loader.PICKUP_SLA_MINUTES`)
- `critical_tat_multiplier`: `2.0` (matches `utils.data_loader.CRITICAL_TAT_MULTIPLIER`)

## Running & Testing

```bash
cd dbt/diagnostic_lab_ops
dbt deps
dbt build
```

Cross-layer parity between these SQL models and the Python/Streamlit KPI engine is enforced automatically via:

```bash
pytest -v tests/test_kpi_reconciliation.py
```
