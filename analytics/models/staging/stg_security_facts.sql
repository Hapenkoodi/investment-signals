select
    upper(trim(ticker)) as ticker,
    nullif(trim(name), '') as name,
    nullif(nullif(trim(sector), ''), 'Unknown') as sector,
    nullif(trim(country), '') as country
from {{ source('raw', 'security_facts') }}
