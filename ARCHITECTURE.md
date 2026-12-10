# Architecture Record · Day 24 · Track 3

Nguyễn Thị Hải Yến · 2A202603567. Mã nguồn: `src/student_agent/workflow.py`. Tài liệu chỉ ghi quyết định
kiểm chứng được; không ghi prompt hay chain-of-thought (workflow không dùng LLM).

## 1. System overview

```text
inputs/<case_id>.json
   │  (CLI ghi case_received)
   ▼
Coordinator (solve_case) ── đọc referenced_order_ids + regex trên lời khách để CHỌN HƯỚNG điều tra
   │ task_assigned
   ├──► order-agent ──── get_order, get_order_items ──┐
   │      (đơn không tồn tại / không truy cập được → insufficient_evidence, dừng)
   ├──► refund-agent ─── get_refunds ─────────────────┤   (nếu order_status = canceled | unavailable)
   ├──► payment-agent ── get_payments ────────────────┤   (đơn huỷ/hết hàng chưa có refund, hoặc khách kêu về tiền)
   ├──► shipment-agent ─ get_shipment ────────────────┤   (đơn đã giao, khách kêu giao trễ / không nhận)
   └──► policy-agent ─── get_policy(topic) ───────────┤   (luật cho loại vấn đề; data_sources khi có xung đột)
                                                      │
          mọi lời gọi: ResilientGateway (idempotency · retry · timeout) ── MCP/HTTP ── Evidence Gateway
                                                      │
   ◄── handoff (decision_code + evidence_refs) ───────┘
   │
Coordinator ghép output nháp (primary_issue, refund_lines, parties, evidence_refs, data_conflicts)
   │ task_assigned
   ▼
Verifier (không gọi tool) ── PASS hoặc DOWNGRADED_<lý do> ── verification_completed
   ▼
outputs/<case_id>.json · traces/trace.jsonl   (CLI ghi case_finalized)
```

## 2. Agent ownership

| Actor | Input | Trách nhiệm | Output/handoff |
| --- | --- | --- | --- |
| Coordinator | `case` (case_id, referenced_order_ids, customer_message, received_at) và handoff của các agent | Chọn agent cần giao việc; áp luật nghiệp vụ để chọn 1 trong 11 `primary_issue`, tính `refund_lines`, bên chịu trách nhiệm; chỉ trích dẫn evidence chứng minh kết luận. **Không gọi tool.** | `task_assigned` cho từng agent; output nháp gửi verifier |
| Order/item | `order_id` | Gọi **chỉ** `get_order`, `get_order_items`. Xác định đơn có tồn tại, `order_status`, các item, seller, `shipping_limit_date`, tiền hàng + phí ship | `handoff` `ORDER_FOUND` / `ORDER_NOT_FOUND` / `ORDER_SOURCE_UNREACHABLE` + refs |
| Payment | `order_id` | Gọi **chỉ** `get_payments`: các lần capture, `authorization_id`, tổng đã trả | `handoff` `PAYMENTS_FOUND` / `PAYMENTS_UNREACHABLE` + ref |
| Refund | `order_id` | Gọi **chỉ** `get_refunds`: trạng thái `pending`/`failed`, `expected_by`, số tiền | `handoff` `REFUNDS_FOUND` / `REFUNDS_UNREACHABLE` + ref |
| Shipment | `order_id` | Gọi **chỉ** `get_shipment`: `handed_to_carrier_at`, `delivered_at`, `estimated_delivery_date`, `carrier_id` | `handoff` `SHIPMENT_FOUND` / `SHIPMENT_UNREACHABLE` + ref |
| Policy | `topic` ∈ {`refund`, `refund_sla`, `payments`, `late_delivery`, `data_sources`} | Gọi **chỉ** `get_policy`. Số tiền hoàn, bên chịu trách nhiệm và hành động đi theo nội dung luật này | `policy_decided` `APPLY_<TOPIC>` + `handoff` `POLICY_FOUND` / `POLICY_UNREACHABLE` |
| Verifier | Output nháp + tập `received_refs` của case | Kiểm invariant (mục 6). **Không gọi tool**, không sửa kết luận cho đẹp; sai thì hạ cấp | `verification_completed` `PASS` hoặc `DOWNGRADED_<LÝ_DO>` |

`get_seller`, `get_customer`, `get_product` không được dùng: các kết luận cần `seller_id` lấy từ
`get_order_items`, và gọi thêm chỉ làm tăng evidence không liên quan.

## 3. Giao tiếp giữa các agent

- **Message envelope:** mỗi agent là một hàm `async` nhận đối tượng `Investigation` (giữ `case_id`,
  gateway, trace và tập `received_refs` của **một** case) và tham số miền (`order_id` hoặc `topic`);
  trả về evidence envelope (`evidence_ref`, `data`) hoặc `None` khi nguồn không truy cập được.
- **Correlation:** mọi lời gọi tool và mọi trace event đều mang đúng `case_id` của case đang xử lý;
  `received_refs` được tạo mới cho từng case nên evidence không đi chéo case.
- **Điều kiện handoff:** agent emit `handoff` về `coordinator` ngay sau khi gọi xong tool của mình, với
  `decision_code` mô tả kết quả (`ORDER_FOUND`, `PAYMENTS_UNREACHABLE`, ...).
- **Định tuyến (không có vòng lặp):** luồng là cây quyết định một chiều: order → (refund → payment) hoặc
  payment hoặc shipment → policy → verifier. Mỗi agent được giao tối đa một lần cho mỗi topic, nên
  không có gọi vòng; số lời gọi mỗi case bị chặn trên (tối đa 5 lời gọi MCP).
- **Timeout:** do `ResilientGateway` đảm nhiệm (`call_timeout` 60 s, 3 lần thử); agent không tự retry.
- **Trace:** chỉ ghi event quan sát được (`task_assigned`, `tool_result_consumed`, `handoff`,
  `policy_decided`, `verification_completed`) và decision code; không ghi nội dung lời khách hay dữ
  liệu cá nhân.

## 4. Evidence lifecycle

1. Agent gọi `gateway.try_call(tool, case_id=..., **args)`. `EvidenceGateway.call` đã kiểm envelope theo
   `mcp-evidence-response-v1` (`Contracts.validate_evidence`); response sai contract thành
   `ErrorKind.INVALID_RESPONSE` và không được dùng.
2. Nếu `outcome.ok`, `Investigation.fetch` lưu `evidence_ref` vào `received_refs` và emit
   `tool_result_consumed` (actor = agent, `tool_name`, `evidence_refs=[ref]`).
3. Entity không tồn tại vẫn trả evidence với `data.found = false`: đây là **bằng chứng của sự vắng mặt**
   và được trích dẫn khi kết luận `insufficient_evidence`.
4. Coordinator map evidence vào kết luận qua `_conclude(refs=[...])`: chỉ trích dẫn evidence thuộc
   nhóm mà loại vấn đề cần (ví dụ `duplicate_charge`: payment + policy `payments`;
   `late_delivery_*`: order + item + shipment + policy `late_delivery` (+ `data_sources` nếu xung đột)).
5. Không tạo, sửa hay chép `evidence_ref`. CLI gọi `gateway.forget_case(case_id)` sau mỗi case nên cache
   idempotency không tái sử dụng evidence giữa các case.

## 5. Failure policy

| Failure | Retry? | Fallback | Trace event/code |
| --- | --- | --- | --- |
| MCP timeout / 5xx / 429 | Có: tối đa 3 lần, exponential backoff + jitter, `call_timeout` 60s (`resilience.py`) | Agent dùng `try_call` nên không raise: nguồn hỏng hẳn → agent báo `*_UNREACHABLE`, coordinator hạ cấp `insufficient_evidence` / `needs_investigation`, confidence 0,2, hoàn 0 | `handoff` `ORDER_SOURCE_UNREACHABLE` / `PAYMENTS_UNREACHABLE` / ...; verifier `PASS` trên kết luận đã hạ cấp |
| Not found | Không: cache âm theo idempotency key | Evidence `found=false` → `insufficient_evidence`, trích dẫn chính ref đó | `handoff` `ORDER_NOT_FOUND` |
| Response sai evidence contract | Không | Coi như nguồn không truy cập được, không dùng dữ liệu đó | `handoff` `*_UNREACHABLE` |
| LLM lỗi / timeout / JSON hỏng | Không áp dụng: workflow không gọi LLM, định tuyến bằng regex | — | — |
| Source conflict | Không retry | `order.order_delivered_customer_date` ≠ `shipment.delivered_at` → policy-agent lấy `get_policy("data_sources")`; dùng `shipment.delivered_at` (tracking của hãng vận chuyển là nguồn tin cậy); ghi `data_conflicts` (`field` = `delivered_at`, `selected_source` = `shipment.delivered_at`, `resolution_code` = `CARRIER_TRACKING_AUTHORITATIVE`); confidence giảm từ 0,9 xuống 0,75 | `policy_decided` `APPLY_DATA_SOURCES` |
| Invalid specialist result | Không | Thiếu dữ liệu cần thiết (không có capture, không có ngày giao, mẫu thanh toán không khớp luật nào) → `insufficient_evidence` / `needs_investigation`; verifier phát hiện vi phạm invariant → hạ cấp, bỏ tiền hoàn, `ESCALATE_TO_MANUAL_REVIEW` | `verification_completed` `DOWNGRADED_<LÝ_DO>` |

Kiểm thử offline: `day24 simulate` và `pytest` (xem `docs/resilience.md`).

Retry có giới hạn và idempotent. Thiếu evidence không bao giờ bị thay bằng dữ liệu phỏng đoán.

## 6. Verification invariants

Verifier kiểm trước khi chốt (hàm `verifier` trong `workflow.py`):

1. **Money totals:** tổng `refund_lines[].amount_brl` = `recommended_refund_brl` (làm tròn 2 chữ số).
2. **Evidence ownership / scope:** mọi `evidence_ref` trong output thuộc `received_refs`, tức là ref thật
   nhận từ gateway **trong case này**.
3. **Status/refund consistency:** `case_status = no_action` thì không có tiền hoàn.
4. **Action consistency:** `case_status = action_required` thì có ít nhất một `resolution_action`.
5. **Confidence bounds:** `primary_issue = insufficient_evidence` thì không hoàn tiền và confidence ≤ 0,5.
6. **Claim linkage:** mọi kết luận khác `insufficient_evidence` phải có ít nhất một evidence.
7. **Schema:** CLI kiểm output theo `l3a-output-v2` trước khi ghi file; `day24 validate` kiểm lại cả trace.

Vi phạm bất kỳ invariant nào → `needs_investigation`, confidence ≤ 0,4, bỏ `refund_lines`,
`ESCALATE_TO_MANUAL_REVIEW`, ghi `DOWNGRADED_<lý do đầu tiên>`.

**Luật nghiệp vụ dùng để chọn `primary_issue`** (lấy từ `get_policy`):

| Điều kiện trên evidence | `primary_issue` | Hoàn tiền | Bên chịu trách nhiệm |
| --- | --- | --- | --- |
| `get_order` `found=false` | `insufficient_evidence` | 0 | unknown |
| Đơn huỷ/hết hàng, có refund `failed` | `refund_failed` | toàn bộ số tiền refund lỗi (entity = `refund_id`) | payment_provider |
| Đơn huỷ/hết hàng, refund `pending`, `received_at` ≤ `expected_by` | `refund_pending` | 0, báo khách ngày dự kiến | — |
| Đơn huỷ, chưa có refund | `canceled_order_paid` | toàn bộ tiền đã capture (entity = `order_id`) | platform |
| Đơn hết hàng, chưa có refund | `unavailable_order_paid` | toàn bộ tiền đã capture | seller |
| ≥ 2 capture cùng `authorization_id` và cùng số tiền | `duplicate_charge` | capture trùng (entity = `payment_reference`) | payment_provider |
| Tổng capture > tiền hàng + phí ship | `payment_mismatch` | phần chênh lệch | platform |
| Nhiều capture, tổng = tiền hàng + phí ship | `valid_split_payment` | 0 | — |
| Ngày giao ≤ ngày hẹn (so ngày lịch) | `unsupported_claim` | 0 | — |
| Trễ, `handed_to_carrier_at` > `shipping_limit_date` muộn nhất (so cả giờ) | `late_delivery_seller` | tổng `freight_value` | seller |
| Trễ, bàn giao đúng hạn | `late_delivery_logistics` | tổng `freight_value` | logistics_provider (`carrier_id`) |

## 7. Reproducibility

- **Model/config:** không dùng LLM; toàn bộ quyết định là luật tất định trong `workflow.py`. Chỉ cần
  `MCP_API_KEY` (bắt đầu bằng MSSV) và `MCP_ENDPOINT=http://127.0.0.1:8001/mcp` trong `.env`
  (không commit).
- **Dependency:** Python 3.11+, cài `pip install -e ".[dev]"` theo `pyproject.toml` của repo.
- **Concurrency:** CLI xử lý tuần tự từng case; trong một case các agent chạy tuần tự (không gọi song song).
- **Random seed:** workflow không dùng số ngẫu nhiên. Nguồn ngẫu nhiên duy nhất là lỗi tiêm của
  mock-server (`--fault-rate`) và jitter của backoff, nên `retries` thay đổi giữa các lần chạy, còn
  kết luận ở `fault=0` là tất định.
- **Lệnh chạy:** `day24 mock-server` (terminal riêng) → `day24 run --note "final"` → `day24 validate` →
  `day24 package` → `day24 verify --mssv 2A202603567`. Thí nghiệm: `day24 mock-server --fault-rate F`
  với F ∈ {0; 0,05; 0,2}, rồi `day24 run --note "fault=F"`.
- **Tài nguyên:** chạy trên CPU; 100 case ở `fault=0` mất khoảng 10–20 giây, ở `fault=0.2` khoảng 1–2 phút.
