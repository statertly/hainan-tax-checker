"""事实层 v1：把 QCC/PDF 的同一类事实统一成可比较字段。

每条事实必须带 source + as_of/period；没有时间锚点的不进事实库。
这里只做事实，不判 15/25；规则引擎读取 facts 后自行裁决。
"""
from __future__ import annotations

from typing import Any

from app import qcc

SCHEMA_VERSION = "fact_v1"


def _fact(key: str, label: str, value: Any, source: str, *,
          as_of: str = "", period: str = "", url: str = "",
          page: int | None = None, bbox: list[float] | None = None) -> dict:
    return {
        "key": key, "label": label, "value": value,
        "source": source, "as_of": as_of, "period": period,
        "url": url, "page": page, "bbox": bbox,
    }


def qcc_facts(name: str, year: str | None = None) -> dict:
    """当前事实层：工商 + 年报 + 开票 + 分支；不调用 LLM。"""
    reg = qcc.registration(name)
    if not reg:
        return {"schema": SCHEMA_VERSION, "entity": None, "facts": [], "conflicts": []}
    credit = str(reg.get("统一社会信用代码") or "")
    url = f"https://www.qcc.com/firm/{credit}.html" if credit else "https://www.qcc.com/"
    as_of = str(reg.get("核准日期") or "")
    entity = {
        "name": str(reg.get("企业名称") or name),
        "credit_code": credit,
        "source": "qcc",
        "as_of": as_of,
        "url": url,
    }
    facts = [
        _fact("registration_status", "登记状态", reg.get("登记状态"), "qcc", as_of=as_of, url=url),
        _fact("registered_address", "注册地址", reg.get("注册地址"), "qcc", as_of=as_of, url=url),
        _fact("registered_capital", "注册资本", reg.get("注册资本"), "qcc", as_of=as_of, url=url),
        _fact("paid_in_capital", "实缴资本", reg.get("实缴资本"), "qcc", as_of=as_of, url=url),
        _fact("established_at", "成立日期", reg.get("成立日期"), "qcc", as_of=as_of, url=url),
    ]

    ann = qcc.annual_reports(name)
    reports = ann.get("企业年报信息") or []
    report = None
    if year:
        report = next((r for r in reports if str(r.get("年报年度") or "").startswith(str(year))), None)
    report = report or (reports[0] if reports else None)
    if report:
        period = str(report.get("年报年度") or "").replace("年度报告", "")
        ann_url = url
        basic = report.get("企业基本信息") or {}
        social = report.get("社保信息") or {}
        facts.append(_fact("employees_total", "从业人数", basic.get("从业人数") or None,
                           "qcc_annual", as_of=str(report.get("发布日期") or ""),
                           period=period, url=ann_url))
        facts.append(_fact("insured_employees", "社保参保人数", social.get("城镇职工基本养老保险") or None,
                           "qcc_annual", as_of=str(report.get("发布日期") or ""),
                           period=period, url=ann_url))
        facts.append(_fact("annual_main_business", "年报主营业务", basic.get("企业主营业务活动") or None,
                           "qcc_annual", as_of=str(report.get("发布日期") or ""),
                           period=period, url=ann_url))

    tax = qcc.tax_invoice(name)
    if tax:
        facts.append(_fact("bank_name", "开户行", tax.get("开户行") or None,
                           "qcc_tax", as_of=as_of, url=url))
        facts.append(_fact("tax_address", "开票地址", tax.get("地址") or None,
                           "qcc_tax", as_of=as_of, url=url))

    br = qcc.branches(name)
    if br:
        facts.append(_fact("branch_status", "分支机构", br.get("搜索结果") or None,
                           "qcc", as_of=as_of, url=url))

    return {
        "schema": SCHEMA_VERSION,
        "entity": entity,
        "facts": facts,
        "conflicts": [],
        "sources": [{"site": "企查查", "title": entity["name"], "url": url, "as_of": as_of}],
    }
