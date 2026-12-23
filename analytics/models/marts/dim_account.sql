with named as (
    select account from {{ ref('stg_transactions') }}
    union
    select account from {{ ref('stg_holdings') }}
)

select
    account,
    case
        when replace(replace(replace(replace(replace(
            account, 'ä', 'a'), 'ö', 'o'), 'å', 'a'), '-', ''), ' ', '')
            in ('osakesaastotili', 'osas', 'equitysavingsaccount')
            then 'Equity savings account'
        else 'Book-entry account'
    end as account_type
from named
