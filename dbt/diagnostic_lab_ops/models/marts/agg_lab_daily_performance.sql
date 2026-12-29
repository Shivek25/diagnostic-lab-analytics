{{ config(materialized='table',
          alias='agg_lab_daily_performance') }}

-- Aggregates lab performance metrics by lab_id and collection date.
-- TAT averages include all non-rejected released journeys (both on-time Completed and Delayed).
-- SLA breach and expected TAT overrun rates use non-rejected released journeys as denominator.
with base as (
    select
        lab_id,
        lab_name,
        collection_date as activity_date,
        sample_id,
        sample_status,
        rejection_flag,
        sla_breach_flag,
        expected_tat_overrun_flag,
        critical_delay_flag,
        total_tat_minutes,
        total_tat_hours,
        lab_processing_minutes,
        test_processing_minutes,
        delivery_to_lab_minutes
    from {{ ref('fct_sample_journey') }}
)

select
    lab_id,
    any_value(lab_name) as lab_name,
    activity_date,
    count(*) as total_samples,
    countif(sample_status = 'Completed') as completed_samples,
    countif(sample_status = 'Delayed') as delayed_samples,
    countif(sample_status in ('Completed', 'Delayed')) as released_samples,
    countif(rejection_flag = 1) as rejected_samples,
    countif(sla_breach_flag = 1) as sla_breaches,
    countif(expected_tat_overrun_flag = 1) as expected_tat_overruns,
    countif(critical_delay_flag = 1) as critical_delays,
    round(avg(total_tat_minutes), 2) as avg_total_tat_minutes,
    round(avg(total_tat_hours), 2) as avg_total_tat_hours,
    round(avg(lab_processing_minutes), 2) as avg_lab_processing_minutes,
    round(avg(test_processing_minutes), 2) as avg_test_processing_minutes,
    round(avg(delivery_to_lab_minutes), 2) as avg_delivery_to_lab_minutes,
    round(safe_divide(countif(sla_breach_flag = 1), countif(rejection_flag = 0 and total_tat_minutes is not null)), 4) as sla_breach_rate,
    round(safe_divide(countif(sla_breach_flag = 1), countif(rejection_flag = 0 and total_tat_minutes is not null)) * 100, 2) as sla_breach_rate_pct,
    round(safe_divide(countif(expected_tat_overrun_flag = 1), countif(rejection_flag = 0 and total_tat_minutes is not null)), 4) as expected_tat_overrun_rate,
    round(safe_divide(countif(expected_tat_overrun_flag = 1), countif(rejection_flag = 0 and total_tat_minutes is not null)) * 100, 2) as expected_tat_overrun_rate_pct,
    round(safe_divide(countif(rejection_flag = 1), count(*)), 4) as rejection_rate,
    round(safe_divide(countif(rejection_flag = 1), count(*)) * 100, 2) as rejection_rate_pct
from base
group by lab_id, activity_date
