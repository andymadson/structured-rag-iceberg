select
    c.complaint_id,
    c.created_at,
    c.created_date,
    c.zone_id,
    z.zone,
    z.borough,
    c.channel,
    c.category,
    c.complaint_text,
    c.status,
    c.refund_amount
from {{ ref('stg_complaints') }} c
left join {{ ref('stg_zones') }} z on c.zone_id = z.location_id
