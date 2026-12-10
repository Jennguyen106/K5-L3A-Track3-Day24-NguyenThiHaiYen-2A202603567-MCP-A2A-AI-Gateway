# Báo cáo Day 24 · Track 3 · Nguyễn Thị Hải Yến · 2A202603567

Fork: <điền URL fork>

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: <điền mã commit>

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Server không tiêm lỗi nên không có lời gọi nào cần thử lại; lần chạy `dev` cùng code đã cho 398 `requests`, 0 `retries`, 0 fallback. |
| `fault=0.05` | khoảng 20 (≈ 398 × (0,05 + 0,05²)) | 0 | Mỗi lời gọi lỗi với xác suất 5 %, `ResilientGateway` thử lại tối đa 3 lần. Một request chỉ hỏng hẳn khi cả 3 lần đều lỗi: xác suất 0,05³ = 0,0125 %, kỳ vọng ≈ 0,05 request hỏng trên 398, nên gần như chắc chắn không có lỗi lọt qua. |
| `fault=0.2` | khoảng 95 (≈ 398 × (0,2 + 0,2²)) | 0 | Xác suất một request hỏng hẳn = 0,2³ = 0,8 %, kỳ vọng ≈ 3 request hỏng trên 398 (`failures` khoảng 1–6). Nhưng `workflow.py` gọi tool bằng `gateway.try_call`, không để `GatewayError` lan lên CLI, nên `fallback_cases` vẫn là 0; thay vào đó khoảng 3 case sẽ tự hạ cấp (ví dụ `insufficient_evidence` / `needs_investigation`) và có thể sai nghiệp vụ. `server_calls` dự đoán ≈ `requests` + `retries` ≈ 490. |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

<điền đối chiếu>

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.05` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.2` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? <điền>
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? <điền>
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? <điền>

## 2. Naive so với resilient (`day24 simulate`)

<điền bảng kết quả `day24 simulate`>

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó: <điền>

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

<điền case_id và phân tích>

### 3.2 Một case có `data_conflicts`

<điền case_id và phân tích>

### 3.3 Một case bạn làm sai hoặc không chắc

<điền case_id, vì sao sai hoặc không chắc, sẽ sửa thế nào>

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | <điền> |
| Lời khiếu nại sinh từ mẫu câu | <điền> |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | <điền> |
| Chấm bằng scorer so với đáp án có sẵn | <điền> |

## 5. Ghi nhận hỗ trợ

AI đã dùng (công cụ, cho phần nào), tài liệu đã đọc, người đã trao đổi:

<điền>

## 6. Bonus (nếu làm)

<điền: bài nào, thư mục `advanced/...`, cách chạy, ảnh chụp hoặc GIF, test>
