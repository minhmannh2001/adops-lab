---
id: 3
title: Tracer lấy dữ liệu Google từ API đến ClickHouse, có trace
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 17, 22–26, 76, 77, 79)

## What to build
Lát mỏng nhất đi qua toàn bộ pipeline lấy dữ liệu. Một lệnh CLI chạy cho một account và một ngày:
- Adapter Google gọi fake-ads, lấy đủ mọi trang.
- Ghi raw JSON vào S3 (SeaweedFS, bucket `raw`) theo partition nền tảng, account, ngày và lần chạy. Không ghi đè file cũ.
- Chuẩn hoá về bản ghi số liệu ngày: tiền là số nguyên yên, CV là số thực.
- Upsert vào bảng ClickHouse `ReplacingMergeTree`, khoá theo (nền tảng, ad, ngày).

Đồng thời tạo telemetry helper dùng chung: OTel SDK với exporter OTLP, auto-instrumentation cho httpx, span thủ công cho ClickHouse, log JSON có `trace_id`.

## Acceptance criteria
- [x] Chạy CLI hai lần cho cùng một ngày: số dòng (đọc với FINAL) không đổi.
- [x] `cost_micros` được đổi đúng sang yên số nguyên.
- [x] Mỗi lần chạy sinh ra một file raw mới trong S3.
- [x] Grafana/Tempo hiện một trace có span gọi fake-ads và span ghi ClickHouse.
- [x] Mỗi dòng log là JSON và có `trace_id` khớp với trace.
- [x] Có integration test cho loader: nạp hai lần không sinh dòng trùng.
- [x] Có unit test cho phần chuẩn hoá của adapter Google.

## Blocked by
- #2

## Kết quả (27/12/2026)

Làm theo TDD: 5 test (3 unit, 2 integration), đều pass. Code nằm ở `ingest/` (package `adops_ingest`).

**Giao diện:**
- `GoogleAdapter(http, base_url, page_size).fetch_raw(account_id, day)` trả về các page.
- `GoogleAdapter.normalize(pages)` trả về `DailyAdStat`.
- `RawStore(s3, bucket).put(...)` trả về key của file raw.
- `Warehouse(ch, db)` có `create_schema`, `upsert`, `count`, `total_cost_jpy`.
- `ingest(account_id, day, adapter=, raw=, wh=)`.
- `setup_telemetry(service, otlp_endpoint, log_stream)`.
- CLI: `python -m adops_ingest google <id> <ngày>`.

**Quyết định trong lúc làm:**
- Test adapter gọi app fake-ads thật bên trong cùng tiến trình, qua `TestClient`, không mock. Thư mục `fake-ads` được thêm vào `pythonpath` của pytest.
- Mỗi page raw được gắn thêm `account_id`, vì các dòng trong response của Google không chứa customer id.
- Ghi raw **trước** rồi mới parse. Nếu parse lỗi thì vẫn còn file raw để sửa và parse lại (#16).
- Mỗi integration test dùng một database ClickHouse và một bucket S3 riêng, xoá đi sau khi chạy xong.
- Thư viện `clickhouse-connect` và boto3 không được instrument tự động, nên span `clickhouse insert` và `s3 put` được tạo thủ công.
- Log hiện ghi JSON ra stderr. **Chưa đẩy log vào Loki:** Python SDK cho phần OTLP logs vẫn đang thử nghiệm. Khi cần thì làm ở #17.

**Kiểm tra tính hiệu quả của test (mutation check):**
- Bỏ `FINAL` khỏi câu truy vấn: test idempotency fail (36 ≠ 18).
- Dùng key raw cố định: lúc đầu test **không** fail. Test đã được siết lại bằng `first != second`, sau đó mới fail đúng như mong đợi.

**Chạy thật trên compose:**
- Chạy CLI 2 lần: đọc với `FINAL` ra 18 dòng, chi phí 883,022 yên. Bảng thật có 36 bản ghi chờ merge.
- Tempo hiện trace `ingest` (144 ms) với các span con: `POST` tới fake-ads (98 ms), `s3 put` (26 ms), `clickhouse insert` (19 ms).
