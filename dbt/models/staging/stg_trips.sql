-- Cleaned trips: keep plausible January 2024 rides only.
select
    vendor_id,
    pickup_at,
    dropoff_at,
    cast(pickup_at as date)                                  as pickup_date,
    passenger_count,
    trip_distance,
    rate_code_id,
    pickup_zone_id,
    dropoff_zone_id,
    payment_type,
    fare_amount,
    tip_amount,
    tolls_amount,
    congestion_surcharge,
    airport_fee,
    total_amount,
    date_diff('minute', pickup_at, dropoff_at)               as duration_minutes
from {{ source('raw', 'yellow_trips') }}
where total_amount > 0
  and trip_distance > 0
  and dropoff_at > pickup_at
  and date_diff('minute', pickup_at, dropoff_at) between 1 and 360
