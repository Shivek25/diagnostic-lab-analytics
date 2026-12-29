# Frequently Asked Questions (FAQ)

### 1. Do I need a cloud database to run this dashboard?
No. The Streamlit application runs completely locally (or on Streamlit Community Cloud) using either the built-in synthetic Demo Mode or uploaded CSV/XLSX/TSV files. When you are ready for warehouse scale, the repository also includes a complete `dbt` project (`dbt/diagnostic_lab_ops/`) targeting Google BigQuery.

### 2. Is patient data secure?
In Upload Mode, uploaded files are processed strictly in memory for your active session and are never persisted to an external database. In Demo Mode, all 1,000 sample journeys are completely synthetic with SHA-256 hashed patient IDs and zero real PII or clinical data.

### 3. What if my Laboratory Information System (LIS) uses different column names?
Upload Mode includes a token-aware schema mapper (`utils/schema_mapper.py`). For example, columns such as `order_no`, `pickup_ts`, `accessioned_at`, or `signoff_time` are automatically mapped to canonical fields (`sample_id`, `pickup_time`, `lab_received_at`, `report_released_at`), and you can review or override every mapping in the UI before building the dashboard.

### 4. Can I export filtered tables and summaries?
Yes. The sidebar provides one-click CSV downloads for both the full filtered sample journey dataset and the aggregated lab performance summary report.

### 5. How are SLA rules defined and kept consistent across SQL and Python?
All SLA thresholds and formulas are shared 1:1 between `dbt/diagnostic_lab_ops/dbt_project.yml` + `models/marts/` and `utils/data_loader.py` + `utils/metrics.py`:
- **SLA Breach:** Non-rejected released sample where `total_tat_hours > promised_tat_hours`
- **Expected TAT Overrun:** Non-rejected released sample where `total_tat_hours > expected_tat_hours`
- **Critical Delay:** Non-rejected released sample where `total_tat_hours > 2x expected_tat_hours`
- **Courier Transit SLA Breach:** Delivery where `courier_transit_hours > sla_hours`
- **Pickup SLA Breach:** Pickup wait exceeding `60 minutes` (`pickup_sla_minutes`)

Automated reconciliation tests (`tests/test_kpi_reconciliation.py`) verify these rules across all 1,000 rows on every run.
