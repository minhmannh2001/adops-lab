---
id: 10
title: Late conversion — lấy lại cửa sổ 28/14 ngày và ghi đè CV
type: AFK
labels: [ready-for-agent]
status: done
---
## Parent
`docs/prd.md` (story 12, 72–75)

## What to build
- **Bộ sinh dữ liệu giả:** CV của một ngày tăng dần theo thời điểm truy vấn trong 28 ngày, sau đó giữ nguyên.
- **DAG hằng ngày:** lấy lại dữ liệu Meta của 28 ngày gần nhất và Google của 14 ngày gần nhất. Tham số `lookback_days` ghi đè được cửa sổ này.
- **Loader và mart:** số CV mới phải ghi đè số cũ.

## Acceptance criteria
- [x] Unit test: CV tăng đơn điệu theo thời điểm truy vấn và không đổi sau 28 ngày.
- [x] Sau hai DAG run liên tiếp, CV của ngày D-3 tăng lên mà không sinh thêm dòng trùng.
- [x] Mart và dashboard hiện số CV mới sau DAG run kế tiếp.
- [x] Backfill với `lookback_days=0` chỉ gọi API cho đúng ngày của mỗi run.

## Blocked by
- #5
- #7

## Kết quả (28/12/2026)

Làm theo TDD qua 4 vòng, với 5 test mới: generator (chạy cho 2 nền tảng), API của fake-ads, 2 test cho planner, và 1 integration test. Tất cả đều pass: fake-ads 23, ingest 29, api 9, dbt 3.

**Giao diện:**
- `generate(seed, account, day, as_of=None)`: `as_of` là ngày gọi API. `None` nghĩa là gọi sau rất lâu, khi CV đã về đủ.
  - CV hiện ra = `floor(CV cuối × reported_share(platform, tuổi))`.
  - Tỉ lệ ghi nhận dồn về những ngày đầu, đạt 100% sau 28 ngày với Meta và 14 ngày với Google (`ATTRIBUTION_DAYS`).
- **fake-ads có "hôm nay" riêng**, mặc định là ngày thật theo JST.
  - Đổi bằng `PUT /_fake/today {"date": ...}`; gửi `null` để quay về ngày thật.
  - Hoặc đặt khi khởi động bằng biến môi trường `FAKE_TODAY`.
- `plan_jobs(..., lookback_days=None)`: `None` nghĩa là dùng `LOOKBACK_DAYS` (Meta 28, Google 14). Param của DAG giờ mặc định là `null`.
- Thêm `Warehouse.total_conversions()`.

**Quyết định và điều phát hiện trong lúc làm:**
- **Dùng `floor` trên một tỉ lệ chỉ tăng**, nên CV không bao giờ giảm, và bằng đúng CV cuối khi tỉ lệ đạt 1. Đã chạy mutation check: đổi `floor` thành `round` thì test fail, vì CV đạt đủ sớm hơn hạn.
- **CV phụ thuộc vào thời điểm gọi API, không phụ thuộc vào ngày logic của DAG.** Hai DAG run cách nhau vài phút gọi API trong cùng một ngày thật, nên CV không đổi. Vì vậy phải có "hôm nay giả" để demo được.
- **Test phải cố định "hôm nay"** vào 1/1/2030. Ngay sau khi sửa generator, test Meta đã fail vì hôm nay (28/12) mới cách 1/12 có 27 ngày, chưa đủ 28. Nếu không cố định, test sẽ pass hay fail tùy ngày chạy.
- **Không phải sửa phần nạp và mart.** `ReplacingMergeTree` cùng `fct_ad_daily` (bản nạp mới nhất thắng) đã ghi đè CV từ #3 và #7. Lần này có thêm test để chứng minh.
- **Mỗi DAG run hằng ngày giờ có 59 task fetch** (29 + 15 + 15). Backfill phải truyền `lookback_days: 0`.

**Kiểm tra trên compose (account 1112223333):**
- **Lần 1:** "hôm nay" là 28/12, chạy DAG bằng tay. Run có 15 task fetch (từ 13/12 đến 27/12). Ngày D-3 = 24/12, campaign c2 có 14 CV, CPA 20,788 yên.
- **Lần 2:** "hôm nay" là 29/12, chạy lại DAG. Campaign c2 ngày 24/12 có 16 CV, CPA 18,190 yên, thấy được cả trong mart lẫn API của dashboard. `fct_ad_daily` vẫn có đúng 18 dòng cho ngày đó.
- **Backfill 10–11/12 với `lookback_days: 0`:** mỗi run chỉ có 1 task fetch.
