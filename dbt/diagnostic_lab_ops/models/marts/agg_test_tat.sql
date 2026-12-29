{{ config(materialized='table',
          alias='agg_test_tat') }}

-- Aggregates test performance metrics by test_type_id and collection date.
-- TAT averages include all non-rejected released journeys; SLA breach rate excludes rejected samples.
with base as (
    select
        test_type_id,
        test_name,
        test_category,
        is_critical_test,
        collection_date as activity_date,
        sample_id,
        sample_status,
        total_tat_minutes,
        total_tat_hours,
        expected_tat_hours,
        rejection_flag,
        sla_breach_flag,
        expected_tat_overrun_flag,
        critical_delay_flag
    from {{ ref('fct_sample_journey') }}
)

select
    test_type_id,
    test_name,
    test_category,
    any_value(is_critical_test) as is_critical_test,
    activity_date,
    count(*) as total_samples,
    countif(sample_status in ('Completed', 'Delayed')) as released_samples,
    round(avg(total_tat_minutes), 2) as avg_total_tat_minutes,
    round(avg(total_tat_hours), 2) as avg_total_tat_hours,
    round(avg(expected_tat_hours * 60), 2) as avg_expected_tat_minutes,
    round(avg(expected_tat_hours), 2) as avg_expected_tat_hours,
    countif(rejection_flag = 1) as rejected_samples,
    round(safe_divide(countif(rejection_flag = 1), count(*)), 4) as rejection_rate,
    round(safe_divide(countif(rejection_flag = 1), count(*)) * 100, 2) as rejection_rate_pct,
    countif(sla_breach_flag = 1) as sla_breaches,
    round(safe_divide(countif(sla_breach_flag = 1), countif(rejection_flag = 0 and total_tat_minutes is not null)), 4) as sla_breach_rate,
    round(safe_divide(countif(sla_breach_flag = 1), countif(rejection_flag = 0 and total_tat_minutes is not null)) * 100, 2) as sla_breach_rate_pct,
    countif(expected_tat_overrun_flag = 1) as expected_tat_overruns,
    countif(critical_delay_flag = 1) as critical_delays
from base
group by test_type_id, test_name, test_category, activity_date
