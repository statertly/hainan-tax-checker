"""把三家虚构公司写成 DOCX 档案，导 PDF，再用 PyMuPDF 反向解析出字段 + 真实 bbox。

这样演示的输入是“真实文件”，不是 JSON 直灌；source_refs 的 bbox 来自 PDF 行框。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pymupdf

try:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt
except Exception:  # pragma: no cover
    Document = None

from .fixtures import BOOL_FIELDS, FIELD_LABELS, NUM_FIELDS


def _set_cn_font(doc):
    style = doc.styles["Normal"]
    style.font.name = "Microsoft YaHei"
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")


def build_docx(company: dict, out_dir: str) -> str:
    if Document is None:
        raise RuntimeError("python-docx not available")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{company['id']}-{company['name']}.docx")
    doc = Document()
    _set_cn_font(doc)
    doc.add_heading(f"公司档案：{company['name']}", level=1)
    doc.add_paragraph("说明：本档案为比赛演示用虚构数据，仅用于规则自查演示。")
    current = None
    for section, line in company["archive_lines"]:
        if section != current:
            doc.add_heading(section, level=2)
            current = section
        doc.add_paragraph(line)
    doc.save(path)
    return path


def docx_to_pdf(docx_path: str, pdf_path: str) -> str:
    import win32com.client as win32

    app = win32.DispatchEx("Word.Application")
    app.Visible = False
    app.DisplayAlerts = 0
    try:
        doc = app.Documents.Open(os.path.abspath(docx_path), ReadOnly=True)
        doc.ExportAsFixedFormat(os.path.abspath(pdf_path), 17)
        doc.Close(False)
    finally:
        app.Quit()
    return pdf_path


def _norm_num(text: str) -> int | None:
    m = re.search(r"-?\d[\d,]*", text or "")
    if not m:
        return None
    try:
        return int(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _norm_bool(text: str) -> bool | None:
    if "待补充" in text or "未提供" in text or "缺失" in text:
        return None
    if "是" in text:
        return True
    if "否" in text:
        return False
    return None


def parse_archive(pdf_path: str, company_id: str, doc_id: str | None = None) -> dict:
    doc_id = doc_id or company_id
    doc = pymupdf.open(pdf_path)
    lines = []  # (page_no, bbox, text)
    for pno, page in enumerate(doc, start=1):
        d = page.get_text("dict")
        for block in d.get("blocks", []):
            for line in block.get("lines", []):
                text = "".join(s.get("text", "") for s in line.get("spans", []))
                if text.strip():
                    lines.append((pno, tuple(round(v, 2) for v in line["bbox"]), text.strip()))
    doc.close()

    fields: dict[str, object] = {}
    refs: dict[str, list[dict]] = {}
    for field, label in FIELD_LABELS.items():
        hit = next((ln for ln in lines if label in ln[2]), None)
        if not hit:
            fields[field] = None
            refs[field] = []
            continue
        pno, bbox, text = hit
        value_text = text.split(label, 1)[1].lstrip("：: ").strip()
        if field in BOOL_FIELDS:
            value = _norm_bool(value_text)
        elif field in NUM_FIELDS:
            value = _norm_num(value_text)
        else:
            value = value_text or None
        fields[field] = value
        refs[field] = [{
            "doc_id": doc_id,
            "page": pno,
            "bbox": list(bbox),
            "space": "pdf_pt",
        }]
    return {"id": company_id, "fields": fields, "refs": refs, "raw_lines": len(lines)}


def build_and_parse(company: dict, out_dir: str, doc_id: str | None = None) -> dict:
    docx_path = build_docx(company, out_dir)
    pdf_path = os.path.splitext(docx_path)[0] + ".pdf"
    docx_to_pdf(docx_path, pdf_path)
    parsed = parse_archive(pdf_path, company["id"], doc_id=doc_id)
    parsed["name"] = company["name"]
    parsed["source_files"] = {"docx": docx_path, "pdf": pdf_path}
    return parsed
