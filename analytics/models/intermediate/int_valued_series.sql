-- What values the current holdings: the adjusted closes and the rates of their currencies.
with held as (
    select distinct holdings.ticker, holdings.currency
    from {{ ref('stg_holdings') }} as holdings
    where holdings.ticker in (select ticker from {{ ref('stg_adjusted_prices') }})
      and (
        holdings.currency = 'EUR'
        or holdings.currency in (select currency from {{ ref('stg_fx_rates') }})
      )
)

select 'price' as kind, prices.ticker as code, prices.day, prices.close as value
from {{ ref('stg_adjusted_prices') }} as prices
where prices.ticker in (select ticker from held)
union all
select 'rate' as kind, rates.currency as code, rates.day, rates.eur_per_unit as value
from {{ ref('stg_fx_rates') }} as rates
where rates.currency in (select currency from held where currency <> 'EUR')
