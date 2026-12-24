select
    cast(holding_no as integer) as holding_no,
    upper(trim(ticker)) as ticker,
    nullif(upper(trim(isin)), '') as isin,
    name,
    cast(units as double) as units,
    upper(trim(currency)) as currency,
    cast(cost_eur as double) as cost_eur,
    lower(trim(account)) as account,
    instrument,
    cast(nullif(manual_price_eur, '') as double) as manual_price_eur,
    cast(nullif(manual_price_day, '') as date) as manual_price_day
from {{ source('raw', 'holdings') }}
