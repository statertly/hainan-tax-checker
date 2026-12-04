"""把 QCC 当前事实合入已解析结果，并按事实重算检查/结论。

边界：
    · 历史 PDF 的“无实际经营”不能直接否决 QCC 当前参保/账户事实；
    · QCC 只补事实，不直接写 decision；最终由规则层按年度裁决；
    · 冲突保留在 result["conflicts"]，不隐藏。
"""
from __future__ import annotations

import re

from .decision import decide


def _first(bundle: dict, key: str):
    rows = bundle.get(key) or []
    for row in rows:
        value = row.get("value") if isinstance(row, dict) else row
        if value not in (None, "", "企业选择不公示"):
            return row
    return rows[0] if rows else None


def _val(bundle: dict, key: str) -> str:
    row = _first(bundle, key)
    if not row:
        return ""
    return str(row.get("value") or "") if isinstance(row, dict) else str(row)


def _num(text: str) -> int:
    m = re.search(r"\d+", text or "")
    return int(m.group(0)) if m else 0


def _by_id(result: dict) -> dict:
    return {str(c.get("id")): c for c in result.get("checks") or []}


def apply_facts(result: dict, bundle: dict, year: str | None = None) -> dict:
    checks = _by_id(result)
    conflicts = []
    address = _val(bundle, "registered_address")
    insured = _val(bundle, "insured_employees")
    bank = _val(bundle, "bank_name")
    as_of = ""
    for key in ("registered_address", "insured_employees", "bank_name"):
        row = _first(bundle, key)
        if isinstance(row, dict) and row.get("as_of"):
            as_of = str(row["as_of"])
            break

    def mark(cid: str, status: str, detail: str, source: str = "qcc"):
        c = checks.get(cid)
        if not c:
            return
        c["status"] = status
        c["detail"] = detail
        c["fact_source"] = source
        c["as_of"] = as_of

    if address and "海南" in address:
        mark("REG", "pass", f"已核验事实：注册地址 {address}")
        mark("ADDRESS", "pass", f"已核验事实：注册地址 {address}")
        mark("PRODUCTION", "reported",
             f"已核验事实：注册地在海南；参保 {insured or '未公示'}；开户行 {bank or '未返回'}")

    if insured and _num(insured) > 0:
        mark("PERSONNEL", "reported",
             f"已核验事实：社保参保 {insured}；从业总人数 {_val(bundle, 'employees_total') or '企业选择不公示'}")

    if bank and ("海南" in bank or "海口" in bank):
        mark("ACCOUNTS", "pass", f"已核验事实：开户行 {bank}")

    # 历史“无实际经营” vs 当前参保/账户：保留冲突，按最新事实处理。
    sub = checks.get("SUBSTANCE")
    if sub and sub.get("status") == "fail":
        old_detail = str(sub.get("detail") or "")
        if old_detail and ("无实际经营" in old_detail or "未实际经营" in old_detail) and (insured or bank):
            conflicts.append({
                "key": "actual_operation",
                "pdf": {"value": old_detail[:160], "source": "pdf_history"},
                "qcc": {"value": f"参保 {insured or '-'}；开户行 {bank or '-'}", "as_of": as_of},
                "resolution": "use_latest",
            })
            sub["status"] = "reported"
            sub["detail"] = (
                f"PDF 历史披露“无实际经营”；当前已核验事实：参保 {insured or '-'}、开户行 {bank or '-'}；"
                "按最新事实，历史表述不用于当前年度"
            )
            sub["fact_source"] = "qcc"
            sub["as_of"] = as_of

    # 资本事实补进 CAPITAL（不改规则计算）。
    cap = _val(bundle, "registered_capital")
    paid = _val(bundle, "paid_in_capital")
    if cap or paid:
        c = checks.get("CAPITAL")
        if c:
            c["detail"] = f"已核验事实：注册资本 {cap or '-'}；实缴 {paid or '-'}；{c.get('detail') or ''}"[:500]
            c["fact_source"] = "qcc"

    result["checks"] = list(checks.values())
    result["facts"] = bundle
    result["conflicts"] = conflicts + (result.get("conflicts") or [])
    result["facts_year"] = year or (result.get("annual") or {}).get("report_year") or ""

    # 结论按合并后检查重算；税率仍取 PDF 披露，不拿 QCC 猜税率。
    annual = dict(result.get("annual") or {})
    rate = annual.get("disclosed_rate")
    if rate is None:
        tax = checks.get("TAX")
        m = re.search(r"(\d{2})\s*%", str((tax or {}).get("detail") or ""))
        if m:
            rate = int(m.group(1))
            annual["disclosed_rate"] = rate
    if rate == 20:
        result.update({
            "decision": "not_eligible", "decision_label": "不能享受 15%（按 20%）",
            "decision_confidence": "高", "probability": 0,
            "decision_reason": "报告期披露 20% 优惠税率，非 15%；需按该年度实际税率处理。",
            "disqualifiers": [{"id": "RATE", "label": "适用税率", "detail": "披露 20%"}],
            "followups": [],
        })
    elif rate == 25:
        result.update({
            "decision": "not_eligible", "decision_label": "不能享受 15%",
            "decision_confidence": "高", "probability": 0,
            "decision_reason": "报告期披露 25%，未享受 15% 优惠税率。",
            "disqualifiers": [{"id": "RATE", "label": "适用税率", "detail": "披露 25%"}],
            "followups": [],
        })
    else:
        out = decide(result["checks"], "facts", annual)
        result.update(out)
    return result
