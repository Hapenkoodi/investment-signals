-- Every security with a price history on every day that any of them has a close.
-- A missing close or rate is the last known one.
with priced as (
    select security.ticker, security.currency
    from {{ ref('dim_security') }} as security
    where security.ticker in (select ticker from {{ ref('stg_prices') }})
      and (
        security.currency = 'EUR'
        or security.currency in (select currency from {{ ref('stg_fx_rates') }})
      )
),

days as (
    select distinct prices.day
    from {{ ref('stg_prices') }} as prices
    inner join priced using (ticker)
),

sequence as (
    select day, lag(day) over (order by day) as day_before from days
)

select
    priced.ticker,
    priced.currency,
    sequence.day,
    sequence.day_before,
    prices.close,
    case when priced.currency = 'EUR' then 1.0 else rates.eur_per_unit end as eur_per_unit,
    prices.close
        * case when priced.currency = 'EUR' then 1.0 else rates.eur_per_unit end as close_eur
from priced
cross join sequence
asof left join {{ ref('stg_prices') }} as prices
    on prices.ticker = priced.ticker and prices.day <= sequence.day
asof left join {{ ref('stg_fx_rates') }} as rates
    on rates.currency = priced.currency and rates.day <= sequence.day
