-- One row per load (several versions of the same ad-day can exist). Names only, no logic.
select
    platform,
    account_id,
    campaign_id,
    ad_id,
    day,
    impressions,
    clicks,
    cost_jpy    as cost,
    conversions as cv,
    loaded_at
from {{ source('raw', 'ad_stats_daily') }}
