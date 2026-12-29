# Diagnostic Lab Operational Analytics & Sample Logistics Platform

**Data Engineering & BI Portfolio Case Study #2: Operations, Logistics & SLA Analytics**

An end-to-end data engineering, analytics modeling, and operational BI platform built for private diagnostic lab chains. It tracks the full lifecycle of every clinical specimen from patient collection and courier dispatch to lab accessioning, bench testing, and final report release, with **1:1 KPI reconciliation between `dbt` SQL marts and the Python/Streamlit analytics engine**.

- **Live Demo:** [https://labops-insights.streamlit.app/](https://labops-insights.streamlit.app/)
- **Automated Verification:** `pytest -v tests/test_kpi_reconciliation.py` (validates row-level flags, durations, and mart rollups between `dbt` SQL and Python)

---

## Executive Summary & Verified Baseline (1,000-Sample Demo Dataset)

Diagnostic labs often manage specimen handoffs across disconnected LIS exports, courier logs, and manual spreadsheets. This platform unifies those sources into a star-schema warehouse (`BigQuery` + `dbt`) and an interactive **Streamlit** operations dashboard (supporting both Demo Mode and schema-agnostic LIS Upload Mode).

| Metric | Verified Value | Definition & Denominator |
| --- | ---: | --- |
| **Total Samples** | `1,000` | All collected specimens across 4 labs, 5 couriers, 10 test types |
| **On-Time Completed** | `513` (`51.3%`) | Non-rejected specimens released within `promised_tat_hours` |
| **SLA Breaches (Delayed)** | `406` (`44.18%`) | Non-rejected released specimens past `promised_tat_hours` (`406 / 919`) |
| **Expected TAT Overruns** | `650` (`70.73%`) | Non-rejected released specimens past test benchmark `expected_tat_hours` (`650 / 919`) |
| **Critical Delays** | `42` (`4.57%`) | Non-rejected released specimens past `2x expected_tat_hours` (`42 / 919`) |
| **Rejected Samples** | `81` (`8.10%`) | Pre-analytical or sample-quality rejections (`81 / 1,000`) |
| **Avg Total TAT** | `11.42 hrs` | Mean collection-to-release TAT across **all 919 released journeys** (on-time + delayed) |
| **Avg Courier Transit** | `2.45 hrs` | Mean pickup-to-delivery transit (`147.08 mins`; `0.40%` exceed courier transit SLA) |
| **Avg Pickup Wait** | `63.69 mins` | Mean collection-to-pickup wait (`50.80%` exceed 60-minute pickup SLA) |
| **Avg Lab Processing** | `6.85 hrs` | Mean lab receipt to test completion (`6.06 hrs` active bench time + `47.03 mins` queue) |

### Key Operational Takeaways
1. **Pickup wait, not road transit, is the primary logistics bottleneck:** Courier road transit meets vendor SLA on `99.60%` of deliveries (`0.40%` breach rate, peaking at `1.02%` for NCR Express Logistics), whereas `50.80%` of pickups wait longer than the `60-minute` pickup SLA.
2. **Short-TAT assays drive end-to-end SLA breaches:** `Blood Sugar Fasting` (`86.3%` SLA breach rate, `7.74 hrs` avg TAT vs `4 hr` benchmark) and `CBC` (`76.1%` SLA breach rate, `8.92 hrs` vs `6 hr` benchmark) breach routinely once pickup, transit, and lab accessioning overhead are factored in, while `Vitamin D` (`18.77 hrs` avg TAT vs `24 hr` benchmark) maintains a `0.98%` breach rate.
3. **Pre-analytical quality varies sharply by facility:** `Gurugram Diagnostic Center` (`10.1%`) and `Delhi Reference Lab` (`9.8%`) lead in rejections compared to `Noida Central Lab` (`3.2%`), led by damaged (`20`) and clotted (`18`) specimens.

---

## Dashboard Preview (Streamlit)

| Executive Overview | Alerts & Operational Insights |
| :---: | :---: |
| ![Executive Overview](./screenshots/executive_dashboard.png) | ![Alerts & Insights](./screenshots/alerts_and_insights.png) |

| Courier Performance | Sample Journey Audit Table |
| :---: | :---: |
| ![Courier Performance](./screenshots/courier_performance.png) | ![Sample Journey](./screenshots/sample_journey.png) |

---

## Architecture & Tech Stack

### Interactive Analytics Layer (Local & Streamlit Cloud)
- **Streamlit** (`app.py`): 6-tab operations dashboard with Demo Mode, schema-agnostic Upload Mode, global filters, and CSV exports
- **Plotly & Pandas** (`utils/`): Executive charts, KPI engine, automated insight generator, and token-aware LIS column mapper
- **Pytest** (`tests/test_kpi_reconciliation.py`): Executes `dbt` mart SQL logic directly against the CSVs and fails on any KPI drift

### Warehouse & Modeling Layer (BigQuery + dbt + Power BI)
- **Python / Faker** (`generate_lab_data.py`): Synthetic diagnostic lab dataset generator (1,000 samples, 2,000 courier events)
- **Google BigQuery + dbt** (`dbt/diagnostic_lab_ops/`): Star-schema staging views (`7` models) and analytical marts (`4` models) with schema and chronological ordering tests
- **Power BI Desktop** (`Lab Ops Analytics Dashboard.pbix`): Executive BI report connected to BigQuery marts

### Warehouse Data Model
- **Staging (`models/staging/`):** `stg_sample_manifest`, `stg_courier_events`, `stg_lab_processing`, `stg_dim_lab`, `stg_dim_courier`, `stg_dim_test_type`, `stg_dim_zone`
- **Marts (`models/marts/`):**
  - `fct_sample_journey`: 1 row per `sample_id` with seconds-precision durations (`pickup_delay_minutes`, `courier_transit_hours`, `delivery_to_lab_minutes`, `lab_processing_hours`, `test_processing_minutes`, `total_tat_hours`), unified `sample_status`, and reconciled flags (`pickup_delay_flag`, `courier_delay_flag`, `sla_breach_flag`, `expected_tat_overrun_flag`, `critical_delay_flag`, `rejection_flag`)
  - `agg_lab_daily_performance`: Daily lab throughput, unbiased TAT, non-rejected SLA breach rate, expected TAT overrun rate, and rejection rate
  - `agg_courier_sla`: Daily courier transit duration, pickup SLA breaches, transit SLA breach rate (`courier_delay_flag`), and on-time delivery compliance
  - `agg_test_tat`: Daily test-type volume, unbiased actual vs expected TAT, non-rejected SLA breach rate, and rejection rate

---

## Project Structure

```text
E2E_DataEngineeringProject/
├── .streamlit/config.toml               # Dark slate theme & toolbarMode = "minimal"
├── app.py                               # Streamlit 6-tab operations dashboard
├── generate_lab_data.py                 # Synthetic operational data generator
├── requirements.txt                     # Python dependencies (incl. openpyxl for XLSX)
├── utils/
│   ├── data_loader.py                   # Canonical journey builder (1:1 with fct_sample_journey.sql)
│   ├── metrics.py                       # Reconciled KPI & aggregation engine
│   ├── insights.py                      # Automated alerts & executive summary generator
│   ├── schema_mapper.py                 # Token-aware column mapping for LIS Upload Mode
│   ├── validators.py                    # Schema and timestamp validation helpers
│   └── templates.py                     # Downloadable CSV ingestion templates
├── tests/
│   └── test_kpi_reconciliation.py       # Automated dbt <-> Python 1:1 reconciliation suite
├── dbt/diagnostic_lab_ops/
│   ├── dbt_project.yml                  # Shared SLA vars (pickup_sla_minutes, critical_tat_multiplier)
│   ├── macros/tests/column_gte_column.sql
│   └── models/
│       ├── staging/                     # 7 staging views + schema.yml tests
│       └── marts/                       # fct_sample_journey + 3 daily aggregate marts + schema.yml
├── docs/
│   ├── architecture.md                  # End-to-end architecture & reconciliation contract
│   ├── project_report.md                # Full technical & business case study report
│   ├── client_pitch.md                  # Stakeholder pitch & value proposition
│   └── faq.md                           # Common operational & technical questions
├── screenshots/                         # Verified dashboard screenshots
├── Lab Ops Analytics Dashboard.pbix     # Power BI Desktop workbook (see refresh note below)
├── Lab Ops Analytics Dashboard.pdf      # Exported Power BI PDF snapshot
└── Diagnostic Lab Operational Analytics Sample Logistics Project/
    └── data/                            # raw/, reference/, processed/ synthetic CSVs
```

> **Path Hygiene Recommendation:** The data directory `Diagnostic Lab Operational Analytics Sample Logistics Project/data/` contains long spaces from an earlier repository layout. It is preserved as-is here so existing bookmarks, Power BI queries, and external references do not break. In a future breaking-change release, moving it to top-level `data/` (and updating `DATA_BASE` in `utils/data_loader.py` and `BASE_DIR` in `generate_lab_data.py`) will simplify shell scripts and CI paths.

---

## Quick Start

### 1. Run Locally (Streamlit Dashboard)
```bash
pip install -r requirements.txt
streamlit run app.py
```
The dashboard launches at `http://localhost:8501` with 6 tabs:
1. **Executive Overview:** Reconciled KPI cards, semantic status split, daily volume trend, priority split
2. **Alerts & Insights:** Separated SLA Breaches (`406`), Expected TAT Overruns (`650`), Critical Delays (`42`), automated insights, and executive summary
3. **Lab Performance:** Volume, unbiased TAT, rejection rate, SLA breach rate, and capacity load
4. **Courier Performance:** Transit SLA vs pickup SLA KPIs, transit times, delay rates, and vendor scorecard
5. **Test Type Analytics:** Volume by critical tier, actual vs expected TAT, SLA breach rate, and rejections
6. **Sample Journey:** Full searchable lifecycle audit table

### 2. Run Automated KPI Reconciliation Tests
```bash
pip install pytest
pytest -v tests/test_kpi_reconciliation.py
```

### 3. Run the Cloud Warehouse Pipeline (BigQuery + dbt)
1. Load `raw/` and `reference/` CSVs into BigQuery schema `lab_ops_raw`.
2. Configure `~/.dbt/profiles.yml` for profile `diagnostic_lab_ops`.
3. Run `dbt deps && dbt build` inside `dbt/diagnostic_lab_ops/`.

---

## Power BI Desktop Manual Refresh Notes (`Lab Ops Analytics Dashboard.pbix`)

The binary Power BI files (`Lab Ops Analytics Dashboard.pbix` and `Lab Ops Analytics Dashboard.pdf`) were exported prior to the `dbt` mart fixes and cannot be refreshed headlessly without Power BI Desktop. After running `dbt build` on the updated SQL models, open `Lab Ops Analytics Dashboard.pbix` in Power BI Desktop, refresh data, and apply these 4 measure/visual fixes before re-exporting `Lab Ops Analytics Dashboard.pdf`:

1. **Executive Overview & Test Analytics (`SLA Breach Rate %`):** Currently displays `40.50%` (`405 / 1,000`) due to the old BigQuery integer-minute rounding drift on `SMP000259` and including rejected samples in the denominator. Update the DAX measure to divide `SUM(sla_breaches)` by `SUM(released_samples)` (non-rejected) so it reconciles to **`44.18%`** (`406 / 919`).
2. **Lab Performance (`SLA Breach Rate % by Lab Name`):** Currently displays `38.8%` to `42.1%` (includes rejected samples). Rebind to the non-rejected denominator so labs reconcile to **`43.0%` - `46.8%`**.
3. **Courier Performance (Page 3):**
   - `Avg Transit Time` currently shows `151.23 mins` (inflated by the old `max(transit_minutes)` bug and unweighted averaging of daily averages). Replace with weighted `DIVIDE(SUMX(agg_courier_sla, avg_transit_minutes * evaluated_deliveries), SUM(evaluated_deliveries))` (or direct average on `fct_sample_journey`) to match **`147.08 mins` (`2.45 hrs`)**.
   - `Delay Rate %` currently shows `18.00%` (CityCare `11%`, HealthMove `7%`) and the table Total row shows `Completion Rate % = 5513.00%` because Power BI summed daily rate columns. Replace with weighted DAX `DIVIDE(SUM(delayed_deliveries), SUM(evaluated_deliveries))` (**`0.40%`**) and `1 - [Delay Rate]` (**`99.60%`**).
4. **Test Analytics (Page 4):**
   - `Expected vs Actual TAT by Test Name` currently plots **`Sum of avg_expected_tat_minutes`** (`5K` to `24K`, summing daily values across 22 days) alongside `Average of avg_total_tat_minutes`. Switch expected TAT aggregation to `Average` (or `MIN` from `dim_test_type`) so bars sit on the same `0 - 24 hr` scale.

*(Similarly, `docs/project_report.docx` and `docs/project_report.pdf` are binary exports of `docs/project_report.md` and should be re-exported from the updated Markdown report when finalizing offline deliverables.)*

---

## Data Privacy

All data in this repository is synthetic and de-identified. Patient identifiers are SHA-256 hashes, and no real clinical or PII records are present.

---

**Author:** Shivek Sharma
