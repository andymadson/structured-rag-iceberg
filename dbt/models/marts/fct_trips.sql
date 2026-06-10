select
    t.vendor_id,
    t.pickup_at,
    t.dropoff_at,
    t.pickup_date,
    t.passenger_count,
    t.trip_distance,
    t.rate_code_id,
    t.pickup_zone_id,
    pz.zone                                   as pickup_zone,
    pz.borough                                as pickup_borough,
    t.dropoff_zone_id,
    dz.zone                                   as dropoff_zone,
    dz.borough                                as dropoff_borough,
    t.payment_type,
    case t.payment_type
        when 1 then 'credit_card'
        when 2 then 'cash'
        when 3 then 'no_charge'
        when 4 then 'dispute'
        else 'unknown'
    end                                       as payment_method,
    t.fare_amount,
    t.tip_amount,
    t.tolls_amount,
    t.congestion_surcharge,
    t.airport_fee,
    t.total_amount,
    t.duration_minutes
from {{ ref('stg_trips') }} t
left join {{ ref('stg_zones') }} pz on t.pickup_zone_id = pz.location_id
left join {{ ref('stg_zones') }} dz on t.dropoff_zone_id = dz.location_id
