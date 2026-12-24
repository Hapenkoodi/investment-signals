-- One day's return: the units of the evening before at today's close, plus their
-- dividends, against their value the evening before. Trades change the next day.
with dividends as (
    select today.ticker, today.day, sum(paid.amount) as amount
    from {{ ref('int_price_days') }} as today
    inner join {{ ref('stg_corporate_actions') }} as paid
        on paid.ticker = today.ticker
        and paid.kind = 'dividend'
        and paid.day > today.day_before
        and paid.day <= today.day
    group by today.ticker, today.day
),

held as (
    select
        today.day,
        today.day_before,
        before.value_eur as opened_eur,
        before.units * today.close_eur as closed_eur,
        before.units * today.eur_per_unit * coalesce(dividends.amount, 0) as dividends_eur
    from {{ ref('fct_holdings') }} as before
    inner join {{ ref('int_price_days') }} as today
        on today.ticker = before.ticker and today.day_before = before.day
    left join dividends on dividends.ticker = today.ticker and dividends.day = today.day
    where before.value_eur is not null and today.close_eur is not null
)

select
    day,
    day_before,
    count(*) as holdings,
    sum(opened_eur) as opened_eur,
    sum(closed_eur) as closed_eur,
    sum(dividends_eur) as dividends_eur,
    (sum(closed_eur) + sum(dividends_eur)) / sum(opened_eur) - 1 as total_return,
    sum(closed_eur) / sum(opened_eur) - 1 as price_return
from held
group by day, day_before
having sum(opened_eur) > 0
