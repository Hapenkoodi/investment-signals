-- Without this, an empty export would match empty models.
select 1 as problem
where (select count(*) from {{ source('raw', 'app_figures') }}) = 0
  and (select count(*) from {{ ref('stg_adjusted_prices') }}) > 0
