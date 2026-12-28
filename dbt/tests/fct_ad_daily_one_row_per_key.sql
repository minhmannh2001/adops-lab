-- Fails with every (platform, account, ad, day) that appears more than once.
select platform, account_id, ad_id, day, count() as n
from {{ ref('fct_ad_daily') }}
group by platform, account_id, ad_id, day
having n > 1
