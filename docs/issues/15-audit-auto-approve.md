---
id: 15
title: Audit log và rule tự duyệt
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 50 (tự duyệt), 71)

## What to build
- **Bảng audit** chỉ được thêm, không bao giờ sửa hay xoá. Mỗi lần action đổi trạng thái thì ghi một dòng: ai hoặc rule nào, giá trị trước và sau, kết quả, thời điểm.
- **API và trang UI** để xem audit log.
- **Rule tự duyệt:** rule có cờ `auto=true` thì đề xuất được chuyển thẳng sang APPROVED. Ở dòng audit, người duyệt ghi là "rule".

## Acceptance criteria
- [x] Mỗi action đã DONE có đủ chuỗi audit: PROPOSED, APPROVED, EXECUTING, DONE.
- [x] Không có API nào sửa hoặc xoá được audit.
- [x] Rule tự duyệt dẫn đến action được thực thi mà không cần bấm Approve, và audit ghi người duyệt là "rule".
- [x] Rule tự duyệt vẫn phải qua guardrail.

## Blocked by
- #12

## Kết quả (29/12/2026)
- Migration 005: bảng `audit`, cột `actions.actor`, trigger ghi audit mỗi khi `actions.status` đổi (kể cả INSERT), trigger chặn UPDATE/DELETE/TRUNCATE trên `audit`.
- Ai làm: người bắt đầu một lượt ghi `actor` cùng câu UPDATE (`rule:<id>` khi đề xuất, `rule` khi tự duyệt, `operator` khi Approve/Reject, `executor:<worker>` khi claim, `reconcile` khi reconcile); các UPDATE sau trong lượt đó kế thừa.
- Rule `auto`: lưu PROPOSED rồi chuyển APPROVED với actor `rule`, lưu `traceparent` của task `evaluate_rules`; dry-run thì không tự duyệt; vẫn qua guardrail.
- API `GET /api/audit?action_id=` (chỉ đọc, method khác → 405). UI: tab Audit, cột `#` ở trang Đề xuất.
- Test: rules 41 (+8 audit), API 15 (+1). Mutation: cho phép UPDATE audit, không bao giờ tự duyệt, tự duyệt cả dry-run, reconcile không ghi actor đều bị test bắt.
- Chạy thật: rule tự duyệt "CPA > 50,000 thì dừng" → 8 action không cần bấm: 6 DONE, 2 BLOCKED (cooldown); mỗi action đủ chuỗi audit; một trace từ Airflow `evaluate_rules` sang 8 lần `execute action`.
- Hạn chế: chưa có đăng nhập nên Approve/Reject ghi `operator`; action tạo trước migration 005 không có lịch sử audit; chưa tách quyền DB (user app vẫn là chủ bảng, chặn bằng trigger).
