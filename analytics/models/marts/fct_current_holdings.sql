-- All holdings are valued on one day: the last one that every price and rate reaches.
with valued as (
    select min(last_day) as day
    from (
        select max(day) as last_day from {{ ref('int_valued_series') }} group by kind, code
    )
),

latest as (
    select series.kind, series.code, arg_max(series.value, series.day) as value
    from {{ ref('int_valued_series') }} as series
    cross join valued
    where series.day <= valued.day
    group by series.kind, series.code
),

priced as (
    select
        holdings.*,
        coalesce(valued.day, holdings.manual_price_day) as day,
        prices.value is null as is_manual_price,
        case
            when prices.value is not null
                then prices.value * case when holdings.currency = 'EUR' then 1 else rates.value end
            -- A price that has no rate yet is not replaced by a manual one.
            when holdings.ticker not in (select ticker from {{ ref('stg_adjusted_prices') }})
                then holdings.manual_price_eur
        end as price_eur
    from {{ ref('stg_holdings') }} as holdings
    cross join valued
    left join latest as prices on prices.kind = 'price' and prices.code = holdings.ticker
    left join latest as rates on rates.kind = 'rate' and rates.code = holdings.currency
)

select
    holding_no,
    row_number() over (order by holding_no) as priced_no,
    day,
    ticker,
    account,
    units,
    price_eur,
    is_manual_price,
    units * price_eur as value_eur,
    cost_eur,
    units * price_eur - cost_eur as gain_eur
from priced
where price_eur is not null
