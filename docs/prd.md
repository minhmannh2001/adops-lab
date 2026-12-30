---
title: "PRD: Ad Ops Lab (bản demo nền tảng vận hành quảng cáo)"
labels: [ready-for-agent]
created: 2026-12-26
source: docs/decisions.md
---

# PRD: Ad Ops Lab

**Tóm tắt:** một sản phẩm demo chạy local để học nghiệp vụ và công cụ của ngành ad-tech. Hệ thống lấy số liệu quảng cáo từ Google và Meta (dùng server giả) và hiển thị dashboard CPA. Rule tự động đề xuất hành động (tạm dừng ad, đổi ngân sách); hành động được duyệt rồi thực thi qua hàng đợi có guardrail. Số liệu được cập nhật lại khi chuyển đổi đến muộn. Mọi request đều trace được bằng OpenTelemetry.

## Thuật ngữ

PRD này dùng các thuật ngữ sau:

| Thuật ngữ | Nghĩa |
|---|---|
| Account | Tài khoản quảng cáo của một khách hàng trên một nền tảng |
| Campaign > Ad group/Ad set > Ad | Các cấp quản lý quảng cáo. Ad là đơn vị nhỏ nhất, có chi phí, impression, click và chuyển đổi |
| Conversion (CV) | Một lần khách mua hàng, đăng ký,... nhờ quảng cáo |
| CPA | Chi phí trên mỗi chuyển đổi, bằng `cost / CV`. Khi CV = 0 thì CPA không xác định, không bằng 0 |
| Late conversion | Chuyển đổi được nền tảng ghi nhận muộn. Meta chỉ chốt số liệu sau 28 ngày |
| Raw | Kết quả API giữ nguyên, chưa xử lý |
| Mart | Bảng đã tổng hợp sẵn, dành cho dashboard và rule |
| Proposal / Action | Hành động do rule đề xuất, ví dụ tạm dừng ad hoặc đặt ngân sách |
| Guardrail | Giới hạn an toàn áp lên mọi hành động |
| Idempotency key | Khoá đảm bảo một hành động chỉ được thực thi một lần, dù được gửi lại nhiều lần |
| Reconcile | Đọc trạng thái thật từ nền tảng để chốt những hành động có kết quả chưa rõ |

## Problem Statement

Tôi là backend engineer (Python/Go), sắp làm việc trong mảng ad-tech. Tôi chưa có nền tảng về nghiệp vụ quảng cáo và chưa từng xây một data pipeline kiểu ad-ops. Tôi đã đọc tài liệu về thiết kế, nhưng chưa tự tay giải các bài toán khó của ngành:
- API nền tảng bị giới hạn tần suất gọi và hay lỗi.
- Mỗi nền tảng dùng một đơn vị tiền khác nhau.
- Số liệu của những ngày đã qua vẫn thay đổi.
- Rule tự động có thể đốt tiền khách hàng nếu chạy hai lần hoặc chạy trên dữ liệu sai.

Tôi cũng chưa dùng các tool phổ biến trong ngành: Airflow, ClickHouse, dbt, S3, OpenTelemetry. Thiếu kinh nghiệm thực hành, tôi sẽ chậm bắt nhịp trong những tuần đầu đi làm.

## Solution

Xây một hệ thống ad-ops thu nhỏ, chạy trọn bằng `docker compose` trên máy cá nhân, không cần tài khoản cloud hay API thật. Hệ thống làm 4 việc:

1. **UC1, lấy số liệu:**
   - Mỗi ngày, Airflow lấy số liệu từ server giả của Google và Meta. Server giả có giới hạn tần suất, lỗi ngẫu nhiên và report bất đồng bộ.
   - Kết quả gốc được lưu vào S3 (SeaweedFS), rồi nạp idempotent vào ClickHouse.
2. **UC2, dashboard:** trang web hiển thị CPA theo account, campaign và ngày. Dữ liệu đọc từ mart do dbt tạo.
3. **UC3, rule tự động:**
   - Rule chỉ chạy khi dữ liệu đã qua `dbt test`, và ghi ra các đề xuất.
   - Người vận hành duyệt đề xuất, hoặc rule tự duyệt nếu được cấu hình như vậy.
   - Executor thực thi hành động với idempotency key và guardrail, có audit log và reconcile.
4. **UC4, chuyển đổi đến muộn:** mỗi ngày lấy lại cửa sổ 28 ngày gần nhất. Số CV của các ngày cũ được cập nhật mà không sinh dòng trùng, và dashboard cùng rule nhận được số mới.

Mọi luồng đều có trace, log và metric xem được trong Grafana. Đặc biệt, một trace đi liền từ cú click Approve trên UI, qua hàng đợi, đến lúc gọi API nền tảng.

## User Stories

Các vai trong phần này:
- **Người học:** tôi, người xây và chạy demo.
- **Người vận hành:** chị Yuki, người quản lý quảng cáo cho khách hàng.
- **Hệ thống:** các tiến trình tự động.

### Chạy và môi trường

1. Là người học, tôi muốn khởi động toàn bộ hệ thống bằng một lệnh, để không mất thời gian cài đặt.
2. Là người học, tôi muốn hệ thống chạy được hoàn toàn offline, không cần tài khoản cloud hay thẻ thanh toán, để thử nghiệm thoải mái mà không lo phát sinh phí.
3. Là người học, tôi muốn xoá sạch dữ liệu và khởi động lại từ đầu bằng một lệnh, để làm lại một kịch bản nhiều lần.
4. Là người học, tôi muốn dữ liệu giả được sinh theo seed, để mỗi lần chạy đều ra cùng số liệu và dễ đối chiếu.
5. Là người học, tôi muốn có một tài liệu ngắn mô tả các kịch bản thử, để biết nên làm gì và nên nhìn vào đâu.

### Server giả của nền tảng (fake-ads)

6. Là người học, tôi muốn server giả trả chi phí của Google bằng đơn vị micros, để phải tự xử lý việc chuẩn hoá đơn vị tiền.
7. Là người học, tôi muốn server giả của Google phân trang bằng page token, để phải viết vòng lặp lấy đủ mọi trang.
8. Là người học, tôi muốn server giả của Meta chạy report bất đồng bộ (tạo job, hỏi trạng thái, lấy kết quả), để học cách xử lý async report job.
9. Là người học, tôi muốn server giả của Meta trả số chuyển đổi trong một danh sách `actions` theo loại, để phải tự trích đúng loại `purchase`.
10. Là người học, tôi muốn server giả trả lỗi 429 kèm header cho biết mức quota đã dùng, để học cách đọc quota và giảm tốc độ gọi.
11. Là người học, tôi muốn chỉnh được tỉ lệ lỗi 500 qua cấu hình, để chủ động gây lỗi và quan sát cách hệ thống retry.
12. Là người học, tôi muốn số chuyển đổi của một ngày tăng dần theo thời điểm truy vấn trong 28 ngày rồi dừng hẳn, để mô phỏng late conversion.
13. Là người học, tôi muốn số liệu giả luôn hợp lý (click không vượt impression, chi phí không âm, CV không vượt click), để demo không sai về mặt nghiệp vụ.
14. Là người học, tôi muốn server giả có API ghi (tạm dừng ad, đặt ngân sách) và API đọc trạng thái hiện tại của ad, để executor và reconcile có chỗ để gọi.
15. Là người học, tôi muốn API ghi của server giả thỉnh thoảng timeout sau khi đã thực hiện thành công, để mô phỏng tình huống không biết lệnh đã chạy hay chưa.
16. Là người học, tôi muốn server giả ghi lại mọi lệnh ghi nhận được, để kiểm tra một hành động có bị thực thi hai lần hay không.

### UC1: Lấy số liệu

17. Là hệ thống, tôi muốn lấy số liệu theo ngày cho từng account trên từng nền tảng, để có dữ liệu cho dashboard và rule.
18. Là hệ thống, tôi muốn retry với backoff tăng dần và jitter khi gặp lỗi 500 hoặc timeout, để lỗi tạm thời không làm mất dữ liệu.
19. Là hệ thống, tôi muốn giới hạn tốc độ gọi cho từng account bằng token bucket, để không vượt quota của nền tảng.
20. Là hệ thống, tôi muốn tự giảm tốc độ khi header báo quota sắp hết hoặc khi gặp 429, để tránh bị nền tảng chặn.
21. Là hệ thống, tôi muốn dừng hẳn và báo lỗi khi đã retry quá số lần cho phép, để lỗi không bị che giấu.
22. Là hệ thống, tôi muốn lưu mọi kết quả gốc vào S3, chia thư mục theo nền tảng, account, ngày và lần chạy, để parse lại được mà không phải gọi API lần nữa.
23. Là hệ thống, tôi muốn chuẩn hoá số liệu của Google và Meta về cùng một dạng (tiền là số nguyên yên, CV là số thực), để các bước sau không phải biết dữ liệu đến từ nền tảng nào.
24. Là hệ thống, tôi muốn nạp dữ liệu vào ClickHouse theo khoá (nền tảng, ad, ngày), sao cho chạy lại bao nhiêu lần cũng không sinh dòng trùng.
25. Là người học, tôi muốn chạy bước lấy dữ liệu bằng tay qua command line mà không cần Airflow, để debug từng bước.
26. Là người học, tôi muốn số dòng trong warehouse không đổi sau khi chạy lấy dữ liệu hai lần liên tiếp, để kiểm chứng tính idempotent.
27. Là người học, tôi muốn dù đặt tỉ lệ lỗi 30% thì cuối cùng vẫn lấy đủ dữ liệu, để kiểm chứng retry.

### Điều phối bằng Airflow

28. Là hệ thống, tôi muốn chạy pipeline mỗi ngày theo thứ tự: lấy raw, nạp warehouse, dbt run, dbt test, chạy rule.
29. Là hệ thống, tôi muốn mỗi lần chạy DAG chỉ xử lý đúng khoảng ngày của nó (`data_interval`), để chạy lại hay backfill đều an toàn.
30. Là người vận hành, tôi muốn backfill số liệu của N ngày trong quá khứ bằng một lệnh, để bổ sung khi thêm account mới hoặc sau sự cố.
30a. Là người vận hành, tôi muốn backfill chỉ cho một account, để onboard khách mới mà không gọi lại API của mọi account.
30b. Là người vận hành, tôi muốn khi backfill thì tắt được phần lookback, để không gọi trùng hàng trăm lần và tốn quota.
30c. Là người vận hành, tôi muốn sửa lỗi parse bằng cách parse lại từ raw đã lưu, không phải gọi lại API.
30d. Là hệ thống, tôi muốn sau khi bị tắt vài ngày thì tự chạy bù các ngày còn thiếu.
31. Là hệ thống, tôi muốn task bị lỗi được retry riêng, không phải chạy lại cả DAG.
32. Là hệ thống, tôi muốn bỏ qua bước chạy rule khi `dbt test` fail, để không ra quyết định dựa trên dữ liệu sai.
33. Là người học, tôi muốn xem trạng thái và log của từng task trên Airflow UI, để hiểu pipeline đang chạy đến đâu.

### Biến đổi dữ liệu bằng dbt

34. Là hệ thống, tôi muốn lớp staging làm sạch và chuẩn hoá tên cột của dữ liệu thô.
35. Là hệ thống, tôi muốn bảng fact theo ngày và ad luôn chỉ lấy phiên bản mới nhất của mỗi dòng, để late conversion được phản ánh đúng.
36. Là hệ thống, tôi muốn mart tổng hợp chi phí, CV và CPA theo account, campaign và ngày, để dashboard và rule đọc nhanh.
37. Là hệ thống, tôi muốn dbt test kiểm tra khoá không trùng, không null, click ≤ impression và chi phí ≥ 0.
38. Là người học, tôi muốn xem được lineage giữa các model, để hiểu dữ liệu chảy qua các bảng ra sao.

### UC2: Dashboard

39. Là người vận hành, tôi muốn chọn một account và một khoảng ngày để xem tổng chi phí, CV và CPA.
40. Là người vận hành, tôi muốn xem số liệu theo campaign hoặc theo ngày, để tìm ra campaign đang kéo CPA lên.
41. Là người vận hành, tôi muốn những dòng chưa có CV hiển thị CPA là "—", không phải 0 hay vô cực, để không hiểu nhầm.
42. Là người vận hành, tôi muốn thấy dữ liệu đã được cập nhật đến thời điểm nào, để biết số liệu có còn mới hay không.
43. Là người vận hành, tôi muốn xem biểu đồ chi phí và CPA theo ngày, để thấy xu hướng.
44. Là người học, tôi muốn API dashboard trả tiền dạng số nguyên và có tham số lọc rõ ràng, để học cách thiết kế API cho dashboard.
45. Là người học, tôi muốn API trả lỗi 4xx rõ ràng khi tham số không hợp lệ (khoảng ngày ngược, account không tồn tại).

### UC3: Rule tự động

46. Là người vận hành, tôi muốn định nghĩa rule gồm chỉ số, phép so sánh, ngưỡng, cửa sổ ngày và hành động, ví dụ "CPA 7 ngày > 8,000 yên thì tạm dừng ad".
47. Là người vận hành, tôi muốn rule có thể là "tăng ngân sách khi CPA tốt", với mức tăng tính ra số tuyệt đối.
48. Là người vận hành, tôi muốn rule có điều kiện tối thiểu như số CV hoặc chi phí tối thiểu, để không ra quyết định trên dữ liệu quá ít.
49. Là người vận hành, tôi muốn rule không bao giờ áp lên ad chưa có CV (CPA không xác định).
50. Là người vận hành, tôi muốn bật hoặc tắt từng rule, và đặt chế độ tự duyệt hoặc cần duyệt cho từng rule.
51. Là hệ thống, tôi muốn rule chỉ dùng các chỉ số và phép so sánh nằm trong danh sách cho phép, không bao giờ `eval` chuỗi người dùng nhập.
52. Là hệ thống, tôi muốn mỗi lần chạy rule ghi ra các đề xuất, kèm lý do (chỉ số thực tế, ngưỡng, cửa sổ ngày).
53. Là hệ thống, tôi muốn chạy rule hai lần trên cùng dữ liệu không sinh ra đề xuất trùng.
54. Là người vận hành, tôi muốn xem danh sách đề xuất đang chờ, mỗi đề xuất có lý do và giá trị trước/sau dự kiến.
55. Là người vận hành, tôi muốn duyệt hoặc từ chối từng đề xuất.
56. Là người vận hành, tôi muốn bấm Approve hai lần (hoặc mạng gửi lại request) mà hành động vẫn chỉ thực thi một lần.
57. Là người vận hành, tôi muốn chạy rule ở chế độ dry-run, để xem rule sẽ làm gì mà không gọi API.

### Guardrail

58. Là người vận hành, tôi muốn mỗi lần thay đổi ngân sách bị giới hạn ở ±20% giá trị hiện tại, để rule sai không đốt tiền khách. Ví dụ: đặt 50,000 từ mức 10,000 sẽ bị giảm xuống 12,000.
59. Là người vận hành, tôi muốn mỗi ad có cooldown 24 giờ giữa hai hành động, để rule không lật qua lật lại.
60. Là người vận hành, tôi muốn mỗi account có giới hạn số hành động mỗi ngày.
61. Là người vận hành, tôi muốn có kill switch toàn hệ thống, bật lên là executor ngừng thực thi mọi hành động ngay.
62. Là người vận hành, tôi muốn thấy hành động nào bị guardrail chặn hoặc giảm bớt, kèm lý do.

### Executor và reconcile

63. Là hệ thống, tôi muốn executor chạy như một tiến trình riêng và lấy hành động đã duyệt từ hàng đợi Postgres, để tách khỏi Airflow.
64. Là hệ thống, tôi muốn nhiều executor chạy song song không bao giờ lấy trùng một hành động.
65. Là hệ thống, tôi muốn idempotency key được ghi trước khi gọi API, để executor chết giữa chừng thì lần chạy sau không thực thi lại.
66. Là hệ thống, tôi muốn luôn gửi giá trị tuyệt đối (đặt ngân sách bằng X), không gửi giá trị tương đối, để retry vẫn cho cùng kết quả.
67. Là hệ thống, tôi muốn hành động lỗi tạm thời được retry có giới hạn, còn hành động lỗi vĩnh viễn thì chuyển sang FAILED.
68. Là hệ thống, tôi muốn hành động bị timeout chuyển sang UNKNOWN, không đoán là thành công hay thất bại.
69. Là hệ thống, tôi muốn job reconcile đọc trạng thái thật của ad từ nền tảng, rồi chuyển hành động UNKNOWN sang DONE hoặc thực thi lại.
70. Là hệ thống, tôi muốn hành động bị kẹt vì executor chết sẽ được tiến trình khác lấy lại sau khi hết hạn lease.
71. Là người vận hành, tôi muốn xem audit log của mọi hành động: ai hoặc rule nào đề xuất, ai duyệt, giá trị trước và sau, kết quả, thời gian.

### UC4: Chuyển đổi đến muộn

72. Là hệ thống, tôi muốn mỗi ngày lấy lại số liệu Meta của 28 ngày gần nhất và của Google trong một cửa sổ ngắn hơn, để bắt được late conversion.
73. Là hệ thống, tôi muốn số CV mới ghi đè số cũ mà không sinh dòng trùng.
74. Là người vận hành, tôi muốn dashboard và rule thấy số CV mới sau lần chạy kế tiếp.
75. Là người học, tôi muốn xem được số CV của một ngày thay đổi qua các lần chạy, để thấy rõ late conversion.

### Trace, log, metric

76. Là người học, tôi muốn mỗi request HTTP vào API hoặc ra fake-ads đều có span, để xem thời gian của từng bước.
77. Là người học, tôi muốn các truy vấn Postgres và ClickHouse có span riêng, để thấy truy vấn nào chậm.
78. Là người học, tôi muốn có một trace đi liền từ cú click Approve qua API, hàng đợi, executor đến fake-ads, kể cả các lần retry.
79. Là người học, tôi muốn mỗi dòng log là JSON có `trace_id`, để từ trace bấm sang được log liên quan.
80. Là người học, tôi muốn có metric về số lỗi 429/500, độ trễ của executor và độ tươi của dữ liệu, để vẽ dashboard Grafana.
81. Là người học, tôi muốn khi đặt tỉ lệ lỗi cao thì thấy ngay các lần retry trên trace và lỗi tăng vọt trên metric.
82. Là người học, tôi muốn log của task Airflow có `dag_run_id`, để nối task với log của nó.

## Implementation Decisions

### Stack và triển khai

- Toàn bộ code backend viết bằng Python. Frontend dùng React (Vite). Mọi service chạy trong một file `docker compose`, local, không dùng cloud.
- Các service: fake-ads, Postgres, ClickHouse, SeaweedFS (S3), Airflow (một container `standalone`: api-server, scheduler, dag-processor), API, executor, web UI và `grafana/otel-lgtm`.
- Bộ nhớ ước tính khoảng 6 GB. Riêng phần hạ tầng (issue #1) đang dùng khoảng 0.95 GB. Yêu cầu RAM đã ghi trong README.

### Các module

Các module sâu được đánh dấu ★: giao diện nhỏ và ổn định, bên trong nhiều logic, test riêng được.

1. **★ Bộ sinh dữ liệu giả.** Giao diện: nhận seed, account, ngày và thời điểm truy vấn, trả về số liệu từng ad của ngày đó. Cam kết:
   - Cùng đầu vào thì cùng đầu ra.
   - Số liệu luôn hợp lý: click ≤ impression, CV ≤ click, chi phí ≥ 0.
   - CV tăng đơn điệu theo thời điểm truy vấn và không đổi sau 28 ngày.
   - **Đã chốt ở issue #10:** tỉ lệ ghi nhận dồn về những ngày đầu, đủ 100% sau 28 ngày với Meta và 14 ngày với Google. "Hôm nay" của fake-ads đổi được qua `PUT /_fake/today` hoặc biến `FAKE_TODAY` để demo; test cố định "hôm nay" vào năm 2030.
   - Phải có sẵn một ad không có CV nào (để kiểm thử trường hợp CPA không xác định).
2. **fake-ads HTTP.** Lớp mỏng phía trên module 1, có ba nhóm endpoint:
   - Google: dữ liệu dạng hàng, tiền tính bằng micros, phân trang bằng page token.
   - Meta: tạo report job, hỏi trạng thái job, lấy kết quả. Số chuyển đổi nằm trong `actions[]`.
   - Ghi: tạm dừng ad, đặt ngân sách, đọc trạng thái ad.

   Các lỗi giả lập (429 kèm header quota, 500, timeout sau khi đã ghi) được bật bằng biến môi trường. Server lưu nhật ký mọi lệnh ghi nhận được.
3. **★ Resilient caller.**
   - Bọc mọi lời gọi HTTP ra nền tảng: retry khi lỗi tạm thời (500, timeout, 429), backoff tăng dần có jitter, giới hạn số lần thử.
   - Có token bucket riêng cho từng account. Đọc header quota để giảm tốc.
   - Đồng hồ (clock) được truyền vào từ ngoài, để test không phải chờ thật.
4. **★ Platform adapter Google/Meta.** Chung một giao diện gồm hai thao tác:
   - Lấy raw pages của một account trong một khoảng ngày. Phân trang và async job được giấu bên trong.
   - Chuẩn hoá raw thành bản ghi số liệu ngày theo ad.

   Thêm nền tảng mới chỉ cần thêm adapter mới và đăng ký vào registry.
5. **Raw store.**
   - Ghi kết quả gốc vào S3 (SeaweedFS), qua S3 API chuẩn (boto3).
   - Đường dẫn phân vùng theo nền tảng, account, ngày và mã lần chạy.
   - Không bao giờ ghi đè file cũ.
   - **Đã chốt ở issue #16:** parse lại bằng CLI (`make reparse`), không qua tham số DAG. `latest()` lấy file raw mới nhất của mỗi partition (tên run có micro giây); adapter không có HTTP client; partition thiếu raw được liệt kê và trả mã thoát 1.
6. **★ Warehouse loader.**
   - Nạp bản ghi đã chuẩn hoá vào ClickHouse.
   - Bảng dùng engine `ReplacingMergeTree`, khoá theo (nền tảng, ad, ngày), cột phiên bản là thời điểm nạp.
   - Chạy lại không sinh dòng trùng khi đọc với FINAL hoặc qua dbt.
7. **dbt project (dbt-clickhouse).**
   - Ba lớp: staging, fact theo ngày và ad (khử trùng lặp, lấy phiên bản mới nhất), mart CPA theo account, campaign và ngày.
   - Các test: unique, not_null, click ≤ impression, chi phí ≥ 0.
   - **Đã chốt ở issue #7 (28/12/2026):**
     - Các model: `stg_ad_stats` (view), `fct_ad_daily` (mỗi dòng một ad × ngày, giữ bản nạp mới nhất bằng `LIMIT 1 BY`), `mart_cpa_daily` (mỗi dòng một account × campaign × ngày).
     - CPA của nhóm bằng tổng chi phí chia tổng CV, trả NULL khi CV = 0.
     - Fact và mart dựng lại toàn bộ mỗi lần chạy, vì dữ liệu còn nhỏ.
     - Unit test của dbt dùng target `ci` với schema riêng `adops_ci`. Data test chạy trên dữ liệu thật.
     - dbt cài trong venv riêng bên trong image Airflow.
8. **Airflow DAG.**
   - Lớp mỏng, chỉ gọi các module trên.
   - Một DAG chạy hằng ngày, bật catchup.
   - Lịch chạy dùng `CronDataIntervalTimetable` với timezone `Asia/Tokyo`. Trong Airflow 3, nếu chỉ viết `@daily` thì khoảng `data_interval` có độ dài bằng 0. "Một ngày" phải tính theo giờ JST của khách.
   - Task lấy ngày cần xử lý từ `data_interval_start`, không bao giờ dùng `now()`/`today()`. Nhờ vậy chạy lại, retry hay backfill đều xử lý đúng ngày đó.
   - Tham số DAG run (conf):
     - `account_id`: bỏ trống thì chạy mọi account; truyền vào thì chỉ chạy một account, dùng khi onboard.
     - `lookback_days`: ghi đè cửa sổ lấy lại mặc định. Khi backfill nên đặt 0, để không gọi trùng N × 28 lần.
   - Các task theo thứ tự: lấy raw, nạp warehouse, dbt run, dbt test, chạy rule. Bước chạy rule chỉ chạy khi dbt test pass.
   - Cửa sổ lấy lại: Meta 28 ngày, Google 14 ngày.
   - **Đã chốt ở issue #6 (28/12/2026):**
     - DAG `adops_daily` gồm 3 task: `plan`, rồi `fetch` (mỗi account × ngày một task, qua dynamic task mapping), rồi `load`. Các task `dbt_run`, `dbt_test` và `run_rules` (giữ chỗ) đã thêm ở #7; logic rule làm ở #11.
     - Planner là hàm thuần. Nó đổi `data_interval_start` (ở dạng UTC) sang JST rồi mới lấy ngày.
     - `run_id` dùng `run_after`, tức thời điểm cuối khoảng. Ví dụ `scheduled__2026-12-27T15:00:00+00:00` là run của ngày 27/12 JST.
     - Backfill chỉ chạy khi DAG không pause.
     - Mặc định `lookback_days` là 0 cho đến #10. Từ #10, giá trị mặc định là `null`, nghĩa là dùng cửa sổ của từng nền tảng (Meta 28, Google 14), tức 59 task fetch mỗi ngày; backfill truyền 0.
     - `max_active_runs=2`, mỗi task retry 2 lần.
     - Airflow 3.4.1 chạy bằng `standalone` với LocalExecutor, metadata lưu trong database `airflow` trên Postgres, UI ở cổng 8081.
   - **Phân biệt backfill với lookback:**
     - Lookback chạy trong mọi DAG run hằng ngày, để xử lý dữ liệu đang thay đổi theo cách bình thường (late conversion, UC4).
     - Backfill tạo DAG run cho các ngày trong quá khứ, khi dữ liệu thiếu hoặc sai. Airflow 3 dùng lệnh `airflow backfill create`, hoặc bấm trên UI, hoặc gọi REST API. Nên giới hạn số DAG run chạy song song để không vượt quota.
   - **Các luồng sinh ra backfill:**
     - Hệ thống tắt hoặc DAG bị pause vài ngày: catchup tự tạo bù các DAG run còn thiếu.
     - Onboard account mới: backfill N ngày, chỉ cho account đó.
     - Sự cố API hoặc bug ở adapter: backfill khoảng ngày bị ảnh hưởng.
     - Chỉ sai ở bước parse: parse lại từ raw trong S3, không gọi API.
     - Sửa logic dbt: chạy dbt full-refresh, không cần backfill Airflow.
9. **★ Rule engine.**
   - Hàm thuần, không I/O.
   - Đầu vào: danh sách rule và số liệu theo cửa sổ ngày. Đầu ra: danh sách đề xuất kèm lý do.
   - Định nghĩa rule là JSON: chỉ số, phép so sánh, ngưỡng, cửa sổ ngày, điều kiện tối thiểu, hành động và tham số, chế độ tự duyệt.
   - Chỉ số và phép so sánh lấy từ danh sách cho phép. Ad có CPA không xác định thì bị loại.
   - **Đã chốt ở issue #11:** package `rules/` (`adops_rules`). Engine `evaluate(rules, ad_days, ad_states, window_end)` đọc `fct_ad_daily` (không đọc mart vì rule tác động theo ad). Rule kiểm tra bằng pydantic `Literal` (metric `cpa|cost|cv`, op `> >= < <=`, action `pause | set_budget(change_pct)`), so sánh bằng module `operator`. Idempotency key `rule:platform:ad:window_end`, `ON CONFLICT DO NOTHING`. Migration SQL đánh số, chạy một lần bởi service compose `migrate` trước khi API/Airflow khởi động; app không tự chạy DDL. Rủi ro đã thấy: CV đến muộn làm CPA mấy ngày gần nhất cao giả, rule có thể dừng nhầm; chưa xử lý (dùng `min_cv` hoặc lùi cửa sổ).
10. **★ Guardrail.**
    - Hàm thuần.
    - Đầu vào: hành động dự kiến, trạng thái hiện tại của ad, lịch sử hành động, cấu hình.
    - Đầu ra: cho phép, cho phép nhưng giảm giá trị (clamp), hoặc từ chối, kèm lý do.
    - Các quy tắc: thay đổi ngân sách tối đa ±20%, cooldown 24 giờ cho mỗi ad, giới hạn số hành động mỗi account mỗi ngày, kill switch.
    - **Đã chốt ở issue #13:** guardrail so với ngân sách **thật** của ad lúc thực thi (đọc từ fake-ads), không so với lúc đề xuất. Lịch sử lấy từ bảng `actions` (DONE/EXECUTING). Giới hạn mỗi ngày tính theo ngày JST, mặc định 10. Kill switch không nằm trong hàm guardrail: nó được kiểm tra trong câu claim, bật thì action chờ ở APPROVED thay vì BLOCKED.
11. **★ Action executor.**
    - Lấy hành động từ bảng `actions` trong Postgres bằng `FOR UPDATE SKIP LOCKED`, kèm lease có thời hạn.
    - Ghi idempotency key, gọi API ghi qua resilient caller, rồi cập nhật trạng thái.
    - Có thêm job reconcile cho các hành động UNKNOWN.
    - **Đã chốt ở issue #12:** code ở `adops_rules/executor.py`, chạy như service compose `executor` (dùng image của API). Lease 30 giây; commit EXECUTING trước khi gọi API; lỗi tạm thời chưa retry (#14). Trace nối qua hàng đợi bằng cột `traceparent`: span `execute action` là con của span Approve. fake-ads có một API ghi chung `POST /_state/ads/{ad_id}` và nhật ký `GET /_state/writes`.
    - **Đã chốt ở issue #14:** retry ở cấp hàng đợi (`attempts`, `retry_at` lùi 10 giây × số lần, tối đa 3), caller của executor không tự retry để timeout không bị gửi lại mù. Reconcile gộp UNKNOWN và EXECUTING hết lease vào một chỗ: đọc trạng thái thật của ad rồi DONE hoặc APPROVED. Giá trị sẽ gửi được ghi vào DB trước khi gọi API.
    - **Đã chốt ở issue #15:** audit ghi bằng trigger Postgres trên `actions` (không ghi trong code), actor lấy từ cột `actions.actor`; bảng `audit` chặn sửa/xoá bằng trigger. Rule `auto` tự duyệt ngay khi lưu đề xuất, actor `rule`, vẫn qua guardrail.
12. **API (FastAPI).**
    - Đọc CPA và độ tươi dữ liệu từ ClickHouse.
    - Quản lý rule, đề xuất, duyệt hoặc từ chối, và audit log trong Postgres.
    - **Đã chốt ở issue #8 (28/12/2026):**
      - API đọc `fct_ad_daily`, cộng dồn theo khoảng ngày rồi mới chia để ra CPA. Hàm `cpa()` là chỗ duy nhất làm phép chia.
      - `data_as_of` là giá trị `loaded_at` lớn nhất của account, có kèm múi giờ.
      - API ở cổng 8090, Web ở cổng 5173 (nginx chuyển `/api` sang API).
      - Telemetry dùng lại `adops_ingest.telemetry`.
    - **Đã chốt ở issue #9 (28/12/2026):**
      - Tham số `group_by=ad|campaign|day`, cả ba cách đều đọc `fct_ad_daily`. Khi nhóm theo ngày, `WITH FILL` chèn đủ các ngày trống.
      - Dashboard có hai biểu đồ (chi phí, CPA) dùng chung trục ngày, không dùng hai trục Y.
      - Client ClickHouse của API tắt session, để chạy được nhiều truy vấn song song.
      - `mart_cpa_daily` hiện không được API đọc.
13. **Web UI (React).** Ba trang:
    - Dashboard: bảng và biểu đồ CPA, có lọc.
    - Đề xuất: danh sách, Approve/Reject.
    - Audit log.
14. **Telemetry helper.**
    - Một hàm khởi tạo dùng chung cho mọi service Python.
    - Cài OTel SDK, exporter OTLP, auto-instrumentation cho FastAPI, httpx và psycopg.
    - Log JSON có `trace_id`. Cung cấp tiện ích tạo span thủ công cho ClickHouse.
    - **Đã chốt ở issue #17:** log gửi thêm vào Loki qua OTLP (cùng `setup_telemetry`), mỗi bản ghi mang `trace_id`/`span_id`, nên từ span trong Tempo bấm "Related logs" ra đúng log. Độ tươi dữ liệu là gauge `adops_data_age_seconds` do API phát (Grafana của lgtm không có plugin ClickHouse). Dashboard "Ad Ops Lab" provision từ file. Process ngắn (task Airflow) chỉ export counter một lần nên panel lỗi dùng `last_over_time` thay `increase()`. fake-ads lưu trạng thái ad ra file trên volume để build lại không mất.

### Trạng thái của hành động

Mỗi hành động đi qua các trạng thái sau:

```
PROPOSED ──approve / auto──► APPROVED ──claim──► EXECUTING ──ok──► DONE
    │                            │                    │
  reject                     guardrail deny           ├─ lỗi tạm thời ──► APPROVED (retry, giới hạn số lần)
    ▼                            ▼                    ├─ lỗi vĩnh viễn ─► FAILED
 REJECTED                     BLOCKED                 └─ timeout ───────► UNKNOWN ──reconcile──► DONE | APPROVED
DRY_RUN: kết quả khi rule chạy ở chế độ dry-run, không bao giờ được thực thi
EXECUTING quá hạn lease thì tiến trình khác được claim lại.
```

### Dữ liệu

- **Postgres:**
  - account (có `tenant_id` để sau này mở rộng)
  - rule
  - action: khoá unique trên idempotency key; có cột trạng thái, giá trị trước/sau, lý do, lease, số lần thử và `traceparent`
  - audit (không bao giờ sửa)
  - system flag (kill switch)
- **Idempotency key của hành động:** ghép từ rule, nền tảng, đối tượng và ngày cuối của cửa sổ dữ liệu. Đề xuất trùng sẽ bị khoá unique chặn lại.
- **ClickHouse:** bảng số liệu ngày theo ad, khoá (nền tảng, ad, ngày). Lưu thêm campaign và account để tổng hợp. Tiền là số nguyên yên, CV là số thực.
- **S3 (SeaweedFS):** một bucket `raw`, mỗi lần gọi API là một file JSON.

### API

- Đọc CPA của một account: tham số khoảng ngày và cách nhóm (theo campaign hoặc theo ngày). CPA trả null khi CV = 0. Có kèm thời điểm dữ liệu mới nhất.
- Danh sách đề xuất: lọc theo trạng thái.
- Duyệt và từ chối đề xuất. Gọi lặp lại không có tác dụng phụ và trả về trạng thái hiện tại.
- Bật hoặc tắt kill switch.
- Đọc audit log.
- Lỗi đầu vào trả về 4xx với thông báo rõ ràng.

### Trace xuyên qua hàng đợi

Khi một hành động được duyệt, API ghi `traceparent` hiện tại vào dòng action. Executor đọc giá trị đó và tạo span con dưới cùng trace. Các lần retry là các span con của cùng trace.

## Testing Decisions

- **Một test tốt chỉ kiểm tra hành vi nhìn thấy từ bên ngoài**, qua giao diện của module: đầu vào, đầu ra và các tác dụng phụ quan sát được (dòng trong DB, lời gọi tới fake-ads). Không kiểm tra hàm private hay thứ tự gọi nội bộ. Refactor mà không đổi hành vi thì test không được vỡ.
- **Unit test (không cần container):**
  - Bộ sinh dữ liệu giả: tính tất định, các bất biến số liệu, CV tăng đơn điệu rồi chốt sau 28 ngày.
  - Resilient caller: retry đúng loại lỗi, dừng sau số lần tối đa, token bucket với đồng hồ giả.
  - Adapter: chạy với fake-ads trong tiến trình hoặc qua một transport giả. Kiểm tra lấy đủ các trang, chờ async job, chuẩn hoá micros thành yên và trích `purchase` từ `actions`.
  - Rule engine: chọn đúng ad. Ví dụ G1 có CPA 15,000 lớn hơn ngưỡng 8,000 nên bị chọn; G2 có CPA 2,000 thì không; M1 có 0 CV nên không bị chọn.
  - Guardrail: clamp 50,000 xuống 12,000, cooldown, giới hạn mỗi ngày, kill switch.
- **Integration test (Postgres và ClickHouse chạy trong container):**
  - Loader: nạp hai lần thì số dòng không đổi. Late conversion ghi đè số cũ.
  - Executor: approve hai lần chỉ có một lời gọi tới fake-ads. Hai executor song song không lấy trùng việc. Ghi xong rồi timeout thì vào UNKNOWN và được reconcile thành DONE. Lease hết hạn thì có tiến trình khác lấy lại.
- **dbt test:** các ràng buộc dữ liệu trong mart và fact. Pipeline chặn bước chạy rule khi dbt test fail.
- **Không test:** web UI và DAG Airflow (chỉ là lớp mỏng). Hai phần này kiểm tra bằng cách chạy tay các kịch bản trong README.
- **Tham chiếu:** một bản prototype một file (không có trong repo) đã có các self-check theo đúng phong cách này: ingest hai lần không trùng, late conversion được cập nhật, rule chỉ chọn G1, executor chạy lại không gọi API lần hai, clamp ngân sách, dry-run, token bucket với đồng hồ giả. Có thể chuyển các kiểm tra đó thành bộ test đầu tiên.

## Out of Scope

- Gọi API thật của Google Ads hoặc Meta, và OAuth thật.
- Deploy lên cloud (AWS hay GCP), Terraform, CI/CD.
- Multi-tenant đầy đủ, đăng nhập, phân quyền. Chỉ có sẵn cột `tenant_id`.
- Gợi ý bằng AI/LLM (UC6). Có thể làm sau khi xong M5.
- Redis cache cho dashboard.
- OTel tích hợp sẵn của Airflow (vẫn đang thử nghiệm).
- E2E test cho UI. Giao diện đẹp hay responsive.
- Nền tảng quảng cáo khác ngoài Google và Meta.

## Further Notes

- **Mục đích là học, không phải dùng cho production.** Khi phải chọn, ưu tiên cách làm thể hiện rõ một bài toán của ngành (idempotency, late conversion, rate limit) hơn là cách ngắn gọn nhất.
- **Thứ tự làm theo lát cắt dọc,** mỗi mốc chạy được từ đầu đến cuối:

  | Mốc | Nội dung |
  |---|---|
  | M0 | Compose chạy fake-ads và hạ tầng (Postgres, ClickHouse, SeaweedFS, otel-lgtm) |
  | M1 | Lấy dữ liệu chạy tay, có OTel |
  | M2 | Airflow, dbt và dbt test |
  | M3 | Dashboard |
  | M4 | Rule, executor, Approve, reconcile |
  | M5 | Late conversion |

  Tiêu chí hoàn thành của từng mốc nằm trong `docs/decisions.md`.
- **Đã chốt ở issue #1 (27/12/2026):**
  - Seed gồm 3 account, khoảng 50 ad, 60 ngày.
  - Máy là Apple M4 (arm64), RAM 16 GB, Docker được cấp khoảng 10 GB.
  - Lưu trữ S3 dùng SeaweedFS thay cho MinIO, vì MinIO đã gỡ image khỏi Docker Hub và quay.io vào năm 2025. Vẫn là S3 API nên thiết kế không đổi.
- **Ví dụ số liệu dùng xuyên suốt** (khách hàng giả định Hana Cosmetics, CPA mục tiêu 8,000 yên):

  | Ad | Chi phí | CV | CPA |
  |---|---|---|---|
  | G1 | 60,000 | 4 | 15,000 |
  | G2 | 20,000 | 10 | 2,000 |
  | M1 | 12,000 | 0 | không xác định |
