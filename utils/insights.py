"""
insights.py
-----------
Generates dynamic text insights and executive operational summaries
based on current dashboard data.

All metrics referenced in alerts and summaries reconcile 1:1 with
`utils/metrics.py` and the `dbt` mart layer.
"""

from __future__ import annotations

import pandas as pd

from utils import metrics as m


def generate_insights(df: pd.DataFrame) -> list[str]:
    """Analyze the dataframe and return a list of actionable operational insights."""
    if df.empty:
        return ["No data available for insights."]

    insights: list[str] = []

    # 1. Lab with highest rejection rate
    lab_df = m.lab_summary(df)
    if not lab_df.empty:
        valid_labs = lab_df[lab_df["sample_count"] >= 10]
        if valid_labs.empty:
            valid_labs = lab_df

        worst_lab = valid_labs.sort_values("rejection_rate_pct", ascending=False).iloc[0]
        if worst_lab["rejection_rate_pct"] > 0:
            insights.append(
                f"🚨 **{worst_lab['lab_name']}** has the highest rejection rate at "
                f"**{worst_lab['rejection_rate_pct']:.1f}%** "
                f"(based on {int(worst_lab['sample_count'])} samples)."
            )

    # 2. Courier transit SLA breach insight (explicitly scoped to courier transit SLA, not end-to-end TAT)
    cou_df = m.courier_summary(df)
    if not cou_df.empty:
        valid_cou = cou_df[cou_df["evaluated_deliveries"] >= 10]
        if valid_cou.empty:
            valid_cou = cou_df

        worst_cou = valid_cou.sort_values("delay_rate_pct", ascending=False).iloc[0]
        if worst_cou["delay_rate_pct"] > 0:
            sla_note = (
                f" exceeded its {worst_cou['sla_hours']:.1f} hr courier SLA"
                if "sla_hours" in worst_cou and pd.notna(worst_cou["sla_hours"])
                else " exceeded courier SLA"
            )
            insights.append(
                f"🚚 **{worst_cou['courier_name']}** has the highest courier transit SLA breach rate at "
                f"**{worst_cou['delay_rate_pct']:.1f}%** "
                f"({int(worst_cou['delayed_deliveries'])}/{int(worst_cou['evaluated_deliveries'])} deliveries{sla_note})."
            )

        # Pickup SLA wait insight
        pu_rate = m.pickup_delay_rate(df)
        if pu_rate >= 25.0:
            avg_pu = m.avg_pickup_delay_minutes(df)
            insights.append(
                f"⏱️ **{pu_rate:.1f}%** of courier pickups exceeded the "
                f"**{int(m.PICKUP_SLA_MINUTES)}-minute pickup SLA** "
                f"(avg pickup wait: **{avg_pu:.1f} mins**), contributing to downstream TAT breaches."
            )

    # 3. Test with highest SLA breach rate & longest average TAT
    test_df = m.test_type_summary(df)
    if not test_df.empty:
        valid_tests = test_df.dropna(subset=["avg_tat_hours"])
        if not valid_tests.empty:
            longest_test = valid_tests.sort_values("avg_tat_hours", ascending=False).iloc[0]
            if longest_test["avg_tat_hours"] > 0:
                exp_note = (
                    f" vs {longest_test['expected_tat_hours']:.0f}h expected"
                    if "expected_tat_hours" in longest_test
                    and pd.notna(longest_test["expected_tat_hours"])
                    else ""
                )
                insights.append(
                    f"⏳ **{longest_test['test_name']}** has the longest average turnaround time at "
                    f"**{longest_test['avg_tat_hours']:.1f} hrs** (across all {int(longest_test['released_count'])} released samples{exp_note})."
                )

            worst_breach_test = valid_tests.sort_values(
                "sla_breach_rate_pct", ascending=False
            ).iloc[0]
            if worst_breach_test["sla_breach_rate_pct"] > 0:
                insights.append(
                    f"📉 **{worst_breach_test['test_name']}** has the highest end-to-end SLA breach rate at "
                    f"**{worst_breach_test['sla_breach_rate_pct']:.1f}%** "
                    f"(avg TAT **{worst_breach_test['avg_tat_hours']:.1f} hrs**)."
                )

    # 4. City with most SLA breaches (strictly aligned with SLA Breaches count)
    breaches_df = m.get_sla_breaches_df(df)
    if not breaches_df.empty and "city" in breaches_df.columns:
        city_breaches = breaches_df["city"].value_counts()
        if not city_breaches.empty:
            worst_city = city_breaches.index[0]
            count = int(city_breaches.iloc[0])
            total_breaches = len(breaches_df)
            share_pct = round(count / total_breaches * 100, 1) if total_breaches else 0.0
            insights.append(
                f"🏙️ **{worst_city}** leads in end-to-end SLA breaches with "
                f"**{count:,}** breached samples (**{share_pct:.1f}%** of all {total_breaches:,} SLA breaches)."
            )

    if not insights:
        insights.append("✅ All systems operating normally within selected filters.")

    return insights


def generate_executive_summary(df: pd.DataFrame) -> dict[str, str]:
    """
    Generate a plain-English operational summary for management.
    All numbers reconcile 1:1 with `utils/metrics.py`.
    """
    if df.empty:
        return {}

    total = m.total_samples(df)
    released = m.released_samples(df)
    breached = m.sla_breach_count(df)
    overruns = m.expected_tat_overrun_count(df)
    rejected = m.rejected_samples(df)
    sla_br = m.sla_breach_rate(df)
    overrun_rt = m.expected_tat_overrun_rate(df)
    rej_rt = m.rejection_rate(df)
    avg_tat = m.avg_tat_hours(df)
    cou_delay_rt = m.courier_delay_rate(df)
    pu_delay_rt = m.pickup_delay_rate(df)

    summary: dict[str, str] = {
        "total_samples": f"{total:,}",
        "released_samples": f"{released:,} ({round(released / total * 100, 1) if total else 0.0}% of total)",
        "sla_breach_rate": f"{sla_br:.2f}% ({breached:,} / {released:,} non-rejected)",
        "expected_tat_overrun_rate": f"{overrun_rt:.2f}% ({overruns:,} / {released:,} non-rejected)",
        "rejection_rate": f"{rej_rt:.2f}% ({rejected:,} / {total:,})",
        "avg_tat": f"{avg_tat:.2f} hrs (all {released:,} released)",
        "courier_sla_breach_rate": f"{cou_delay_rt:.2f}% (transit > courier SLA)",
        "pickup_sla_breach_rate": f"{pu_delay_rt:.2f}% (> {int(m.PICKUP_SLA_MINUTES)} min pickup wait)",
        # Backward-compatible key
        "delay_rate": f"{round(breached / total * 100, 1) if total else 0.0}% ({breached:,} / {total:,} total)",
    }

    # Highest rejection lab
    lab_df = m.lab_summary(df)
    if not lab_df.empty:
        worst = lab_df.sort_values("rejection_rate_pct", ascending=False).iloc[0]
        summary["highest_rejection_lab"] = (
            f"{worst['lab_name']} ({worst['rejection_rate_pct']:.1f}%)"
        )
    else:
        summary["highest_rejection_lab"] = "N/A"

    # Slowest courier (by avg transit time)
    cou_df = m.courier_summary(df)
    if not cou_df.empty:
        slowest = cou_df.dropna(subset=["avg_transit_hours"]).sort_values(
            "avg_transit_hours", ascending=False
        )
        if not slowest.empty:
            row = slowest.iloc[0]
            summary["slowest_courier"] = (
                f"{row['courier_name']} ({row['avg_transit_hours']:.2f} hrs avg transit)"
            )
        else:
            summary["slowest_courier"] = "N/A"
    else:
        summary["slowest_courier"] = "N/A"

    # Longest TAT test type (across all released samples)
    test_df = m.test_type_summary(df)
    if not test_df.empty:
        worst_test = test_df.dropna(subset=["avg_tat_hours"]).sort_values(
            "avg_tat_hours", ascending=False
        )
        if not worst_test.empty:
            trow = worst_test.iloc[0]
            summary["most_delayed_test"] = (
                f"{trow['test_name']} ({trow['avg_tat_hours']:.2f} hrs avg TAT)"
            )
        else:
            summary["most_delayed_test"] = "N/A"
    else:
        summary["most_delayed_test"] = "N/A"

    # Top city by SLA breaches
    breaches_df = m.get_sla_breaches_df(df)
    if not breaches_df.empty and "city" in breaches_df.columns:
        city_counts = breaches_df["city"].value_counts()
        if not city_counts.empty:
            city_val = (
                f"{city_counts.index[0]} ({int(city_counts.iloc[0]):,} SLA breaches)"
            )
            summary["top_sla_breach_city"] = city_val
            summary["top_delayed_city"] = city_val
        else:
            summary["top_sla_breach_city"] = "N/A"
            summary["top_delayed_city"] = "N/A"
    else:
        summary["top_sla_breach_city"] = "N/A"
        summary["top_delayed_city"] = "N/A"

    return summary
