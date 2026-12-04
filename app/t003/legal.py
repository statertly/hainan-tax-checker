"""法律意见书/税务核查：只取标的公司的税项披露，不当成完整年报。"""
from __future__ import annotations

import re

import pymupdf

from .audit import NotCompanyDocument, _in_hainan
from .tax_subjects import extract_tax_subjects


def parse_legal_opinion(path: str, doc_id: str) -> dict:
    subjects = extract_tax_subjects(path, doc_id)
    if not subjects:
        raise NotCompanyDocument("法律意见书未找到标的公司的纳税主体税率披露")
    # 只保留海南标的（本产品只回答海南 15%）
    hn = [s for s in subjects if s.get("is_hainan")]
    pick = (hn or subjects)[0]
    with pymupdf.open(path) as doc:
        cover = " ".join(doc[i].get_text() for i in range(min(len(doc), 2)))
        year = None
        m = re.search(r"(20\d{2})\s*年", cover)
        if m:
            year = int(m.group(1))
    ref = {"doc_id": doc_id, "page": pick["page"], "bbox": pick["bbox"], "space": "pdf_pt"}
    return {
        "id": doc_id,
        "name": pick["name"],
        "kind": "legal_opinion",
        "document_type": "法律意见书",
        "fields": {
            "registered_in_hainan": True if pick.get("is_hainan") else None,
            "address_consistent": None,
            "main_business": None,
            "main_business_revenue": None,
            "total_revenue": None,
            "employees_total": None,
            "employees_hainan_183d": None,
            "payroll_via_hainan_bank": None,
            "books_in_hainan": None,
            "basic_account_in_hainan": None,
            "settlement_account_in_hainan": None,
            "assets_in_hainan": None,
            "negative_shell": None,
            "taxable_income": None,
        },
        "refs": {"registered_in_hainan": [ref], "disclosed_rate": [ref]},
        "annual": {
            "report_year": year,
            "report_type": "法律意见书",
            "registered_address": None,
            "main_business": None,
            "catalog_match": {"matched": False, "reason": "法律意见书未提供主营业务目录信息"},
            "disclosed_rate": pick["rate"],
            "tax_subject": pick,
            "tax_subjects": subjects,
        },
        "tax_subjects": subjects,
    }
