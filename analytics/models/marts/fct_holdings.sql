-- Units are counted back from what is held now, by undoing the later trades.
with held as (
    select ticker, sum(units) as units from {{ ref('stg_holdings') }} group by ticker
),

undone as (
    select prices.ticker, prices.day, sum(changes.units_changed_today) as units
    from {{ ref('int_price_days') }} as prices
    inner join {{ ref('int_unit_changes') }} as changes
        on changes.ticker = prices.ticker and changes.trade_day > prices.day
    group by prices.ticker, prices.day
),

units as (
    select prices.*, coalesce(held.units, 0) - coalesce(undone.units, 0) as units
    from {{ ref('int_price_days') }} as prices
    left join held using (ticker)
    left join undone on undone.ticker = prices.ticker and undone.day = prices.day
)

select
    day,
    ticker,
    units,
    close,
    currency,
    eur_per_unit,
    close_eur,
    units * close_eur as value_eur
from units
-- Less than this is a rounding remainder, not a position.
where units >= 0.000001
