"""Day24 · L3A · Hệ multi-agent điều tra khiếu nại.

Luồng mỗi case:
    coordinator ──task_assigned──> order-agent / payment-agent / shipment-agent / refund-agent
                                    (mỗi agent chỉ gọi tool của miền mình, trả kết quả bằng handoff)
    coordinator ──task_assigned──> policy-agent (lấy luật nghiệp vụ theo loại vấn đề)
    coordinator ghép output nháp ──> verifier (kiểm chéo, không gọi tool) ──> output

Nguyên tắc: lời khách chỉ dùng để chọn hướng điều tra; MỌI kết luận dựa trên evidence lấy qua MCP.
"""

from __future__ import annotations

import re
from typing import Any

from . import OUTPUT_SCHEMA_VERSION
from .resilience import ResilientGateway
from .trace import TraceWriter

# Mức tin cậy: chắc chắn / có xung đột dữ liệu / bị verifier hạ cấp / thiếu bằng chứng
CONF_HIGH = 0.9
CONF_CONFLICT = 0.75
CONF_DOWNGRADED = 0.4
CONF_INSUFFICIENT = 0.2

# Từ khoá trong lời khách -> hướng điều tra (chỉ để định tuyến, không dùng làm bằng chứng)
PAYMENT_WORDS = re.compile(r"charge|charged|twice|amount|payment|more than the price", re.I)
DELIVERY_WORDS = re.compile(r"late|after the promised|never received|arrived", re.I)


def _money(value: float) -> float:
    """Làm tròn tiền 2 chữ số, tránh sai số kiểu 0.1 + 0.2 = 0.30000000000000004."""
    return round(value + 1e-9, 2)


def _day(timestamp: str | None) -> str:
    """Lấy phần ngày 'YYYY-MM-DD' của một mốc thời gian (so sánh theo ngày lịch)."""
    return (timestamp or "")[:10]


class Investigation:
    """Hồ sơ điều tra của MỘT case: giữ evidence đã nhận và ghi trace cho từng bước."""

    def __init__(self, case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter):
        self.case = case
        self.cid = case["case_id"]
        self.gateway = gateway
        self.trace = trace
        self.received_refs: set[str] = set()  # mọi ref thật nhận từ gateway trong case này

    # ---- ghi trace ------------------------------------------------------------------
    def assign(self, agent: str, code: str) -> None:
        self.trace.emit(case_id=self.cid, event_type="task_assigned", actor="coordinator",
                        target=agent, decision_code=code)

    def handoff(self, agent: str, code: str, refs: list[str]) -> None:
        self.trace.emit(case_id=self.cid, event_type="handoff", actor=agent,
                        target="coordinator", decision_code=code, evidence_refs=refs or None)

    # ---- gọi tool qua gateway -------------------------------------------------------
    async def fetch(self, agent: str, tool: str, **args: str) -> dict[str, Any] | None:
        """Agent gọi một tool. Lỗi không cứu được -> trả None để agent tự hạ cấp, không đoán."""
        outcome = await self.gateway.try_call(tool, case_id=self.cid, **args)
        if not outcome.ok or outcome.evidence is None:
            return None
        evidence = outcome.evidence
        self.received_refs.add(evidence["evidence_ref"])
        self.trace.emit(case_id=self.cid, event_type="tool_result_consumed", actor=agent,
                        tool_name=tool, evidence_refs=[evidence["evidence_ref"]])
        return evidence


# =====================================================================================
# CÁC AGENT CHUYÊN TRÁCH: mỗi agent chỉ gọi tool trong miền của mình
# =====================================================================================

async def order_agent(inv: Investigation, order_id: str) -> dict[str, Any]:
    """Tra đơn hàng và các món hàng: get_order, get_order_items."""
    inv.assign("order-agent", "LOOKUP_ORDER")
    order = await inv.fetch("order-agent", "get_order", order_id=order_id)
    items = None
    if order and order["data"].get("found", True):
        items = await inv.fetch("order-agent", "get_order_items", order_id=order_id)
    if order is None:
        code = "ORDER_SOURCE_UNREACHABLE"
    elif not order["data"].get("found", True):
        code = "ORDER_NOT_FOUND"
    else:
        code = "ORDER_FOUND"
    refs = [e["evidence_ref"] for e in (order, items) if e]
    inv.handoff("order-agent", code, refs)
    return {"order": order, "items": items, "code": code}


async def payment_agent(inv: Investigation, order_id: str) -> dict[str, Any] | None:
    """Tra các lần trừ tiền: get_payments."""
    inv.assign("payment-agent", "CHECK_PAYMENTS")
    payments = await inv.fetch("payment-agent", "get_payments", order_id=order_id)
    inv.handoff("payment-agent", "PAYMENTS_FOUND" if payments else "PAYMENTS_UNREACHABLE",
                [payments["evidence_ref"]] if payments else [])
    return payments


async def refund_agent(inv: Investigation, order_id: str) -> dict[str, Any] | None:
    """Tra các lệnh hoàn tiền: get_refunds."""
    inv.assign("refund-agent", "CHECK_REFUNDS")
    refunds = await inv.fetch("refund-agent", "get_refunds", order_id=order_id)
    inv.handoff("refund-agent", "REFUNDS_FOUND" if refunds else "REFUNDS_UNREACHABLE",
                [refunds["evidence_ref"]] if refunds else [])
    return refunds


async def shipment_agent(inv: Investigation, order_id: str) -> dict[str, Any] | None:
    """Tra vận chuyển: get_shipment."""
    inv.assign("shipment-agent", "CHECK_SHIPMENT")
    shipment = await inv.fetch("shipment-agent", "get_shipment", order_id=order_id)
    inv.handoff("shipment-agent", "SHIPMENT_FOUND" if shipment else "SHIPMENT_UNREACHABLE",
                [shipment["evidence_ref"]] if shipment else [])
    return shipment


async def policy_agent(inv: Investigation, topic: str) -> dict[str, Any] | None:
    """Lấy luật nghiệp vụ: get_policy(topic). Số tiền và bên chịu trách nhiệm đi theo luật này."""
    inv.assign("policy-agent", f"POLICY_{topic.upper()}")
    policy = await inv.fetch("policy-agent", "get_policy", topic=topic)
    if policy:
        inv.trace.emit(case_id=inv.cid, event_type="policy_decided", actor="policy-agent",
                       decision_code=f"APPLY_{topic.upper()}",
                       evidence_refs=[policy["evidence_ref"]])
    inv.handoff("policy-agent", "POLICY_FOUND" if policy else "POLICY_UNREACHABLE",
                [policy["evidence_ref"]] if policy else [])
    return policy


# =====================================================================================
# COORDINATOR: chọn hướng điều tra, suy luận theo luật, ghép output
# =====================================================================================

def _empty_output(cid: str) -> dict[str, Any]:
    return {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "case_id": cid,
        "assessment": {"primary_issue": "insufficient_evidence",
                       "case_status": "needs_investigation", "confidence": CONF_INSUFFICIENT},
        "affected_entities": {"order_ids": [], "item_ids": [], "seller_ids": [],
                              "payment_references": [], "shipment_ids": []},
        "root_cause_analysis": {"ranked_causes": [], "responsible_parties": []},
        "evidence_refs": [],
        "data_conflicts": [],
        "financial_resolution": {"currency": "BRL", "recommended_refund_brl": 0.0,
                                 "refund_lines": []},
        "resolution_actions": [],
    }


def _conclude(out: dict[str, Any], *, issue: str, status: str, confidence: float,
              cause: str, parties: list[tuple[str, str | None]], refs: list[dict | None],
              lines: list[tuple[str, float, str | None]], actions: list[str]) -> None:
    """Điền kết luận vào output. `refs` chỉ gồm evidence thật sự chứng minh kết luận."""
    out["assessment"] = {"primary_issue": issue, "case_status": status,
                         "confidence": confidence}
    out["root_cause_analysis"] = {
        "ranked_causes": [{"cause_code": cause, "rank": 1}],
        "responsible_parties": [{"party_type": t, "party_id": i} for t, i in parties],
    }
    out["evidence_refs"] = list(dict.fromkeys(e["evidence_ref"] for e in refs if e))
    refund_lines = [{"reason_code": r, "amount_brl": _money(a), "entity_id": e}
                    for r, a, e in lines]
    out["financial_resolution"]["refund_lines"] = refund_lines
    out["financial_resolution"]["recommended_refund_brl"] = _money(
        sum(line["amount_brl"] for line in refund_lines))
    out["resolution_actions"] = actions


async def solve_case(
    case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter
) -> dict[str, Any]:
    inv = Investigation(case, gateway, trace)
    cid = inv.cid
    out = _empty_output(cid)
    order_ids = case.get("referenced_order_ids") or []

    # ---- 1. Khách không nêu mã đơn -> không có gì để tra -----------------------------
    if not order_ids:
        _conclude(out, issue="insufficient_evidence", status="needs_investigation",
                  confidence=CONF_INSUFFICIENT, cause="NO_ORDER_REFERENCED",
                  parties=[("unknown", None)], refs=[], lines=[],
                  actions=["ASK_CUSTOMER_FOR_ORDER_ID"])
        return verifier(inv, out)
    order_id = order_ids[0]

    # ---- 2. Order agent: đơn có tồn tại không? ---------------------------------------
    found = await order_agent(inv, order_id)
    order, items = found["order"], found["items"]
    if found["code"] != "ORDER_FOUND":
        # Đơn không tồn tại: evidence found=false chính là "bằng chứng của sự vắng mặt".
        cause = "ORDER_NOT_FOUND" if order else "ORDER_SOURCE_UNREACHABLE"
        _conclude(out, issue="insufficient_evidence", status="needs_investigation",
                  confidence=CONF_INSUFFICIENT, cause=cause, parties=[("unknown", None)],
                  refs=[order], lines=[], actions=["ESCALATE_TO_MANUAL_REVIEW"])
        return verifier(inv, out)

    o = order["data"]
    item_rows = items["data"].get("items", []) if items else []
    out["affected_entities"]["order_ids"] = [order_id]
    status = o.get("order_status")
    message = case.get("customer_message", "")

    # ---- 3. Đơn đã huỷ / hết hàng: xem có lệnh hoàn tiền chưa, rồi tới thanh toán -----
    if status in ("canceled", "unavailable"):
        refunds = await refund_agent(inv, order_id)
        refund_rows = refunds["data"].get("refunds", []) if refunds else []
        if refund_rows:
            return verifier(inv, await _refund_case(inv, out, refunds, refund_rows))
        payments = await payment_agent(inv, order_id)
        return verifier(inv, await _canceled_case(inv, out, status, order, items, item_rows,
                                                  payments))

    # ---- 4. Đơn đã giao: lời khách nói về tiền -> payment; về giao hàng -> shipment ---
    if PAYMENT_WORDS.search(message) and not DELIVERY_WORDS.search(message):
        payments = await payment_agent(inv, order_id)
        return verifier(inv, await _payment_case(inv, out, items, item_rows, payments))
    shipment = await shipment_agent(inv, order_id)
    return verifier(inv, await _delivery_case(inv, out, order, items, item_rows, shipment))


async def _refund_case(inv, out, refunds, refund_rows) -> dict[str, Any]:
    """Đã có lệnh hoàn tiền: đang chờ (trong hạn) hay bị lỗi phía cổng thanh toán."""
    policy = await policy_agent(inv, "refund_sla")
    failed = [r for r in refund_rows if r.get("status") == "failed"]
    pending = [r for r in refund_rows if r.get("status") == "pending"]
    if failed:
        # Luật: hoàn lại toàn bộ số tiền của lệnh hoàn bị lỗi; lỗi thuộc payment provider.
        _conclude(out, issue="refund_failed", status="action_required", confidence=CONF_HIGH,
                  cause="REFUND_FAILED_AT_PAYMENT_PROVIDER",
                  parties=[("payment_provider", None)], refs=[refunds, policy],
                  lines=[("REISSUE_FAILED_REFUND", r["amount"], r["refund_id"]) for r in failed],
                  actions=["REISSUE_REFUND"])
        out["affected_entities"]["payment_references"] = sorted(
            {r["payment_reference"] for r in failed if r.get("payment_reference")})
        return out
    received = inv.case.get("received_at", "").replace("T", " ").rstrip("Z")
    within_sla = pending and all(received <= (r.get("expected_by") or "") for r in pending)
    if within_sla:
        # Luật: còn trong hạn xử lý -> không hoàn thêm, báo khách ngày dự kiến.
        _conclude(out, issue="refund_pending", status="no_action", confidence=CONF_HIGH,
                  cause="REFUND_WITHIN_SLA", parties=[], refs=[refunds, policy], lines=[],
                  actions=["INFORM_CUSTOMER_EXPECTED_REFUND_DATE"])
    else:
        # Hoàn tiền quá hạn hoặc trạng thái lạ: không đoán, chuyển người xem.
        _conclude(out, issue="refund_pending", status="needs_investigation",
                  confidence=CONF_DOWNGRADED, cause="REFUND_STATUS_UNCLEAR",
                  parties=[("unknown", None)], refs=[refunds, policy], lines=[],
                  actions=["ESCALATE_TO_MANUAL_REVIEW"])
    return out


async def _canceled_case(inv, out, status, order, items, item_rows, payments) -> dict[str, Any]:
    """Đơn huỷ / hết hàng nhưng đã bị trừ tiền: hoàn toàn bộ tiền đã capture."""
    policy = await policy_agent(inv, "refund")
    pay_rows = payments["data"].get("payments", []) if payments else []
    captured = _money(sum(p["payment_value"] for p in pay_rows if p.get("status") == "captured"))
    if not payments or captured <= 0:
        _conclude(out, issue="insufficient_evidence", status="needs_investigation",
                  confidence=CONF_INSUFFICIENT, cause="NO_CAPTURE_EVIDENCE",
                  parties=[("unknown", None)], refs=[order, payments], lines=[],
                  actions=["ESCALATE_TO_MANUAL_REVIEW"])
        return out
    sellers = sorted({i["seller_id"] for i in item_rows if i.get("seller_id")})
    if status == "canceled":
        issue, cause = "canceled_order_paid", "ORDER_CANCELED_AFTER_PAYMENT"
        parties = [("platform", None)]
        refs = [order, payments, policy]
    else:
        # Hàng hết: thường items rỗng -> không có seller_id, không đoán id.
        issue, cause = "unavailable_order_paid", "ITEM_UNAVAILABLE_AFTER_PAYMENT"
        parties = [("seller", s) for s in sellers] or [("seller", None)]
        refs = [order, items, payments, policy]
    _conclude(out, issue=issue, status="action_required", confidence=CONF_HIGH, cause=cause,
              parties=parties, refs=refs,
              lines=[("FULL_REFUND_CAPTURED_AMOUNT", captured,
                      out["affected_entities"]["order_ids"][0])],
              actions=["REFUND_FULL_AMOUNT"])
    out["affected_entities"]["payment_references"] = [p["payment_reference"] for p in pay_rows]
    out["affected_entities"]["item_ids"] = [i["item_id"] for i in item_rows]
    out["affected_entities"]["seller_ids"] = sellers
    return out


async def _payment_case(inv, out, items, item_rows, payments) -> dict[str, Any]:
    """Nhiều lần trừ tiền: trùng (duplicate), thu thừa (mismatch) hay trả nhiều phần hợp lệ."""
    policy = await policy_agent(inv, "payments")
    pay_rows = payments["data"].get("payments", []) if payments else []
    if not payments or not items or not pay_rows:
        _conclude(out, issue="insufficient_evidence", status="needs_investigation",
                  confidence=CONF_INSUFFICIENT, cause="PAYMENT_EVIDENCE_MISSING",
                  parties=[("unknown", None)], refs=[payments], lines=[],
                  actions=["ESCALATE_TO_MANUAL_REVIEW"])
        return out
    expected = _money(sum(i["price"] + i["freight_value"] for i in item_rows))
    paid = _money(sum(p["payment_value"] for p in pay_rows))
    out["affected_entities"]["payment_references"] = [p["payment_reference"] for p in pay_rows]

    # Trùng: hai capture cùng authorization_id và cùng số tiền -> hoàn capture thứ hai trở đi.
    seen: dict[tuple[str, float], dict] = {}
    duplicates = []
    for p in sorted(pay_rows, key=lambda p: p.get("payment_sequential", 0)):
        key = (p.get("authorization_id"), _money(p["payment_value"]))
        if key in seen:
            duplicates.append(p)
        else:
            seen[key] = p
    if duplicates:
        _conclude(out, issue="duplicate_charge", status="action_required", confidence=CONF_HIGH,
                  cause="DUPLICATE_CAPTURE", parties=[("payment_provider", None)],
                  refs=[payments, policy],
                  lines=[("DUPLICATE_CAPTURE", p["payment_value"], p["payment_reference"])
                         for p in duplicates],
                  actions=["REFUND_DUPLICATE_CAPTURE"])
    elif paid > expected:
        # Thu thừa: tổng đã trừ > tiền hàng + phí ship -> hoàn phần chênh lệch.
        _conclude(out, issue="payment_mismatch", status="action_required", confidence=CONF_HIGH,
                  cause="OVERCHARGE", parties=[("platform", None)], refs=[payments, items, policy],
                  lines=[("OVERCHARGE_DIFFERENCE", paid - expected,
                          out["affected_entities"]["order_ids"][0])],
                  actions=["REFUND_OVERCHARGE"])
    elif paid == expected and len(pay_rows) > 1:
        # Nhiều phần nhưng tổng đúng bằng tiền hàng + ship -> hợp lệ, không hoàn.
        _conclude(out, issue="valid_split_payment", status="no_action", confidence=CONF_HIGH,
                  cause="SPLIT_PAYMENT_VALID", parties=[], refs=[payments, items, policy],
                  lines=[], actions=["EXPLAIN_SPLIT_PAYMENT_TO_CUSTOMER"])
    else:
        # Không khớp luật nào: không đoán.
        _conclude(out, issue="insufficient_evidence", status="needs_investigation",
                  confidence=CONF_INSUFFICIENT, cause="PAYMENT_PATTERN_UNCLEAR",
                  parties=[("unknown", None)], refs=[payments, items], lines=[],
                  actions=["ESCALATE_TO_MANUAL_REVIEW"])
    return out


async def _delivery_case(inv, out, order, items, item_rows, shipment) -> dict[str, Any]:
    """Giao hàng: có trễ không (theo ngày lịch), trễ do seller hay do hãng vận chuyển."""
    policy = await policy_agent(inv, "late_delivery")
    o = order["data"]
    s = shipment["data"] if shipment else {}
    if not shipment or not s.get("found", True):
        _conclude(out, issue="insufficient_evidence", status="needs_investigation",
                  confidence=CONF_INSUFFICIENT, cause="SHIPMENT_EVIDENCE_MISSING",
                  parties=[("unknown", None)], refs=[order, shipment], lines=[],
                  actions=["ESCALATE_TO_MANUAL_REVIEW"])
        return out
    out["affected_entities"]["shipment_ids"] = [s["shipment_id"]] if s.get("shipment_id") else []

    # Xung đột nguồn: ngày giao trên đơn khác ngày giao của hãng vận chuyển.
    confidence = CONF_HIGH
    sources_policy = None
    delivered = s.get("delivered_at")
    if o.get("order_delivered_customer_date") and delivered and \
            o["order_delivered_customer_date"] != delivered:
        sources_policy = await policy_agent(inv, "data_sources")
        # Luật data_sources: tracking của hãng vận chuyển (shipment) được tin hơn order.
        out["data_conflicts"] = [{
            "field": "delivered_at",
            "sources": ["order.order_delivered_customer_date", "shipment.delivered_at"],
            "selected_source": "shipment.delivered_at",
            "resolution_code": "CARRIER_TRACKING_AUTHORITATIVE",
        }]
        confidence = CONF_CONFLICT

    estimated = s.get("estimated_delivery_date") or o.get("order_estimated_delivery_date")
    if not delivered or not estimated:
        _conclude(out, issue="insufficient_evidence", status="needs_investigation",
                  confidence=CONF_INSUFFICIENT, cause="DELIVERY_DATE_MISSING",
                  parties=[("unknown", None)], refs=[order, shipment], lines=[],
                  actions=["ESCALATE_TO_MANUAL_REVIEW"])
        return out

    if _day(delivered) <= _day(estimated):
        # Giao đúng hạn (hoặc sớm) nhưng khách nói trễ / không nhận -> lời khách không có cơ sở.
        _conclude(out, issue="unsupported_claim", status="no_action", confidence=confidence,
                  cause="CLAIM_CONTRADICTED_BY_TRACKING", parties=[],
                  refs=[order, shipment, policy, sources_policy], lines=[],
                  actions=["SHARE_DELIVERY_PROOF_WITH_CUSTOMER"])
        return out

    # Trễ thật. Seller bàn giao sau shipping_limit_date muộn nhất (so cả ngày và giờ)?
    latest_limit = max((i.get("shipping_limit_date") or "" for i in item_rows), default="")
    handed = s.get("handed_to_carrier_at") or ""
    freight = sum(i["freight_value"] for i in item_rows)
    sellers = sorted({i["seller_id"] for i in item_rows if i.get("seller_id")})
    out["affected_entities"]["item_ids"] = [i["item_id"] for i in item_rows]
    if latest_limit and handed > latest_limit:
        issue, cause = "late_delivery_seller", "SELLER_LATE_HANDOVER"
        parties = [("seller", sid) for sid in sellers]
        out["affected_entities"]["seller_ids"] = sellers
    else:
        issue, cause = "late_delivery_logistics", "CARRIER_DELAY"
        parties = [("logistics_provider", s.get("carrier_id"))]
    _conclude(out, issue=issue, status="action_required", confidence=confidence, cause=cause,
              parties=parties, refs=[order, items, shipment, policy, sources_policy],
              lines=[("LATE_DELIVERY_FREIGHT_REFUND", freight,
                      out["affected_entities"]["order_ids"][0])],
              actions=["REFUND_FREIGHT"])
    return out


# =====================================================================================
# VERIFIER: không gọi tool, chỉ kiểm chéo output nháp; sai thì HẠ CẤP, không "sửa cho đẹp"
# =====================================================================================

def verifier(inv: Investigation, out: dict[str, Any]) -> dict[str, Any]:
    inv.assign("verifier", "VERIFY_OUTPUT")
    problems: list[str] = []
    fin = out["financial_resolution"]
    total_lines = _money(sum(line["amount_brl"] for line in fin["refund_lines"]))
    status = out["assessment"]["case_status"]
    issue = out["assessment"]["primary_issue"]

    if total_lines != _money(fin["recommended_refund_brl"]):
        problems.append("REFUND_LINES_MISMATCH")
    if any(ref not in inv.received_refs for ref in out["evidence_refs"]):
        problems.append("UNKNOWN_EVIDENCE_REF")
    if status == "no_action" and fin["recommended_refund_brl"] > 0:
        problems.append("NO_ACTION_WITH_REFUND")
    if status == "action_required" and not out["resolution_actions"]:
        problems.append("ACTION_REQUIRED_WITHOUT_ACTION")
    if issue == "insufficient_evidence" and (fin["recommended_refund_brl"] > 0
                                             or out["assessment"]["confidence"] > 0.5):
        problems.append("INSUFFICIENT_EVIDENCE_TOO_CONFIDENT")
    if issue != "insufficient_evidence" and not out["evidence_refs"]:
        problems.append("CONCLUSION_WITHOUT_EVIDENCE")

    if problems:
        # Hạ cấp: không chắc thì không kết luận mạnh, không hoàn tiền.
        out["evidence_refs"] = [r for r in out["evidence_refs"] if r in inv.received_refs]
        out["assessment"]["case_status"] = "needs_investigation"
        out["assessment"]["confidence"] = min(out["assessment"]["confidence"], CONF_DOWNGRADED)
        fin["refund_lines"] = []
        fin["recommended_refund_brl"] = 0.0
        out["resolution_actions"] = ["ESCALATE_TO_MANUAL_REVIEW"]
        decision = "DOWNGRADED_" + problems[0]
    else:
        decision = "PASS"
    inv.trace.emit(case_id=inv.cid, event_type="verification_completed", actor="verifier",
                   decision_code=decision[:80], evidence_refs=out["evidence_refs"][:20] or None)
    inv.handoff("verifier", decision[:80], [])
    return out
