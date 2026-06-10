select
    complaint_id,
    created_at,
    cast(created_at as date) as created_date,
    zone_id,
    channel,
    category,
    complaint_text,
    status,
    refund_amount
from {{ source('raw', 'complaints') }}
