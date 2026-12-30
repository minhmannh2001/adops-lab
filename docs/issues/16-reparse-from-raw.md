---
id: 16
title: Parse lại từ raw trong S3, không gọi API
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 30c)

## What to build
Thêm chế độ "parse lại", chạy được bằng CLI hoặc bằng tham số của DAG. Với một khoảng ngày (và tuỳ chọn một account), chế độ này đọc file raw mới nhất của mỗi partition trong S3, chuẩn hoá lại và upsert vào ClickHouse. Không gọi fake-ads.

## Acceptance criteria
- [x] Parse lại 7 ngày mà fake-ads không nhận request nào (kiểm bằng log hoặc trace).
- [x] Sửa một lỗi giả định trong phần chuẩn hoá, parse lại thì số trong ClickHouse được sửa đúng, không sinh dòng trùng.
- [x] Partition không có file raw thì được báo ra, không âm thầm bỏ qua.

## Blocked by
- #6

## Kết quả (29/12/2026)
- CLI `python -m adops_ingest.reparse START END [--account]`, gọi qua `make reparse START= END= [ACCOUNT=]` (chạy trong container airflow, parse lại xong thì `dbt run`). Không làm qua tham số DAG: partition thiếu raw sẽ làm `load.expand` thành `upstream_failed`, xử lý trong Airflow phức tạp hơn CLI.
- `RawStore.latest()` lấy key lớn nhất trong partition; tên run giờ có micro giây để hai lần fetch trong cùng một giây vẫn đúng thứ tự.
- `pipeline.reparse()` trả `None` khi không có raw; CLI tạo adapter với `http=None` nên không thể gọi API.
- Partition thiếu: log WARNING, dòng `MISSING raw: …`, mã thoát 1; phần còn lại vẫn được nạp.
- Một trace cho mỗi lần chạy (span `reparse range`).
- Test: ingest 34 (+5): parse lại không gọi API, sửa lỗi chuẩn hoá (chi phí nhân đôi) rồi parse lại thì đúng và không trùng dòng, dùng lần fetch mới nhất, partition thiếu, CLI liệt kê partition thiếu. Mutation: lấy file cũ nhất thay vì mới nhất bị test bắt.
- Chạy thật: 21–27/12 → 21 partition, 294 dòng, số dòng và chi phí không đổi, 0 request API tới fake-ads (chỉ có healthcheck). 1–3/12 → 5 partition nạp, 4 partition thiếu được liệt kê, mã thoát 1.
