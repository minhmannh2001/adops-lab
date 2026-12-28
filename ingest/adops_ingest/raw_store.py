"""Raw API responses in S3. One object per fetch, never overwritten, so any day can be re-parsed."""
import json
import uuid
from datetime import date, datetime, timezone

from opentelemetry import trace

tracer = trace.get_tracer(__name__)


class RawStore:
    def __init__(self, s3, bucket: str):
        self.s3, self.bucket = s3, bucket

    def put(self, platform: str, account_id: str, day: date, pages: list[dict]) -> str:
        run = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
        key = f"{platform}/acc={account_id}/date={day.isoformat()}/run={run}.json"
        with tracer.start_as_current_span("s3 put", attributes={"s3.bucket": self.bucket, "s3.key": key}):
            self.s3.put_object(Bucket=self.bucket, Key=key, Body=json.dumps(pages).encode(),
                               ContentType="application/json")
        return key

    def get(self, key: str) -> list[dict]:
        with tracer.start_as_current_span("s3 get", attributes={"s3.bucket": self.bucket, "s3.key": key}):
            return json.loads(self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read())
