select
    upper(trim(ticker)) as ticker,
    cast(day as date) as day,
    cast(close as double) as close
from {{ source('raw', 'adjusted_prices') }}
