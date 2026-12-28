-- A click needs an impression first: clicks > impressions means the source sent garbage.
select * from {{ ref('fct_ad_daily') }} where clicks > impressions
