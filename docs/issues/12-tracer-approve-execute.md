---
id: 12
title: Tracer Approve đến executor và fake-ads, trace xuyên hàng đợi
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 14, 16, 55, 56, 63–66, 78)

## What to build
**fake-ads:**
- Thêm API ghi: tạm dừng ad, đặt ngân sách.
- Thêm API đọc trạng thái hiện tại của ad.
- Lưu nhật ký mọi lệnh ghi nhận được.

**API và UI:**
- Nút Approve và Reject. Gọi lặp lại không có tác dụng phụ.
- Khi Approve, lưu `traceparent` hiện tại vào dòng action.

**Executor** là một service riêng (module sâu):
- Lấy action APPROVED bằng `FOR UPDATE SKIP LOCKED`, kèm lease.
- Ghi idempotency key trước khi gọi API.
- Luôn gửi giá trị tuyệt đối.
- Thành công thì chuyển sang DONE.
- Tạo span con dưới `traceparent` đã lưu.

Các trạng thái theo sơ đồ trong PRD:

```
PROPOSED ──approve──► APPROVED ──claim──► EXECUTING ──ok──► DONE
    └─reject──► REJECTED
```

## Acceptance criteria
- [x] Integration test: Approve hai lần thì nhật ký fake-ads chỉ có một lệnh ghi.
- [x] Integration test: hai executor chạy song song không lấy trùng action.
- [x] Lệnh đặt ngân sách gửi giá trị tuyệt đối, không gửi phần trăm.
- [x] Grafana hiện một trace liền mạch: click UI, API, Postgres, executor, rồi lời gọi fake-ads.
- [x] Action bị Reject không bao giờ được thực thi.

## Blocked by
- #11

## Kết quả (28/12/2026)
- fake-ads: `POST /_state/ads/{ad_id}` (chỉ nhận giá trị tuyệt đối), `GET /_state/ads` phản ánh thay đổi, `GET /_state/writes` là nhật ký lệnh ghi. Một dạng chung cho cả hai nền tảng.
- `store.approve` / `store.reject`: chỉ đổi action PROPOSED; lặp lại không đổi gì; Approve action REJECTED/DRY_RUN → `Conflict` (API trả 409). Approve lưu `traceparent` của request.
- Executor (`adops_rules/executor.py`, service compose `executor`, image của API): claim bằng `FOR UPDATE SKIP LOCKED` + lease 30 giây, commit EXECUTING trước khi gọi API, gửi giá trị tuyệt đối kèm `Idempotency-Key`, xong thì DONE; lỗi thì FAILED (retry/UNKNOWN ở #14). Span `execute action` là con của `traceparent` đã lưu.
- Migration 002: cột `traceparent`, `claimed_by`, `lease_until`, `attempts`, `error`, `executed_at`.
- UI: nút Approve / Reject ở dòng PROPOSED.
- Test: rules 17 (+6 executor), API 13 (+1), fake-ads 26 (+2). Mutation: gửi phần trăm, Approve từ mọi trạng thái, bỏ `SKIP LOCKED` đều bị test bắt.
- Chạy thật: double-click Approve → 1 lệnh ghi, action DONE, ad PAUSED; Reject → không ghi, Approve sau đó → 409. Tempo: một trace gồm `POST /approve` (adops-api) → `UPDATE` → `execute action` (adops-executor) → `POST` fake-ads → `postgres UPDATE actions`.
- Khác kế hoạch: trace bắt đầu ở API (không có OTel trên trình duyệt); span Postgres của executor tạo tay để vòng poll không sinh trace rác; bỏ endpoint `DELETE /_state` vì test chạy fake-ads trong tiến trình và reset qua `app.state`.
