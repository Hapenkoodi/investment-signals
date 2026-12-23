-- change: the units held now, valued on the first and the last day, cash included.
-- total_return: the daily returns of what was really held, multiplied together.
with series as (
    select * from {{ ref('int_valued_series') }}
),

change_starts as (
    select
        periods.period,
        case
            when periods.days is null then date_trunc('year', latest.day)
            else latest.day - cast(periods.days as integer)
        end as wanted
    from {{ ref('periods') }} as periods
    cross join (select max(day) as day from series where kind = 'price') as latest
),

-- The last value before the wanted day opens a series. The latest opening is the first day.
openings as (
    select period, max(opening) as day
    from (
        select
            starts.period,
            coalesce(
                max(series.day) filter (where series.day < starts.wanted), min(series.day)
            ) as opening
        from change_starts as starts
        cross join series
        group by starts.period, series.kind, series.code
    )
    group by period
),

opening_values as (
    select
        openings.period,
        openings.day,
        series.kind,
        series.code,
        arg_max(series.value, series.day) as value
    from openings
    inner join series on series.day <= openings.day
    group by all
),

opening_totals as (
    select
        openings.period,
        openings.day,
        sum(
            case
                when holdings.is_manual_price then holdings.value_eur
                else holdings.units * prices.value * coalesce(rates.value, 1)
            end
        ) as value_eur
    from openings
    cross join {{ ref('fct_current_holdings') }} as holdings
    inner join {{ ref('stg_holdings') }} as named using (holding_no)
    left join opening_values as prices
        on prices.period = openings.period
        and prices.kind = 'price'
        and prices.code = holdings.ticker
    left join opening_values as rates
        on rates.period = openings.period
        and rates.kind = 'rate'
        and rates.code = named.currency
    group by openings.period, openings.day
),

now as (
    select
        (select sum(value_eur) from {{ ref('fct_current_holdings') }}) as holdings_eur,
        (select sum(cast(cash_eur as double)) from {{ source('raw', 'cash') }}) as cash_eur
),

changes as (
    select
        opening_totals.period,
        opening_totals.day as change_from,
        (now.holdings_eur + now.cash_eur)
            / nullif(opening_totals.value_eur + now.cash_eur, 0) - 1 as change
    from opening_totals
    cross join now
),

return_starts as (
    select
        periods.period,
        coalesce(
            max(days.day) filter (
                where days.day <= case
                    when periods.days is null then date_trunc('year', days.latest)
                    else days.latest - cast(periods.days as integer)
                end
            ),
            min(days.day)
        ) as day
    from {{ ref('periods') }} as periods
    cross join (
        select day, max(day) over () as latest
        from (select distinct day from {{ ref('int_price_days') }})
    ) as days
    group by periods.period
),

returns as (
    select
        starts.period,
        min(days.day_before) as return_from,
        product(1 + days.total_return) - 1 as total_return,
        product(1 + days.price_return) - 1 as price_return
    from return_starts as starts
    inner join {{ ref('fct_portfolio_days') }} as days on days.day > starts.day
    group by starts.period
)

select
    periods.period,
    changes.change_from,
    changes.change,
    returns.return_from,
    returns.total_return,
    returns.price_return
from {{ ref('periods') }} as periods
left join changes using (period)
left join returns using (period)
