---
id: 9
title: Dashboard nhóm theo campaign/ngày và biểu đồ
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 40, 43)

## What to build
- Thêm tham số nhóm cho API CPA: theo campaign hoặc theo ngày.
- Trên UI, cho chọn cách nhóm và thêm biểu đồ chi phí và CPA theo ngày.

## Acceptance criteria
- [x] Khi nhóm theo campaign, tổng chi phí khớp với tổng khi chưa nhóm.
- [x] Biểu đồ có đúng số điểm bằng số ngày được chọn. Ngày có CPA null hiện thành khoảng trống, không vẽ thành 0.
- [x] Tham số nhóm không hợp lệ trả 4xx.

## Blocked by
- #8

## Kết quả (28/12/2026)

Làm theo TDD qua 3 vòng, có thêm 1 test cho lỗi chạy song song phát hiện trên trình duyệt. API hiện có 9 test. Tất cả các bộ test đều pass: fake-ads 20, ingest 26, api 9, dbt 3.

**Giao diện:**
- API nhận `group_by=ad|campaign|day`, mặc định `ad`. Response đổi khoá `ads` thành `rows` và có thêm trường `group_by`.
- `group_by=day` trả đủ mọi ngày trong khoảng chọn. Ngày không có dữ liệu có chi phí 0 và CPA `null`; phần này dùng `ORDER BY day WITH FILL` có sẵn của ClickHouse.
- Báo lỗi: `group_by` không hợp lệ trả 422 (FastAPI tự kiểm qua kiểu `Literal`), khoảng ngày quá 366 ngày trả 400.

**Quyết định và điều phát hiện trong lúc làm:**
- **Cả ba cách nhóm đều đọc `fct_ad_daily` qua một câu truy vấn**, cột để nhóm chọn từ một danh sách cố định. Nhờ vậy tổng của mọi cách nhóm chắc chắn bằng nhau. API không đọc `mart_cpa_daily`.
- **Không dùng biểu đồ hai trục Y**, theo hướng dẫn của skill dataviz. Thay vào đó là hai biểu đồ nhỏ dùng chung trục ngày: cột chi phí và đường CPA.
  - Ngày không có CV thì đường CPA bị ngắt (`connectNulls=false`), không vẽ thành 0.
  - Có chấm ở từng điểm, để một ngày lẻ nằm giữa hai ngày trống vẫn nhìn thấy.
  - Màu `#257de0` lấy từ bảng màu mặc định.
- **Lỗi chạy song song** (phát hiện khi mở trình duyệt):
  - Dashboard gửi 2 request cùng lúc, một cho bảng và một cho biểu đồ.
  - Client ClickHouse mặc định gắn với một session nên không cho chạy hai truy vấn cùng lúc, trong khi FastAPI chạy các endpoint đồng bộ trên nhiều thread. Kết quả là lỗi 500.
  - Đã viết test tái hiện (40 request song song), rồi sửa bằng `clickhouse_client()` tắt session. Test và `main.py` cùng dùng hàm này.
- **Lỗi bảng trộn dòng ở web:**
  - Đổi cách nhóm thì tiêu đề bảng đổi ngay, nhưng dữ liệu theo ad cũ vẫn còn. Nhiều dòng ad mang cùng key `campaign_id`, nên React không xoá được các dòng cũ.
  - Đã sửa: bảng dựng theo `group_by` trả về trong response.
  - Thêm cờ `ignore` để response cũ về muộn không đè lên response mới.
- Khi API trả lỗi không phải JSON (ví dụ trang 500), web hiện mã HTTP thay vì lỗi parse.

**Kiểm tra trên trình duyệt:**
- Account Meta, khoảng 4–27/12 (24 ngày): biểu đồ có 24 điểm. Từ 8/12 đến 19/12 không có dữ liệu: không có cột chi phí, và đường CPA bị ngắt.
- Nhóm theo campaign cho 3 dòng: 3,707,706 + 1,673,236 + 1,327,425 = 6,708,367 yên, bằng tổng chi phí.
