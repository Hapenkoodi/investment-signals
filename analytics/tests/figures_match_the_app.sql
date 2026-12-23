-- The models are written in SQL and the app in Python. Both must give the same figures.
with models as (
    select 'holding_value' as figure, cast(priced_no as varchar) as item, value_eur as value
    from {{ ref('fct_current_holdings') }}
    union all
    select 'total_value', '', sum(value_eur) + (
        select sum(cast(cash_eur as double)) from {{ source('raw', 'cash') }}
    )
    from {{ ref('fct_current_holdings') }}
    having count(*) > 0
    union all
    select 'unrealised_gain', '', sum(gain_eur)
    from {{ ref('fct_current_holdings') }}
    having count(*) > 0
    union all
    select 'change', period, change
    from {{ ref('fct_period_returns') }}
    where change is not null
    union all
    select 'total_return', period, total_return
    from {{ ref('fct_period_returns') }}
    where total_return is not null
    union all
    select 'price_return', period, price_return
    from {{ ref('fct_period_returns') }}
    where total_return is not null
),

app as (
    select figure, coalesce(item, '') as item, cast(value as double) as value
    from {{ source('raw', 'app_figures') }}
)

select
    figure,
    item,
    models.value as model_value,
    app.value as app_value
from models
full outer join app using (figure, item)
where models.value is null
   or app.value is null
   or abs(models.value - app.value) > 0.000001 * greatest(1, abs(app.value))
