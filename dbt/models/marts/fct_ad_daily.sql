-- One row per (platform, account, ad, day): the latest load wins, so late conversions overwrite old counts.
-- ponytail: full rebuild each run (~3k rows); switch to incremental when it gets slow.
select platform, account_id, campaign_id, ad_id, day, impressions, clicks, cost, cv, loaded_at
from {{ ref('stg_ad_stats') }}
order by loaded_at desc
limit 1 by platform, account_id, ad_id, day
