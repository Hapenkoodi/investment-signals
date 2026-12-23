select
    upper(trim(currency)) as currency,
    cast(day as date) as day,
    cast(eur_per_unit as double) as eur_per_unit
from {{ source('raw', 'fx_rates') }}
