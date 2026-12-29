# Diagnostic Lab Operational Analytics

**Case Study #2: End-to-End Operations, Logistics & SLA Analytics Platform**

**Author:** Shivek Sharma  
**Live Demo:** [https://labops-insights.streamlit.app/](https://labops-insights.streamlit.app/)

---

## Executive Summary

Diagnostic labs handle thousands of specimens daily, yet tracking exact status from patient collection and courier transit to lab processing and report release remains fragmented across legacy systems. This platform serves as a unified operational intelligence layer: it ingests specimen, courier, and laboratory data into a reconciled star-schema data model (`BigQuery` + `dbt`) and surfaces live bottlenecks, turnaround times (TAT), and SLA compliance inside an interactive Streamlit dashboard.

Every KPI in the dashboard is verified 1:1 against the `dbt` mart SQL models via automated tests (`tests/test_kpi_reconciliation.py`), eliminating reporting drift between SQL and BI layers.

## Business Problem

Private diagnostic lab chains face recurring operational blind spots:
- **Manual Sample Tracking:** Teams chase specimen status across spreadsheets, courier messages, and siloed LIS exports.
- **Inconsistent TAT Reporting:** Excluding delayed samples or mixing expected vs promised SLA targets hides true turnaround performance.
- **Unattributed Logistics Delays:** Road transit time is rarely separated from collection-to-pickup wait time, misdirecting courier vendor reviews.
- **Pre-Analytical Rejections:** Root causes (damaged, clotted, mislabeled specimens) are rarely tied back to specific labs or assays.
- **Fragmented Executive Visibility:** Operations leaders lack a single daily cockpit to prioritize interventions.

## Verified Demo Dataset Baseline (1,000 Specimens)

The built-in synthetic demo dataset models 1,000 clinical journeys across 4 labs, 5 courier vendors, 4 urban zones, and 10 diagnostic assays:

| Metric | Verified Value | Notes |
| --- | ---: | --- |
| **Total Samples** | `1,000` | `513` on-time completed, `406` SLA breaches (delayed), `81` rejected |
| **Released Journeys** | `919` (`91.9%`) | All non-rejected completed journeys (denominator for TAT & SLA rates) |
| **SLA Breaches (Past Promised TAT)** | `406` (`44.18%`) | Exceeded customer `promised_tat_hours` (`406 / 919` non-rejected) |
| **Expected TAT Overruns** | `650` (`70.73%`) | Exceeded internal test benchmark `expected_tat_hours` (`650 / 919`) |
| **Critical Delays (> 2x Expected TAT)** | `42` (`4.57%`) | Severe outliers requiring immediate escalation (`42 / 919`) |
| **Rejection Rate** | `8.10%` (`81`) | Highest at Gurugram Diagnostic Center (`10.1%`); lowest at Noida Central Lab (`3.2%`) |
| **Avg End-to-End TAT** | `11.42 hrs` | Unbiased average across all `919` released journeys (on-time + delayed) |
| **Avg Courier Transit Time** | `2.45 hrs` | `147.08 mins`; only `0.40%` (`4 / 1,000`) breached courier road-transit SLA |
| **Avg Pickup Wait Time** | `63.69 mins` | `50.80%` (`508 / 1,000`) exceeded the `60-minute` pickup SLA |
| **Avg Lab Processing Time** | `6.85 hrs` | Lab receipt to test completion (`6.06 hrs` active bench + `47.03 mins` intake queue) |

### Key Analytical Findings
- **Dispatch & Pickup Wait vs Road Transit:** Road transit SLA compliance is `99.60%` across all five vendors (peaking at `1.02%` breach rate for NCR Express Logistics), whereas `50.80%` of samples wait over 60 minutes for courier pickup. Improving dispatch scheduling yields far larger TAT gains than renegotiating road transit SLAs.
- **Short-TAT Test Bottlenecks:** Fast-turnaround assays such as `Blood Sugar Fasting` (`86.3%` SLA breach rate, `7.74 hrs` avg TAT vs `4 hr` benchmark) and `CBC` (`76.1%` SLA breach rate, `8.92 hrs` vs `6 hr` benchmark) absorb fixed pickup + transit + accessioning overhead (`~4.1 hrs`) before testing even begins.
- **Facility Rejection Variance:** `Gurugram Diagnostic Center` (`10.1%`), `Delhi Reference Lab` (`9.8%`), and `Noida Collection Hub` (`9.2%`) show roughly 3x the rejection rate of `Noida Central Lab` (`3.2%`), led by damaged (`20`) and clotted (`18`) samples.

## Solution Overview

1. **Executive Overview:** Reconciled KPI cards, semantic status distribution, daily volume trend, and priority breakdown.
2. **Alerts & Insights:** Strictly separated SLA Breaches (`406`), Expected TAT Overruns (`650`), and Critical Delays (`42`), paired with automated operational callouts and an executive summary card.
3. **Lab Performance:** Sample volume, unbiased avg TAT, rejection rate, SLA breach rate (excl. rejected), and capacity load utilization.
4. **Courier Performance:** Dedicated transit SLA vs pickup SLA KPI strip, vendor transit times, SLA breach rates, and scorecard table.
5. **Test Type Analytics:** Volume by critical test tier, actual avg TAT vs expected benchmark TAT, SLA breach rate, and rejection rate.
6. **Sample Journey Audit Table:** Searchable row-level trace of all timestamps, durations, SLA flags, and rejection reasons.
7. **Universal Upload Mode:** Schema-agnostic CSV/XLSX/TSV uploader with token-aware column inference, persistent mapping confirmation, and downloadable ingestion templates.

## Dashboard Screenshots

![Executive Overview](../screenshots/executive_dashboard.png)

![Alerts and Insights](../screenshots/alerts_and_insights.png)

![Courier Performance](../screenshots/courier_performance.png)

![Sample Journey](../screenshots/sample_journey.png)

## Limitations & Refresh Notes

- **Synthetic Demo Data:** Built-in Demo Mode uses de-identified synthetic data and is intended for demonstration and portfolio evaluation.
- **Power BI Workbook Refresh:** `Lab Ops Analytics Dashboard.pbix` and `Lab Ops Analytics Dashboard.pdf` reflect an earlier BigQuery export prior to the `dbt` mart fixes and should be refreshed in Power BI Desktop following the checklist in `README.md`.
- **Binary Report Exports:** `docs/project_report.docx` and `docs/project_report.pdf` are static exports and should be regenerated from this updated Markdown file when producing offline client packets.

## Future Roadmap

- Real-time LIS/courier webhook ingestion (Cloud Functions / Pub/Sub)
- Automated Slack, Email, or WhatsApp escalation for Critical Delays (`> 2x` expected TAT)
- Zone-level courier routing and dispatch optimization
- Multi-tenant B2B hospital portal with scheduled PDF reporting
