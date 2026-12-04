"""AI extraction fallback for new document formats.

Only called when deterministic parsers leave a field missing. The model must
return a page number and a verbatim quote; the quote is re-checked against the
PDF and converted to a bbox before it reaches the UI.
"""
from __future__ import annotations

import re

import pymupdf

from ..llm import LLMUnavailable, chat_json

FIELD_HINTS = {
    "revenue": ("营业收入", "营业总收入", "主营业收入"),
    "profit": ("利润总额", "净利润"),
    "income_tax": ("所得税费用", "所得税"),
    "rate": ("企业所得税税率", "适用税率", "减按15%"),
    "employees": ("员工", "职工", "在职员工"),
    "main_business": ("主营业务", "主要业务"),
    "registered_address": ("注册地址", "住所"),
    "registered_capital": ("注册资本",),
    "taxable_income": ("应纳税所得额",),
}

SYSTEM = """你是财务文档字段抽取器。只从用户提供的页面文本中抽取，绝不猜测，绝不补全。
只输出 JSON：{"items":[{"field":"字段名","value":"字段值","page":页码,"quote":"该页原文中的连续片段"}]}。
quote 必须是页面原文里真实存在的连续片段，不能改写；找不到的字段直接省略。"""


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _candidate_pages(path: str, fields: list[str], limit: int = 8) -> list[tuple[int, str]]:
    hints = []
    for field in fields:
        hints.extend(FIELD_HINTS.get(field, (field,)))
    out = []
    with pymupdf.open(path) as doc:
        for pno, page in enumerate(doc, start=1):
            text = page.get_text()
            if any(h in text for h in hints):
                out.append((pno, text[:5000]))
                if len(out) >= limit:
                    break
    return out


def _quote_bbox(page, quote: str):
    norm_quote = _norm(quote)
    if len(norm_quote) < 4:
        return None
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", []))
            if norm_quote in _norm(text):
                b = line["bbox"]
                return [round(b[0], 2), round(b[1], 2), round(b[2], 2), round(b[3], 2)]
    for probe in (quote, quote[:80], quote[:40]):
        hits = page.search_for(probe)
        if hits:
            r = hits[0]
            return [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)]
    return None


def extract_fields(path: str, doc_id: str, fields: list[str]) -> list[dict]:
    pages = _candidate_pages(path, fields)
    if not pages:
        return []
    payload = {
        "fields": fields,
        "pages": [{"page": pno, "text": text} for pno, text in pages],
    }
    try:
        data = chat_json(SYSTEM, str(payload))
    except LLMUnavailable:
        return []
    items = data.get("items") or []
    if not isinstance(items, list):
        return []

    page_map = {pno: text for pno, text in pages}
    out = []
    with pymupdf.open(path) as doc:
        for item in items:
            if not isinstance(item, dict):
                continue
            field = str(item.get("field") or "")
            value = str(item.get("value") or "").strip()
            quote = str(item.get("quote") or "").strip()
            try:
                pno = int(item.get("page"))
            except Exception:
                continue
            if field not in fields or not value or pno not in page_map:
                continue
            if len(_norm(quote)) < 4:
                continue
            if _norm(quote) not in _norm(page_map[pno]):
                continue
            bbox = _quote_bbox(doc[pno - 1], quote)
            if not bbox:
                continue
            out.append({
                "field": field,
                "value": value,
                "page": pno,
                "quote": quote[:300],
                "bbox": bbox,
                "space": "pdf_pt",
                "doc_id": doc_id,
                "source": "ai_fallback",
            })
    return out
