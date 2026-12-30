---
id: 4
title: Chịu lỗi khi gọi API — lỗi 500/429 ở fake-ads và resilient caller
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 10, 11, 18–21, 27, 81)

## What to build
**Phía fake-ads:**
- Thêm lỗi 500 với tỉ lệ đặt bằng `FAIL_RATE`.
- Thêm giới hạn tần suất gọi: trả 429 khi quá giới hạn, và mọi response đều có header cho biết phần trăm quota đã dùng.

**Resilient caller** (module sâu) bọc mọi lời gọi ra nền tảng:
- Retry khi gặp 500, timeout hoặc 429, với backoff tăng dần có jitter. Giới hạn số lần thử, hết lượt thì báo lỗi rõ ràng.
- Token bucket riêng cho từng account.
- Tự giảm tốc khi header báo quota sắp hết.
- Đồng hồ (clock) truyền từ ngoài vào, để test không phải chờ thật.

Thêm metric đếm số lần gặp lỗi 429 và 500.

## Acceptance criteria
- [x] Đặt `FAIL_RATE=0.3`: CLI ở #3 vẫn lấy đủ dữ liệu.
- [x] Trace hiện các lần retry thành những span riêng.
- [x] Hết số lần thử thì lệnh thoát với mã lỗi khác 0 và có log rõ ràng.
- [x] Unit test: retry đúng loại lỗi, không retry lỗi 4xx (trừ 429), dừng sau số lần tối đa, token bucket chạy với đồng hồ giả.
- [x] Metric đếm 429/500 xem được trong Grafana.

## Blocked by
- #3

## Kết quả (27/12/2026)

Làm theo TDD qua 9 vòng. Phía ingest thêm 10 test, phía fake-ads thêm 1 test. Hiện ingest có 15 test, fake-ads có 20 test, tất cả đều pass.

**Giao diện:**
- `ResilientHttp(http, max_attempts, base_delay, max_delay, rate, burst, quota_threshold, quota_pause, sleep, clock, rng).post(url, limit_key=...)`.
- `TokenBucket(rate, burst, clock).acquire()` trả về số giây phải chờ.
- `ApiError(url, status, attempts)`. `status = 0` nghĩa là không nhận được response (timeout hoặc mất kết nối).
- fake-ads: `Faults(fail_rate, rate_limit, seed, clock)` nằm ở `app.state.faults`. Biến môi trường `FAIL_RATE` và `RATE_LIMIT` đặt giá trị mặc định.

**Quyết định trong lúc làm:**
- **Đồng hồ giả dùng chung.** Test truyền cùng một đồng hồ giả cho client (hàm `sleep`) và cho fake-ads (`clock`). Mỗi lần client "ngủ" thì giờ của server tiến lên, nên mô phỏng được 429 và Retry-After mà không phải chờ thật.
- **Giới hạn ở client phải thấp hơn giới hạn của server.** Test đầu tiên đặt cả hai cùng 2/s và vẫn bị 429. Token bucket cho đi các lần gọi ở t, t và t+0.5, cả ba rơi vào cùng một cửa sổ một giây của server. Vì vậy CLI đặt mặc định 2/s, kèm hướng dẫn chọn thấp hơn giới hạn của nền tảng.
- **Thứ tự xử lý khi gặp lỗi:**
  - Có `Retry-After` thì chờ đúng thời gian đó.
  - Không có thì backoff `min(max_delay, base × 2^(n-1)) × jitter`.
  - Lỗi 4xx (trừ 429) không retry.
  - Timeout và lỗi kết nối được retry giống lỗi 5xx.
- **Khi quota gần hết:** `X-Quota-Usage` ≥ 80% thì dừng cố định 1 giây (có comment `ponytail:` ghi rõ giới hạn của cách làm này).
- `ResilientHttp` mặc định không giới hạn tốc độ (`rate=None`). Giới hạn được đặt ở CLI, là nơi lắp ráp các thành phần.
- `GoogleAdapter` bỏ `raise_for_status`. Giờ `ResilientHttp` raise `ApiError` cho mọi response không thành công.

**Chạy thật trên compose** (`FAIL_RATE=0.3`, `RATE_LIMIT=3`, `PAGE_SIZE=2`, account `4445556666`):
- Có 5 lần lỗi 500 và 6 lần 200, vẫn lấy đủ 12 dòng qua 6 trang. Không có 429 vì client gọi 2/s, thấp hơn 3/s.
- Trong Tempo, mỗi lần retry là một span `POST` riêng, nằm dưới span `ingest`.
- Prometheus: `ads_api_errors_total{status="500"} = 5`.
