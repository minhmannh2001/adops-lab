select * from {{ ref('fct_ad_daily') }} where cost < 0
