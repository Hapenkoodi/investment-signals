select
    source_row as dividend_id,
    trade_day as day,
    ticker,
    account,
    currency,
    eur_per_unit,
    gross_amount * eur_per_unit as gross_eur,
    withholding_tax * eur_per_unit as withheld_eur,
    (gross_amount - withholding_tax) * eur_per_unit as net_eur
from {{ ref('stg_transactions') }}
where action = 'dividend'
