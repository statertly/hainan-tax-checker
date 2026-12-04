"""年报口径解析与判定（真实 PDF 用）。

不假装能拿到年报没披露的东西：
- 能取：公司名、注册地址、主营、营业收入、员工总数、母公司披露税率、利润总额；
- 取不到：183 天人数、本地发薪、账务/基本户/财产明细 → caveat，不伪造。
披露税率只作报告期事实（status=reported），资格单独核验；不把 25% 披露叫“不通过”。
"""
from __future__ import annotations

import re

import pymupdf

from .catalog import match_catalog
from .decision import decide
from .rules import POLICY_REFS
from .tax_subjects import extract_tax_subjects


def _lines(doc):
    for pno, page in enumerate(doc, start=1):
        page_text = page.get_text()
        for block in page.get_text("dict").get("blocks", []):
            for line in block.get("lines", []):
                text = "".join(s.get("text", "") for s in line.get("spans", []))
                if text.strip():
                    yield pno, tuple(round(v, 2) for v in line["bbox"]), text.strip(), page_text


def _num(text: str) -> float | None:
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", text or "")
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _parent_rate(text: str):
    """从一句/一段披露中取母公司适用税率；子公司单独披露不算母公司。"""
    if "企业所得税" not in text:
        return None
    m = re.search(r"本公司(.{0,200}?)适用\s*(\d{1,2})%", text)
    if not m:
        return None
    mid = m.group(1)
    joint_subject = ("本公司以及" in text) or ("本公司及" in text)
    subsidiary_only = any(k in mid for k in ("之子公司", "子公司", "下属"))
    if subsidiary_only and not joint_subject:
        return None
    return int(m.group(2))


def _unit_mult(page_text: str) -> float:
    if "单位：千元" in page_text or "单位:千元" in page_text:
        return 1000.0
    if "单位：万元" in page_text or "单位:万元" in page_text:
        return 10000.0
    return 1.0


def _unit_near(lines, pno):
    """报表单位可能只在上一页页眉；向前最多找 3 页。"""
    pages = {item[0]: item[3] for item in lines}
    for p in range(pno, max(0, pno - 4), -1):
        mult = _unit_mult(pages.get(p, ""))
        if mult != 1:
            return mult
    return 1.0


def _ref(doc_id, pno, bbox):
    return [{"doc_id": doc_id, "page": pno, "bbox": list(bbox), "space": "pdf_pt"}]


def _union_bbox(items):
    x0 = min(i[1][0] for i in items)
    y0 = min(i[1][1] for i in items)
    x1 = max(i[1][2] for i in items)
    y1 = max(i[1][3] for i in items)
    return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]


def _first(lines, pattern, flags=0, start=0):
    for item in lines[start:]:
        if re.search(pattern, item[2], flags):
            return item
    return None


def _value_after(lines, label, max_lines=2):
    for idx, (pno, bbox, text, page_text) in enumerate(lines):
        pos = text.find(label)
        if pos < 0:
            continue
        rest = text[pos + len(label):].lstrip("：: ")
        if rest:
            return rest, bbox, pno
        # 值在下一行
        if idx + 1 < len(lines):
            nxt = lines[idx + 1]
            return nxt[2], nxt[1], nxt[0]
    return None, None, None


def _row_value(lines, label_pattern, value_pattern=r"-?[\d,]+(?:\.\d+)?"):
    """同一水平行的单元格拼接后取值（年报表格常用独立单元格）。"""
    for item in lines:
        if not re.search(label_pattern, item[2]):
            continue
        pno, yc = item[0], (item[1][1] + item[1][3]) / 2
        row = [x for x in lines if x[0] == pno and abs((x[1][1] + x[1][3]) / 2 - yc) <= 10]
        joined = " ".join(x[2] for x in row)
        m = re.search(label_pattern + r".{0,50}?(" + value_pattern + ")", joined)
        if not m:
            m = re.search(r"(" + value_pattern + ")", joined)
        if m:
            return m.group(1), pno, _union_bbox(row), item[3]
    return None, None, None, None


def _ratio_proxy(lines, total_rev):
    """年报“扣除与主营业务无关…营业收入”口径，仅作披露口径参考，不当税法收入总额。"""
    if not total_rev:
        return None, None
    for pno in sorted({x[0] for x in lines if "扣除与主营业务无关" in x[3]}):
        page_text = next((x[3] for x in lines if x[0] == pno), "")
        flat = re.sub(r"\s+", " ", page_text)
        m = re.search(r"扣除与主营业务无关.{0,200}?营\s*业\s*收\s*入\s*([\d,]+(?:\.\d+)?)", flat)
        if m:
            main = _num(m.group(1))
            if main is not None:
                main *= _unit_near(lines, pno)
                if total_rev:
                    return main / total_rev, pno
    return None, None


def parse_annual_report(pdf_path: str, doc_id: str) -> dict:
    doc = pymupdf.open(pdf_path)
    lines = list(_lines(doc))
    doc.close()

    # 公司名（半年报封面常只写简称，全称在“公司概况”页）
    name = None
    name_ref = None
    for pno, bbox, text, _ in lines[:600]:
        m = re.search(r"([\u4e00-\u9fa5A-Za-z（）()]{2,40}股份有限公司)", text)
        if m and not any(k in m.group(1) for k in ("证券", "会计师事务所", "律师事务所")):
            name = m.group(1)
            name_ref = {"doc_id": doc_id, "page": pno, "bbox": list(bbox), "space": "pdf_pt"}
            break
    if not name:
        raise ValueError("无法从 PDF 识别公司名称")

    # 报告期年份（封面/首页）
    report_year = None
    for pno, bbox, text, page_text in lines[:40]:
        m = re.search(r"(20\d{2})\s*(?:年\s*)?(?:半年度|年度)报告", text)
        if m:
            report_year = int(m.group(1))
            break
    if report_year is None:
        for pno, bbox, text, page_text in lines[:40]:
            m = re.search(r"(20\d{2})\s*(?:年\s*)?(?:半年度|年度)报告", page_text or "")
            if m:
                report_year = int(m.group(1))
                break

    # 注册地址 / 办公地址
    addr, addr_bbox, addr_page = _value_after(lines, "注册地址")
    office, office_bbox, office_page = _value_after(lines, "办公地址")

    def _in_hainan(s):
        return bool(s) and any(k in s for k in ("海南", "海口", "三亚", "儋州", "洋浦", "琼海", "文昌"))

    registered_in_hainan = _in_hainan(addr) if addr else None
    # 两地址都在海南不等于“注册地址与实际经营地址一致”，不做该推断
    address_consistent = None

    # 主营业务
    biz_line = None
    for item in lines:
        if any(k in item[2] for k in ("主营业务为", "主要从事", "主营业务是", "本公司主营业务")):
            biz_line = item
            break
    main_business = biz_line[2][:180] if biz_line else None
    biz_ref = _ref(doc_id, biz_line[0], biz_line[1]) if biz_line else []
    catalog = match_catalog(main_business)

    # 营业收入 / 营业总收入：优先利润表“一、营业总收入”，按同一行单元格拼接取值
    rev_text, rev_pno, rev_bbox, rev_page_text = _row_value(
        lines, r"^一、营业总收入", r"-?[\d,]+(?:\.\d+)?")
    if rev_text is None:
        rev_text, rev_pno, rev_bbox, rev_page_text = _row_value(
            lines, r"营业总收入", r"-?[\d,]+(?:\.\d+)?")
    total_rev = None
    rev_ref = []
    if rev_text is not None:
        total_rev = _num(rev_text)
        if total_rev is not None:
            total_rev *= _unit_mult(rev_page_text)
            rev_ref = _ref(doc_id, rev_pno, rev_bbox)
    ratio_proxy, ratio_page = _ratio_proxy(lines, total_rev)

    # 主营业务收入 / 收入总额：年报按会计口径披露，不能直接当税法口径；
    # 不把合并营业收入填进税法“收入总额”，也不把“扣除与主营业务无关”当主营业务收入。
    main_rev = None
    main_rev_note = "年报未单列税法口径主营业务收入；合并营业收入仅作经营规模参考"

    # 员工总数：标签和值在相邻文本块，按同一行合并
    emp_text, emp_pno, emp_bbox, _ = _row_value(lines, r"在职员工的数量合计", r"[\d,]{2,}")
    employees = _num(emp_text) if emp_text else None
    emp_ref = _ref(doc_id, emp_pno, emp_bbox) if emp_pno else []

    # 母公司披露税率：先跨行找“本公司…适用15%”，再按同页同一水平行合并表格单元格
    rate = None
    rate_ref = []
    for i in range(len(lines) - 1):
        window = lines[i:i + 3]
        joined = " ".join(x[2] for x in window)
        cand = _parent_rate(joined)
        if cand is not None:
            rate = cand
            same = [x for x in window if x[0] == window[0][0]]
            rate_ref = _ref(doc_id, window[0][0], _union_bbox(same))
            break
    if rate is None:
        by_page = {}
        for item in lines:
            by_page.setdefault(item[0], []).append(item)
        for pno in sorted(by_page):
            groups = []
            for item in by_page[pno]:
                yc = (item[1][1] + item[1][3]) / 2
                for g in groups:
                    if abs(g["yc"] - yc) <= 6:
                        g["items"].append(item)
                        break
                else:
                    groups.append({"yc": yc, "items": [item]})
            for g in groups:
                joined = " ".join(x[2] for x in g["items"])
                if name in joined:
                    m = re.search(r"(\d{1,2})%", joined)
                    if m:
                        rate = int(m.group(1))
                        rate_ref = _ref(doc_id, pno, _union_bbox(g["items"]))
                        break
            if rate is not None:
                break

    # 利润总额（仅作经营规模参考，不填税法应纳税所得额）
    profit_text, profit_pno, profit_bbox, profit_page_text = _row_value(
        lines, r"[三四五]、利润总额", r"-?[\d,]{4,}(?:\.\d+)?")
    pretax = None
    profit_ref = []
    if profit_text:
        pretax = _num(profit_text)
        if pretax is not None:
            pretax *= _unit_near(lines, profit_pno)
            profit_ref = _ref(doc_id, profit_pno, profit_bbox)

    refs = {
        "registered_in_hainan": _ref(doc_id, addr_page, addr_bbox) if addr_page else [],
        "address_consistent": (_ref(doc_id, addr_page, addr_bbox) if addr_page else [])
        + (_ref(doc_id, office_page, office_bbox) if office_page else []),
        "main_business": biz_ref,
        "total_revenue": rev_ref,
        "employees_total": emp_ref,
        "disclosed_rate": rate_ref,
        "pretax_profit": profit_ref,
    }

    fields = {
        "registered_in_hainan": registered_in_hainan,
        "address_consistent": address_consistent,
        "main_business": main_business,
        "main_business_revenue": main_rev,
        "total_revenue": None,
        "employees_total": employees,
        "employees_hainan_183d": None,
        "payroll_via_hainan_bank": None,
        "books_in_hainan": None,
        "basic_account_in_hainan": None,
        "settlement_account_in_hainan": None,
        "assets_in_hainan": None,
        "negative_shell": None,
        "taxable_income": None,
    }
    # 税项附注里的“不同纳税主体税率表”；没有则保持母公司单卡
    tax_subjects = extract_tax_subjects(pdf_path, doc_id)

    return {
        "id": doc_id,
        "name": name,
        "kind": "annual_report",
        "fields": fields,
        "refs": refs,
        "tax_subjects": tax_subjects,
        "annual": {
            "report_year": report_year,
            "registered_address": addr,
            "office_address": office,
            "main_business": main_business,
            "consolidated_revenue": total_rev,
            "main_business_revenue": main_rev,
            "main_revenue_note": main_rev_note,
            "catalog_match": catalog,
            "ratio_proxy": ratio_proxy,
            "ratio_proxy_page": ratio_page,
            "employees_total": employees,
            "disclosed_rate": rate,
            "pretax_profit": pretax,
            "tax_subjects": tax_subjects,
        },
    }


def _check(cid, label, status, detail, refs=None):
    return {"id": cid, "label": label, "status": status, "detail": detail, "evidence_refs": refs or []}


def evaluate_annual(parsed: dict) -> dict:
    f = parsed["fields"]
    refs = parsed.get("refs", {})
    a = parsed.get("annual", {})
    rate = a.get("disclosed_rate")
    checks = []

    reg = f.get("registered_in_hainan")
    checks.append(_check("REG", "注册在海南自贸港",
                         "missing" if reg is None else ("pass" if reg else "fail"),
                         "注册地址在海南" if reg else ("年报未载明注册地址" if reg is None else "注册地不在海南"),
                         refs.get("registered_in_hainan")))

    if rate in (15, 25):
        subject = a.get("tax_subject")
        who = f"主体 {subject['name']} " if subject else "母公司"
        checks.append(_check("RATE", "报告期披露所得税税率" if subject else "报告期母公司披露所得税税率", "reported",
                             f"税项附注披露{who}本期适用 {rate}% 企业所得税税率；这是报告期披露事实，不计入资格通过/失败",
                             refs.get("disclosed_rate")))
    else:
        checks.append(_check("RATE", "报告期母公司披露所得税税率", "missing",
                             "年报未找到母公司适用 15%/25% 的明确披露", refs.get("disclosed_rate")))

    cat = a.get("catalog_match") or {}
    if cat.get("matched"):
        cat_status = "reported"
        cat_detail = f"匹配目录：{cat.get('item_text')}（{cat.get('category')}；{cat.get('source')}）"
    else:
        cat_status = "missing"
        cat_detail = cat.get("reason") or "未匹配到鼓励类目录条目"
    checks.append(_check("CATALOG", "鼓励类目录匹配", cat_status, cat_detail, refs.get("main_business")))

    ratio = a.get("ratio_proxy")
    if ratio is not None:
        checks.append(_check("RATIO", "主营业务收入 ≥60%",
                             "reported" if ratio >= 0.60 else "fail",
                             f"年报披露主营相关收入占比 {ratio:.1%}（扣除与主营业务无关口径）",
                             refs.get("total_revenue")))
    else:
        checks.append(_check("RATIO", "主营业务收入 ≥60%", "missing",
                             "年报未披露税法口径主营业务收入/收入总额", refs.get("total_revenue")))

    prod_ok = bool(f.get("registered_in_hainan") and a.get("main_business"))
    checks.append(_check("PRODUCTION", "实质性运营·生产经营在海南", "reported" if prod_ok else "missing",
                         "年报披露海南注册地址与主营业务，作为经营证据；实质性运营核查仍待补证" if prod_ok else "年报未披露可核的生产经营信息",
                         refs.get("registered_in_hainan") + (refs.get("main_business") or [])))

    checks.append(_check("PERSONNEL", "实质性运营·人员在海南（183 天阶梯）", "missing",
                         "需补 183 天居住人数与本地发薪流水", refs.get("employees_total")))
    checks.append(_check("ACCOUNTS", "实质性运营·账务在海南", "missing",
                         "年报未披露会计档案存放、基本户/结算户开立明细", []))
    checks.append(_check("ASSETS", "实质性运营·财产在海南", "missing",
                         "年报未披露财产权属/使用地与生产经营匹配明细", []))
    checks.append(_check("NEGATIVE", "负面清单（空壳/走票）", "missing",
                         "年报未披露负面清单核查结论，不能仅凭业务描述认定未触发",
                         refs.get("main_business")))
    addr_ok = f.get("address_consistent")
    checks.append(_check("ADDRESS", "注册地址与实际经营一致", "missing" if addr_ok is None else ("pass" if addr_ok else "fail"),
                         "注册地址与办公地址均在海南" if addr_ok else ("年报披露两地址，但未做一致性判定" if addr_ok is None else "注册/办公地址不一致"),
                         refs.get("address_consistent")))

    if rate == 25:
        verdict, label = "pending", "报告期披露 25%"
    elif rate == 15:
        verdict, label = "pending", "报告期披露 15%"
    else:
        verdict, label = "pending", "未披露母公司税率"

    tax = None
    result = {
        "company_id": parsed.get("id"),
        "name": parsed.get("name"),
        "verdict": verdict,
        "verdict_label": label,
        "checks": checks,
        "tax": tax,
        "missing_evidence": [c["label"] for c in checks if c["status"] == "missing"],
        "policy_refs": POLICY_REFS,
        "scope": {
            "assumptions": ["依据公开年报披露口径", "母公司披露税率仅作报告期披露事实，不作资格结论"],
            "note": "结论按已提供材料自查。",
        },
        "basis": "annual_report",
        "annual": a,
    }
    result.update(decide(checks, "annual_report", a))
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
