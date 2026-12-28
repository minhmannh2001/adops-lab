"""Every supported ad platform. Adding one = write an adapter with platform, fetch_raw(account_id, day)
and normalize(pages), then register it here; the CLI, pipeline and warehouse need no change."""
from adops_ingest.google import GoogleAdapter
from adops_ingest.meta import MetaAdapter

ADAPTERS = {a.platform: a for a in (GoogleAdapter, MetaAdapter)}
