select
    fiscal_year,
    year,
    month,
    year_month,
    prefecture_code,
    prefecture,
    city_and_county,
    extra_high_and_high_demand_mwh,
    low_demand_mwh,
    total_demand_mwh,
    published_as_of
from {{ ref('stg_power_demand_municipality') }}
