---
id: 11
title: Rule engine sinh đề xuất và trang xem đề xuất
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 46–49, 50 (bật/tắt), 51–54, 57)

## What to build
- **Postgres:** bảng rule và bảng action, kèm migration.
- **Rule** lưu dạng JSON: chỉ số, phép so sánh, ngưỡng, cửa sổ ngày, điều kiện tối thiểu, hành động và tham số, cờ bật/tắt.
- **Rule engine** (module sâu, hàm thuần):
  - Chỉ dùng chỉ số và phép so sánh trong danh sách cho phép. Không bao giờ dùng `eval`.
  - Loại các ad có CPA không xác định.
  - Hành động tăng ngân sách được tính ra giá trị tuyệt đối.
- **Task `evaluate_rules`** trong DAG thay cho task giữ chỗ ở #7. Task đọc mart và ghi đề xuất PROPOSED kèm lý do. Idempotency key ghép từ rule, nền tảng, đối tượng và ngày cuối của cửa sổ dữ liệu, có ràng buộc unique.
- **Chế độ dry-run:** ghi đề xuất với trạng thái DRY_RUN.
- **API và trang UI:** danh sách đề xuất, chỉ để xem.

## Acceptance criteria
- [x] Unit test với rule "CPA 7 ngày > 8,000 thì tạm dừng": chọn G1, không chọn G2, không chọn M1.
- [x] Rule dùng chỉ số hoặc phép so sánh ngoài danh sách cho phép bị từ chối khi tạo.
- [x] Chạy `evaluate_rules` hai lần trên cùng dữ liệu không sinh đề xuất trùng.
- [x] Rule đang tắt không sinh đề xuất.
- [x] Mỗi đề xuất có lý do (giá trị thực tế, ngưỡng, cửa sổ) và giá trị trước/sau dự kiến.

## Blocked by
- #7
- #8

## Kết quả (28/12/2026)
- Package `rules/` (`adops_rules`): `engine.py` (hàm thuần), `store.py` (Postgres), `job.py` (I/O quanh engine), `migrations/001_rules_actions.sql`.
- Task `evaluate_rules` thay `run_rules`, chạy sau `dbt_test`. Đọc `fct_ad_daily` (không đọc mart, vì rule tác động theo ad), trạng thái ad từ fake-ads `GET /_state/ads`.
- API: `POST/GET /api/rules`, `PATCH /api/rules/{id}`, `GET /api/proposals?status=`. Web: tab "Đề xuất" (chỉ xem).
- Test: rules 11 (engine 10 + store 1), API +3 (tổng 12), fake-ads +1 (tổng 24). Mutation bỏ điểm đầu cửa sổ bị test bắt.
- Chạy thật: 2 rule (dừng khi CPA > 8,000; dry-run +20% ngân sách khi CPA < 3,000) → 17 PROPOSED + 3 DRY_RUN; chạy lại cùng ngày → `new_proposals: 0`. Rule `metric: roas` → 422.
- Migration chạy một lần bởi service compose `migrate` (`python -m adops_rules.store`); `api` và `airflow` chờ nó xong (`service_completed_successfully`), không tự chạy DDL.
- Rủi ro chưa xử lý: CV đến muộn làm CPA ngày gần cao giả (thấy CPA 274,557), rule có thể dừng nhầm ad.
