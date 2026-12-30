---
id: 5
title: Adapter Meta — report bất đồng bộ và lấy CV từ actions
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 8, 9, 23)

## What to build
**Phía fake-ads,** thêm các endpoint kiểu Meta:
- Tạo report job.
- Hỏi trạng thái job (trải qua vài lần "đang chạy" rồi mới "xong").
- Lấy kết quả. Số chuyển đổi nằm trong `actions[]`, mỗi phần tử có `action_type` và `value`.

**Phía hệ thống:**
- Adapter Meta dùng chung giao diện với adapter Google. Việc chờ job được giấu bên trong adapter.
- Chuẩn hoá: chỉ lấy `purchase` làm CV.
- Có registry nền tảng: CLI chọn adapter theo tên nền tảng.

## Acceptance criteria
- [x] CLI chạy được với nền tảng Meta, dữ liệu vào cùng bảng ClickHouse với Google.
- [x] Adapter hỏi trạng thái cho đến khi job xong. Có timeout tổng; quá hạn thì báo lỗi.
- [x] Chỉ đếm `purchase`; các loại action khác bị bỏ qua.
- [x] Unit test cho phần chờ job và phần chuẩn hoá `actions`.
- [x] Thêm nền tảng mới không phải sửa code của CLI hay loader.

## Blocked by
- #3

## Kết quả (27/12/2026)

Làm theo TDD qua 6 vòng, có 6 test mới. Hiện ingest có 21 test, fake-ads có 20 test, tất cả đều pass.

**Giao diện:**
- `MetaAdapter(http, base_url, page_size=500, poll_interval=2, max_wait=300, sleep, clock)`, với hai hàm `fetch_raw` và `normalize`. Giao diện giống `GoogleAdapter`.
- `ReportJobError` cho các trường hợp job Failed, job Skipped hoặc quá `max_wait`.
- `ResilientHttp` thêm `.get()` và `.request(method, ...)`.
- `platforms.ADAPTERS` là registry, CLI chọn adapter từ đây.
- Lỗi giả lập ở fake-ads: `job_polls` (biến môi trường `JOB_POLLS`: compose đặt 2, khi chạy test mặc định là 0 để không phải chờ thật) và `job_fail`.

**Quyết định trong lúc làm:**
- **Endpoint giả theo đúng luồng của Meta:** tạo job, hỏi trạng thái, rồi lấy kết quả có phân trang bằng cursor. Cursor được mã hoá base64 để client không đoán được cấu trúc bên trong.
- **Không có lượt mua thì không có phần tử `purchase` trong `actions`.** Phát hiện trong lúc làm: `sum([])` trả về số nguyên `0`, nên test so `0 == 0.0` vẫn pass dù kiểu sai. Đã sửa giá trị mặc định thành `0.0` và test kiểm tra luôn kiểu `float`.
- Phần tử `link_click` (bằng số click) cố ý nằm cạnh `purchase`. Nếu adapter cộng hết các phần tử trong `actions` thì test sẽ fail.
- `max_wait` dùng đồng hồ truyền từ ngoài vào, nên test có thể mô phỏng job chạy mãi mà không phải chờ thật.
- CLI chỉ truyền `page_size` khi có biến `PAGE_SIZE`. Nếu không có, mỗi adapter dùng giá trị mặc định của mình: Google 10,000, Meta 500.

**Chạy thật trên compose** (`JOB_POLLS=2`):
- `python -m adops_ingest meta act_7778889999 2026-12-01` nạp được 12 dòng: chi phí 552,507 yên, 81 CV. Dữ liệu Google của cùng ngày vẫn nằm trong cùng bảng (18 dòng).
- Trace: `ingest` mất 4.1 giây, gồm `POST` tạo job, rồi `meta report job` 4.0 giây (3 lần `GET` hỏi trạng thái), rồi `GET` lấy kết quả, `s3 put` và `clickhouse insert`. Thời gian chủ yếu nằm ở việc chờ job.
