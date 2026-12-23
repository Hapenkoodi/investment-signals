with used as (
    select trade_day as day from {{ ref('stg_transactions') }}
    union
    select day from {{ ref('stg_prices') }}
),

calendar as (
    select cast(unnest(generate_series(min(day), max(day), interval 1 day)) as date) as day
    from used
)

select
    day,
    year(day) as year,
    quarter(day) as quarter,
    month(day) as month,
    isodow(day) as weekday,
    day in (select day from {{ ref('stg_prices') }}) as has_prices
from calendar
