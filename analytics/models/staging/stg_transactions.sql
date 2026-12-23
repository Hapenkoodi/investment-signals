select
    cast(source_row as integer) as source_row,
    cast(trade_date as date) as trade_day,
    lower(trim(account)) as account,
    upper(trim(ticker)) as ticker,
    action,
    cast(quantity as double) as units,
    cast(unit_price as double) as unit_price,
    cast(gross_amount as double) as gross_amount,
    upper(trim(currency)) as currency,
    cast(fee as double) as fee,
    cast(fx_rate_to_eur as double) as eur_per_unit,
    cast(withholding_tax as double) as withholding_tax,
    instrument
from {{ source('raw', 'transactions') }}
