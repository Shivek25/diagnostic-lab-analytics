"""
app.py - Diagnostic Lab Operational Analytics Dashboard
=======================================================
Interactive Streamlit dashboard for monitoring diagnostic lab sample
logistics, turnaround time (TAT), courier SLA compliance, and rejections.

All KPI definitions reconcile 1:1 with `dbt/diagnostic_lab_ops/models/marts/`
and are continuously verified by `tests/test_kpi_reconciliation.py`.

Supports two data source modes:
  1. Demo Mode   : Uses the built-in 1,000-sample synthetic dataset
  2. Upload Mode : Upload CSV/XLSX/TSV exports from any LIS with schema mapping

Run with:
    streamlit run app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# Ensure utils/ is importable regardless of working directory
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils import metrics as m
from utils import templates as tmpl
from utils.data_loader import get_journey_df
from utils.insights import generate_executive_summary, generate_insights
from utils.schema_mapper import (
    CANONICAL_SCHEMA,
    infer_mapping,
    merge_normalized_dfs,
    normalize_dataframe,
)

# ═══════════════════════════════════════════════════════════════════════════
# Page Config
# ═══════════════════════════════════════════════════════════════════════════
st.set_page_config(
    page_title="Lab Ops Analytics Dashboard",
    page_icon="🧪",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ═══════════════════════════════════════════════════════════════════════════
# Global CSS (executive dark slate palette, crisp hierarchy, zero clutter)
# ═══════════════════════════════════════════════════════════════════════════
st.markdown(
    """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

        html, body, [class*="css"] { font-family: 'Inter', sans-serif; }

        /* Sidebar */
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0B1120 0%, #111827 100%);
            border-right: 1px solid #1E293B;
        }
        section[data-testid="stSidebar"] * { color: #E2E8F0 !important; }
        section[data-testid="stSidebar"] .stMarkdown h2 {
            color: #38BDF8 !important; font-size: 1.05rem; letter-spacing: 0.03em;
        }
        section[data-testid="stSidebar"] .stMarkdown h3 {
            color: #7DD3FC !important; font-size: 0.9rem; letter-spacing: 0.03em;
        }

        /* Compact top padding */
        .block-container { padding-top: 1.25rem; padding-bottom: 2rem; }

        /* KPI cards */
        .kpi-card {
            background: linear-gradient(145deg, #111827 0%, #0F172A 100%);
            border: 1px solid #1E293B;
            border-top: 3px solid var(--accent, #38BDF8);
            border-radius: 12px;
            padding: 18px 20px;
            text-align: left;
            color: #F1F5F9;
            min-height: 112px;
            box-shadow: 0 4px 16px rgba(0, 0, 0, 0.22);
        }
        .kpi-label {
            font-size: 0.74rem;
            font-weight: 600;
            color: #94A3B8;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            margin-bottom: 8px;
        }
        .kpi-value {
            font-size: 1.95rem;
            font-weight: 700;
            color: var(--accent, #38BDF8);
            line-height: 1.1;
            font-variant-numeric: tabular-nums;
        }
        .kpi-sub {
            font-size: 0.76rem;
            color: #94A3B8;
            margin-top: 6px;
            line-height: 1.3;
        }

        /* Section headers */
        .section-title {
            font-size: 1.05rem;
            font-weight: 600;
            color: #E2E8F0;
            border-left: 3px solid #38BDF8;
            padding-left: 11px;
            margin: 22px 0 12px 0;
            letter-spacing: -0.01em;
        }
        .section-caption {
            font-size: 0.8rem;
            color: #94A3B8;
            margin: -8px 0 12px 14px;
        }

        /* Tabs */
        .stTabs [data-baseweb="tab-list"] {
            gap: 8px;
            border-bottom: 1px solid #1E293B;
            padding-bottom: 2px;
        }
        .stTabs [data-baseweb="tab"] {
            font-size: 0.86rem;
            font-weight: 500;
            padding: 8px 16px;
            border-radius: 8px 8px 0 0;
            color: #94A3B8;
        }
        .stTabs [aria-selected="true"] {
            color: #38BDF8 !important;
            font-weight: 600;
        }

        /* Executive summary table */
        .exec-panel {
            background: #111827;
            border: 1px solid #1E293B;
            border-radius: 12px;
            padding: 16px 22px;
        }
        .exec-row {
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            gap: 16px;
            padding: 9px 0;
            border-bottom: 1px solid #1E293B;
        }
        .exec-row:last-child { border-bottom: none; }
        .exec-label {
            font-size: 0.8rem;
            color: #94A3B8;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .exec-value {
            font-size: 0.94rem;
            font-weight: 600;
            color: #F8FAFC;
            text-align: right;
            font-variant-numeric: tabular-nums;
        }

        /* Empty state */
        .empty-state {
            text-align: center;
            padding: 56px 20px;
            color: #64748B;
            border: 1px dashed #1E293B;
            border-radius: 12px;
            margin-top: 16px;
        }
        .empty-state h3 { color: #CBD5E1; margin-bottom: 8px; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ═══════════════════════════════════════════════════════════════════════════
# Constants & Executive Palette
# ═══════════════════════════════════════════════════════════════════════════
APP_VERSION = "2.0.0"
GITHUB_REPO = (
    "https://github.com/Shivek25/"
    "DiagnosticLabOperationalAnalyticsSampleLogistics_Project"
)

ACCENT_SKY = "#38BDF8"
ACCENT_EMERALD = "#10B981"
ACCENT_AMBER = "#F59E0B"
ACCENT_RED = "#EF4444"
ACCENT_INDIGO = "#818CF8"
ACCENT_SLATE = "#64748B"

STATUS_COLOR_MAP = {
    "Completed": ACCENT_EMERALD,
    "Delayed": ACCENT_AMBER,
    "Rejected": ACCENT_RED,
    "In Progress": ACCENT_SLATE,
}

PRIORITY_COLOR_MAP = {
    "High": ACCENT_RED,
    "Normal": ACCENT_SKY,
    "Low": ACCENT_SLATE,
}

# Dark-mode sequential scales (never fade to blinding white on dark backgrounds)
SEQ_BLUE_SCALE = ["#1E3A5F", "#0369A1", "#0EA5E9", "#38BDF8"]
SEQ_GREEN_SCALE = ["#064E3B", "#059669", "#10B981", "#34D399"]
CHART_BG = "rgba(0,0,0,0)"
AXIS_TEXT = "#94A3B8"
GRID_COLOR = "#1E293B"


def apply_chart_style(fig: go.Figure, height: int = 340) -> go.Figure:
    fig.update_layout(
        height=height,
        paper_bgcolor=CHART_BG,
        plot_bgcolor=CHART_BG,
        font=dict(family="Inter, sans-serif", color="#E2E8F0", size=12),
        margin=dict(l=12, r=48, t=28, b=16),
        legend=dict(
            bgcolor="rgba(0,0,0,0)",
            font=dict(size=11, color="#CBD5E1"),
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
        ),
        xaxis=dict(
            gridcolor=GRID_COLOR,
            zerolinecolor=GRID_COLOR,
            tickfont=dict(color=AXIS_TEXT, size=11),
            title_font=dict(color="#CBD5E1", size=12),
        ),
        yaxis=dict(
            gridcolor=GRID_COLOR,
            zerolinecolor=GRID_COLOR,
            tickfont=dict(color=AXIS_TEXT, size=11),
            title_font=dict(color="#CBD5E1", size=12),
        ),
        hoverlabel=dict(bgcolor="#0F172A", bordercolor="#334155", font_color="#F8FAFC"),
    )
    return fig


def kpi(label: str, value: str, sub: str = "", accent: str = ACCENT_SKY) -> str:
    return (
        f'<div class="kpi-card" style="--accent:{accent};">'
        f'<div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{value}</div>'
        f'<div class="kpi-sub">{sub}</div>'
        f"</div>"
    )


def empty_state(title: str, message: str) -> None:
    st.markdown(
        f'<div class="empty-state"><h3>{title}</h3><p>{message}</p></div>',
        unsafe_allow_html=True,
    )


def _severity_bucket(val: float, warn: float = 5.0, high: float = 10.0) -> str:
    if val > high:
        return f"High (>{high:.0f}%)"
    if val > warn:
        return f"Elevated (>{warn:.0f}%)"
    return f"Healthy (<={warn:.0f}%)"


# ═══════════════════════════════════════════════════════════════════════════
# Sidebar: Data Source Selection
# ═══════════════════════════════════════════════════════════════════════════
with st.sidebar:
    st.markdown("## 🧪 Lab Ops Dashboard")
    st.caption("Diagnostic Lab Operational Analytics")
    st.divider()

    st.markdown("### 📂 Data Source")
    data_mode = st.radio(
        label="Select data source",
        options=["🔬 Demo Mode", "📤 Upload Your Own Data"],
        index=0,
        label_visibility="collapsed",
    )
    IS_UPLOAD_MODE = data_mode == "📤 Upload Your Own Data"

    st.divider()

# ═══════════════════════════════════════════════════════════════════════════
# Upload Mode: Universal Schema Mapper
# ═══════════════════════════════════════════════════════════════════════════
df_full: pd.DataFrame = pd.DataFrame()

if IS_UPLOAD_MODE:
    with st.sidebar:
        st.markdown("### 📤 Upload Your Data")
        st.caption("Provide one or more exports from your LIS or logistics system.")

        ufs = st.file_uploader(
            "Drop CSV, XLSX, or TSV files here",
            type=["csv", "xlsx", "tsv"],
            accept_multiple_files=True,
        )

        st.divider()
        st.markdown("### 📥 Example Templates")
        st.caption("Download a template to test Upload Mode:")

        st.download_button(
            "Single Flat File",
            data=tmpl.flat_file_template(),
            file_name="flat_template.csv",
            mime="text/csv",
            width="stretch",
        )
        st.download_button(
            "Orders File",
            data=tmpl.basic_order_template(),
            file_name="orders_template.csv",
            mime="text/csv",
            width="stretch",
        )
        st.download_button(
            "Results File",
            data=tmpl.basic_result_template(),
            file_name="results_template.csv",
            mime="text/csv",
            width="stretch",
        )
        st.download_button(
            "Courier File",
            data=tmpl.courier_tracking_template(),
            file_name="courier_template.csv",
            mime="text/csv",
            width="stretch",
        )

    if not ufs:
        st.session_state.pop("upload_confirmed_sig", None)
        st.session_state.pop("upload_df", None)
        st.info(
            "👋 **Welcome to Universal Upload Mode!**\n\n"
            "Upload one or more CSV, XLSX, or TSV files from your lab. "
            "The schema mapper automatically aligns your columns into the "
            "canonical data model used across every dashboard tab."
        )
        st.stop()

    upload_sig = tuple((uf.name, uf.size) for uf in ufs)
    if st.session_state.get("upload_confirmed_sig") != upload_sig:
        raw_dfs: dict[str, pd.DataFrame] = {}
        for uf in ufs:
            try:
                if uf.name.endswith(".xlsx"):
                    raw_dfs[uf.name] = pd.read_excel(uf)
                elif uf.name.endswith(".tsv"):
                    raw_dfs[uf.name] = pd.read_csv(uf, sep="\t")
                else:
                    raw_dfs[uf.name] = pd.read_csv(uf)
            except Exception as exc:
                st.error(f"Failed to read `{uf.name}`: {exc}")
                st.stop()

        st.markdown("### 🗺️ Schema Mapping Wizard")
        st.markdown(
            "Confirm or adjust how your uploaded columns map to the canonical fields."
        )

        if "mappings" not in st.session_state:
            st.session_state["mappings"] = {}

        all_normalized_dfs: list[pd.DataFrame] = []

        for fname, df_raw in raw_dfs.items():
            with st.expander(f"📄 Mapping for **{fname}** ({len(df_raw):,} rows)", expanded=True):
                st.dataframe(df_raw.head(3), width="stretch", hide_index=True)

                if fname not in st.session_state["mappings"]:
                    st.session_state["mappings"][fname] = infer_mapping(df_raw.columns.tolist())

                c_map = st.session_state["mappings"][fname]
                cols = st.columns(4)
                updated_map: dict[str, str] = {}
                options = ["-- Ignore --"] + list(CANONICAL_SCHEMA.keys())

                for idx, src_col in enumerate(df_raw.columns):
                    col_container = cols[idx % 4]
                    curr_val = c_map.get(src_col)
                    def_idx = options.index(curr_val) if curr_val in options else 0
                    chosen = col_container.selectbox(
                        f"`{src_col}` maps to:",
                        options=options,
                        index=def_idx,
                        key=f"map_{fname}_{src_col}",
                    )
                    if chosen != "-- Ignore --":
                        updated_map[src_col] = chosen

                st.session_state["mappings"][fname] = updated_map

                if not any(v == "sample_id" for v in updated_map.values()):
                    st.warning("No column mapped to `sample_id`. This file cannot be joined.")
                else:
                    all_normalized_dfs.append(normalize_dataframe(df_raw, updated_map))

        st.divider()
        if st.button("🚀 Confirm Mapping & Build Dashboard", type="primary", width="stretch"):
            if not all_normalized_dfs:
                st.error("At least one uploaded file must map a column to `sample_id`.")
                st.stop()
            st.session_state["upload_df"] = merge_normalized_dfs(all_normalized_dfs)
            st.session_state["upload_confirmed_sig"] = upload_sig
            st.rerun()
        else:
            st.stop()

    df_full = st.session_state.get("upload_df", pd.DataFrame())
    with st.sidebar:
        if st.button("🔄 Edit Column Mapping", width="stretch"):
            st.session_state.pop("upload_confirmed_sig", None)
            st.rerun()

else:
    @st.cache_data(show_spinner="Loading demo dataset...")
    def _load_demo() -> pd.DataFrame:
        return get_journey_df()

    df_full = _load_demo()

# ═══════════════════════════════════════════════════════════════════════════
# Sidebar: Global Filters & Exports
# ═══════════════════════════════════════════════════════════════════════════
with st.sidebar:
    if not df_full.empty:
        st.markdown("### 🔍 Dashboard Filters")

        try:
            col_dates_series = pd.to_datetime(df_full["collection_date"]).dt.date
            min_date = col_dates_series.dropna().min()
            max_date = col_dates_series.dropna().max()
        except Exception:
            min_date, max_date = None, None

        date_range = st.date_input(
            "📅 Date Range",
            value=[],
            min_value=min_date if pd.notna(min_date) else None,
            max_value=max_date if pd.notna(max_date) else None,
        )

        st.divider()

        cities = sorted(df_full["city"].dropna().unique().tolist())
        sel_cities = st.multiselect("🏙️ City", cities, default=[])

        labs = sorted(df_full["lab_name"].dropna().unique().tolist())
        sel_labs = st.multiselect("🏥 Lab", labs, default=[])

        couriers = sorted(df_full["courier_name"].dropna().unique().tolist())
        sel_couriers = st.multiselect("🚚 Courier", couriers, default=[])

        tests = sorted(df_full["test_name"].dropna().unique().tolist())
        sel_tests = st.multiselect("🔬 Test Type", tests, default=[])

        statuses = sorted(df_full["sample_status"].dropna().unique().tolist())
        sel_statuses = st.multiselect("📊 Sample Status", statuses, default=[])

        st.divider()

        try:
            d_start, d_end = date_range[0], date_range[1]
        except (IndexError, TypeError):
            d_start, d_end = min_date, max_date

        mask = pd.Series(True, index=df_full.index)
        if pd.notna(d_start) and pd.notna(d_end):
            col_date = pd.to_datetime(df_full["collection_date"]).dt.date
            mask &= (col_date >= d_start) & (col_date <= d_end)

        if sel_cities:
            mask &= df_full["city"].isin(sel_cities)
        if sel_labs:
            mask &= df_full["lab_name"].isin(sel_labs)
        if sel_couriers:
            mask &= df_full["courier_name"].isin(sel_couriers)
        if sel_tests:
            mask &= df_full["test_name"].isin(sel_tests)
        if sel_statuses:
            mask &= df_full["sample_status"].isin(sel_statuses)

        df = df_full[mask].copy()

        st.markdown("### 📥 Export Data")
        if not df.empty:
            st.download_button(
                label="Download Filtered Data (CSV)",
                data=df.to_csv(index=False).encode("utf-8"),
                file_name="lab_ops_filtered_data.csv",
                mime="text/csv",
                width="stretch",
            )
            st.download_button(
                label="Download Lab Summary (CSV)",
                data=m.lab_summary(df).to_csv(index=False).encode("utf-8"),
                file_name="lab_ops_summary_report.csv",
                mime="text/csv",
                width="stretch",
            )
    else:
        df = pd.DataFrame()
        d_start = d_end = None

    st.divider()
    if IS_UPLOAD_MODE:
        st.caption("Mode: Upload · In-memory processing")
    else:
        st.caption("Mode: Demo · 1,000 synthetic journeys")

# ═══════════════════════════════════════════════════════════════════════════
# Header
# ═══════════════════════════════════════════════════════════════════════════
mode_badge = (
    '<span style="background:#0C4A6E;color:#38BDF8;border:1px solid #0284C7;'
    'border-radius:999px;padding:3px 12px;font-size:0.74rem;font-weight:600;'
    'margin-left:12px;vertical-align:middle;">📤 Upload Mode</span>'
    if IS_UPLOAD_MODE
    else '<span style="background:#064E3B;color:#34D399;border:1px solid #059669;'
    'border-radius:999px;padding:3px 12px;font-size:0.74rem;font-weight:600;'
    'margin-left:12px;vertical-align:middle;">🔬 Demo Mode</span>'
)

st.markdown(
    f"""
    <div style="background:linear-gradient(120deg, #0F172A 0%, #172554 100%);
                border:1px solid #1E3A8A;border-radius:14px;
                padding:20px 28px;margin-bottom:20px;">
        <h1 style="color:#F8FAFC;margin:0;font-size:1.65rem;font-weight:700;letter-spacing:-0.02em;">
            🏥 Diagnostic Lab Operations &amp; SLA Analytics {mode_badge}
        </h1>
        <p style="color:#94A3B8;margin:6px 0 0 0;font-size:0.88rem;">
            End-to-End Sample Logistics, Turnaround Time &amp; Courier SLA Intelligence
            &nbsp;·&nbsp; <span style="color:#64748B;">v{APP_VERSION} · dbt-reconciled KPIs</span>
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)

# Collapsible platform overview (collapsed by default so executive KPIs are above the fold)
if not IS_UPLOAD_MODE:
    with st.expander("ℹ️ About this platform & KPI definitions", expanded=False):
        col_intro, col_defs = st.columns([3, 3])
        with col_intro:
            st.markdown(
                """
                ### Platform Overview
                Monitors the complete sample lifecycle from patient collection and
                courier pickup to lab accessioning, testing, and report release.

                - **Demo Mode:** 1,000 synthetic sample journeys across 4 labs, 5 couriers, and 10 test types.
                - **Upload Mode:** Drag-and-drop CSV/XLSX/TSV exports from any LIS with automated schema mapping.
                """
            )
        with col_defs:
            st.markdown(
                """
                ### Reconciled KPI Definitions (1:1 with dbt Marts)
                - **SLA Breaches (Delayed):** Non-rejected samples where actual total TAT exceeded `promised_tat_hours`.
                - **Expected TAT Overruns:** Non-rejected samples where actual total TAT exceeded test benchmark `expected_tat_hours`.
                - **Critical Delays:** Non-rejected samples exceeding `2x expected_tat_hours`.
                - **Avg Total TAT:** Mean across **all non-rejected released journeys** (both on-time and delayed).
                - **Courier SLA Breach Rate:** Deliveries where transit exceeded courier `sla_hours` (separate from 60-min pickup SLA).
                """
            )

# ═══════════════════════════════════════════════════════════════════════════
# Tabs
# ═══════════════════════════════════════════════════════════════════════════
tab_overview, tab_alerts, tab_lab, tab_courier, tab_test, tab_journey = st.tabs([
    "📊 Executive Overview",
    "🚨 Alerts & Insights",
    "🏥 Lab Performance",
    "🚚 Courier Performance",
    "🔬 Test Type Analytics",
    "🗺️ Sample Journey",
])

# ┌───────────────────────────────────────────────────────────────────────┐
# │ 1. EXECUTIVE OVERVIEW                                                 │
# └───────────────────────────────────────────────────────────────────────┘
with tab_overview:
    if df.empty:
        empty_state(
            "📭 No Data to Show",
            "No records match the active sidebar filters. Try clearing one or more filters.",
        )
    else:
        st.markdown('<div class="section-title">Key Performance Indicators</div>', unsafe_allow_html=True)

        total = m.total_samples(df)
        on_time = m.completed_samples(df)
        released = m.released_samples(df)
        rej = m.rejected_samples(df)
        breached = m.sla_breach_count(df)
        sla_br = m.sla_breach_rate(df)
        rej_rt = m.rejection_rate(df)
        avg_tat = m.avg_tat_hours(df)
        avg_cou = m.avg_courier_transit_hours(df)
        avg_lab = m.avg_lab_processing_hours(df)

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.markdown(
                kpi("Total Samples", f"{total:,}", f"{released:,} released journeys", ACCENT_SKY),
                unsafe_allow_html=True,
            )
        with c2:
            st.markdown(
                kpi(
                    "On-Time Completed",
                    f"{on_time:,}",
                    f"{on_time / total * 100:.1f}% of total" if total else "-",
                    ACCENT_EMERALD,
                ),
                unsafe_allow_html=True,
            )
        with c3:
            st.markdown(
                kpi(
                    "SLA Breaches (Delayed)",
                    f"{breached:,}",
                    f"{breached / total * 100:.1f}% of total · past promised TAT" if total else "-",
                    ACCENT_AMBER,
                ),
                unsafe_allow_html=True,
            )
        with c4:
            st.markdown(
                kpi("Rejected Samples", f"{rej:,}", f"{rej_rt:.1f}% rejection rate", ACCENT_RED),
                unsafe_allow_html=True,
            )

        st.markdown('<div style="height:14px;"></div>', unsafe_allow_html=True)

        c5, c6, c7, c8 = st.columns(4)
        with c5:
            st.markdown(
                kpi(
                    "SLA Breach Rate",
                    f"{sla_br:.2f}%",
                    f"{breached:,} / {released:,} non-rejected released",
                    ACCENT_AMBER,
                ),
                unsafe_allow_html=True,
            )
        with c6:
            st.markdown(
                kpi(
                    "Avg Total TAT",
                    f"{avg_tat:.2f} hrs",
                    f"All {released:,} released journeys",
                    ACCENT_SKY,
                ),
                unsafe_allow_html=True,
            )
        with c7:
            st.markdown(
                kpi(
                    "Avg Courier Transit",
                    f"{avg_cou:.2f} hrs",
                    "Pickup to lab delivery",
                    ACCENT_INDIGO,
                ),
                unsafe_allow_html=True,
            )
        with c8:
            st.markdown(
                kpi(
                    "Avg Lab Processing",
                    f"{avg_lab:.2f} hrs",
                    "Lab receipt to test completion",
                    ACCENT_INDIGO,
                ),
                unsafe_allow_html=True,
            )

        # Charts row
        col_donut, col_trend = st.columns([1, 2])

        with col_donut:
            st.markdown('<div class="section-title">Sample Status Split</div>', unsafe_allow_html=True)
            status_counts = df["sample_status"].value_counts().reset_index()
            status_counts.columns = ["Status", "Count"]
            fig_donut = px.pie(
                status_counts,
                names="Status",
                values="Count",
                hole=0.58,
                color="Status",
                color_discrete_map=STATUS_COLOR_MAP,
            )
            fig_donut.update_traces(
                textinfo="percent+label",
                textfont=dict(size=12, color="#F8FAFC"),
                pull=[0.02] * len(status_counts),
            )
            fig_donut = apply_chart_style(fig_donut, height=330)
            fig_donut.update_layout(showlegend=False)
            st.plotly_chart(fig_donut, width="stretch")

        with col_trend:
            st.markdown('<div class="section-title">Daily Sample Volume Trend</div>', unsafe_allow_html=True)
            daily = m.daily_volume(df)
            fig_trend = px.line(
                daily,
                x="collection_date",
                y="count",
                color="sample_status",
                markers=True,
                color_discrete_map=STATUS_COLOR_MAP,
                labels={
                    "collection_date": "Collection Date",
                    "count": "Samples",
                    "sample_status": "Status",
                },
            )
            fig_trend.update_traces(line=dict(width=2.4), marker=dict(size=6))
            fig_trend = apply_chart_style(fig_trend, height=330)
            st.plotly_chart(fig_trend, width="stretch")

        if "priority_flag" in df.columns and df["priority_flag"].notna().any():
            st.markdown('<div class="section-title">Sample Priority Distribution</div>', unsafe_allow_html=True)
            priority_df = df["priority_flag"].value_counts().reset_index()
            priority_df.columns = ["Priority", "Count"]
            fig_priority = px.bar(
                priority_df,
                x="Priority",
                y="Count",
                color="Priority",
                color_discrete_map=PRIORITY_COLOR_MAP,
                labels={"Count": "Samples"},
                text="Count",
            )
            fig_priority.update_traces(textposition="outside", textfont=dict(color="#E2E8F0"))
            fig_priority = apply_chart_style(fig_priority, height=270)
            fig_priority.update_layout(showlegend=False)
            st.plotly_chart(fig_priority, width="stretch")


# ┌───────────────────────────────────────────────────────────────────────┐
# │ 2. ALERTS & INSIGHTS                                                  │
# └───────────────────────────────────────────────────────────────────────┘
with tab_alerts:
    if df.empty:
        empty_state(
            "📭 No Data to Show",
            "No records match the current filters. Expand the date range or filter selection.",
        )
    else:
        st.markdown('<div class="section-title">SLA &amp; Turnaround Alerts</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="section-caption">'
            "SLA Breaches measure promised customer commitments; Expected TAT Overruns measure internal test benchmarks."
            "</div>",
            unsafe_allow_html=True,
        )

        released_n = m.released_samples(df)
        num_sla_breach = m.sla_breach_count(df)
        num_overruns = m.expected_tat_overrun_count(df)
        num_critical = m.critical_delay_count(df)

        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown(
                kpi(
                    "SLA Breaches (Delayed)",
                    f"{num_sla_breach:,}",
                    f"Past promised TAT · {m.sla_breach_rate(df):.1f}% of {released_n:,} released",
                    ACCENT_AMBER,
                ),
                unsafe_allow_html=True,
            )
        with c2:
            st.markdown(
                kpi(
                    "Expected TAT Overruns",
                    f"{num_overruns:,}",
                    f"Past test benchmark TAT · {m.expected_tat_overrun_rate(df):.1f}% of {released_n:,} released",
                    ACCENT_SKY,
                ),
                unsafe_allow_html=True,
            )
        with c3:
            crit_pct = round(num_critical / released_n * 100, 1) if released_n else 0.0
            st.markdown(
                kpi(
                    "Critical Delays",
                    f"{num_critical:,}",
                    f"> 2x expected TAT · {crit_pct:.1f}% of {released_n:,} released",
                    ACCENT_RED,
                ),
                unsafe_allow_html=True,
            )

        st.markdown('<div class="section-title">Automated Operational Insights</div>', unsafe_allow_html=True)
        for insight in generate_insights(df):
            st.info(insight)

        st.markdown('<div class="section-title">Executive Operational Summary</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="section-caption">Reconciled management snapshot across all operational layers</div>',
            unsafe_allow_html=True,
        )

        exec_summary = generate_executive_summary(df)
        if exec_summary:
            rows = [
                ("Total Samples Analyzed", exec_summary.get("total_samples", "-")),
                ("Released Journeys (Non-Rejected)", exec_summary.get("released_samples", "-")),
                ("SLA Breach Rate (Past Promised TAT)", exec_summary.get("sla_breach_rate", "-")),
                ("Expected TAT Overrun Rate", exec_summary.get("expected_tat_overrun_rate", "-")),
                ("Overall Rejection Rate", exec_summary.get("rejection_rate", "-")),
                ("Avg End-to-End TAT", exec_summary.get("avg_tat", "-")),
                ("Courier Transit SLA Breach Rate", exec_summary.get("courier_sla_breach_rate", "-")),
                ("Pickup SLA Breach Rate", exec_summary.get("pickup_sla_breach_rate", "-")),
                ("Highest Rejection Lab", exec_summary.get("highest_rejection_lab", "-")),
                ("Slowest Courier (Avg Transit)", exec_summary.get("slowest_courier", "-")),
                ("Longest TAT Test Type", exec_summary.get("most_delayed_test", "-")),
                ("Top City by SLA Breaches", exec_summary.get("top_sla_breach_city", "-")),
            ]
            summary_html = '<div class="exec-panel">'
            for label, val in rows:
                summary_html += (
                    f'<div class="exec-row">'
                    f'<span class="exec-label">{label}</span>'
                    f'<span class="exec-value">{val}</span>'
                    f"</div>"
                )
            summary_html += "</div>"
            st.markdown(summary_html, unsafe_allow_html=True)


# ┌───────────────────────────────────────────────────────────────────────┐
# │ 3. LAB PERFORMANCE                                                    │
# └───────────────────────────────────────────────────────────────────────┘
with tab_lab:
    if df.empty:
        empty_state("📭 No Data to Show", "No records match the current filters.")
    elif "lab_name" not in df.columns or df["lab_name"].isnull().all():
        empty_state(
            "⚠️ Lab Data Unavailable",
            "Lab information is missing. Upload lab data or map the `lab_name` column.",
        )
    else:
        lab_df = m.lab_summary(df)

        st.markdown('<div class="section-title">Samples Handled by Lab</div>', unsafe_allow_html=True)
        fig_lab_vol = px.bar(
            lab_df,
            x="lab_name",
            y="sample_count",
            color="sample_count",
            color_continuous_scale=SEQ_BLUE_SCALE,
            labels={"lab_name": "Lab", "sample_count": "Samples"},
            text="sample_count",
        )
        fig_lab_vol.update_traces(textposition="outside", textfont=dict(color="#E2E8F0"))
        fig_lab_vol = apply_chart_style(fig_lab_vol, height=320)
        fig_lab_vol.update_coloraxes(showscale=False)
        st.plotly_chart(fig_lab_vol, width="stretch")

        col_tat, col_rej = st.columns(2)

        with col_tat:
            st.markdown('<div class="section-title">Avg Total TAT by Lab (All Released Journeys)</div>', unsafe_allow_html=True)
            fig_tat = px.bar(
                lab_df.dropna(subset=["avg_tat_hours"]).sort_values("avg_tat_hours", ascending=True),
                x="avg_tat_hours",
                y="lab_name",
                orientation="h",
                color="avg_tat_hours",
                color_continuous_scale=SEQ_BLUE_SCALE,
                labels={"avg_tat_hours": "Avg TAT (hrs)", "lab_name": ""},
                text="avg_tat_hours",
            )
            fig_tat.update_traces(texttemplate="%{text:.2f}h", textposition="outside", cliponaxis=False, textfont=dict(color="#E2E8F0"))
            fig_tat = apply_chart_style(fig_tat, height=320)
            fig_tat.update_coloraxes(showscale=False)
            st.plotly_chart(fig_tat, width="stretch")

        with col_rej:
            st.markdown('<div class="section-title">Rejection Rate by Lab (%)</div>', unsafe_allow_html=True)
            rej_plot_df = lab_df.sort_values("rejection_rate_pct", ascending=True).copy()
            rej_plot_df["rej_bucket"] = rej_plot_df["rejection_rate_pct"].apply(
                lambda x: _severity_bucket(x, warn=5.0, high=10.0)
            )
            fig_rej = px.bar(
                rej_plot_df,
                x="rejection_rate_pct",
                y="lab_name",
                orientation="h",
                color="rej_bucket",
                color_discrete_map={
                    "High (>10%)": ACCENT_RED,
                    "Elevated (>5%)": ACCENT_AMBER,
                    "Healthy (<=5%)": ACCENT_EMERALD,
                },
                labels={"rejection_rate_pct": "Rejection Rate (%)", "lab_name": ""},
                text="rejection_rate_pct",
            )
            fig_rej.update_traces(texttemplate="%{text:.1f}%", textposition="outside", cliponaxis=False, textfont=dict(color="#E2E8F0"))
            fig_rej = apply_chart_style(fig_rej, height=320)
            fig_rej.update_layout(showlegend=False)
            st.plotly_chart(fig_rej, width="stretch")

        st.markdown('<div class="section-title">SLA Breach Rate by Lab (%, Excl. Rejected)</div>', unsafe_allow_html=True)
        sla_plot_df = lab_df.sort_values("sla_breach_rate_pct", ascending=False).copy()
        sla_plot_df["sla_bucket"] = sla_plot_df["sla_breach_rate_pct"].apply(
            lambda x: _severity_bucket(x, warn=20.0, high=40.0)
        )
        fig_sla = px.bar(
            sla_plot_df,
            x="lab_name",
            y="sla_breach_rate_pct",
            color="sla_bucket",
            color_discrete_map={
                "High (>40%)": ACCENT_RED,
                "Elevated (>20%)": ACCENT_AMBER,
                "Healthy (<=20%)": ACCENT_EMERALD,
            },
            labels={"lab_name": "Lab", "sla_breach_rate_pct": "SLA Breach Rate (%)"},
            text="sla_breach_rate_pct",
        )
        fig_sla.update_traces(texttemplate="%{text:.1f}%", textposition="outside", textfont=dict(color="#E2E8F0"))
        fig_sla = apply_chart_style(fig_sla, height=320)
        fig_sla.update_layout(showlegend=False)
        st.plotly_chart(fig_sla, width="stretch")

        if "capacity_per_day" in df.columns and not df["capacity_per_day"].isnull().all():
            st.markdown('<div class="section-title">Lab Capacity Utilization Summary</div>', unsafe_allow_html=True)
            cap_df = df.groupby("lab_name", as_index=False).agg(
                total_samples=("sample_id", "count"),
                capacity_per_day=("capacity_per_day", "first"),
            )
            cap_df["capacity_per_day"] = pd.to_numeric(cap_df["capacity_per_day"], errors="coerce")
            try:
                days = max(1, (d_end - d_start).days + 1) if pd.notna(d_start) and pd.notna(d_end) else 21
            except Exception:
                days = 21
            cap_df["avg_daily_samples"] = (cap_df["total_samples"] / days).round(1)
            safe_cap = cap_df["capacity_per_day"].replace(0, pd.NA)
            cap_df["load_pct"] = (cap_df["avg_daily_samples"] / safe_cap * 100).astype(float).round(1)
            cap_df["status"] = cap_df["load_pct"].apply(
                lambda x: "N/A"
                if pd.isna(x)
                else ("🔴 Overloaded" if x > 80 else ("🟡 Near Capacity" if x > 60 else "🟢 Normal"))
            )
            st.dataframe(
                cap_df[
                    [
                        "lab_name",
                        "total_samples",
                        "capacity_per_day",
                        "avg_daily_samples",
                        "load_pct",
                        "status",
                    ]
                ].rename(
                    columns={
                        "lab_name": "Lab",
                        "total_samples": "Total Samples",
                        "capacity_per_day": "Daily Capacity",
                        "avg_daily_samples": "Avg Daily Samples",
                        "load_pct": "Load %",
                        "status": "Status",
                    }
                ),
                width="stretch",
                hide_index=True,
            )


# ┌───────────────────────────────────────────────────────────────────────┐
# │ 4. COURIER PERFORMANCE                                                │
# └───────────────────────────────────────────────────────────────────────┘
with tab_courier:
    if df.empty:
        empty_state("📭 No Data to Show", "No records match the current filters.")
    elif "courier_name" not in df.columns or df["courier_name"].isnull().all():
        empty_state(
            "⚠️ Courier Data Unavailable",
            "Courier information is missing. Upload tracking data or map the `courier_name` column.",
        )
    else:
        cou_df = m.courier_summary(df)

        # Logistics KPI strip separating Courier Transit SLA from Pickup SLA
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            st.markdown(
                kpi("Avg Courier Transit", f"{m.avg_courier_transit_hours(df):.2f} hrs", "Pickup to lab delivery", ACCENT_SKY),
                unsafe_allow_html=True,
            )
        with k2:
            st.markdown(
                kpi("Transit SLA Breach Rate", f"{m.courier_delay_rate(df):.2f}%", "Transit > courier SLA", ACCENT_EMERALD),
                unsafe_allow_html=True,
            )
        with k3:
            st.markdown(
                kpi("Avg Pickup Wait", f"{m.avg_pickup_delay_minutes(df):.1f} mins", "Collection to courier pickup", ACCENT_AMBER),
                unsafe_allow_html=True,
            )
        with k4:
            st.markdown(
                kpi(
                    "Pickup SLA Breach Rate",
                    f"{m.pickup_delay_rate(df):.1f}%",
                    f"Pickup wait > {int(m.PICKUP_SLA_MINUTES)} mins",
                    ACCENT_RED,
                ),
                unsafe_allow_html=True,
            )

        st.markdown('<div class="section-title">Samples Transported by Courier</div>', unsafe_allow_html=True)
        fig_cou_vol = px.bar(
            cou_df,
            x="courier_name",
            y="sample_count",
            color="sample_count",
            color_continuous_scale=SEQ_BLUE_SCALE,
            labels={"courier_name": "Courier", "sample_count": "Samples"},
            text="sample_count",
        )
        fig_cou_vol.update_traces(textposition="outside", textfont=dict(color="#E2E8F0"))
        fig_cou_vol = apply_chart_style(fig_cou_vol, height=310)
        fig_cou_vol.update_coloraxes(showscale=False)
        st.plotly_chart(fig_cou_vol, width="stretch")

        col_transit, col_delay = st.columns(2)

        with col_transit:
            st.markdown('<div class="section-title">Avg Transit Time by Courier (hrs)</div>', unsafe_allow_html=True)
            transit_df = cou_df.dropna(subset=["avg_transit_hours"]).sort_values("avg_transit_hours", ascending=True)
            fig_transit = px.bar(
                transit_df,
                x="avg_transit_hours",
                y="courier_name",
                orientation="h",
                color="avg_transit_hours",
                color_continuous_scale=SEQ_BLUE_SCALE,
                labels={"avg_transit_hours": "Avg Transit (hrs)", "courier_name": ""},
                text="avg_transit_hours",
            )
            fig_transit.update_traces(texttemplate="%{text:.2f}h", textposition="outside", cliponaxis=False, textfont=dict(color="#E2E8F0"))
            fig_transit = apply_chart_style(fig_transit, height=310)
            fig_transit.update_coloraxes(showscale=False)
            st.plotly_chart(fig_transit, width="stretch")

        with col_delay:
            st.markdown('<div class="section-title">Courier Transit SLA Breach Rate (%)</div>', unsafe_allow_html=True)
            delay_plot_df = cou_df.sort_values("delay_rate_pct", ascending=True).copy()
            delay_plot_df["delay_bucket"] = delay_plot_df["delay_rate_pct"].apply(
                lambda x: _severity_bucket(x, warn=5.0, high=10.0)
            )
            fig_delay = px.bar(
                delay_plot_df,
                x="delay_rate_pct",
                y="courier_name",
                orientation="h",
                color="delay_bucket",
                color_discrete_map={
                    "High (>10%)": ACCENT_RED,
                    "Elevated (>5%)": ACCENT_AMBER,
                    "Healthy (<=5%)": ACCENT_EMERALD,
                },
                labels={"delay_rate_pct": "Transit SLA Breach (%)", "courier_name": ""},
                text="delay_rate_pct",
            )
            fig_delay.update_traces(texttemplate="%{text:.2f}%", textposition="outside", cliponaxis=False, textfont=dict(color="#E2E8F0"))
            fig_delay = apply_chart_style(fig_delay, height=310)
            fig_delay.update_layout(showlegend=False)
            st.plotly_chart(fig_delay, width="stretch")

        st.markdown('<div class="section-title">Courier Transit On-Time Compliance (%)</div>', unsafe_allow_html=True)
        fig_on_time = px.bar(
            cou_df.sort_values("on_time_rate_pct", ascending=False),
            x="courier_name",
            y="on_time_rate_pct",
            color="on_time_rate_pct",
            color_continuous_scale=SEQ_GREEN_SCALE,
            labels={"courier_name": "Courier", "on_time_rate_pct": "On-Time Rate (%)"},
            text="on_time_rate_pct",
        )
        fig_on_time.update_traces(texttemplate="%{text:.2f}%", textposition="outside", textfont=dict(color="#E2E8F0"))
        fig_on_time.update_yaxes(range=[0, 108])
        fig_on_time = apply_chart_style(fig_on_time, height=300)
        fig_on_time.update_coloraxes(showscale=False)
        st.plotly_chart(fig_on_time, width="stretch")

        st.markdown('<div class="section-title">Courier SLA Scorecard</div>', unsafe_allow_html=True)
        cou_rename = {
            "courier_name": "Courier",
            "sample_count": "Samples",
            "evaluated_deliveries": "Evaluated",
            "sla_hours": "Transit SLA (hrs)",
            "avg_transit_hours": "Avg Transit (hrs)",
            "avg_pickup_delay_minutes": "Avg Pickup Wait (mins)",
            "delayed_deliveries": "SLA Breaches",
            "delay_rate_pct": "Transit Breach (%)",
            "on_time_rate_pct": "On-Time (%)",
            "pickup_delay_rate_pct": "Pickup >60m (%)",
        }
        st.dataframe(
            cou_df.rename(columns={k: v for k, v in cou_rename.items() if k in cou_df.columns}),
            width="stretch",
            hide_index=True,
        )


# ┌───────────────────────────────────────────────────────────────────────┐
# │ 5. TEST TYPE ANALYTICS                                                │
# └───────────────────────────────────────────────────────────────────────┘
with tab_test:
    if df.empty:
        empty_state("📭 No Data to Show", "No records match the current filters.")
    elif "test_name" not in df.columns or df["test_name"].isnull().all():
        empty_state(
            "⚠️ Test Type Data Unavailable",
            "Test type information is missing. Upload test data or map the `test_name` column.",
        )
    else:
        test_df = m.test_type_summary(df)

        st.markdown('<div class="section-title">Sample Volume by Test Type</div>', unsafe_allow_html=True)
        vol_df = test_df.copy()
        vol_df["Test Tier"] = vol_df["is_critical_test"].map({True: "Critical Test", False: "Standard Test"})
        fig_tvol = px.bar(
            vol_df,
            x="test_name",
            y="sample_count",
            color="Test Tier",
            color_discrete_map={"Critical Test": "#F472B6", "Standard Test": ACCENT_SKY},
            labels={"test_name": "Test Type", "sample_count": "Samples"},
            text="sample_count",
        )
        fig_tvol.update_traces(textposition="outside", textfont=dict(color="#E2E8F0"))
        fig_tvol = apply_chart_style(fig_tvol, height=330)
        st.plotly_chart(fig_tvol, width="stretch")

        col_tat2, col_breach2 = st.columns(2)

        with col_tat2:
            st.markdown('<div class="section-title">Actual vs Expected Avg TAT (hrs)</div>', unsafe_allow_html=True)
            tat_plot = test_df.dropna(subset=["avg_tat_hours"]).sort_values("avg_tat_hours", ascending=True)
            fig_ttat = go.Figure()
            fig_ttat.add_trace(
                go.Bar(
                    y=tat_plot["test_name"],
                    x=tat_plot["avg_tat_hours"],
                    name="Actual Avg TAT (All Released)",
                    orientation="h",
                    marker_color=ACCENT_SKY,
                    text=tat_plot["avg_tat_hours"].map(lambda v: f"{v:.1f}h"),
                    textposition="outside",
                    cliponaxis=False,
                    textfont=dict(color="#E2E8F0"),
                )
            )
            if "expected_tat_hours" in tat_plot.columns and tat_plot["expected_tat_hours"].notna().any():
                fig_ttat.add_trace(
                    go.Scatter(
                        y=tat_plot["test_name"],
                        x=tat_plot["expected_tat_hours"],
                        name="Expected Benchmark TAT",
                        mode="markers",
                        marker=dict(color=ACCENT_AMBER, size=10, symbol="diamond"),
                    )
                )
            fig_ttat.update_xaxes(title_text="Hours")
            fig_ttat = apply_chart_style(fig_ttat, height=390)
            st.plotly_chart(fig_ttat, width="stretch")

        with col_breach2:
            st.markdown('<div class="section-title">SLA Breach Rate by Test Type (%)</div>', unsafe_allow_html=True)
            br_plot = test_df.sort_values("sla_breach_rate_pct", ascending=True).copy()
            br_plot["breach_bucket"] = br_plot["sla_breach_rate_pct"].apply(
                lambda x: _severity_bucket(x, warn=20.0, high=50.0)
            )
            fig_tbr = px.bar(
                br_plot,
                x="sla_breach_rate_pct",
                y="test_name",
                orientation="h",
                color="breach_bucket",
                color_discrete_map={
                    "High (>50%)": ACCENT_RED,
                    "Elevated (>20%)": ACCENT_AMBER,
                    "Healthy (<=20%)": ACCENT_EMERALD,
                },
                labels={"sla_breach_rate_pct": "SLA Breach Rate (%)", "test_name": ""},
                text="sla_breach_rate_pct",
            )
            fig_tbr.update_traces(texttemplate="%{text:.1f}%", textposition="outside", cliponaxis=False, textfont=dict(color="#E2E8F0"))
            fig_tbr = apply_chart_style(fig_tbr, height=390)
            fig_tbr.update_layout(showlegend=False)
            st.plotly_chart(fig_tbr, width="stretch")

        st.markdown('<div class="section-title">Rejection Rate by Test Type (%)</div>', unsafe_allow_html=True)
        trej_df = test_df.sort_values("rejection_rate_pct", ascending=False).copy()
        trej_df["rej_bucket"] = trej_df["rejection_rate_pct"].apply(
            lambda x: _severity_bucket(x, warn=5.0, high=10.0)
        )
        fig_trej = px.bar(
            trej_df,
            x="test_name",
            y="rejection_rate_pct",
            color="rej_bucket",
            color_discrete_map={
                "High (>10%)": ACCENT_RED,
                "Elevated (>5%)": ACCENT_AMBER,
                "Healthy (<=5%)": ACCENT_EMERALD,
            },
            labels={"test_name": "Test Type", "rejection_rate_pct": "Rejection Rate (%)"},
            text="rejection_rate_pct",
        )
        fig_trej.update_traces(texttemplate="%{text:.1f}%", textposition="outside", textfont=dict(color="#E2E8F0"))
        fig_trej = apply_chart_style(fig_trej, height=310)
        fig_trej.update_layout(showlegend=False)
        st.plotly_chart(fig_trej, width="stretch")


# ┌───────────────────────────────────────────────────────────────────────┐
# │ 6. SAMPLE JOURNEY DETAIL                                              │
# └───────────────────────────────────────────────────────────────────────┘
with tab_journey:
    if df.empty:
        empty_state("📭 No Data to Show", "No records match the current filters.")
    else:
        st.markdown('<div class="section-title">Full Sample Journey: Filterable Audit Table</div>', unsafe_allow_html=True)
        st.caption(
            "One row per sample covering collection, courier pickup, lab delivery, "
            "accessioning, bench testing, and report release."
        )

        search_id = st.text_input("🔍 Search by Sample ID (e.g. SMP000042)", value="")

        journey_cols = [
            "sample_id",
            "test_name",
            "city",
            "lab_name",
            "courier_name",
            "sample_status",
            "priority_flag",
            "sample_collected_at",
            "pickup_time",
            "delivery_time",
            "lab_received_at",
            "test_started_at",
            "test_completed_at",
            "report_released_at",
            "pickup_delay_minutes",
            "courier_transit_hours",
            "lab_processing_hours",
            "total_tat_hours",
            "expected_tat_hours",
            "promised_tat_hours",
            "sla_breach",
            "expected_tat_overrun",
            "rejection_reason",
        ]
        available_cols = [c for c in journey_cols if c in df.columns]
        jdf = df[available_cols].copy()

        if search_id.strip():
            jdf = jdf[
                jdf["sample_id"].astype(str).str.contains(search_id.strip(), case=False, na=False)
            ]

        for col in [
            "pickup_delay_minutes",
            "courier_transit_hours",
            "lab_processing_hours",
            "total_tat_hours",
        ]:
            if col in jdf.columns:
                jdf[col] = jdf[col].round(2)

        rename_map = {
            "sample_id": "Sample ID",
            "test_name": "Test",
            "city": "City",
            "lab_name": "Lab",
            "courier_name": "Courier",
            "sample_status": "Status",
            "priority_flag": "Priority",
            "sample_collected_at": "Collected At",
            "pickup_time": "Pickup Time",
            "delivery_time": "Delivery Time",
            "lab_received_at": "Lab Received At",
            "test_started_at": "Test Started",
            "test_completed_at": "Test Completed",
            "report_released_at": "Report Released",
            "pickup_delay_minutes": "Pickup Wait (mins)",
            "courier_transit_hours": "Transit (hrs)",
            "lab_processing_hours": "Lab Processing (hrs)",
            "total_tat_hours": "Total TAT (hrs)",
            "expected_tat_hours": "Expected TAT (hrs)",
            "promised_tat_hours": "Promised TAT (hrs)",
            "sla_breach": "SLA Breach",
            "expected_tat_overrun": "Expected Overrun",
            "rejection_reason": "Rejection Reason",
        }
        jdf = jdf.rename(columns={k: v for k, v in rename_map.items() if k in jdf.columns})

        def _style_status(val):
            if val == "Rejected":
                return "color: #EF4444; font-weight: 600"
            if val == "Delayed":
                return "color: #F59E0B; font-weight: 600"
            if val == "Completed":
                return "color: #10B981; font-weight: 600"
            return ""

        styled_jdf = (
            jdf.style.map(_style_status, subset=["Status"])
            if "Status" in jdf.columns
            else jdf.style
        )

        st.dataframe(styled_jdf, width="stretch", hide_index=True, height=480)
        st.caption(
            f"Showing **{len(jdf):,}** records. "
            "Use the sidebar filters or search box above to narrow down."
        )

# ═══════════════════════════════════════════════════════════════════════════
# Footer
# ═══════════════════════════════════════════════════════════════════════════
_mode_str = "Upload Mode · Custom Dataset" if IS_UPLOAD_MODE else "Demo Mode · Synthetic Dataset (1,000 Samples)"
_env_badge_style = (
    "background:#1C1917;color:#D6D3D1;"
    if IS_UPLOAD_MODE
    else "background:#172554;color:#93C5FD;"
)
st.markdown(
    f"""
    <div style="text-align:center;color:#64748B;font-size:0.76rem;margin-top:44px;padding-top:18px;
                border-top:1px solid #1E293B;line-height:2.1;">
        <strong style="color:#94A3B8;">🧪 Diagnostic Lab Operational Analytics &amp; Sample Logistics Platform</strong>
        &nbsp;·&nbsp; v{APP_VERSION}
        &nbsp;·&nbsp; Reconciled with dbt Marts &amp; Automated KPI Tests
        <br/>
        <span style="{_env_badge_style}border-radius:6px;padding:2px 10px;font-size:0.74rem;">
            {_mode_str}
        </span>
        &nbsp;
        <a href="{GITHUB_REPO}" target="_blank" style="color:#38BDF8;text-decoration:none;">GitHub ↗</a>
        &nbsp;·&nbsp;
        <span style="color:#475569;">Powered by Streamlit, Plotly &amp; dbt</span>
    </div>
    """,
    unsafe_allow_html=True,
)
