-- CPA per account, campaign and day. CPA = sum(cost) / sum(cv), never an average of ad CPAs.
-- No conversions means CPA is unknown (NULL), not 0.
select
    platform,
    account_id,
    campaign_id,
    day,
    sum(impressions) as impressions,
    sum(clicks)      as clicks,
    sum(cost)        as cost,
    sum(cv)          as cv,
    -- ClickHouse: `cost` and `cv` here are the aliases above (the sums); sum(cv) again would nest aggregates.
    if(cv = 0, null, cost / cv) as cpa
from {{ ref('fct_ad_daily') }}
group by platform, account_id, campaign_id, day
