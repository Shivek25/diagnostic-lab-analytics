{{ config(materialized='table',
          alias='fct_sample_journey') }}

-- Core sample-level operational fact table (1 row per sample_id).
-- All durations, status rules, and SLA flags match utils/data_loader.py and utils/metrics.py 1:1.
with manifest as (
    select
        sample_id,
        patient_id_hash,
        test_type_id,
        lab_id as manifest_lab_id,
        city,
        zone_id,
        sample_collected_at,
        promised_tat_hours,
        priority_flag
    from {{ ref('stg_sample_manifest') }}
),

courier_events_agg as (
    select
        sample_id,
        any_value(courier_id) as courier_id,
        min(case when event_type = 'PickedUp' then event_time end) as pickup_time,
        min(case when event_type = 'Delivered' then event_time end) as delivery_time,
        -- Filter strictly to Delivered events; PickedUp rows store pickup wait in transit_minutes.
        max(case when event_type = 'Delivered' then distance_km end) as distance_km,
        max(case when event_type = 'Delivered' then transit_minutes end) as reported_transit_minutes,
        max(case when event_type = 'Delivered' then status end) as courier_delivery_status
    from {{ ref('stg_courier_events') }}
    group by sample_id
),

courier_dim as (
    select
        courier_id,
        courier_name,
        courier_type,
        sla_hours as courier_sla_hours
    from {{ ref('stg_dim_courier') }}
),

lab_dim as (
    select
        lab_id,
        lab_name,
        lab_type,
        city as lab_city,
        capacity_per_day
    from {{ ref('stg_dim_lab') }}
),

lab_process as (
    select
        sample_id,
        lab_id as process_lab_id,
        lab_received_at,
        test_started_at,
        test_completed_at,
        report_released_at,
        result_status,
        rejection_reason
    from {{ ref('stg_lab_processing') }}
),

test_dim as (
    select
        test_type_id,
        test_name,
        test_category,
        sample_type,
        expected_tat_hours,
        cost,
        is_critical_test
    from {{ ref('stg_dim_test_type') }}
),

base_joined as (
    select
        m.sample_id,
        m.patient_id_hash,
        m.test_type_id,
        t.test_name,
        t.test_category,
        t.sample_type,
        t.expected_tat_hours,
        t.cost,
        t.is_critical_test,

        m.manifest_lab_id as lab_id,
        ld.lab_name,
        ld.lab_type,
        coalesce(ld.lab_city, m.city) as city,
        ld.capacity_per_day,
        m.zone_id,
        m.sample_collected_at,
        date(m.sample_collected_at) as collection_date,
        m.promised_tat_hours,
        m.priority_flag,

        c.courier_id,
        cd.courier_name,
        cd.courier_type,
        cd.courier_sla_hours,
        c.pickup_time,
        c.delivery_time,
        c.distance_km,
        c.courier_delivery_status,

        l.lab_received_at,
        l.test_started_at,
        l.test_completed_at,
        l.report_released_at,
        l.result_status,
        l.rejection_reason,

        -- Exact seconds-based durations (avoids integer-minute truncation drift)
        case
            when c.pickup_time is not null and m.sample_collected_at is not null
            then timestamp_diff(c.pickup_time, m.sample_collected_at, second) / 60.0
            else null
        end as pickup_delay_minutes,

        case
            when c.delivery_time is not null and c.pickup_time is not null
            then timestamp_diff(c.delivery_time, c.pickup_time, second) / 60.0
            else c.reported_transit_minutes
        end as transit_minutes,

        case
            when c.delivery_time is not null and c.pickup_time is not null
            then timestamp_diff(c.delivery_time, c.pickup_time, second) / 3600.0
            else null
        end as courier_transit_hours,

        case
            when l.lab_received_at is not null and c.delivery_time is not null
            then timestamp_diff(l.lab_received_at, c.delivery_time, second) / 60.0
            else null
        end as delivery_to_lab_minutes,

        case
            when coalesce(l.result_status, '') != 'Rejected'
             and l.test_completed_at is not null
             and l.lab_received_at is not null
            then timestamp_diff(l.test_completed_at, l.lab_received_at, second) / 60.0
            else null
        end as lab_processing_minutes,

        case
            when coalesce(l.result_status, '') != 'Rejected'
             and l.test_completed_at is not null
             and l.lab_received_at is not null
            then timestamp_diff(l.test_completed_at, l.lab_received_at, second) / 3600.0
            else null
        end as lab_processing_hours,

        case
            when coalesce(l.result_status, '') != 'Rejected'
             and l.test_completed_at is not null
             and l.test_started_at is not null
            then timestamp_diff(l.test_completed_at, l.test_started_at, second) / 60.0
            else null
        end as test_processing_minutes,

        case
            when coalesce(l.result_status, '') != 'Rejected'
             and l.report_released_at is not null
             and m.sample_collected_at is not null
            then timestamp_diff(l.report_released_at, m.sample_collected_at, second) / 60.0
            else null
        end as total_tat_minutes,

        case
            when coalesce(l.result_status, '') != 'Rejected'
             and l.report_released_at is not null
             and m.sample_collected_at is not null
            then timestamp_diff(l.report_released_at, m.sample_collected_at, second) / 3600.0
            else null
        end as total_tat_hours
    from manifest m
    left join courier_events_agg c
        on m.sample_id = c.sample_id
    left join courier_dim cd
        on c.courier_id = cd.courier_id
    left join lab_dim ld
        on m.manifest_lab_id = ld.lab_id
    left join lab_process l
        on m.sample_id = l.sample_id
    left join test_dim t
        on m.test_type_id = t.test_type_id
),

flagged as (
    select
        *,
        case
            when result_status = 'Rejected' then 1
            else 0
        end as rejection_flag,

        case
            when pickup_delay_minutes is not null
             and pickup_delay_minutes > {{ var('pickup_sla_minutes', 60) }}
            then 1
            else 0
        end as pickup_delay_flag,

        case
            when courier_transit_hours is not null
             and courier_sla_hours is not null
             and courier_transit_hours > courier_sla_hours
            then 1
            else 0
        end as courier_delay_flag,

        -- SLA Breach: non-rejected sample whose actual total TAT exceeded promised TAT
        case
            when coalesce(result_status, '') != 'Rejected'
             and total_tat_hours is not null
             and promised_tat_hours is not null
             and total_tat_hours > promised_tat_hours
            then 1
            else 0
        end as sla_breach_flag,

        -- Expected TAT Overrun: non-rejected sample whose actual total TAT exceeded test benchmark TAT
        case
            when coalesce(result_status, '') != 'Rejected'
             and total_tat_hours is not null
             and expected_tat_hours is not null
             and total_tat_hours > expected_tat_hours
            then 1
            else 0
        end as expected_tat_overrun_flag,

        -- Critical Delay: non-rejected sample exceeding 2x expected test TAT
        case
            when coalesce(result_status, '') != 'Rejected'
             and total_tat_hours is not null
             and expected_tat_hours is not null
             and total_tat_hours > ({{ var('critical_tat_multiplier', 2.0) }} * expected_tat_hours)
            then 1
            else 0
        end as critical_delay_flag
    from base_joined
)

select
    *,
    case
        when rejection_flag = 1 then 'Rejected'
        when result_status = 'Delayed' or sla_breach_flag = 1 then 'Delayed'
        when report_released_at is not null then 'Completed'
        else 'In Progress'
    end as sample_status
from flagged
