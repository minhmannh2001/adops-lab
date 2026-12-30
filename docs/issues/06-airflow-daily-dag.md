---
id: 6
title: Airflow DAG hằng ngày — data_interval theo giờ JST, catchup, backfill
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 28–31, 30a, 30b, 30d, 33, 82)

## What to build
Thêm Airflow vào compose, kèm một DAG hằng ngày gọi lại các module của #3 (lớp mỏng). DAG gồm hai bước: lấy raw, rồi nạp warehouse.

Cấu hình DAG:
- Lịch chạy dùng `CronDataIntervalTimetable` với timezone `Asia/Tokyo`.
- Task lấy ngày cần xử lý từ `data_interval_start`. Không dùng `now()`.
- Bật catchup. Task lỗi được retry riêng.
- Tham số khi chạy DAG:
  - `account_id`: chỉ chạy cho một account.
  - `lookback_days`: ghi đè cửa sổ lấy lại.
- Log có `dag_run_id`.

## Acceptance criteria
- [x] Backfill 7 ngày bằng `airflow backfill create` tạo đúng 7 DAG run, mỗi run xử lý đúng ngày của mình.
- [x] Chạy lại một DAG run cũ không sinh dòng trùng trong ClickHouse.
- [x] Backfill với `account_id` chỉ gọi API của account đó (kiểm bằng log hoặc trace).
- [x] Pause DAG 2 ngày rồi bật lại: catchup tự tạo bù 2 DAG run.
- [x] Giới hạn số DAG run chạy song song khi backfill.
- [x] Log của task có `dag_run_id`.

## Blocked by
- #3

## Kết quả (28/12/2026)

Theo PRD, DAG là lớp mỏng nên không viết test. TDD chỉ áp dụng cho phần logic tách ra khỏi DAG, gồm 5 vòng với 5 test mới. Hiện ingest có 26 test, fake-ads có 20 test, tất cả đều pass. DAG được kiểm tra bằng cách chạy tay từng kịch bản trên compose.

**Giao diện mới:**
- `planner.plan_jobs(data_interval_start, account_id=None, lookback_days=0)`: hàm thuần, trả về danh sách `{platform, account_id, day}`. Danh sách account khai báo cứng trong `ACCOUNTS`; truyền account lạ thì báo `ValueError` trước khi gọi bất kỳ API nào.
- Pipeline tách làm 2 bước: `fetch_to_raw` (gọi API rồi ghi S3, trả về `raw_key`) và `load_from_raw` (đọc S3 rồi nạp ClickHouse). Hàm `ingest()` chỉ gọi lần lượt hai bước. `RawStore` có thêm `.get()`. Bước load dùng lại được cho #16.
- `runtime.connect(platform, service, log_stream)`: tạo client thật từ biến môi trường. CLI và DAG cùng dùng hàm này.

**Quyết định và điều phát hiện trong lúc làm:**
- **Múi giờ.**
  - Airflow đưa `data_interval_start` ở dạng UTC. Ngày 1/12 theo giờ JST có `data_interval_start = 2026-11-30T15:00Z`.
  - Nếu lấy `.date()` thẳng từ giá trị UTC thì sẽ lệch về trước một ngày. Planner đổi sang JST trước khi lấy ngày.
  - Đã chạy mutation check: bỏ bước đổi múi giờ thì test fail.
- **`run_id` và bảng của `backfill create --dry-run` đều dùng `run_after`**, tức thời điểm kết thúc khoảng. Ví dụ `scheduled__2026-12-27T15:00:00+00:00` là run xử lý ngày 27/12 JST.
  - Lúc đầu dry-run chỉ hiện 6 dòng, nên tưởng là thiếu một ngày. Chạy thật thì có đủ 7 run, đi từ 1/12 đến 7/12.
- **DAG đang pause thì backfill không chạy**: các run nằm ở trạng thái queued cho đến khi unpause.
- **Hai task là `fetch` và `load`**, dùng dynamic task mapping, mỗi cặp account × ngày là một task. Task load lỗi thì retry riêng mà không gọi lại API. XCom chỉ chứa chuỗi: ngày dạng ISO và `raw_key`.
- **Log.**
  - Airflow ghi mọi dòng ra stderr thành level `error`, nên trong Airflow log của mình đi ra stdout.
  - Mỗi dòng có `dag_run_id` (thêm qua LogRecordFactory) và `trace_id`.
  - Span gốc `airflow fetch` / `airflow load` có attribute `airflow.dag_run_id`.
- **Hạ tầng.**
  - Image `apache/airflow:3.4.1-python3.12`, cài sẵn `adops_ingest`. Phiên bản Airflow được pin để pip không tự nâng hay hạ.
  - Chạy bằng `airflow standalone` với LocalExecutor.
  - Metadata lưu trong database `airflow` trên Postgres sẵn có, tạo bằng `scripts/pg-init.sql`. Script này chỉ chạy trên volume mới.
  - UI ở cổng 8081, ai vào cũng là admin.

**Kiểm tra tay trên compose:**
- **Backfill 7 ngày, có `account_id=act_7778889999` và `--max-active-runs 2`:**
  - Có đúng 7 run, xử lý các ngày 1/12 đến 7/12 JST, mỗi ngày 12 dòng Meta, tổng cộng 84 dòng.
  - Không có object raw mới nào của Google, nghĩa là chỉ API của account đó bị gọi.
- **Số run chạy song song:** tối đa 2 run cùng lúc, cả với backfill lẫn catchup.
- **Chạy lại run ngày 3/12** (`tasks clear`): có thêm object raw thứ 2, nhưng vẫn chỉ 12 dòng với `FINAL`, tổng chi phí giữ nguyên 561,938 yên.
- **Catchup:**
  - Lần unpause đầu tự tạo 8 run cho các ngày 20/12 đến 27/12.
  - Pause DAG, xoá 2 run gần nhất qua REST API, rồi unpause: scheduler tạo lại đủ 2 run.
- **Trace của một task fetch Meta:** `airflow fetch` (6.8 giây) gồm `fetch raw`, `POST`, `meta report job` (3 lần hỏi trạng thái) và `s3 put`, có `airflow.dag_run_id`.
