-- One row per (pickup_date, pickup zone): the governed rollup agents should
-- prefer over re-aggregating 2.9M raw trips.
with trips as (
    select
        pickup_date,
        pickup_zone_id              as zone_id,
        pickup_zone                 as zone,
        pickup_borough              as borough,
        count(*)                    as trip_count,
        sum(total_amount)           as revenue,
        avg(total_amount)           as avg_total_amount,
        avg(trip_distance)          as avg_trip_distance,
        avg(duration_minutes)       as avg_duration_minutes,
        sum(tip_amount) / nullif(sum(fare_amount), 0) as tip_rate
    from {{ ref('fct_trips') }}
    group by 1, 2, 3, 4
),

complaints as (
    select
        created_date  as pickup_date,
        zone_id,
        count(*)      as complaint_count,
        sum(refund_amount) as refunds_paid
    from {{ ref('fct_complaints') }}
    group by 1, 2
)

select
    t.pickup_date,
    t.zone_id,
    t.zone,
    t.borough,
    t.trip_count,
    t.revenue,
    t.avg_total_amount,
    t.avg_trip_distance,
    t.avg_duration_minutes,
    t.tip_rate,
    coalesce(c.complaint_count, 0) as complaint_count,
    coalesce(c.refunds_paid, 0)    as refunds_paid
from trips t
left join complaints c
    on t.pickup_date = c.pickup_date
   and t.zone_id = c.zone_id
