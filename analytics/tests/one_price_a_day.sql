select ticker, day from {{ ref('stg_prices') }} group by ticker, day having count(*) > 1
