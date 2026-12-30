# Ad Ops Lab: các quyết định đã chốt (26/12/2026)

**Mục đích:** có kiến thức nền về vận hành quảng cáo (ad ops). Ba trọng tâm là use case, thiết kế hệ thống và tool. Trace là phần thêm để học, không phải trọng tâm.

## Phạm vi

| Use case | Nội dung |
|---|---|
| UC1 | Lấy số liệu hằng ngày từ Google và Meta (dùng server giả) |
| UC2 | Dashboard CPA theo account, campaign và ngày |
| UC3 | Rule tự động (tạm dừng ad, đổi ngân sách) có guardrail và nút Approve |
| UC4 | Cập nhật chuyển đổi đến muộn: lấy lại cửa sổ 28 ngày của Meta |

Ngoài phạm vi:
- UC5 (multi-tenant, đăng nhập): chỉ thêm cột `tenant_id`.
- UC6 (AI giải thích CPA): làm sau M5 nếu còn hứng.

## Stack

Toàn bộ code viết bằng Python, chạy local bằng `docker compose`, không dùng cloud.

| Phần | Tool |
|---|---|
| Server giả của nền tảng quảng cáo | `fake-ads`, viết bằng FastAPI |
| Lên lịch chạy job, backfill | Airflow |
| Lưu kết quả API gốc (raw) | SeaweedFS, tương thích S3 (ban đầu định dùng MinIO, nhưng MinIO đã gỡ image vào năm 2025) |
| Warehouse | ClickHouse, bảng `ReplacingMergeTree` |
| Biến đổi dữ liệu | dbt-clickhouse |
| Dữ liệu ứng dụng | Postgres |
| API và giao diện | FastAPI, React (Vite) |
| Trace, log, metric | OpenTelemetry, `grafana/otel-lgtm` |

## Quyết định chính

1. **Server giả `fake-ads` giống thật ở mức vừa phải:**
   - Phía Google: trả tiền theo đơn vị `cost_micros` và phân trang bằng `page_token`.
   - Phía Meta: report chạy bất đồng bộ (async) và trả số chuyển đổi trong `actions[]`.
   - Có lỗi 429 kèm header quota, và lỗi 500 với tỉ lệ đặt bằng `FAIL_RATE`.
   - Số CV của ngày cũ tăng dần trong 28 ngày.
   - Dữ liệu sinh theo seed, và giữ đúng logic số liệu (click luôn ≤ impression).
2. **Adapter tự viết, không dùng dlt.** Upsert idempotent, retry có backoff và token bucket đều tự cài.
3. **Phân lớp dữ liệu:**
   - File raw lưu ở `raw/{platform}/acc=/date=/run=`.
   - Dữ liệu nạp vào bảng ClickHouse khoá theo (ad, ngày).
   - dbt có ba lớp: `stg`, `fct_ad_daily`, `mart_cpa_by_campaign`.
4. **DAG chạy theo thứ tự** `fetch_raw → load_clickhouse → dbt run → dbt test → evaluate_rules`. Nếu `dbt test` fail thì rule không được chạy.
5. **Rule:**
   - Lưu dạng JSON trong Postgres và không dùng `eval`.
   - Đọc số liệu từ ClickHouse `fct_ad_daily` (theo ad; mart chỉ có campaign). *(chốt ở #11)*
   - Package riêng `rules/` (`adops_rules`): engine thuần + store Postgres (psycopg 3, migration SQL đánh số chạy bởi service compose `migrate` một lần, không ORM). *(chốt ở #11)*
   - Trạng thái/ngân sách hiện tại của ad lấy từ fake-ads `GET /_state/ads` (ngân sách gắn theo ad cho đơn giản). *(chốt ở #11)*
   - Ghi đề xuất vào bảng `actions` với trạng thái PROPOSED.
   - Rule có `auto=true` thì tự chuyển sang APPROVED; rule còn lại phải được duyệt trên UI.
   - Audit ghi bằng trigger Postgres, bảng chỉ thêm (trigger chặn UPDATE/DELETE/TRUNCATE). *(chốt ở #15)*
6. **Executor là tiến trình riêng, không chạy trong Airflow:**
   - Lấy việc từ hàng đợi Postgres bằng `SKIP LOCKED`.
   - Service compose `executor`, code ở `adops_rules/executor.py`; trace nối qua hàng đợi bằng `traceparent` lưu lúc Approve. *(chốt ở #12)*
   - Ghi idempotency key **trước** khi gọi API.
   - Retry qua hàng đợi (tối đa 3 lần, lùi dần); timeout → UNKNOWN; reconcile xử lý cả UNKNOWN lẫn EXECUTING hết lease. *(chốt ở #14)*
   - Luôn gửi giá trị tuyệt đối, ví dụ `set_budget(12000)`.
   - Trạng thái: DONE, FAILED (sẽ retry), UNKNOWN (cần reconcile).
7. **Guardrail:**
   - Mỗi lần đổi ngân sách tối đa ±20%.
   - Cooldown 24 giờ cho mỗi ad.
   - Giới hạn số hành động mỗi account mỗi ngày.
   - Có kill switch: kiểm tra trong câu claim của executor, bật thì action chờ ở APPROVED (không BLOCKED). *(chốt ở #13)*
   - Guardrail so với ngân sách thật của ad lúc thực thi; giới hạn mỗi ngày tính theo ngày JST. *(chốt ở #13)*
   - Ad chưa có CV thì CPA không xác định, nên không áp rule.
8. **API:** `GET /accounts/{id}/cpa?from=&to=&group_by=` và `POST /actions/{id}/approve`. Tiền lưu dạng số nguyên (int). Không có Redis cache.
9. **Trace:**
   - Bật auto-instrumentation cho FastAPI, httpx và psycopg.
   - Span cho ClickHouse phải tạo thủ công.
   - Lưu `traceparent` vào dòng `actions`, để trace đi liền từ UI qua executor đến fake-ads.
   - Log dạng JSON, mỗi dòng có `trace_id`.
   - 3 metric: số lỗi 429/500, độ trễ executor, độ tươi dữ liệu.
   - Log vào Loki qua OTLP (không dùng bộ thu log container); độ tươi là gauge do API phát (`now - max(loaded_at)` của `fct_ad_daily`); dashboard Grafana provision từ file `grafana/`. *(chốt ở #17)*
   - Chưa bật OTel của Airflow.

## Các mốc

| Mốc | Nội dung | Kiểm tra là xong |
|---|---|---|
| M0 | Compose chạy Postgres, ClickHouse, SeaweedFS (S3), otel-lgtm và fake-ads | `curl` fake-ads ra dữ liệu với click ≤ impression. Mở được Grafana |
| M1 | Script lấy dữ liệu chạy tay, cài OTel helper | Chạy 2 lần mà số dòng không đổi. Với `FAIL_RATE=0.3` vẫn lấy đủ dữ liệu. Trace thấy các lần retry |
| M2 | Airflow DAG, dbt và dbt test | Backfill 7 ngày, dbt test đều pass |
| M3 | Dashboard (UC2) | CPA của G1 = 15,000. M1 chưa có CV nên hiển thị "—" |
| M4 | Rule, executor, Approve, reconcile, audit (UC3) | Approve 2 lần chỉ gọi API 1 lần. Ngân sách 10,000 đặt 50,000 bị chặn còn 12,000. Có một trace liền từ UI đến fake-ads |
| M5 | Chuyển đổi đến muộn (UC4) | CV của ngày D-3 tăng mà không có dòng trùng, mart và rule nhận số mới |

## Đã chốt sau đó

- PRD: `docs/prd.md`. Issues: `docs/issues/` (17 issue, tất cả đã xong).
- Mức độ test:
  - Unit test cho các module sâu.
  - Integration test cho loader và executor, chạy với container thật.
  - dbt test cho dữ liệu.
  - Không test UI và DAG.
- Seed: 3 account, khoảng 50 ad, 60 ngày.
- Máy: Apple M4, 16 GB RAM, Docker được cấp khoảng 10 GB, đủ cho cả hệ thống.
- MinIO được thay bằng SeaweedFS 4.05, vì MinIO đã gỡ image vào năm 2025.
- Airflow 3.4.1 chạy bằng `airflow standalone`, tức một container, cổng 8081. Metadata lưu trong database `airflow` trên Postgres sẵn có. Đủ cho môi trường local; production sẽ tách api-server, scheduler và worker.
- dbt-core 1.12 và dbt-clickhouse 1.10, chạy trong venv riêng bên trong image Airflow. Unit test của dbt chạy trên schema `adops_ci`.
- Dashboard: API FastAPI ở cổng 8090, React 19 + Vite + TypeScript chạy sau nginx ở cổng 5173. Hai dịch vụ cùng origin nên không cần CORS.
