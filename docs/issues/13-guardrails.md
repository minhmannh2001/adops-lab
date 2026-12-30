---
id: 13
title: Guardrail — clamp ±20%, cooldown, giới hạn mỗi ngày, kill switch
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 58–62)

## What to build
**Guardrail** (module sâu, hàm thuần). Đầu vào: action dự kiến, trạng thái của ad, lịch sử action, cấu hình. Đầu ra: cho phép, cho phép nhưng giảm giá trị (clamp), hoặc từ chối, kèm lý do. Các quy tắc:
- Thay đổi ngân sách tối đa ±20%.
- Cooldown 24 giờ cho mỗi ad.
- Giới hạn số action mỗi account mỗi ngày.
- Kill switch.

Executor gọi guardrail trước khi thực thi. Action bị từ chối chuyển sang BLOCKED, kèm lý do. Kill switch bật/tắt được qua API và UI, giá trị lưu trong Postgres.

## Acceptance criteria
- [x] Unit test: đặt ngân sách 50,000 từ mức 10,000 bị clamp xuống 12,000.
- [x] Unit test: action thứ hai cho cùng một ad trong vòng 24 giờ bị từ chối vì cooldown.
- [x] Unit test: vượt giới hạn mỗi ngày thì bị từ chối.
- [x] Bật kill switch thì executor không gọi fake-ads lần nào. Tắt đi thì chạy tiếp bình thường.
- [x] UI hiện trạng thái BLOCKED hoặc giá trị đã clamp, kèm lý do.

## Blocked by
- #12

## Kết quả (28/12/2026)
- `adops_rules/guardrail.py` (hàm thuần): `check(action, live_state, ad_history, account_today, now, config)` trả `allow | clamp | deny` kèm lý do. Mặc định (`Config`): ±20%, cooldown 24 giờ, 10 action mỗi account mỗi ngày JST.
- Executor: sau khi claim, đọc ngân sách **thật** của ad từ fake-ads và lịch sử từ bảng `actions`, gọi guardrail. Deny → BLOCKED (không gọi fake-ads); clamp → gửi giá trị đã giảm. Lưu `{verdict, reason, requested}` vào `actions.guardrail`.
- Kill switch: bảng `system_flags` (migration 003), `GET/PUT /api/kill-switch`, nút trên trang Đề xuất. Kiểm tra ngay trong câu claim: bật thì không claim gì, action đứng ở APPROVED; tắt thì chạy tiếp. (Khác PRD: kill switch không nằm trong hàm guardrail, vì deny sẽ thành BLOCKED vĩnh viễn.)
- UI: cột Guardrail hiện lý do; cột Sau hiện "(clamp từ …)".
- Test: guardrail unit 5, executor +4 (kill switch, clamp, cooldown, giới hạn ngày), API +1. Mutation: gửi giá trị chưa clamp, cooldown không bao giờ chặn, đếm action trong ngày = 0 đều bị test bắt.
- Chạy thật: bật kill switch, Approve 2 đề xuất +50% → 5 giây sau vẫn APPROVED, không có lệnh ghi; tắt → DONE, gửi 33,600 (rule muốn 42,000 từ 28,000) và 57,600 (muốn 72,000 từ 48,000). Cooldown và giới hạn ngày chỉ kiểm qua integration test (dữ liệu demo không có đề xuất thứ hai cho cùng ad).
