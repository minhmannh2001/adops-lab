---
id: 1
title: Khung repo và compose hạ tầng
type: HITL
labels: [ready-for-human]
status: done
---
## Parent
`docs/prd.md`

## What to build
Tạo repo mã nguồn riêng cho Ad Ops Lab. Viết một file compose khởi động Postgres, ClickHouse, SeaweedFS (S3) và `grafana/otel-lgtm`. Có hai lệnh: một lệnh bật toàn bộ, một lệnh xoá sạch dữ liệu để chạy lại từ đầu.

Lát này là HITL vì cần người chốt ba điều:
- Repo đặt ở đâu, có dùng git và GitHub không.
- Kích thước seed. Đề xuất: 3 account, khoảng 50 ad, 60 ngày.
- RAM của máy (Airflow cộng ClickHouse cần khoảng 6 GB).

## Acceptance criteria
- [x] Đã chốt vị trí repo, kích thước seed và RAM, ghi vào README.
- [x] Một lệnh bật toàn bộ hạ tầng. Mọi service đều đạt trạng thái healthy.
- [x] Một lệnh xoá sạch dữ liệu (volume) rồi bật lại.
- [x] Mở được Grafana, S3 API/file browser của SeaweedFS và ClickHouse HTTP ở local.
- [x] README ghi yêu cầu RAM và cách chạy.

## Blocked by
None - can start immediately

## Kết quả (27/12/2026)

**Các quyết định đã chốt:**
- Repo dùng git, nhánh chính `master`.
- Seed gồm 3 account, khoảng 50 ad, 60 ngày.
- Máy là Apple M4, RAM 16 GB, Docker được cấp khoảng 10 GB.

**Thay đổi so với PRD:** MinIO đã gỡ image khỏi Docker Hub và quay.io nên không dùng được. Thay bằng SeaweedFS 4.05, tương thích S3 API. Thiết kế không đổi.

**Kiểm tra:**
- `make reset`: bốn service healthy, bucket `raw` được tạo.
- `make smoke`: cả 6 bước kiểm tra đều đạt.
- Ghi, đọc và xoá file qua S3 API đều thành công.
- Lượng RAM đang dùng khoảng 0.95 GB.
