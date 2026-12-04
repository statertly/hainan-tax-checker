"""政策结论层（负向排除优先）。

先用强证据排除“不能享受”，排除项为空时再给“可以享受”的概率。
证据状态（已披露/未披露/待证明）只做支撑，不再直接决定界面结论。
"""
from __future__ import annotations


HARD_FAIL = {"REG", "CATALOG", "RATIO", "NEGATIVE", "PERSONNEL", "PRODUCTION"}


def decide(checks: list[dict], basis: str, annual: dict | None = None) -> dict:
    by_id = {c.get("id"): c for c in checks}
    annual = annual or {}
    rate = annual.get("disclosed_rate")
    non_hainan = annual.get("non_hainan")
    reg = by_id.get("REG", {}).get("status")
    prod = by_id.get("PRODUCTION", {}).get("status")
    missing = [c.get("label") for c in checks
               if c.get("status") == "missing" and c.get("id") not in ("RATE", "FIN")]
    hard_fail = [c for c in checks
                 if c.get("status") == "fail" and c.get("id") in HARD_FAIL]
    passed = sum(1 for c in checks if c.get("status") == "pass")

    def out(decision, label, confidence, reason, probability,
            disqualifiers=None, followups=None):
        return {
            "decision": decision,
            "decision_label": label,
            "decision_confidence": confidence,
            "decision_reason": reason,
            "probability": probability,
            "disqualifiers": disqualifiers or [],
            "followups": missing if followups is None else followups,
        }

    # 1) 强证据排除：先判“不能享受”
    if non_hainan:
        return out("not_applicable", "不能享受 15%（非海南主体）", "高",
                   str(non_hainan), 0,
                   [{"id": "REG", "label": "注册主体", "detail": str(non_hainan)}], [])
    if hard_fail:
        first = hard_fail[0]
        reasons = [{"id": c.get("id"), "label": c.get("label"),
                    "detail": c.get("detail")} for c in hard_fail]
        return out("not_eligible", "不能享受 15%", "高",
                   first.get("detail") or first.get("label") or "存在硬性不满足项",
                   0, reasons, [])
    if reg == "fail":
        return out("not_eligible", "不能享受 15%", "高", "注册地不在海南", 0,
                   [{"id": "REG", "label": "注册主体", "detail": "注册地不在海南"}], [])
    if rate == 25:
        return out("not_eligible", "不能享受 15%", "高",
                   "报告期母公司披露 25%，未享受 15% 优惠税率", 0,
                   [{"id": "RATE", "label": "母公司税率", "detail": "报告期披露 25%"}], [])

    # 2) 没有排除项：给“可以享受”的概率
    if rate == 15:
        if reg == "pass" and prod in ("pass", "reported"):
            return out("eligible", "可以享受 15%", "中",
                       "母公司披露 15%、注册地海南、有实际经营；缺失项建议留存备查",
                       85)
        return out("likely", "倾向可以享受 15%，补证后确认", "中",
                   "已披露 15%，但注册地或经营信息不完整", 70)
    if basis in ("annual_report", "audit_report"):
        if reg == "pass" and prod in ("pass", "reported"):
            return out("likely", "倾向可以享受 15%，补证后确认", "中低",
                       "海南注册、有实际经营；母公司税率未明确披露", 60)
        return out("insufficient", "暂不能判断，需补关键材料", "低",
                   "缺少母公司税率、注册地或经营信息", 35)

    # 3) 合成档案
    if not missing:
        return out("eligible", "可以享受 15%", "高", "全部检查项通过", 95)
    if passed >= 6:
        return out("likely", "倾向可以享受 15%，补证后确认", "中",
                   "多数检查项通过，仍有材料未闭合", 65)
    return out("insufficient", "暂不能判断，需补关键材料", "低",
               "关键检查项未闭合", 30)
