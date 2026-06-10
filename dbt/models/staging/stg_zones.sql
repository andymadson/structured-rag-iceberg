select
    location_id,
    borough,
    zone,
    service_zone
from {{ source('raw', 'taxi_zones') }}
-- 264/265 are the TLC "Unknown"/"N/A" placeholders; the docs promise real
-- zones only, and agents.dbt_column repeats that promise to the agent
where location_id between 1 and 263
