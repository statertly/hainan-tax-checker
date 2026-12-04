"""审计报告 / 财务报表口径解析（真实 PDF fallback）。

当前只做“能从文本层或附注稳定取到”的字段：
- 公司全称、报告年度、海南地址、主营业务；
- 营业收入、利润总额、所得税费用；
- 母公司披露税率（只在有明确“本公司…按15%”或“本公司”税率行时取）。
不把合并/母公司、附注表号、期间列混在一起；扫描报表页不硬 OCR，改从附注取数。
"""
from __future__ import annotations

import re

import pymupdf

from .annual import _lines, _num, _parent_rate, _ref, _row_value, _union_bbox, _unit_near
from .catalog import match_catalog
from .decision import decide
from .rules import POLICY_REFS
from .tax_subjects import extract_tax_subjects


class NotCompanyDocument(ValueError):
    """不是企业年报/审计报告/财务报表。"""


def _in_hainan(text: str) -> bool:
    return bool(text) and any(k in text for k in ("海南", "海口", "三亚", "儋州", "洋浦", "琼海", "文昌"))


def classify_document(path: str) -> str:
    """annual_report / audit_report / policy / scanned / unknown。"""
    with pymupdf.open(path) as doc:
        pages = len(doc)
        cover = " ".join(doc[i].get_text() for i in range(min(pages, 3)))
        sample = " ".join(doc[i].get_text() for i in range(0, pages, max(1, pages // 8)))
        total = sum(len(doc[i].get_text()) for i in range(pages))
    if "招股说明书" in cover or "募集说明书" in cover:
        return "prospectus"
    if re.search(r"(?:19|20)\d{2}\s*(?:年\s*)?(?:半年度报告|半年报)", cover):
        return "annual_report"
    if re.search(r"(?:19|20)\d{2}\s*(?:年\s*)?年度报告", cover):
        return "annual_report"
    if "审计报告" in cover or ("审计意见" in cover and "财务报表" in cover):
        return "audit_report"
    if "法律意见书" in cover or ("律师事务所" in cover and "税务" in sample):
        return "legal_opinion"
    if "政策指引" in cover or ("税种" in sample and "优惠" in sample and "审计报告" not in sample):
        return "policy"
    if pages > 5 and total < 200:
        return "scanned"
    return "unknown"


def _company_name(lines):
    best = None
    for pno, bbox, text, page_text in lines[:400]:
        t = text.strip()
        m = re.fullmatch(r"([\u4e00-\u9fa5A-Za-z（）()·]{2,40}(?:股份有限公司|有限公司))", t)
        if m:
            cand = m.group(1)
            score = (0 if "股份" in cand else 1, pno)
            if best is None or score < best[0]:
                best = (score, cand, pno, bbox)
            continue
        m = re.search(r"我们审计了([\u4e00-\u9fa5A-Za-z（）()·]{2,40}(?:股份有限公司|有限公司))", t)
        if m:
            cand = m.group(1)
            score = (0 if "股份" in cand else 1, pno)
            if best is None or score < best[0]:
                best = (score, cand, pno, bbox)
            continue
        m = re.match(r"([\u4e00-\u9fa5A-Za-z（）()·]{2,40}(?:股份有限公司|有限公司))(?:全体股东|$)", t)
        if m:
            cand = m.group(1)
            score = (0 if "股份" in cand else 1, pno)
            if best is None or score < best[0]:
                best = (score, cand, pno, bbox)
    if best:
        return best[1], best[2], best[3]
    return None, None, None


def _find_year(lines):
    year_re = re.compile(r"(20\d{2})\s*年\s*12\s*月\s*31\s*日")
    fallback = re.compile(r"(20\d{2})\s*年度")
    for pno, bbox, text, page_text in lines[:400]:
        m = year_re.search(text) or fallback.search(text)
        if m:
            return int(m.group(1)), pno, bbox
    return None, None, None


def _find_address(lines):
    for pno, bbox, text, page_text in lines[:600]:
        if any(k in text for k in ("注册地", "总部地址", "总部位于", "住所")):
            return text[:180], pno, bbox
    return None, None, None


def _find_business(lines):
    for pno, bbox, text, page_text in lines[:600]:
        if any(k in text for k in ("主要经营活动为", "主营业务为", "主要产品和服务为", "主要从事")):
            return text[:200], pno, bbox
    return None, None, None


def _amounts(text: str, min_abs: float = 1000.0):
    out = []
    for m in re.finditer(r"-?\d[\d,]*(?:\.\d+)?", text or ""):
        try:
            v = float(m.group(0).replace(",", ""))
        except ValueError:
            continue
        if abs(v) >= min_abs:
            out.append((v, m.group(0)))
    return out


def _row_amount(items, label_re, page_text, min_abs=1000.0):
    """同一水平行取金额：跳过附注号等小数字，取最后一个大额。"""
    for item in items:
        if not re.search(label_re, item[2]):
            continue
        yc = (item[1][1] + item[1][3]) / 2
        row = [x for x in items if abs((x[1][1] + x[1][3]) / 2 - yc) <= 10]
        joined = " ".join(x[2] for x in row)
        vals = _amounts(joined, min_abs)
        if vals:
            v = vals[0][0]
            return v * _unit_near(items, item[0]), item[0], _union_bbox(row)
    return None, None, None


def _statement_revenue(lines):
    # 文本版合并利润表
    for pno in sorted({x[0] for x in lines if "合并利润表" in x[3] and "营业收入" in x[3]}):
        items = [x for x in lines if x[0] == pno]
        for label in (r"^一、营业总收入", r"^一、营业收入", r"营业总收入", r"^营业收入$"):
            v, pp, bb = _row_amount(items, label, items[0][3] if items else "")
            if v and v > 1_000_000:
                return v, pp, bb, None
    return None, None, None, None


def _notes_revenue(lines):
    # 附注“营业收入和营业成本”：主营业务 + 其他业务
    for pno in sorted({x[0] for x in lines if "营业收入" in x[3] and "营业成本" in x[3]}):
        items = [x for x in lines if x[0] == pno]
        if not any("主营业务" in x[2] for x in items):
            continue
        main, mp, mb = _row_amount(items, r"^主营业务(?:收入)?$", items[0][3])
        other, op, ob = _row_amount(items, r"^其他业务(?:收入)?$", items[0][3])
        if main:
            return (main + (other or 0)), pno, mb, main
        total, tp, tb = _row_amount(items, r"^合\s*计$", items[0][3])
        if total:
            return total, pno, tb, None
    return None, None, None, None


def _profit_tax(lines):
    # 优先利润表文本页，其次附注“所得税费用与利润总额”
    for pno in sorted({x[0] for x in lines if "利润总额" in x[3] and "所得税费用" in x[3]}):
        items = [x for x in lines if x[0] == pno]
        profit, pp, pb = _row_amount(items, r"^[三四五]、?利润总额$", items[0][3])
        if profit is None:
            profit, pp, pb = _row_amount(items, r"^利润总额$", items[0][3])
        tax, tp, tb = _row_amount(items, r"^减[：:]?\s*所得税费用$", items[0][3])
        if tax is None:
            tax, tp, tb = _row_amount(items, r"^所得税费用$", items[0][3])
        if profit is not None and tax is not None:
            return profit, tax, pp, tp, pb, tb
    return None, None, None, None, None, None


def _parent_rate_audit(lines):
    # 表格式披露优先：页内含“所得税税率”，行首为“本公司”，同一行取 15%/25%
    for pno in sorted({x[0] for x in lines if "所得税税率" in x[3]}):
        items = [x for x in lines if x[0] == pno]
        for item in items:
            if item[2].strip() != "本公司":
                continue
            yc = (item[1][1] + item[1][3]) / 2
            row = [x for x in items if abs((x[1][1] + x[1][3]) / 2 - yc) <= 10]
            m = re.search(r"(\d{1,2})%", " ".join(x[2] for x in row))
            if m:
                return int(m.group(1)), pno, _union_bbox(row)
    # 句子式披露：窗口合并 2–3 行，排除“本公司之子公司/子公司/下属”单独主语
    for i in range(len(lines) - 1):
        window = lines[i:i + 3]
        joined = " ".join(x[2] for x in window)
        if "企业所得税" not in joined:
            continue
        cand = _parent_rate(joined)
        if cand is None:
            m = re.search(r"本公司(.{0,100}?)按\s*(\d{1,2})%\s*的税率", joined)
            if m and not any(k in m.group(1) for k in ("子公司", "下属")):
                cand = int(m.group(2))
        if cand is not None:
            same = [x for x in window if x[0] == window[0][0]]
            return cand, window[0][0], _union_bbox(same)
    return None, None, None


def _employees(lines):
    v, pno, bb, _ = _row_value(lines, r"在职员工的数量合计", r"[\d,]{2,}")
    if v:
        return _num(v), pno, bb
    return None, None, None


def _non_hainan(lines, addr):
    if addr and _in_hainan(addr):
        return None
    text = " ".join(x[2] for x in lines[:800])
    if "开曼" in text or "Cayman" in text:
        return "母公司为境外主体（开曼）"
    return None


def parse_audit_report(path: str, doc_id: str) -> dict:
    with pymupdf.open(path) as doc:
        pages = len(doc)
        lines = list(_lines(doc))
        scanned_pages = sum(1 for i in range(pages) if not doc[i].get_text() and doc[i].get_images())
    name, name_page, name_bbox = _company_name(lines)
    if not name:
        raise NotCompanyDocument("未识别到企业名称，不是企业年报/审计报告/财务报表")
    year, year_page, year_bbox = _find_year(lines)
    addr, addr_page, addr_bbox = _find_address(lines)
    business, biz_page, biz_bbox = _find_business(lines)
    rev, rev_page, rev_bbox, main_rev = _statement_revenue(lines)
    if rev is None:
        rev, rev_page, rev_bbox, main_rev = _notes_revenue(lines)
    ratio = (main_rev / rev) if (main_rev and rev) else None
    catalog = match_catalog(business)
    profit, tax_exp, profit_page, tax_page, profit_bbox, tax_bbox = _profit_tax(lines)
    rate, rate_page, rate_bbox = _parent_rate_audit(lines)
    employees, emp_page, emp_bbox = _employees(lines)
    tax_subjects = extract_tax_subjects(path, doc_id)
    refs = {
        "name": _ref(doc_id, name_page, name_bbox) if name_page else [],
        "report_year": _ref(doc_id, year_page, year_bbox) if year_page else [],
        "registered_in_hainan": _ref(doc_id, addr_page, addr_bbox) if addr_page else [],
        "main_business": _ref(doc_id, biz_page, biz_bbox) if biz_page else [],
        "total_revenue": _ref(doc_id, rev_page, rev_bbox) if rev_page else [],
        "pretax_profit": _ref(doc_id, profit_page, profit_bbox) if profit_page else [],
        "tax_expense": _ref(doc_id, tax_page, tax_bbox) if tax_page else [],
        "disclosed_rate": _ref(doc_id, rate_page, rate_bbox) if rate_page else [],
        "employees_total": _ref(doc_id, emp_page, emp_bbox) if emp_page else [],
    }
    return {
        "id": None,
        "kind": "audit_report",
        "name": name,
        "fields": {
            "registered_in_hainan": _in_hainan(addr) if addr else None,
            "address_consistent": None,
            "main_business": business,
            "main_business_revenue": None,
            "total_revenue": None,
            "employees_total": employees,
            "employees_hainan_183d": None,
            "payroll_via_hainan_bank": None,
            "production_site_in_hainan": None,
            "main_control_in_hainan": None,
            "contracts_in_own_name": None,
            "books_in_hainan": None,
            "basic_account_in_hainan": None,
            "settlement_account_in_hainan": None,
            "assets_in_hainan": None,
            "negative_shell": None,
            "taxable_income": None,
        },
        "refs": refs,
        "document_type": "审计报告",
        "scanned_pages": scanned_pages,
        "tax_subjects": tax_subjects,
        "annual": {
            "report_year": year,
            "report_type": "审计报告",
            "registered_address": addr,
            "main_business": business,
            "consolidated_revenue": rev,
            "main_business_revenue": main_rev,
            "revenue_total": rev,
            "revenue_ratio": ratio,
            "catalog_match": catalog,
            "disclosed_rate": rate,
            "pretax_profit": profit,
            "tax_expense": tax_exp,
            "employees_total": employees,
            "non_hainan": _non_hainan(lines, addr),
            "tax_subjects": tax_subjects,
        },
    }


def evaluate_audit(parsed: dict) -> dict:
    from .annual import _check  # local import to keep module surface small

    f = parsed["fields"]
    a = parsed["annual"]
    refs = parsed["refs"]
    rate = a.get("disclosed_rate")
    checks = []
    reg = f.get("registered_in_hainan")
    checks.append(_check("REG", "注册在海南自贸港",
                         "missing" if reg is None else ("pass" if reg else "fail"),
                         "注册地址在海南" if reg else ("审计报告未载明注册地址" if reg is None else "注册地不在海南"),
                         refs.get("registered_in_hainan")))
    if rate is not None:
        subject = a.get("tax_subject")
        who = f"主体 {subject['name']} " if subject else "母公司"
        checks.append(_check("RATE", "报告期披露所得税税率" if subject else "报告期母公司披露所得税税率", "reported",
                             f"审计报告披露{who}本期适用 {rate}% 企业所得税税率",
                             refs.get("disclosed_rate")))
    else:
        checks.append(_check("RATE", "报告期母公司披露所得税税率", "missing",
                             "审计报告未明确披露母公司适用税率", refs.get("disclosed_rate")))
    cat = a.get("catalog_match") or {}
    if cat.get("matched"):
        cat_status = "reported"
        cat_detail = f"匹配目录：{cat.get('item_text')}（{cat.get('category')}；{cat.get('source')}）"
    else:
        cat_status = "missing"
        cat_detail = cat.get("reason") or "未匹配到鼓励类目录条目"
    checks.append(_check("CATALOG", "鼓励类目录匹配", cat_status, cat_detail, refs.get("main_business")))
    ratio = a.get("revenue_ratio")
    if ratio is not None:
        checks.append(_check("RATIO", "主营业务收入 ≥60%",
                             "reported" if ratio >= 0.60 else "fail",
                             f"主营收入占比 {ratio:.1%}（审计报告附注口径）",
                             refs.get("total_revenue")))
    else:
        checks.append(_check("RATIO", "主营业务收入 ≥60%", "missing",
                             "附注未单列主营业务收入/收入总额", refs.get("total_revenue")))
    fin_refs = refs.get("total_revenue", []) + refs.get("pretax_profit", []) + refs.get("tax_expense", [])
    checks.append(_check("FIN", "财务报表数据", "reported" if fin_refs else "missing",
                         "已提取营业收入、利润总额、所得税费用" if fin_refs else "未提取到财务报表数据",
                         fin_refs))
    prod_ok = bool(reg and a.get("main_business"))
    checks.append(_check("PRODUCTION", "实质性运营·生产经营在海南", "reported" if prod_ok else "missing",
                         "审计报告披露海南地址与主营业务" if prod_ok else "审计报告未披露完整经营信息",
                         (refs.get("registered_in_hainan") or []) + (refs.get("main_business") or [])))
    checks.append(_check("PERSONNEL", "实质性运营·人员在海南（183 天阶梯）", "missing",
                         "需补 183 天居住人数与本地发薪流水", refs.get("employees_total")))
    checks.append(_check("ACCOUNTS", "实质性运营·账务在海南", "missing",
                         "需补会计档案存放、基本户/结算户明细", []))
    checks.append(_check("ASSETS", "实质性运营·财产在海南", "missing",
                         "需补财产权属/使用地明细", []))
    checks.append(_check("NEGATIVE", "负面清单（空壳/走票）", "missing",
                         "需补实际经营职能与业务合同材料", refs.get("main_business")))
    checks.append(_check("ADDRESS", "注册地址与实际经营一致", "missing",
                         "需补实际经营地址与联系方式", refs.get("registered_in_hainan")))
    label = "审计报告口径"
    if a.get("non_hainan"):
        label = "非海南主体"
    result = {
        "company_id": parsed.get("id"),
        "name": parsed.get("name"),
        "verdict": "pending",
        "verdict_label": label,
        "checks": checks,
        "tax": None,
        "missing_evidence": [c["label"] for c in checks if c["status"] == "missing"],
        "policy_refs": POLICY_REFS,
        "scope": {"assumptions": ["审计报告/财务报表口径"], "note": "结论按已提供材料自查。"},
        "basis": "audit_report",
        "document_type": parsed.get("document_type"),
        "annual": a,
    }
    result.update(decide(checks, "audit_report", a))
    subj = a.get("tax_subject")
    if subj and rate in (15, 20, 25, 7.5):
        if rate == 15:
            result.update({
                "decision": "eligible",
                "decision_label": "可以享受 15%（税项附注披露）",
                "decision_confidence": "高",
                "decision_reason": f"税项附注明确 {subj.get('name')} 报告期按 15% 缴纳企业所得税。",
                "probability": 95,
                "disqualifiers": [],
                "followups": [],
            })
        else:
            result.update({
                "decision": "not_eligible",
                "decision_label": f"不能享受 15%（披露 {rate}%）",
                "decision_confidence": "高",
                "decision_reason": f"税项附注明确 {subj.get('name')} 报告期适用 {rate}%，不适用 15%。",
                "probability": 0,
                "disqualifiers": [{"id": "RATE", "label": "报告期税率",
                                   "detail": f"披露 {rate}%"}],
                "followups": [],
            })
    return result
