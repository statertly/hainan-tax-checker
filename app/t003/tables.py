"""通用表头 schema 抽取：不绑定公司名、不绑定页码。

招股书/年报里反复出现的是表结构，不是某一家公司的句子：
- 主体表：公司名称 / 成立时间 / 主要业务定位（经营状态）
- 资本沿革表：注册资本变动情况 / 出具时间 / 验资机构 / 验资文号

先用 PyMuPDF 找候选页（含表头关键词），再用 pdfplumber 还原表格和单元格 bbox。
pdfplumber 不可用时返回空，不静默伪造。
"""
from __future__ import annotations

import re
from typing import Iterable

import pymupdf

try:
    import pdfplumber
except ImportError:  # pragma: no cover
    pdfplumber = None


ENTITY_HEADERS = {
    "name": ("公司名称", "主体名称", "企业名称"),
    "date": ("成立时间", "成立日期"),
    "status": ("主要业务定位及分工", "经营状态", "主营业务", "主要业务", "业务定位"),
}

CAPITAL_HEADERS = {
    "change": ("注册资本变动情况", "注册资本变化", "注册资本变动"),
    "date": ("出具时间", "时间", "日期"),
    "firm": ("验资机构", "会计师事务所"),
    "ref": ("验资文号", "验资报告文号"),
}

HINTS = (
    "公司名称", "主体名称", "注册资本变动情况", "注册资本变化",
    "验资文号", "成立时间", "成立日期", "主要业务定位", "经营状态",
)


def clean(value) -> str:
    if value is None:
        return ""
    text = str(value)
    text = text.replace("\u3000", " ")
    text = re.sub(r"\s+", "", text)
    return text.strip()


def _header_map(header: Iterable[str], spec: dict[str, tuple[str, ...]]) -> dict[str, int]:
    cells = [clean(x) for x in header]
    out = {}
    for key, synonyms in spec.items():
        for idx, cell in enumerate(cells):
            if any(syn in cell for syn in synonyms):
                out[key] = idx
                break
    return out


def _detect_schema(header: Iterable[str]) -> tuple[str | None, dict[str, int]]:
    entity = _header_map(header, ENTITY_HEADERS)
    if all(k in entity for k in ("name", "date", "status")):
        return "entity", entity
    capital = _header_map(header, CAPITAL_HEADERS)
    if all(k in capital for k in ("change", "date", "firm", "ref")):
        return "capital", capital
    return None, {}


def _candidate_pages(path: str) -> list[int]:
    pages = []
    with pymupdf.open(path) as doc:
        for idx, page in enumerate(doc, start=1):
            text = page.get_text()
            if any(hint in text for hint in HINTS):
                pages.append(idx)
    return pages


def _row_bbox(row) -> list[float] | None:
    boxes = [cell for cell in (row.cells or []) if cell]
    if not boxes:
        return None
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[2] for b in boxes)
    y1 = max(b[3] for b in boxes)
    return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]


def _cell_bbox(row, idx: int) -> list[float] | None:
    if idx is None:
        return None
    cells = row.cells or []
    if idx < len(cells) and cells[idx]:
        b = cells[idx]
        return [round(b[0], 2), round(b[1], 2), round(b[2], 2), round(b[3], 2)]
    return None


def extract_schema_tables(path: str) -> list[dict]:
    if pdfplumber is None:
        return []
    out = []
    candidates = _candidate_pages(path)
    if not candidates:
        return out
    with pdfplumber.open(path) as pdf:
        for page_no in candidates:
            page = pdf.pages[page_no - 1]
            for table in page.find_tables():
                rows = table.extract()
                if len(rows) < 2:
                    continue
                mapping = _header_map(rows[0], ENTITY_HEADERS)
                schema = "entity" if all(k in mapping for k in ("name", "date", "status")) else None
                if schema is None:
                    mapping = _header_map(rows[0], CAPITAL_HEADERS)
                    schema = "capital" if all(k in mapping for k in ("change", "date", "firm", "ref")) else None
                if not schema:
                    continue
                records = []
                for i, values in enumerate(rows[1:], start=1):
                    if not any(clean(v) for v in values):
                        continue
                    if i - 1 >= len(table.rows):
                        break
                    row = table.rows[i]
                    record = {
                        "page": page_no,
                        "bbox": _row_bbox(row) or [round(x, 2) for x in table.bbox],
                        "values": [clean(v) for v in values],
                    }
                    for key, idx in mapping.items():
                        if idx < len(values):
                            record[key] = clean(values[idx])
                    for key in ("name", "date", "status", "change", "firm", "ref"):
                        if key in mapping:
                            record[f"{key}_bbox"] = _cell_bbox(row, mapping[key])
                    records.append(record)
                if records:
                    out.append({
                        "schema": schema,
                        "page": page_no,
                        "bbox": [round(x, 2) for x in table.bbox],
                        "header": [clean(x) for x in rows[0]],
                        "rows": records,
                    })
    return out
