---
id: 2
title: Bộ sinh dữ liệu giả và endpoint đọc Google của fake-ads
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 4, 6, 7, 13)

## What to build
Service `fake-ads` chạy trong compose, gồm hai phần:
- **Bộ sinh dữ liệu giả** (module sâu, hàm thuần): nhận seed, account, ngày và thời điểm truy vấn, trả về số liệu theo từng ad.
- **Endpoint đọc kiểu Google:** chi phí tính bằng `cost_micros`, phân trang bằng `page_token`.

Dữ liệu seed có các account và campaign của Hana Cosmetics. Phải có ít nhất một ad không có CV nào.

## Acceptance criteria
- [x] Cùng seed và cùng tham số thì kết quả giống hệt nhau.
- [x] Mọi dòng thoả: click ≤ impression, CV ≤ click, chi phí ≥ 0.
- [x] Phân trang theo `page_token` trả đủ dữ liệu, không trùng và không thiếu dòng.
- [x] Có ít nhất một ad với CV = 0.
- [x] Có unit test cho bộ sinh dữ liệu (tính tất định, các bất biến).
- [x] Dùng `curl` vào endpoint trong compose ra được dữ liệu.

## Blocked by
- #1

## Kết quả (27/12/2026)

Làm theo TDD: viết từng test (RED) rồi mới viết code cho test đó qua (GREEN). Có 19 test, đều pass.

**Code** nằm ở `fake-ads/` (FastAPI, quản lý bằng uv), chạy thành service `fake-ads` ở cổng 8080 trong compose. `make smoke` có thêm một bước kiểm tra fake-ads.

**Giao diện:**
- `catalog()` cố định 3 account và 48 ad.
  - Google: `1112223333`, `4445556666`.
  - Meta: `act_7778889999`, chưa có endpoint, sẽ làm ở #5.
- `generate(seed, account_id, day)` là hàm thuần. Mỗi ad có một "tính cách" cố định qua các ngày (reach, CTR, CPC, CVR), cộng thêm dao động theo từng ngày.

**Quyết định trong lúc làm:**
- Ad `...-c1-a1` của mỗi account có chi phí nhưng không bao giờ có CV. Test kiểm tra điều này với 10 seed khác nhau, không chỉ dựa vào seed 42 cho may mắn.
- Thêm một bất biến: không có click thì không có chi phí, vì quảng cáo tính tiền theo click (CPC).
- Endpoint Google trả các trường int64 dưới dạng chuỗi JSON, giống REST API thật. Adapter ở #3 phải tự đổi sang số.
- Chỉ đọc mệnh đề `segments.date BETWEEN` trong GAQL. `pageSize` phải nằm trong khoảng 1–10,000, ngoài khoảng trả 422. pageSize 0 sẽ khiến client lặp vô hạn.
- `as_of` (CV tăng dần theo thời gian) để đến #10.
