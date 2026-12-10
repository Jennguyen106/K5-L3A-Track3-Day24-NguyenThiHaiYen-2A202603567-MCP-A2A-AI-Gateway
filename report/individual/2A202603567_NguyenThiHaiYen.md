# Báo cáo Day 24 · Track 3 · Nguyễn Thị Hải Yến · 2A202603567

Fork: https://github.com/Jennguyen106/K5-L3A-Track3-Day24-NguyenThiHaiYen-2A202603567-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: `37dc9a9` (12:20:39 +07:00, tức 05:20:39Z), trước lần chạy `fault=0` đầu tiên lúc 05:30:41Z trong `results/runs.csv`.

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Server không tiêm lỗi nên không có lời gọi nào cần thử lại; lần chạy `dev` cùng code đã cho 398 `requests`, 0 `retries`, 0 fallback. |
| `fault=0.05` | khoảng 20 (≈ 398 × (0,05 + 0,05²)) | 0 | Mỗi lời gọi lỗi với xác suất 5 %, `ResilientGateway` thử lại tối đa 3 lần. Một request chỉ hỏng hẳn khi cả 3 lần đều lỗi: xác suất 0,05³ = 0,0125 %, kỳ vọng ≈ 0,05 request hỏng trên 398, nên gần như chắc chắn không có lỗi lọt qua. |
| `fault=0.2` | khoảng 95 (≈ 398 × (0,2 + 0,2²)) | 0 | Xác suất một request hỏng hẳn = 0,2³ = 0,8 %, kỳ vọng ≈ 3 request hỏng trên 398 (`failures` khoảng 1–6). Nhưng `workflow.py` gọi tool bằng `gateway.try_call`, không để `GatewayError` lan lên CLI, nên `fallback_cases` vẫn là 0; thay vào đó khoảng 3 case sẽ tự hạ cấp (ví dụ `insufficient_evidence` / `needs_investigation`) và có thể sai nghiệp vụ. `server_calls` dự đoán ≈ `requests` + `retries` ≈ 490. |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

- `fault=0`: đúng. 398 `requests`, 0 `retries`, 0 `fallback_cases`.
- `fault=0.05`: `fallback_cases` = 0 và `failures` = 0 đúng như dự đoán. `retries` thực tế là 27, cao hơn dự đoán ≈ 20 khoảng 35 %. Lỗi được tiêm ngẫu nhiên độc lập cho từng lời gọi nên con số dao động quanh kỳ vọng; với 398 request, độ lệch chuẩn của số lần lỗi lần đầu là √(398 × 0,05 × 0,95) ≈ 4,3, nên 27 nằm trong khoảng ±2 độ lệch chuẩn.
- `fault=0.2`: `retries` thực tế 106 so với dự đoán ≈ 95; `failures` thực tế 4 (`transient`) so với dự đoán ≈ 3; `fallback_cases` = 0 đúng như dự đoán, vì agent dùng `try_call` nên lỗi không lan lên CLI.
- Điều dự đoán **sai**: tôi đoán `requests` giữ nguyên 398, thực tế giảm còn 391. Cơ chế: khi `get_order` hỏng hẳn ở `L3A_MOCK_018` và `L3A_MOCK_098`, order-agent báo `ORDER_SOURCE_UNREACHABLE` và coordinator dừng điều tra case đó, nên các lời gọi phía sau không diễn ra (case 018 bỏ 4 lời gọi `get_order_items`, `get_refunds`, `get_payments`, `get_policy`; case 098 bỏ 3 lời gọi `get_order_items`, `get_payments`, `get_policy`): 398 − 7 = 391.

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | `1e5dffb5133f` | 398 | 398 | 0 | 0 | 0 |
| `fault=0.05` | `1e5dffb5133f` | 398 | 425 | 27 | 0 | 0 |
| `fault=0.2` | `1e5dffb5133f` | 391 | 497 | 106 | 4 (`transient`) | 0 |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? Ở `fault=0.05`, 27 lần thử lại che được toàn bộ lỗi: 0 `failures` trên 398 `requests`. Ở `fault=0.2`, 106 lần thử lại cứu được phần lớn nhưng còn 4 `failures` trên 391 `requests` (≈ 1,0 %, gần mức lý thuyết 0,2³ = 0,8 %), tức là với 3 lần thử, retry bắt đầu để lọt lỗi khi tỷ lệ lỗi lên tới 0,2.
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? `requests` đếm lời gọi logic của agent, `server_calls` đếm số lần thật sự gửi tới server; mỗi lần thử lại là thêm một `server_call` cho cùng một request. Vì vậy chênh lệch đúng bằng `retries`: `fault=0.05`: 425 − 398 = 27; `fault=0.2`: 497 − 391 = 106. Ở `fault=0`, `server_calls` = `requests` = 398 và `cache_hits` = 0 vì workflow không gọi lặp cùng (case_id, tool, args) trong một case.
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? CLI báo `fallback_cases` = 0, nhưng 4 lỗi vẫn ảnh hưởng 4 case qua cơ chế tự hạ cấp của agent (`try_call`):
  - `L3A_MOCK_018`: `get_order` hỏng → `insufficient_evidence`, confidence 0,2, hoàn 0 BRL (ở `fault=0` là `canceled_order_paid`, hoàn 433,59 BRL).
  - `L3A_MOCK_098`: `get_order` hỏng → `insufficient_evidence`, hoàn 0 BRL (ở `fault=0` là `duplicate_charge`, hoàn 46,34 BRL).
  - `L3A_MOCK_029`: `get_payments` hỏng → `insufficient_evidence` (`PAYMENT_EVIDENCE_MISSING`), hoàn 0 BRL (ở `fault=0` là `payment_mismatch`, hoàn 13,05 BRL).
  - `L3A_MOCK_078`: `get_order_items` hỏng nhưng kết luận vẫn là `unavailable_order_paid`, hoàn 80,19 BRL, vì đơn hết hàng vốn có `items: []`; tuy nhiên output thiếu evidence `item` nên điểm evidence của case này giảm.
  - Hệ thống không đoán dữ liệu khi thiếu evidence: 3 case chuyển `needs_investigation` thay vì kết luận sai. Bài nộp được chấm theo lần chạy `final` ở `fault=0`, nên 4 case này được điều tra lại đầy đủ.

## 2. Naive so với resilient (`day24 simulate`)

```text
scenario           naive   calls | resilient calls retry dedup llm           detail
-----------------------------------------------------------------------------------
happy_path         OK          4 | OK            4     0     0 -
transient_timeout  CRASH       2 | OK            3     1     0 -             naive: TimeoutError: MCP tool get_payments timed out
server_503_twice   CRASH       1 | OK            4     2     0 -             naive: RuntimeError: MCP tool get_order failed: 503 service unavailable
hung_call          OK          2 | OK            3     1     0 -
full_outage        CRASH       2 | FALLBACK      4     2     0 -             transient -> insufficient_evidence
not_found          CRASH       1 | FALLBACK      1     0     0 -             not_found -> insufficient_evidence
bad_response       CRASH       2 | FALLBACK      2     0     0 -             invalid_response -> insufficient_evidence
duplicate_calls    OK          5 | OK            2     0     3 -
llm_primary_down   CRASH       1 | OK            1     0     0 secondary     naive: LLMError: overloaded
llm_bad_json       CRASH       1 | OK            1     0     0 secondary     naive: ValueError: no JSON object in response
llm_all_down       CRASH       1 | FALLBACK      1     0     0 rule_fallback LLM down -> rule
```

Tổng hợp: trên 11 kịch bản, hệ naive crash 8 kịch bản; hệ resilient không crash kịch bản nào (7 OK, 4 FALLBACK an toàn về `insufficient_evidence` hoặc rule).

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó:

- **`server_503_twice`** (crash): hệ naive gọi `get_order` 1 lần, nhận `503 service unavailable` và crash. Trong `resilience.py`, `classify()` thấy chữ `503`/`unavailable` thuộc `TRANSIENT_MARKERS` nên xếp lỗi là `ErrorKind.TRANSIENT`; `_call_with_retry()` thử lại tối đa `RetryPolicy.max_attempts` = 3 lần, chờ theo exponential backoff có jitter (`RetryPolicy.delay`: 0,5 s rồi 1 s, ±25 %). Kết quả: 4 lời gọi, 2 retry, OK.
- **`duplicate_calls`** (gọi trùng): hệ naive gửi 5 lời gọi lên server cho cùng một yêu cầu; hệ resilient chỉ gửi 2, có 3 lần gộp trùng (`dedup` = 3). Cơ chế: `idempotency_key(case_id, tool, args)` tạo khoá ổn định cho mỗi yêu cầu logic; kết quả thành công được lưu trong `_results` (gọi lại thì trả bản sao, tăng `cache_hits`), và yêu cầu trùng đang chạy dở chờ chung một future trong `_inflight` (tăng `inflight_joins`), nên server không bị gọi lặp và không cấp thêm `evidence_ref` mới cho cùng một câu hỏi.

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

Số liệu lấy từ lần chạy `final` (05:44:22Z trong `results/runs.csv`), `outputs/` và `traces/trace.jsonl`.

### 3.1 Một case `insufficient_evidence`

**`L3A_MOCK_007`**. Khách viết: *"I paid for order 17730abf… and never heard back. What happened?"*

- coordinator giao `LOOKUP_ORDER` cho order-agent. order-agent gọi `get_order(order_id=17730abf…)` và
  nhận evidence `ev_MOCK_R32k94agsM7mWCpGnM-_aepufzu4HnD9` với `data.found = false` (kèm cảnh báo
  "entity not found in source system"), handoff `ORDER_NOT_FOUND`.
- Kết luận: `insufficient_evidence`, `needs_investigation`, confidence 0,2, hoàn 0 BRL, cause
  `ORDER_NOT_FOUND`, hành động `ESCALATE_TO_MANUAL_REVIEW`. Verifier: `PASS`.
- **Vì sao không phải `unsupported_claim`:** `unsupported_claim` cần có evidence **nói ngược** lời khách
  (ví dụ tracking cho thấy giao đúng hạn). Ở đây hệ thống không có đơn nào để đối chiếu: không biết khách
  có trả tiền hay không, nên không thể nói lời khách sai. Evidence `found=false` là bằng chứng của sự
  vắng mặt, được trích dẫn để chứng minh *vì sao* không kết luận được. Coordinator dừng ở bước này, không
  gọi `get_payments`/`get_shipment` (sẽ chỉ trả `found=false` tiếp và không thêm thông tin).

### 3.2 Một case có `data_conflicts`

**`L3A_MOCK_021`**. Khách viết: *"Order be8e8221… arrived 22 days late. I want compensation."*

- order-agent: `get_order` → `ev_MOCK_dWl7J_lNKZJ1mzVBt0Wri6WLfHoCMhi2` (`order_delivered_customer_date`
  = 2018-01-08, `order_estimated_delivery_date` = 2017-12-18); `get_order_items` →
  `ev_MOCK_GVV1QFtVVI_rzM_4MlS85lpSZM7yJRc8` (`shipping_limit_date` = 2017-12-04 03:31:44,
  `freight_value` = 14,10).
- shipment-agent: `get_shipment` → `ev_MOCK_iwlHIDiE6xgIEx_S1GJMKApBeJ5xjnRg` (`delivered_at` =
  2018-01-09 19:35:24, `handed_to_carrier_at` = 2017-11-29 18:59:01, `carrier_id` = `carrier_loggi`).
- **Xung đột:** đơn hàng ghi giao ngày 08/01, hãng vận chuyển ghi 09/01. policy-agent gọi
  `get_policy("data_sources")` → `ev_MOCK_lPP5g4F_dgDg1nswNOBpV9E8mHgc9YEw`: tracking của hãng vận chuyển
  được tin hơn bản ghi đơn. Ghi `data_conflicts`: `field` = `delivered_at`, `selected_source` =
  `shipment.delivered_at`, `resolution_code` = `CARRIER_TRACKING_AUTHORITATIVE`.
- policy-agent gọi `get_policy("late_delivery")` → `ev_MOCK_JP3Q4Qs2KKQl627RQaE4gz8fiOJlvmG-`.
- Suy luận: ngày giao 09/01/2018 > ngày hẹn 18/12/2017 (so ngày lịch) nên **trễ** (22 ngày theo
  tracking; khách nói 22 ngày, khớp). Seller bàn giao 29/11 18:59, **trước** hạn 04/12 03:31, nên lỗi
  thuộc hãng vận chuyển.
- Kết luận: `late_delivery_logistics`, `action_required`, bên chịu trách nhiệm `logistics_provider`
  `carrier_loggi`, hoàn phí ship 14,10 BRL. Confidence **0,75** thay vì 0,9 vì hai nguồn lệch nhau.
  Verifier: `PASS`.
- Nhận xét: ở case này xung đột không đổi kết luận (cả hai ngày đều trễ), nhưng ở case khác lệch 1 ngày
  có thể quyết định trễ hay không, nên phải chọn nguồn theo policy chứ không lấy tuỳ ý.

### 3.3 Một case bạn làm sai hoặc không chắc

**`L3A_MOCK_001`**. Khách viết: *"My order 82b564e3… was canceled but I was still charged R$ 56.47."*

- order-agent: `get_order` → `ev_MOCK_8lfmRkuhHWZT3jHiEte5UhZG8IfllTWO` (`order_status` = `canceled`);
  `get_order_items` → `ev_MOCK_ZmdtViTtlrTfpnGFc56LGsEfM1OjjiSG`. refund-agent: `get_refunds` →
  `ev_MOCK_lbdjDRpjgiwypxpLw02Y_Pr6UC2YGjb3` (chưa có lệnh hoàn). payment-agent: `get_payments` →
  `ev_MOCK_oDdsDq9k25uDLGIZGXd5ZJ93BwFaisav` (1 capture 56,47, `captured`). policy-agent:
  `get_policy("refund")` → `ev_MOCK_88wlerHFDcDNM8EJL2M9RHL0h5NLeSWo` ("Refund the full amount captured
  for the order", entity = `order_id`).
- Kết luận: `canceled_order_paid`, `action_required`, confidence 0,9, hoàn 56,47 BRL theo `order_id`.
  Output trích dẫn order, payment và policy; không trích items và refunds.
- **Chỗ không chắc:**
  1. **Bên chịu trách nhiệm.** Policy `refund` chỉ nói số tiền hoàn, không nói ai chịu. Tôi chọn
     `platform` (sàn huỷ đơn và giữ tiền). Có thể đáp án là `seller` (seller huỷ đơn) hoặc `unknown`.
     Evidence không cho biết ai huỷ đơn.
  2. **Evidence nào là bắt buộc.** Tôi không trích `get_refunds` (danh sách rỗng). Nhưng chính danh sách
     rỗng này là lý do phân biệt `canceled_order_paid` với `refund_pending`/`refund_failed`, nên có thể
     scorer coi nó là evidence cần có.
  3. **Confidence 0,9** đặt cố định cho mọi kết luận "chắc chắn", không hiệu chỉnh theo dữ liệu.
- **Sẽ sửa thế nào:** trích dẫn thêm evidence `get_refunds` cho nhóm huỷ/hết hàng; chọn
  `responsible_parties` theo thông tin "ai huỷ" nếu có tool cung cấp, nếu không thì dùng `unknown` với
  confidence thấp hơn; so điểm thành phần `evidence` và `consistency` trước và sau khi sửa (cùng
  `fault=0`, `--note "dev"`).



## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | Mỗi case được thiết kế có đúng một mẫu vấn đề rõ ràng (ở `fault=0`, 11 loại phân bố 9–10 case mỗi loại), và luật của tôi dựa trên đúng các trường mà phần tiêm thêm tạo ra (ví dụ trùng tiền = cùng `authorization_id` và cùng số tiền). Dữ liệu vận hành thật có thể có nhiều vấn đề chồng nhau trong một đơn (vừa trễ vừa thu thừa) hoặc thiếu trường, nên độ chính xác ở đây đánh giá cao hơn thực tế. |
| Lời khiếu nại sinh từ mẫu câu | Coordinator định tuyến bằng regex tiếng Anh (`PAYMENT_WORDS`, `DELIVERY_WORDS`) và chạy đúng vì câu theo mẫu. Một tin nhắn thật bằng tiếng Việt hoặc mơ hồ ("đơn của tôi có vấn đề") sẽ không khớp từ khoá nào và bị đưa sang nhánh giao hàng mặc định, có thể kết luận sai loại vấn đề. |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | Lỗi là 503 độc lập từng lời gọi và độ trễ bằng 0, nên 3 lần thử lại đủ cứu 99 % request ở `fault=0.2`. Sự cố thật thường kéo dài liên tục (cả dịch vụ sập vài phút) hoặc chậm thay vì lỗi; khi đó retry trong vài giây không giúp được và số case hạ cấp sẽ lớn hơn nhiều so với 4 lỗi đo được. |
| Chấm bằng scorer so với đáp án có sẵn | Một số lựa chọn không được chính sách nêu rõ (bên chịu trách nhiệm khi đơn huỷ: tôi chọn `platform`; `refund_pending` là `no_action`) được chấm theo đáp án của bộ case chứ không theo đánh giá của nhân viên chăm sóc khách hàng; điểm cao không chứng minh lựa chọn đó đúng trong vận hành thật, và tôi không thấy điểm từng case để kiểm chứng. |

## 5. Ghi nhận hỗ trợ

AI đã dùng (công cụ, cho phần nào), tài liệu đã đọc, người đã trao đổi:

- **AI:** Claude (Anthropic, ứng dụng Claude). Dùng để: giải thích bài giảng CS9 (MCP, A2A, AG-UI, AI Gateway, idempotency); hướng dẫn cài đặt trên Windows PowerShell và xử lý lỗi tải dữ liệu Kaggle; viết script khám phá `explore_mcp.py` (chỉ gọi MCP để đọc 5 policy và dữ liệu mẫu, không commit); viết bản nháp `src/student_agent/workflow.py` kèm chú thích tiếng Việt; gợi ý cách tính dự đoán thí nghiệm; soạn nháp `ARCHITECTURE.md` và các mục của báo cáo này từ số đo do tôi chạy. Tôi tự chạy mọi lệnh, đọc lại code và số liệu, và chịu trách nhiệm giải thích từng dòng.
- **Tài liệu:** `README.md`, `docs/GUIDE.md`, `docs/mock-server.md`, `docs/resilience.md`, `RULES.md`, `RUBRIC.md`, `CHECKPOINTS.md`, slide CS9 (Phạm Mạnh, VinUni).
- **Người đã trao đổi:** Không 
## 6. Bonus (nếu làm)

Không làm bonus.
