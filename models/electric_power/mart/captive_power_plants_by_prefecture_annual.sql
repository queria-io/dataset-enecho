select
    fiscal_year,
    prefecture_code,
    prefecture,
    power_source_group,
    power_source_name,
    is_reference,
    plant_count
from {{ ref('stg_power_captive_halfyear_plants') }}
