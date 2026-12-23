with traded as (
    select
        ticker,
        arg_min(currency, source_row) filter (where action in ('buy', 'sell')) as currency,
        arg_max(instrument, source_row) as instrument
    from {{ ref('stg_transactions') }}
    group by ticker
),

held as (
    select
        ticker,
        arg_min(name, holding_no) as name,
        arg_min(isin, holding_no) as isin,
        arg_min(currency, holding_no) as currency,
        arg_min(instrument, holding_no) as instrument
    from {{ ref('stg_holdings') }}
    group by ticker
)

select
    ticker,
    coalesce(held.name, facts.name, ticker) as name,
    held.isin,
    coalesce(held.currency, traded.currency, 'EUR') as currency,
    coalesce(held.instrument, traded.instrument) as instrument,
    facts.sector,
    facts.country,
    held.ticker is not null as is_held
from held
full outer join traded using (ticker)
left join {{ ref('stg_security_facts') }} as facts using (ticker)
