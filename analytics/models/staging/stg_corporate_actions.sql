select
    upper(trim(ticker)) as ticker,
    cast(day as date) as day,
    kind,
    cast(amount as double) as amount
from {{ source('raw', 'corporate_actions') }}
