"""发行材料（招股书/募集说明书）的关键披露扫描。

大文件不靠“前几页 + 固定标签”，而是逐页搜明确语句：
无实际经营、为税收优惠提前布局、增资/验资、税率披露。
每条结果都带页码和 bbox，前端可直接裁图。
"""
from __future__ import annotations

import re
from typing import Iterable
from .tables import extract_schema_tables

import pymupdf


SPECS = [
    {
        "kind": "subsidiary_status",
        "label": "子公司经营状态",
        "pattern": r"(?:目前|截至[^。]{0,24})?无实际经营|尚未实际经营|未开展实际经营",
        "severity": "high",
        "limit": 8,
    },
    {
        "kind": "tax_intent",
        "label": "税收优惠安排",
        "pattern": r"旨在为享受[^\n]{0,100}?税收优惠|为享受[^\n]{0,60}?税收优惠[^\n]{0,60}?提前布局|税收优惠[^\n]{0,60}?提前布局",
        "severity": "high",
        "limit": 5,
    },
    {
        "kind": "tax_rate",
        "label": "适用税率披露",
        "pattern": r"(?:企业所得税税率|所得税税率|适用税率)[^\n]{0,24}?15%|减按15%|享受15%的优惠税率",
        "severity": "medium",
        "limit": 6,
    },
    {
        "kind": "capital",
        "label": "增资沿革",
        "pattern": r"(?:增资|注册资本[^\n]{0,36}?(?:增至|增加至))",
        "severity": "info",
        "limit": 20,
    },
    {
        "kind": "verification",
        "label": "验资信息",
        "pattern": r"验资(?:文号|报告)?",
        "severity": "info",
        "limit": 6,
    },
    {
        "kind": "address",
        "label": "注册地址",
        "pattern": r"注册地址",
        "severity": "info",
        "limit": 4,
    },
    {
        "kind": "business",
        "label": "主营业务",
        "pattern": r"主营业务",
        "severity": "info",
        "limit": 4,
    },
]


def _page_lines(page):
    out = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", []))
            text = re.sub(r"[ \t]+", " ", text).strip()
            if text:
                out.append((text, pymupdf.Rect(line["bbox"])))
    return out


def _snippet(full: str, start: int, end: int) -> str:
    lo = max(0, start - 110)
    hi = min(len(full), end + 190)
    return re.sub(r"\s+", " ", full[lo:hi]).strip()


def _bbox_for(full: str, lines, start: int, end: int):
    offset = 0
    hit = []
    for text, rect in lines:
        line_start = offset
        line_end = offset + len(text)
        if line_end >= start and line_start <= end:
            hit.append(rect)
        offset = line_end + 1
    if not hit:
        return None
    box = hit[0]
    for rect in hit[1:]:
        box |= rect
    return [round(box.x0, 2), round(box.y0, 2), round(box.x1, 2), round(box.y1, 2)]


def scan_disclosures(path: str, doc_id: str) -> list[dict]:
    findings = []
    seen = set()
    counts = {spec["kind"]: 0 for spec in SPECS}
    with pymupdf.open(path) as doc:
        for pno, page in enumerate(doc, start=1):
            lines = _page_lines(page)
            if not lines:
                continue
            full = "\n".join(text for text, _ in lines)
            for spec in SPECS:
                if counts[spec["kind"]] >= spec["limit"]:
                    continue
                for m in re.finditer(spec["pattern"], full):
                    text = _snippet(full, m.start(), m.end())
                    if len(text) < 6:
                        continue
                    lo = max(0, m.start() - 20)
                    hi = min(len(full), m.end() + 150)
                    bbox = _bbox_for(full, lines, lo, hi)
                    if bbox is None:
                        hits = page.search_for(m.group(0)[:40])
                        if hits:
                            r = hits[0]
                            bbox = [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)]
                    if bbox is None:
                        continue
                    key = (spec["kind"], pno, tuple(bbox))
                    if key in seen:
                        continue
                    seen.add(key)
                    findings.append({
                        "kind": spec["kind"],
                        "label": spec["label"],
                        "severity": spec["severity"],
                        "page": pno,
                        "bbox": bbox,
                        "space": "pdf_pt",
                        "doc_id": doc_id,
                        "text": text[:420],
                    })
                    counts[spec["kind"]] += 1
                    if counts[spec["kind"]] >= spec["limit"]:
                        break
    findings.sort(key=lambda x: (x["page"], x["kind"]))
    return findings


def _first(findings: Iterable[dict], kind: str, contains: str | None = None):
    for f in findings:
        if f.get("kind") != kind:
            continue
        if contains and contains not in f.get("text", ""):
            continue
        return f
    return None


def evaluate_prospectus(p: dict) -> dict:
    findings = p.get("findings") or []
    no_ops = p.get("no_ops") or []
    tax = p.get("tax_findings") or []
    capital = p.get("capital_findings") or []
    verification = p.get("verification_findings") or []
    address = p.get("address") or []

    def ref(f):
        if not f:
            return []
        return [{"doc_id": f["doc_id"], "page": f["page"],
                 "bbox": f["bbox"], "space": "pdf_pt"}]

    first_no_ops = no_ops[0] if no_ops else None
    target = p.get("name") or "目标主体"
    tax_rate = next((f for f in tax if target and target in f.get("text", "") and "15%" in f.get("text", "")),
                    next((f for f in tax if target and target in f.get("text", "")), tax[0] if tax else None))
    first_cap = capital[0] if capital else None
    cap_pages = sorted({f["page"] for f in capital})
    cap_page_text = "、".join(f"P{p}" for p in cap_pages[:6])

    checks = []
    checks.append({
        "id": "REG", "label": "注册在海南自贸港",
        "status": "reported" if p.get("registered_in_hainan") else "missing",
        "detail": "子公司清单披露注册地：海南省海口市" if p.get("registered_in_hainan") else "材料未载明海南注册地址",
        "evidence_refs": ref(address[0] if address else None) or ref(first_no_ops) or ref(tax_rate),
    })
    if first_no_ops:
        checks.append({
            "id": "SUBSTANCE", "label": "实质性运营·实际经营",
            "status": "fail",
            "detail": f"P{first_no_ops['page']}：{first_no_ops['text'][:300]}",
            "evidence_refs": ref(first_no_ops),
        })
    else:
        checks.append({
            "id": "SUBSTANCE", "label": "实质性运营·实际经营",
            "status": "missing",
            "detail": "发行材料未披露目标主体的实际经营状态",
            "evidence_refs": [],
        })
    if tax_rate:
        checks.append({
            "id": "TAX", "label": "报告期适用税率",
            "status": "reported",
            "detail": f"P{tax_rate['page']}：{tax_rate['text'][:260]}",
            "evidence_refs": ref(tax_rate),
        })
    else:
        checks.append({
            "id": "TAX", "label": "报告期适用税率",
            "status": "missing",
            "detail": "发行材料未找到目标主体税率披露",
            "evidence_refs": [],
        })
    if first_cap:
        history = p.get("capital_history") or [f.get("text", "") for f in capital[:8]]
        parts = [f"{i + 1}. {h}" for i, h in enumerate(history[:8])]
        verif = [
            f"{v.get('change', '')}：{v.get('firm', '')}（{v.get('ref', '')}）"
            for v in verification[:8]
        ]
        if verif:
            parts.append("验资：" + "；".join(verif))
        detail = "；".join(parts) + f"。表单位置 {cap_page_text}（共 {len(capital)} 行）。"
        checks.append({
            "id": "CAPITAL", "label": "注册资本沿革",
            "status": "reported",
            "detail": detail,
            "evidence_refs": ref(first_cap) + [r for v in verification for r in ref(v)],
        })
    else:
        checks.append({
            "id": "CAPITAL", "label": "注册资本沿革",
            "status": "missing",
            "detail": "发行材料未检索到增资/注册资本变化",
            "evidence_refs": [],
        })

    missing = [c["label"] for c in checks if c["status"] == "missing"]
    if first_no_ops:
        decision = "not_eligible"
        decision_label = "不能享受 15%"
        probability = 0
        confidence = "高"
        reason = (
            f"P{first_no_ops['page']} 披露 {target} 无实际经营；"
            "不满足实质性运营，不能享受 15%，按法定 25% 计税。"
        )
        disqualifiers = [{
            "id": "SUBSTANCE", "label": "实质性运营",
            "detail": f"招股书披露 {target} 无实际经营",
        }]
        followups = ["在海南形成实际经营、人员、账务后可重新评估"]
        verdict = "fail"
        verdict_label = "不能享受 15%"
    elif not p.get("registered_in_hainan"):
        decision = "not_applicable"
        decision_label = "不能享受 15%（非海南主体）"
        probability = 0
        confidence = "高"
        reason = "注册地不在海南，不能适用海南自贸港 15%；按法定 25% 计税。"
        disqualifiers = [{
            "id": "REG", "label": "注册主体", "detail": "注册地不在海南",
        }]
        followups = []
        verdict = "fail"
        verdict_label = "不能享受 15%（非海南主体）"
    elif tax_rate and "15%" in tax_rate.get("text", ""):
        decision = "eligible"
        decision_label = "可以享受 15%"
        probability = 85
        confidence = "中"
        reason = "海南注册，发行材料披露适用 15% 企业所得税税率。"
        disqualifiers = []
        followups = []
        verdict = "pass"
        verdict_label = "可以享受 15%"
    else:
        decision = "not_eligible"
        decision_label = "不能享受 15%"
        probability = 0
        confidence = "高"
        reason = "发行材料未披露适用 15% 企业所得税税率。"
        disqualifiers = [{
            "id": "TAX", "label": "适用税率", "detail": "未披露 15%",
        }]
        followups = []
        verdict = "fail"
        verdict_label = "不能享受 15%"

    return {
        "company_id": p["doc_id"],
        "name": p["name"],
        "kind": "prospectus",
        "basis": "prospectus",
        "document_type": p.get("report_type"),
        "checks": checks,
        "tax": {},
        "annual": {"report_type": p.get("report_type"), "finding_count": len(findings)},
        "findings": findings,
        "missing_evidence": missing,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "decision": decision,
        "decision_label": decision_label,
        "decision_confidence": confidence,
        "decision_reason": reason,
        "probability": probability,
        "disqualifiers": disqualifiers,
        "followups": followups,
        "policy_refs": [],
        "scope": "发行材料关键披露",
    }


def parse_prospectus(path: str, doc_id: str) -> dict:
    with pymupdf.open(path) as doc:
        pages = len(doc)
        cover = " ".join(doc[i].get_text() for i in range(min(3, pages)))
    if "招股说明书" in cover:
        doctype = "招股说明书"
    elif "募集说明书" in cover:
        doctype = "募集说明书"
    else:
        doctype = "发行材料"

    company = None
    for m in re.finditer(r"([\u4e00-\u9fa5A-Za-z（）()·]{2,40}(?:股份有限公司|有限公司))", cover):
        cand = m.group(1)
        if "股份有限公司" in cand:
            company = cand
            break
    company = company or "发行材料"

    # 机制：先做表头 schema 抽取；主体表/资本沿革表是招股书的共同结构。
    tables = extract_schema_tables(path)
    entity_rows = [
        r for t in tables if t["schema"] == "entity" for r in t["rows"]
    ]
    capital_rows = []
    seen_cap = set()
    for t in tables:
        if t["schema"] != "capital":
            continue
        for r in t["rows"]:
            key = r.get("change", "")
            if key and key not in seen_cap:
                seen_cap.add(key)
                capital_rows.append(r)

    raw = scan_disclosures(path, doc_id)

    def add(kind, label, severity, page, bbox, text):
        if not bbox or not text:
            return
        findings.append({
            "kind": kind, "label": label, "severity": severity,
            "page": page, "bbox": bbox, "space": "pdf_pt",
            "doc_id": doc_id, "text": text[:420],
        })

    findings = []
    no_ops = []
    no_ops_rows = [
        r for r in entity_rows
        if "无实际经营" in r.get("status", "") or "未实际经营" in r.get("status", "")
    ]
    high_risk_rows = [
        r for r in no_ops_rows
        if "税收优惠" in r.get("status", "") or "提前布局" in r.get("status", "")
    ]
    target_row = (high_risk_rows or no_ops_rows or [None])[0]
    target = target_row.get("name") if target_row else company

    for r in no_ops_rows[:2]:
        page = r["page"]
        bbox = r.get("status_bbox") or r.get("bbox")
        text = f"{r.get('name', '')} {r.get('date', '')} {r.get('status', '')}"
        finding = {
            "kind": "subsidiary_status", "label": "子公司经营状态",
            "severity": "high", "page": page, "bbox": bbox,
            "space": "pdf_pt", "doc_id": doc_id, "text": text[:420],
        }
        findings.append(finding)
        no_ops.append(finding)
        if "税收优惠" in r.get("status", "") or "提前布局" in r.get("status", ""):
            findings.append({**finding, "kind": "tax_intent", "label": "税收优惠安排"})

    # 税率披露仍从正文扫描；不绑定公司名，优先命中目标主体。
    tax_all = [f for f in raw if f.get("kind") in ("tax_intent", "tax_rate")]
    target_tax = [f for f in tax_all if target and target in f.get("text", "")]
    tax = target_tax[:2]
    if not tax:
        tax = [f for f in tax_all if f.get("kind") == "tax_rate"][:1]
    for f in tax:
        add(f["kind"], f["label"], f.get("severity", "medium"),
            f["page"], f["bbox"], f["text"])

    # 资本沿革直接用表行，不再按页正则拼时间线。
    capital = []
    for r in capital_rows[:7]:
        page = r["page"]
        text = f"{r.get('change', '')}；出具时间 {r.get('date', '')}；{r.get('firm', '')}；{r.get('ref', '')}"
        finding = {
            "kind": "capital", "label": "注册资本变动",
            "severity": "info", "page": page, "bbox": r.get("change_bbox") or r.get("bbox"),
            "space": "pdf_pt", "doc_id": doc_id, "text": text[:420],
        }
        findings.append(finding)
        capital.append(finding)
    verification = []
    for r in capital_rows[:7]:
        if not r.get("ref"):
            continue
        finding = {
            "kind": "verification", "label": "验资文号",
            "severity": "info", "page": r["page"], "bbox": r.get("ref_bbox") or r.get("bbox"),
            "space": "pdf_pt", "doc_id": doc_id,
            "change": r.get("change", ""), "firm": r.get("firm", ""), "ref": r.get("ref", ""),
            "text": f"{r.get('change', '')}；验资机构：{r.get('firm', '')}；验资文号：{r.get('ref', '')}"[:420],
        }
        findings.append(finding)
        verification.append(finding)

    address = [
        f for f in raw
        if f.get("kind") == "address"
        and ("海南省海口市" in f.get("text", "") or "海南海口" in f.get("text", ""))
    ][:1]
    if no_ops and address:
        findings.append(address[0])

    # 表格没命中时，退回通用披露扫描；仍不按公司名过滤。
    if not no_ops:
        fallback = [f for f in raw if f.get("kind") == "subsidiary_status"][:1]
        findings.extend(fallback)

    seen = set()
    unique = []
    for f in sorted(findings, key=lambda x: (x["page"], x["kind"])):
        key = (f["kind"], f["page"], tuple(f["bbox"]))
        if key in seen:
            continue
        seen.add(key)
        unique.append(f)
    findings = unique

    registered = bool(no_ops and address)
    return {
        "id": doc_id,
        "kind": "prospectus",
        "doc_id": doc_id,
        "name": target,
        "company": company,
        "report_type": doctype,
        "basis": "prospectus",
        "pages": pages,
        "registered_in_hainan": registered,
        "findings": findings,
        "found_total": len(raw) + len(entity_rows) + len(capital_rows),
        "address": address,
        "no_ops": no_ops,
        "tax_findings": tax,
        "capital_findings": capital,
        "verification_findings": verification,
        "capital_history": [r.get("change", "") for r in capital_rows[:7]],
        "source_files": {"pdf": path},
    }
