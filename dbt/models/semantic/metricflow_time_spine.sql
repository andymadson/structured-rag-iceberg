-- Day-grain time spine required by MetricFlow for metric_time grouping.
select cast(range as date) as date_day
from range(date '2023-12-01', date '2024-03-01', interval 1 day)
