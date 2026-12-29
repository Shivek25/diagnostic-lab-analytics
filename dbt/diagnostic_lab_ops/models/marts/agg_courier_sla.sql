{{ config(materialized='table',
          alias='agg_courier_sla') }}

-- Aggregates courier logistics performance metrics by courier_id and pickup date.
-- Delay rate and on-time rate are measured strictly against courier SLA (courier_delay_flag).
with base as (
    select
        courier_id,
        courier_name,
        courier_sla_hours,
        date(pickup_time) as activity_date,
        sample_id,
        transit_minutes,
        courier_transit_hours,
        pickup_delay_minutes,
        pickup_delay_flag,
        distance_km,
        courier_delay_flag
    from {{ ref('fct_sample_journey') }}
    where courier_id is not null
)

select
    courier_id,
    any_value(courier_name) as courier_name,
    any_value(courier_sla_hours) as courier_sla_hours,
    activity_date,
    count(*) as total_deliveries,
    count(transit_minutes) as evaluated_deliveries,
    round(avg(transit_minutes), 2) as avg_transit_minutes,
    round(avg(courier_transit_hours), 2) as avg_transit_hours,
    round(avg(pickup_delay_minutes), 2) as avg_pickup_delay_minutes,
    round(avg(distance_km), 2) as avg_distance_km,
    countif(pickup_delay_flag = 1) as pickup_delayed_deliveries,
    countif(courier_delay_flag = 1) as delayed_deliveries,
    round(safe_divide(countif(courier_delay_flag = 1), count(transit_minutes)), 4) as delay_rate,
    round(safe_divide(countif(courier_delay_flag = 1), count(transit_minutes)) * 100, 2) as delay_rate_pct,
    round(safe_divide(countif(courier_delay_flag = 0 and transit_minutes is not null), count(transit_minutes)), 4) as on_time_rate,
    round(safe_divide(countif(courier_delay_flag = 0 and transit_minutes is not null), count(transit_minutes)) * 100, 2) as on_time_rate_pct
from base
group by courier_id, activity_date
