---
id: 7
title: dbt staging/fact/mart và dbt test chặn bước sau trong DAG
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 32, 34–38)

## What to build
Tạo project dbt-clickhouse với ba lớp:
- **Staging:** làm sạch dữ liệu thô.
- **Fact theo ngày và ad:** khử trùng lặp, chỉ giữ phiên bản mới nhất của mỗi dòng.
- **Mart CPA** theo account, campaign và ngày. CPA để null khi CV = 0.

Thêm vào DAG hai task `dbt run` và `dbt test`, chạy sau bước nạp warehouse. Thêm một task giữ chỗ (placeholder) cho bước rule. Task này chỉ chạy khi dbt test pass.

## Acceptance criteria
- [x] Các dbt test pass: unique và not_null trên khoá, click ≤ impression, chi phí ≥ 0.
- [x] Mart cho đúng số liệu: G1 có cost 60,000 và 4 CV thì CPA = 15,000; ad không có CV thì CPA = null.
- [x] Cố ý chèn một dòng sai (click > impression): dbt test fail và task giữ chỗ của rule bị skip.
- [x] Mở được `dbt docs` và xem được lineage.

## Blocked by
- #6

## Kết quả (28/12/2026)

Làm theo TDD qua 4 vòng, gồm 3 unit test của dbt và 6 data test. `make test` giờ chạy cả unit test của dbt; fake-ads 20 test, ingest 26 test, dbt 3 unit test, tất cả đều pass.

**Model (dbt-core 1.12.8 + dbt-clickhouse 1.10.4, cùng nằm trong database `adops`):**
- `stg_ad_stats` (view): chỉ đổi tên cột, `cost_jpy` thành `cost`, `conversions` thành `cv`.
- `fct_ad_daily` (table, mỗi dòng là một ad × ngày): giữ bản nạp mới nhất bằng `ORDER BY loaded_at DESC LIMIT 1 BY khoá`.
- `mart_cpa_daily` (table, mỗi dòng là một account × campaign × ngày): `cpa = cost / cv`, trả NULL khi `cv = 0`.

**Quyết định và điều phát hiện trong lúc làm:**
- **CPA của một nhóm là tổng chi phí chia tổng CV, không phải trung bình CPA của các ad.** Ví dụ G1 và G2 gộp lại cho CPA khoảng 5,714 yên, trong khi lấy trung bình sẽ ra 8,500 yên. Có unit test riêng cho trường hợp này.
- **Fact không dùng `FINAL`**: unit test của dbt thay input bằng dữ liệu giả, mà `FINAL` chỉ chạy trên bảng thật.
- **Alias trong ClickHouse che tên cột trùng.** Sau khi viết `sum(cv) as cv`, nếu viết `sum(cv)` lần nữa thì nó thành `sum(sum(cv))` và lỗi. Đã sửa bằng cách dùng thẳng alias: `cost / cv`.
- **Mutation check cho thấy test đầu tiên ban đầu không bắt được lỗi.** Đổi CPA từ NULL thành 0 mà test vẫn pass, vì `null` trong YAML bị ép kiểu thành 0. Đã chuyển phần expected sang SQL (`format: sql`); bây giờ test báo `NULL→0.0`. Mutation đổi `desc` thành `asc` và mutation bỏ `LIMIT 1 BY` ở fact cũng đều bị bắt.
- **Unit test cần bảng rỗng của các model** (`dbt run --empty`). Chạy lệnh này vào schema thật sẽ làm rỗng bảng thật, nên `make test` dùng target `ci` với schema riêng `adops_ci`.
- **Trong DAG:**
  - `dbt_run` và `dbt_test` chạy bằng BashOperator, trong một venv riêng (`/home/airflow/dbt-venv`). dbt ghim nhiều thư viện nên tách riêng để tránh xung đột với Airflow.
  - Mỗi lúc chỉ một task dbt chạy, vì dbt dựng lại cả bảng.
  - `dbt_test` không retry và chỉ chạy data test.
  - `run_rules` là task giữ chỗ. Khi `dbt_test` fail, Airflow ghi `run_rules` là `upstream_failed` (không phải `skipped`), và task không chạy.
- **Sửa lỗi của #6:** trong Airflow 3, run kích hoạt tay mà không truyền `--logical-date` thì không có `data_interval`, nên task `plan` bị lỗi. Giờ run tay sẽ xử lý ngày JST gần nhất đã kết thúc (`run_after - 1 ngày`).
- **Còn để ngỏ:** `dbt run` rồi mới `dbt test` thì mart vẫn kịp nhận dữ liệu sai trước khi test chặn rule. Lúc chạy tay, `dbt build` dừng lại trước mart khi test của fact fail. Nếu muốn dashboard cũng không thấy dữ liệu sai thì có thể gộp hai task thành một task `dbt build`.

**Kiểm tra trên compose:**
- Chạy DAG cho một account: cả 6 task đều xanh, run xử lý ngày 27/12.
- Mart của account 1112223333 ngày 1/12 có 3 campaign với chi phí 381,275 + 275,905 + 225,842 = 883,022 yên, khớp với tổng chi phí thấy ở #3.
- Chèn một dòng có click > impression: `dbt_test` fail ở `fct_ad_daily_clicks_within_impressions`, và `run_rules` ở trạng thái `upstream_failed`. Đã xoá dòng sai rồi dựng lại.
- `dbt docs serve --port 8082` trả HTTP 200. Lineage là `ad_stats_daily → stg_ad_stats → fct_ad_daily → mart_cpa_daily`.
