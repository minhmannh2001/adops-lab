---
id: 14
title: Xử lý lỗi của executor — UNKNOWN, reconcile, retry, lease hết hạn
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 15, 67–70, 80)

## What to build
- **fake-ads:** thêm chế độ timeout sau khi đã ghi thành công, bật bằng cấu hình.
- **Executor:**
  - Lỗi tạm thời: đưa action về APPROVED để retry, có giới hạn số lần.
  - Lỗi vĩnh viễn: chuyển sang FAILED.
  - Timeout: chuyển sang UNKNOWN.
- **Job reconcile:** đọc trạng thái thật của ad từ fake-ads. Nếu khớp với giá trị mong muốn thì chuyển action sang DONE, nếu không thì đưa về APPROVED.
- **Lease:** action ở trạng thái EXECUTING quá hạn lease thì tiến trình khác được lấy lại.
- **Metric:** độ trễ của executor.

```
EXECUTING ├─ lỗi tạm thời ─► APPROVED (retry có giới hạn)
          ├─ lỗi vĩnh viễn ► FAILED
          └─ timeout ──────► UNKNOWN ──reconcile──► DONE | APPROVED
```

## Acceptance criteria
- [x] Integration test: ghi xong rồi timeout thì action vào UNKNOWN, reconcile chuyển sang DONE, và fake-ads chỉ có một lệnh ghi.
- [x] Integration test: giết executor khi đang ở EXECUTING, sau khi lease hết hạn thì executor khác hoàn thành action.
- [x] Lỗi 4xx (trừ 429) chuyển sang FAILED, không retry.
- [x] Metric độ trễ executor xem được trong Grafana.

## Blocked by
- #12

## Kết quả (28/12/2026)
- fake-ads: `PUT /_fake/write-faults` với `status` (trả lỗi, không ghi) hoặc `delay` (ghi xong rồi mới trả lời chậm).
- Executor (`adops_rules/executor.py`):
  - Caller không tự retry (`max_attempts=1`); retry qua hàng đợi: 5xx/429/lỗi kết nối → APPROVED với `retry_at` = +10 giây × số lần thử, lần thứ 3 → FAILED. 4xx khác 429 → FAILED ngay. Timeout sau khi đã gửi → UNKNOWN.
  - Ghi giá trị sẽ gửi (đã qua guardrail) vào DB **trước** khi gọi API.
  - `reconcile_once`: lấy action UNKNOWN hoặc EXECUTING hết lease, đọc trạng thái thật của ad: đã đúng → DONE (không ghi lại), chưa đúng → APPROVED. Vòng lặp gọi `reconcile_once` rồi `run_once`.
  - Metric histogram `adops_action_latency_seconds{status}` (từ lúc Approve đến DONE/FAILED/BLOCKED).
- Migration 004: cột `retry_at`, `approved_at`.
- Test: rules 33 (+7: timeout→UNKNOWN→DONE chạy fake-ads thật bằng uvicorn, 4xx, 5xx retry và bỏ cuộc, 5xx hết rồi thành công, executor chết trước/sau khi ghi, lease còn hạn), fake-ads 27 (+1). Mutation: retry mọi lỗi, bỏ qua `retry_at`, bỏ qua lease, không tin trạng thái nền tảng đều bị test bắt.
- Chạy thật: delay 15 giây → UNKNOWN sau 10 giây, reconcile DONE sau 37 ms; 422 → FAILED ở lần 1; 500 → retry ở +10 và +20 giây, FAILED ở lần 3; giết executor khi EXECUTING → khởi động lại, hết lease, reconcile DONE, không ghi lần hai. Metric thấy trong Prometheus.
- Hạn chế: metric xuất mỗi 60 giây, executor bị giết thì mất các điểm chưa xuất.
