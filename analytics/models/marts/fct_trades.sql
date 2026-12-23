select
    trades.source_row as trade_id,
    trades.trade_day as day,
    trades.ticker,
    trades.account,
    trades.action,
    trades.units,
    changes.units_changed_today,
    trades.unit_price,
    trades.currency,
    trades.eur_per_unit,
    trades.units * trades.unit_price * trades.eur_per_unit as value_eur,
    trades.fee * trades.eur_per_unit as fee_eur
from {{ ref('stg_transactions') }} as trades
inner join {{ ref('int_unit_changes') }} as changes using (source_row)
