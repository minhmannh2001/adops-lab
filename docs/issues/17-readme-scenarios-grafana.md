---
id: 17
title: README kịch bản thử và dashboard Grafana
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 5, 79, 80)

## What to build
**Dashboard Grafana** (provision sẵn khi khởi động compose), gồm:
- Số lỗi 429/500.
- Độ trễ của executor.
- Độ tươi dữ liệu: dữ liệu mới nhất trong mart cách hiện tại bao lâu.

**Đẩy log vào Loki** (chuyển từ #3 sang): log JSON của các service được đưa vào Loki, qua OTLP logs hoặc một bộ thu log của container. Mục tiêu là từ một trace trong Tempo bấm sang được log có cùng `trace_id` (story 79).

**README kịch bản thử**, mỗi kịch bản có ba phần: làm gì, nhìn vào đâu, kết quả mong đợi. Các kịch bản:
- Lỗi 30% (`FAIL_RATE=0.3`).
- Backfill 7 ngày.
- Onboard một account mới.
- Late conversion.
- Approve hai lần.
- Clamp ngân sách.
- Kill switch.
- Timeout rồi reconcile.
- Theo một trace từ UI đến fake-ads.

## Acceptance criteria
- [x] Dashboard Grafana có sẵn ngay sau `compose up`, không cần cấu hình tay.
- [x] Từ một span trong Tempo mở được log có cùng `trace_id` trong Loki.
- [x] Tắt DAG thì chỉ số độ tươi dữ liệu tăng dần.
- [x] Người mới chạy theo README đi hết các kịch bản mà không cần đọc code.

## Blocked by
- #4
- #10
- #14

## Kết quả (30/12/2026)
- **Dashboard** `grafana/dashboards/adops.json` + provider `grafana/adops.yaml`, mount vào image lgtm: có sẵn sau `compose up` (tìm thấy qua Grafana API, uid `adops-lab`). Panel: độ tươi (stat + đồ thị), lỗi 429/5xx, độ trễ executor p50/p95, số action kết thúc theo trạng thái.
- **Độ tươi:** gauge `adops_data_age_seconds` do API phát. Tạm dừng DAG: 43,942 → 44,062 sau 2 phút (chỉ tăng).
- **Loki:** `setup_telemetry` thêm `LoggerProvider` + OTLP log exporter (OTel 1.46: `opentelemetry.sdk.logs`, `LoggingHandler` ở `opentelemetry-instrumentation-logging`). Executor ghi `action executed/reconciled` bên trong span của action. Từ span `execute action` trong Tempo bấm "Related logs" ra 3 dòng log cùng `trace_id` (GET, POST, action executed).
- **fake-ads lưu trạng thái** ra `/data/state.json` (volume `fake-ads-data`): restart vẫn giữ ad đã đổi và nhật ký ghi.
- **README:** mục Observability và 10 kịch bản (thêm "dữ liệu cũ dần"); đã tự chạy từng kịch bản theo đúng lệnh trong README.
- **Lỗi tìm ra khi chạy kịch bản:**
  - `evaluate_rules` đọc `/_state/ads` bằng `httpx.get` không retry: với `FAIL_RATE=0.3` task fail. Đổi sang `ResilientHttp`.
  - Panel lỗi rỗng: task Airflow là process ngắn, mỗi chuỗi metric chỉ một mẫu, `increase()` cần hai. Dùng `last_over_time` cho Airflow, `increase()` cho executor.
  - `backfill create` mặc định `--reprocess-behavior none` bỏ qua ngày đã có run (kể cả run do catchup) mà vẫn log "Created backfill Dag run". README thêm `--reprocess-behavior completed`.
  - Onboard rồi hoàn tác: dữ liệu account cũ còn trong ClickHouse làm `evaluate_rules` gọi fake-ads ra 404. Bước hoàn tác thêm xoá dòng + `dbt run`.
- **Kết quả kịch bản:** lỗi 30% → run success, 6 lỗi 500 trên panel, span POST 500 rồi 200; backfill 7 run, tối đa 2 cùng lúc, chi phí không đổi; onboard `act_1231231234` → 6 ad, đủ 20–26/12, chỉ account mới được gọi API; late conversion 24/12 CV 40 → 50, CPA 24,619 → 19,695, vẫn 18 dòng; approve hai lần → 1 lần ghi, approve sau reject → 409; clamp 58,500 → gửi 46,800 (live 39,000); kill switch giữ APPROVED, tắt thì DONE; timeout → UNKNOWN → DONE (reconcile), 1 lần ghi.
- **Test:** API 17 (thêm 2 test độ tươi), fake-ads 28 (thêm 1 test lưu trạng thái), ingest 34, rules 41, dbt unit 3. Mutation: `minOrNull` thay `maxOrNull` → fail; bỏ `_save_state()` → fail.
