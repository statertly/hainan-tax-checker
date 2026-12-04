"""T003 规则引擎：注册主体 / 鼓励类目录+60% / 实质性运营四要素 / 负面清单 → 三态。

不依赖 UI；输入是公司字段 dict，输出可直接序列化为 SSE resource/artifact 数据。
"""
from __future__ import annotations

import math

from .decision import decide

POLICY_REFS = [
    "财税〔2020〕31号：海南自由贸易港企业所得税 15% 政策",
    "财税〔2025〕3号：15% 政策延续至 2027-12-31",
    "海南省税务局等 2021 年第 1 号公告：实质性运营口径",
    "海南省 2025 年第 3 号公告：实质性运营口径延续",
]

CHECK_LABELS = {
    "REG": "注册在海南自贸港",
    "CATALOG": "鼓励类产业目录 + 主营业务收入占比 ≥ 60%",
    "PRODUCTION": "实质性运营·生产经营在海南",
    "PERSONNEL": "实质性运营·人员在海南（183 天阶梯）",
    "ACCOUNTS": "实质性运营·账务在海南",
    "ASSETS": "实质性运营·财产在海南",
    "NEGATIVE": "负面清单（空壳/走票）",
    "ADDRESS": "注册地址与实际经营一致",
}


def personnel_requirement(total: int | None) -> int | None:
    if total is None:
        return None
    if total < 10:
        return 3
    if total < 100:
        return math.ceil(total * 0.30)
    return 30


def _aggregate(values: dict[str, bool | None]) -> str:
    if any(v is False for v in values.values()):
        return "fail"
    if any(v is None for v in values.values()):
        return "missing"
    return "pass"


def _check(check_id: str, status: str, detail: str, refs: list[dict] | None = None) -> dict:
    return {
        "id": check_id,
        "label": CHECK_LABELS[check_id],
        "status": status,
        "detail": detail,
        "evidence_refs": refs or [],
    }


def evaluate_company(company: dict) -> dict:
    f = company.get("fields", {})
    refs = company.get("refs", {})
    checks: list[dict] = []

    # 1. 注册主体
    reg = f.get("registered_in_hainan")
    checks.append(_check(
        "REG",
        "missing" if reg is None else ("pass" if reg else "fail"),
        "注册在海南自贸港" if reg else ("档案未载明注册地" if reg is None else "不在海南自贸港注册"),
        refs.get("registered_in_hainan"),
    ))

    # 2. 鼓励类目录 + 60% 收入占比
    cat = f.get("encouraged_catalog_match")
    mb = f.get("main_business_revenue")
    tr = f.get("total_revenue")
    if cat is None or mb is None or tr is None or tr == 0:
        ratio = None
        cat_status = "missing" if (cat is None or mb is None or tr in (None, 0)) else ("pass" if cat else "fail")
        detail = "收入或目录档案缺失，无法计算占比"
    else:
        ratio = mb / tr
        cat_status = "pass" if (cat and ratio >= 0.60) else "fail"
        pct = f"{ratio:.6%}" if abs(ratio - 0.60) < 0.001 else f"{ratio:.1%}"
        detail = f"主营业务收入 {mb:,} / 收入总额 {tr:,} = {pct}；目录匹配={'是' if cat else '否'}；门槛 ≥60%"
        if ratio < 0.60:
            gap = 0.60 * tr - mb
            detail += f"；低于门槛 {gap:,.0f} 元"
    checks.append(_check("CATALOG", cat_status, detail,
                         (refs.get("encouraged_catalog_match") or [])
                         + (refs.get("main_business_revenue") or [])
                         + (refs.get("total_revenue") or [])))

    # 3. 生产经营在海南（三子项；财产单列）
    prod = {k: f.get(k) for k in ("production_site_in_hainan", "main_control_in_hainan",
                                  "contracts_in_own_name")}
    prod_labels = {
        "production_site_in_hainan": "固定场所/设备",
        "main_control_in_hainan": "管理控制机构",
        "contracts_in_own_name": "以本企业名义签约",
    }
    prod_detail = "；".join(f"{prod_labels[k]}={'是' if v else ('待补' if v is None else '否')}" for k, v in prod.items())
    prod_refs = []
    for k in prod:
        prod_refs.extend(refs.get(k) or [])
    checks.append(_check("PRODUCTION", _aggregate(prod), prod_detail, prod_refs))

    # 4. 人员在海南（183 天阶梯 + 本地发薪）
    total = f.get("employees_total")
    hn = f.get("employees_hainan_183d")
    payroll = f.get("payroll_via_hainan_bank")
    need = personnel_requirement(total)
    if total is None or hn is None or need is None or payroll is None:
        p_status = "missing"
        p_detail = "人员/183 天/本地发薪档案有缺失，无法判断；需补居住证明、社保与海南银行发薪流水"
    elif payroll is False:
        p_status = "fail"
        p_detail = "工资未通过本企业海南银行账户发放，实质性运营人员条件不成立"
    elif hn >= need:
        p_status = "pass"
        p_detail = f"从业 {total} 人，满 183 天 {hn} 人（{hn/total:.1%}），需 {need} 人；工资经海南银行发放"
    else:
        p_status = "fail"
        p_detail = f"从业 {total} 人，满 183 天 {hn} 人（{hn/total:.1%}），低于需 {need} 人"
    checks.append(_check("PERSONNEL", p_status, p_detail,
                         (refs.get("employees_total") or []) + (refs.get("employees_hainan_183d") or []) + (refs.get("payroll_via_hainan_bank") or [])))

    # 5. 账务在海南
    acct = {k: f.get(k) for k in ("books_in_hainan", "basic_account_in_hainan", "settlement_account_in_hainan")}
    acct_labels = {
        "books_in_hainan": "账务档案",
        "basic_account_in_hainan": "基本存款账户",
        "settlement_account_in_hainan": "主营业务结算账户",
    }
    acct_detail = "；".join(f"{acct_labels[k]}={'是' if v else ('待补' if v is None else '否')}" for k, v in acct.items())
    acct_refs = []
    for k in acct:
        acct_refs.extend(refs.get(k) or [])
    checks.append(_check("ACCOUNTS", _aggregate(acct), acct_detail, acct_refs))

    # 6. 财产在海南
    assets = f.get("assets_in_hainan")
    checks.append(_check("ASSETS",
                         "missing" if assets is None else ("pass" if assets else "fail"),
                         "主要财产在海南且与生产经营匹配" if assets else ("财产档案缺失" if assets is None else "主要财产不在海南"),
                         refs.get("assets_in_hainan")))

    # 7. 负面清单
    neg = f.get("negative_shell")
    checks.append(_check("NEGATIVE",
                         "missing" if neg is None else ("fail" if neg else "pass"),
                         "仅承担财务结算/申报/开票等辅助职能，触发空壳/走票负面清单" if neg
                         else ("负面清单档案缺失" if neg is None else "未触发空壳/走票负面清单"),
                         refs.get("negative_shell")))

    # 8. 注册地址一致
    addr = f.get("address_consistent")
    checks.append(_check("ADDRESS",
                         "missing" if addr is None else ("pass" if addr else "fail"),
                         "注册地址与实际经营地址一致" if addr
                         else ("地址一致性档案缺失" if addr is None else "注册地址与实际经营地址不一致/失联"),
                         refs.get("address_consistent")))

    # 三态
    statuses = [c["status"] for c in checks]
    if "fail" in statuses:
        verdict, verdict_label = "fail", "不通过（按 25% 计税）"
    elif "missing" in statuses:
        verdict, verdict_label = "pending", "待补证（暂按 25% 提示风险）"
    else:
        verdict, verdict_label = "pass", "通过（可按 15% 自评申报）"

    # 税额
    y = f.get("taxable_income")
    tax = None
    if y is not None:
        y = max(0, y)
        t15 = round(y * 0.15, 2)
        t25 = round(y * 0.25, 2)
        tax = {
            "taxable_income": y,
            "t15": t15,
            "t25": t25,
            "delta": round(t25 - t15, 2),
            "applied_rate": 0.15 if verdict == "pass" else 0.25,
            "provisional": verdict != "pass",
        }

    missing = [c["label"] for c in checks if c["status"] == "missing"]
    scope = {
        "assumptions": [
            "海南注册、无岛外分支的居民企业",
            "实行查账征收",
        ],
        "note": "结论按已提供材料自查。",
    }
    result = {
        "company_id": company.get("id"),
        "name": company.get("name"),
        "verdict": verdict,
        "verdict_label": verdict_label,
        "checks": checks,
        "tax": tax,
        "missing_evidence": missing,
        "policy_refs": POLICY_REFS,
        "scope": scope,
    }
    result.update(decide(checks, "archive", None))
    return result


def evaluate_all(companies: list[dict]) -> list[dict]:
    return [evaluate_company(c) for c in companies]
