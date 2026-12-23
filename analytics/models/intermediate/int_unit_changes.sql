-- Each buy and sell as a change of units, counted in today's units:
-- one share before a 4-for-1 split is four shares now.
with trades as (
    select
        source_row,
        ticker,
        trade_day,
        case when action = 'buy' then units else -units end as units_changed
    from {{ ref('stg_transactions') }}
    where action in ('buy', 'sell')
),

later_splits as (
    select trades.source_row, product(splits.amount) as ratio
    from trades
    inner join {{ ref('stg_corporate_actions') }} as splits
        on splits.ticker = trades.ticker
        and splits.kind = 'split'
        and splits.day > trades.trade_day
    group by trades.source_row
)

select
    trades.source_row,
    trades.ticker,
    trades.trade_day,
    trades.units_changed,
    trades.units_changed * coalesce(later_splits.ratio, 1) as units_changed_today
from trades
left join later_splits using (source_row)
