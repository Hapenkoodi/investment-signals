select ticker, day from {{ ref('fct_holdings') }} group by ticker, day having count(*) > 1
