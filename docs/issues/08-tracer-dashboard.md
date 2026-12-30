---
id: 8
title: Tracer dashboard — API CPA và trang React
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 39, 41, 42, 44, 45)

## What to build
**API (FastAPI):**
- Endpoint đọc CPA của một account trong một khoảng ngày, dữ liệu lấy từ mart ClickHouse.
- Tiền trả dạng số nguyên. CPA là null khi CV = 0.
- Kèm thời điểm của dữ liệu mới nhất.

**Web UI (React/Vite)** chạy trong compose, có trang Dashboard:
- Chọn account và khoảng ngày.
- Hiển thị tổng số và bảng theo ad. CPA null hiện là "—".

Bật OTel auto-instrumentation cho FastAPI.

## Acceptance criteria
- [x] Dashboard hiển thị đúng CPA của G1 (15,000), G2 (2,000) và M1 ("—").
- [x] Dashboard ghi rõ "dữ liệu cập nhật đến …".
- [x] Tham số sai (ngày bắt đầu sau ngày kết thúc, account không tồn tại) trả 4xx kèm thông báo rõ ràng.
- [x] Trace của request dashboard có span HTTP và span truy vấn ClickHouse.

## Blocked by
- #7

## Kết quả (28/12/2026)

Làm theo TDD qua 4 vòng, cộng thêm 1 test cho danh sách account; API có 5 integration test chạy trên ClickHouse thật. `make test` giờ gồm: fake-ads 20 test, ingest 26 test, api 5 test, dbt 3 unit test. Tất cả đều pass.

**Giao diện:**
- `GET /api/accounts`: trả về danh sách `[{account_id, platform}]`, lấy từ `fct_ad_daily`.
- `GET /api/accounts/{id}/cpa?start=&end=`: trả về `{account_id, start, end, data_as_of, totals, ads[]}`.
  - Tiền là số nguyên yên. CPA được làm tròn, là `null` khi CV = 0.
  - `start` sau `end` trả 400. Account không có dữ liệu trả 404. Cả hai đều kèm `detail` rõ ràng.
- `create_app(ch, database)` nhận client ClickHouse từ ngoài vào, nên test chạy được trên database tạm.
- Các cổng: API ở 8090 (cổng 8000 trên máy này đang bị project khác chiếm), Web ở 5173.

**Quyết định và điều phát hiện trong lúc làm:**
- **G1, G2, M1 chỉ có trong ví dụ của PRD, không có trong dữ liệu giả.** Các con số 15,000 / 2,000 / "—" được kiểm bằng test API với dữ liệu fixture. Tổng mong đợi là chi phí 92,000 yên, 14 CV, CPA 6,571 yên.
- **API đọc `fct_ad_daily` chứ không đọc mart**, vì issue cần bảng theo ad. API cộng dồn theo khoảng ngày trước, rồi mới chia; CPA của một khoảng ngày tùy chọn thì không tính sẵn trong dbt được. `fct_ad_daily` có thêm cột `loaded_at` để trả `data_as_of`.
- **clickhouse-connect trả về datetime không kèm múi giờ.** Gửi giá trị đó cho trình duyệt thì trình duyệt ở Tokyo sẽ hiển thị lệch 9 tiếng. API gắn múi giờ UTC trước khi trả. Đã chạy mutation check: bỏ bước gắn UTC thì test fail.
- **Trong ClickHouse, `max()` trên tập rỗng trả về 1970-01-01, không phải NULL.** Vì vậy kiểm tra "account không tồn tại" phải dùng `maxOrNull()`.
- Telemetry dùng lại `adops_ingest.telemetry` qua path dependency của uv; đây là helper dùng chung theo module 14 của PRD. Mỗi truy vấn có span `clickhouse <tên truy vấn>`.
- **Web:**
  - React 19 + Vite + TypeScript. Ô chọn ngày dùng input date có sẵn của trình duyệt.
  - Trong compose, bản build tĩnh chạy sau nginx; nginx chuyển `/api` sang API nên cùng origin, không cần CORS.
  - Không viết test UI, theo PRD.

**Kiểm tra trên compose:**
- **API với dữ liệu thật:** account 1112223333 ngày 1/12 có chi phí 883,022 yên, 143 CV, CPA 6,175 yên. Ad `-c1-a1` có CPA `null`.
- **Dashboard (http://localhost:5173), khoảng 21–27/12:**
  - Tổng: chi phí ¥6,762,631, 984 CV, CPA ¥6,873.
  - Ad `-c1-a1` và `-c2-a6` hiện "—" (không có CV trong khoảng này).
  - Dòng "Dữ liệu cập nhật đến 2026/12/28 13:35:49 (JST)" khớp với `data_as_of` 04:35:49Z.
- **Trace trên Tempo của service `adops-api`:** `GET /api/accounts/{account_id}/cpa` mất 172 ms, trả 200, gồm span `clickhouse data_as_of` (90 ms) và span `clickhouse cpa_by_ad` (56 ms).
