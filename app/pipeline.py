"""T003 主流水线：档案 PDF -> 解析 -> 三态规则 -> XLSX/DOCX 导出。

对外接口（给 app/main.py）：
    run_events(case: str, note: str) -> Iterator[(event_name, payload_dict)]
事件：stage / resource / notice / artifact / done
"""
from __future__ import annotations

import copy
import os
import re
import time
import uuid
from pathlib import Path

import pymupdf

from .t003.annual import evaluate_annual, parse_annual_report
from .t003.archives import build_and_parse, parse_archive
from .t003.audit import NotCompanyDocument, classify_document, evaluate_audit, parse_audit_report
from .t003.disclosures import evaluate_prospectus, parse_prospectus
from .t003.export import export_docx, export_xlsx
from .t003.fixtures import COMPANIES
from .t003.legal import parse_legal_opinion
from .t003.rules import evaluate_company

BASE = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = BASE / "samples" / "t003" / "archives"
ARTIFACT_DIR = BASE / "artifacts"

# PDF 里常见简称 -> 企查查登记全称。真调只认全称，短名会查空。
QCC_NAME_ALIASES = {
    "润贝（海口）": "润贝航空科技（海口）有限公司",
    "润贝(海口)": "润贝航空科技（海口）有限公司",
}
QCC_FACTS_MAX_COMPANIES = 2  # 每次 run 最多给几家公司挂事实层，防积分失控


def _attach_qcc_facts(results: list[dict]) -> None:
    """给结果挂企查查事实层（缓存优先，受限真调）。任何异常都不影响主流程。"""
    if os.environ.get("QCC_FACTS", "1").strip() == "0":
        return
    try:
        from . import facts as facts_mod
        from .t003 import facts_apply
    except Exception:
        return

    def _prio(r: dict) -> int:
        n = str(r.get("name") or "")
        if "润贝" in n:
            return 0
        if n.startswith("海南航空"):
            return 1
        return 2

    attached = 0
    for r in sorted(results, key=_prio):
        if attached >= QCC_FACTS_MAX_COMPANIES:
            break
        raw = str(r.get("name") or "").strip()
        name = QCC_NAME_ALIASES.get(raw, raw)
        if not name:
            continue
        year = str((r.get("annual") or {}).get("report_year") or "") or None
        try:
            bundle = facts_mod.qcc_facts(name, year)
        except Exception:
            continue
        if not bundle or not bundle.get("facts"):
            continue
        try:
            facts_apply.apply_facts(r, bundle, year)
        except Exception:
            r["facts"] = bundle
            r["entity"] = bundle.get("entity")
            r["conflicts"] = bundle.get("conflicts") or []
        attached += 1


def _doc_id(cid: str) -> str:
    # main.py 的 /api/source 按 "{doc_id}-*.pdf" 匹配 A/B/C
    return cid


def _ensure_archives() -> list[dict]:
    parsed = []
    for company in COMPANIES:
        docx_path = ARCHIVE_DIR / f"{company['id']}-{company['name']}.docx"
        pdf_path = docx_path.with_suffix(".pdf")
        doc_id = _doc_id(company["id"])
        if not pdf_path.exists():
            p = build_and_parse(company, str(ARCHIVE_DIR), doc_id=doc_id)
            p["document_id"] = doc_id
            parsed.append(p)
        else:
            p = parse_archive(str(pdf_path), company["id"], doc_id=doc_id)
            p["name"] = company["name"]
            p["document_id"] = doc_id
            p["source_files"] = {"docx": str(docx_path), "pdf": str(pdf_path)}
            parsed.append(p)
    return parsed


def _is_annual_report(path: str) -> bool:
    with pymupdf.open(path) as doc:
        cover = " ".join(doc[index].get_text() for index in range(min(len(doc), 2)))
    return bool(re.search(r"(?:19|20)\d{2}\s*(?:年\s*)?(?:年度报告|年报)", cover))


def _parse_inputs(doc_paths: list[str] | None, upload_id: str | None = None,
                  file_names: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """返回 (parsed, errors)。上传模式按顺序映射 A/B/C，doc_id 用 up-<upload_id>-<n>。

    upload_id 存在但 doc_paths 为空时返回空结果，绝不回退到预设样例。
    """
    if not doc_paths:
        if upload_id:
            return [], []
        return _ensure_archives(), []
    parsed, errors = [], []
    for idx, path in enumerate(doc_paths):
        has_original_name = file_names and idx < len(file_names)
        display = Path(file_names[idx]).stem if has_original_name else Path(path).stem
        if upload_id and not has_original_name:
            display = re.sub(r"^\d+[-_]", "", display).strip() or display
        try:
            if upload_id:
                cid = chr(65 + idx) if idx < 26 else f"C{idx + 1}"
                doc_id = f"up-{upload_id}-{idx + 1}"
            else:
                cid = display.split("-")[0].strip().upper()
                if any(str(x.get("id") or "").split("-")[0] == cid for x in parsed):
                    cid = f"{cid}-{idx + 1}"
                doc_id = f"file-{idx + 1}"
            doc_type = classify_document(path)
            if doc_type == "annual_report":
                report = parse_annual_report(path, doc_id)
                report["id"] = cid
                report["document_id"] = doc_id
                parsed.append(report)
                continue
            if doc_type == "audit_report":
                report = parse_audit_report(path, doc_id)
                report["id"] = cid
                report["document_id"] = doc_id
                report["source_files"] = {"pdf": path}
                parsed.append(report)
                continue
            if doc_type == "prospectus":
                report = parse_prospectus(path, doc_id)
                report["id"] = cid
                report["document_id"] = doc_id
                parsed.append(report)
                continue
            if doc_type == "legal_opinion":
                report = parse_legal_opinion(path, doc_id)
                report["id"] = cid
                report["document_id"] = doc_id
                report["source_files"] = {"pdf": path}
                parsed.append(report)
                continue
            if doc_type == "policy":
                errors.append({"name": display, "error": "不是企业年报/审计报告/财务报表"})
                continue
            if doc_type == "scanned":
                errors.append({"name": display, "error": "扫描件，需 OCR；本版本未启用"})
                continue
            p = parse_archive(path, cid, doc_id=doc_id)
            if p.get("raw_lines", 0) == 0:
                errors.append({
                    "name": display,
                    "path": path,
                    "error": "无文本层（疑似扫描件），需 OCR；本版本跳过",
                })
                continue
            if upload_id and not any(value is not None for value in p["fields"].values()):
                errors.append({"name": display, "error": "未识别到可用的自查字段"})
                continue
            if not upload_id and not any(value is not None for value in p["fields"].values()):
                errors.append({"name": display, "error": "未识别到可用的自查字段"})
                continue
            p["name"] = display.split("-", 1)[1] if (not upload_id and "-" in display) else display
            p["source_files"] = {"pdf": path}
            p["document_id"] = doc_id
            parsed.append(p)
        except NotCompanyDocument as exc:
            errors.append({"name": display, "error": str(exc)})
        except Exception as exc:
            errors.append({
                "name": display,
                "path": path,
                "error": f"{type(exc).__name__}: 无法解析该 PDF（可能损坏、加密或不是 PDF）",
            })
    return parsed, errors


def _subject_parsed(item: dict, subject: dict, index: int) -> dict:
    """把税表主体变成独立候选卡；不继承集团财务/主营/地址。"""
    doc_id = subject.get("doc_id") or item.get("document_id") or item.get("id") or "doc"
    ref = {"doc_id": doc_id,
           "page": subject.get("page") or 1,
           "bbox": subject.get("bbox") or [0, 0, 1, 1],
           "space": "pdf_pt"}
    item_id = item.get("id") or doc_id
    p = {
        "id": f"{item_id}-{index}",
        "document_id": item.get("document_id") or item_id,
        "name": subject["name"],
        "parent_name": item.get("name"),
        "kind": item.get("kind"),
        "document_type": item.get("document_type"),
        "source_files": item.get("source_files"),
        "tax_subject": subject,
        "tax_subjects": item.get("tax_subjects") or [subject],
        "fields": {
            "registered_in_hainan": None,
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
        "refs": {"disclosed_rate": [ref]},
        "annual": {
            "report_year": (item.get("annual") or {}).get("report_year"),
            "report_type": (item.get("annual") or {}).get("report_type"),
            "registered_address": None,
            "office_address": None,
            "main_business": None,
            "main_business_revenue": None,
            "consolidated_revenue": None,
            "pretax_profit": None,
            "employees_total": None,
            "catalog_match": {"matched": False,
                              "reason": "集团合计口径，不归属单个主体"},
            "ratio_proxy": None,
            "disclosed_rate": subject.get("rate"),
            "tax_subject": subject,
            "tax_subjects": item.get("tax_subjects") or [subject],
            "group_total_note": "集团合计，不归属单个主体",
        },
    }
    return p


def _evaluate_document(item: dict) -> list[dict]:
    """有税表主体就按主体展开；没有就保持原来的单文档结果。"""
    subjects = item.get("tax_subjects") or []
    if subjects:
        hn = [s for s in subjects if s.get("is_hainan")]
        # 没有海南主体就别用非海南税表替换母公司卡（海航这类集团报表税表很杂）
        if not hn:
            if item.get("kind") == "audit_report":
                r = evaluate_audit(item)
            else:
                r = evaluate_annual(item)
            r["document_id"] = item.get("document_id") or item.get("id")
            r["tax_subjects"] = item.get("tax_subjects") or []
            return [r]
        chosen = hn
        # 同名同税率去重，优先前面的页（通常是税率表）
        seen, uniq = set(), []
        for s in chosen:
            key = (re.sub(r"\s+", "", str(s.get("name") or "")), s.get("rate"))
            if key in seen:
                continue
            seen.add(key)
            uniq.append(s)
        # 主体名前缀（去掉股份有限公司/有限公司），用于母卡优先
        parent = re.sub(r"(?:股份有限公司|有限公司|集团)$", "", str(item.get("name") or ""))
        def rank(s):
            name = str(s.get("name") or "")
            return (0 if parent and parent in name else 1,
                    0 if s.get("rate") == 15 else 1,
                    int(s.get("page") or 1))
        uniq.sort(key=rank)
        uniq = uniq[:6]  # 防止一家集团几十家子公司刷屏；完整清单仍在 annual.tax_subjects
        kind = item.get("kind")
        out = []
        for i, s in enumerate(uniq, 1):
            p = _subject_parsed(item, s, i)
            out.append(evaluate_audit(p) if kind == "audit_report"
                       else evaluate_annual(p))
        for r in out:
            r["document_id"] = item.get("document_id") or item.get("id")
            r["tax_subjects"] = item.get("tax_subjects") or []
        return out
    if item.get("kind") == "audit_report":
        r = evaluate_audit(item)
    elif item.get("kind") == "annual_report":
        r = evaluate_annual(item)
    elif item.get("kind") == "prospectus":
        r = evaluate_prospectus(item)
    elif item.get("kind") == "legal_opinion":
        r = evaluate_annual(item)
    else:
        r = evaluate_company(item)
    r["document_id"] = item.get("document_id") or item.get("id")
    r["tax_subjects"] = item.get("tax_subjects") or []
    return [r]


def _all_refs(result: dict) -> list[dict]:
    seen, out = set(), []
    for check in result.get("checks", []):
        for ref in check.get("evidence_refs") or []:
            key = (ref.get("doc_id"), ref.get("page"), tuple(ref.get("bbox") or []))
            if key not in seen:
                seen.add(key)
                out.append(ref)
    return out


def _events(case: str, note: str, run_id: str, doc_paths: list[str] | None = None,
            upload_id: str | None = None, file_names: list[str] | None = None):
    t0 = time.time()
    last = t0

    def stage(step, name, status):
        nonlocal last
        now = time.time()
        ev = ("stage", {"step": step, "name": name, "status": status,
                        "latency_ms": max(1, int((now - last) * 1000))})
        last = now
        return ev

    yield stage(1, "parse", "running")
    parsed, parse_errors = _parse_inputs(doc_paths, upload_id, file_names)
    yield stage(1, "parse", "done")

    annual_count = sum(item.get("kind") == "annual_report" for item in parsed)
    audit_count = sum(item.get("kind") == "audit_report" for item in parsed)
    prospectus_count = sum(item.get("kind") == "prospectus" for item in parsed)
    legal_count = sum(item.get("kind") == "legal_opinion" for item in parsed)
    document_count = annual_count + audit_count + prospectus_count + legal_count
    if upload_id:
        yield ("notice", {
            "level": "info",
            "message": f"已接收 {len(doc_paths or [])} 份文件，识别年报/半年报 {annual_count} 份、审计报告 {audit_count} 份、发行材料 {prospectus_count} 份、法律意见书 {legal_count} 份、自查档案 {len(parsed) - document_count} 份。",
        })
    for err in parse_errors:
        yield ("notice", {
            "level": "warn",
            "message": f"解析失败，已跳过：{err.get('name') or Path(err.get('path', '')).name}（{err['error']}）",
        })
    if not parsed:
        yield ("notice", {"level": "error", "message": "没有可解析的文件，未生成结果。"})
        yield ("done", {"run_id": run_id, "elapsed_ms": max(1, int((time.time() - t0) * 1000)),
                        "mode": "live", "case": case, "results": []})
        return

    yield stage(2, "rules", "running")
    results = []
    for item in parsed:
        results.extend(_evaluate_document(item))
    yield stage(2, "rules", "done")

    if doc_paths:
        _attach_qcc_facts(results)

    for r in results:
        yield ("result", r)

    for r in results:
        yield ("resource", {
            "id": r["company_id"],
            "document_id": r.get("document_id"),
            "type": "company",
            "page": 1,
            "confidence": 1.0,
            "title": r["name"],
            "verdict": r["verdict"],
            "verdict_label": r["verdict_label"],
            "decision": r.get("decision"),
            "decision_label": r.get("decision_label"),
            "decision_confidence": r.get("decision_confidence"),
            "decision_reason": r.get("decision_reason"),
            "probability": r.get("probability"),
            "disqualifiers": r.get("disqualifiers", []),
            "followups": r.get("followups", []),
            "tax": r["tax"],
            "missing_evidence": r["missing_evidence"],
            "source_refs": _all_refs(r),
            "checks": r["checks"],
            "basis": r.get("basis"),
            "document_type": r.get("document_type") or ("年报" if r.get("basis") == "annual_report" else None),
            "annual": r.get("annual"),
            "tax_subjects": r.get("tax_subjects") or [],
            "findings": r.get("findings", []),
            "entity": r.get("entity"),
            "facts": r.get("facts"),
            "conflicts": r.get("conflicts") or [],
            "facts_year": r.get("facts_year"),
        })

    if annual_count or audit_count or legal_count:
        yield ("notice", {
            "level": "info",
            "message": "年报/审计/法律意见书中的纳税主体税率是披露事实；已按税表主体拆分，政策资格按证据单独核验。",
        })
    if prospectus_count:
        yield ("notice", {
            "level": "info",
            "message": "发行材料已按表头结构提取主体/资本沿革，并按原文定位；税率与经营状态按行核验。",
        })
    if document_count < len(parsed):
        yield ("notice", {
            "level": "info",
            "message": "自查档案按海南注册、无岛外分支、实行查账征收的居民企业核验。",
        })

    yield stage(3, "export", "running")
    out_dir = ARTIFACT_DIR / run_id
    xlsx = export_xlsx(results, str(out_dir / "T003-三态台账.xlsx"))
    docx = export_docx(results, str(out_dir / "T003-自查报告.docx"))
    yield stage(3, "export", "done")

    for kind, path in (("xlsx", xlsx), ("docx", docx)):
        yield ("artifact", {
            "id": kind,
            "kind": kind,
            "bytes": os.path.getsize(path),
            "path": path,
            "name": os.path.basename(path),
            "download": f"/api/download/{run_id}/{kind}",
        })

    yield ("done", {
        "run_id": run_id,
        "elapsed_ms": max(1, int((time.time() - t0) * 1000)),
        "mode": "live",
        "case": case,
        "results": results,
    })


def run_events(case: str = "t003", note: str = "", doc_paths: list[str] | None = None,
               upload_id: str | None = None, file_names: list[str] | None = None):
    run_id = "r-" + uuid.uuid4().hex[:8]
    yield from _events(case, note, run_id, doc_paths, upload_id, file_names)


def iter_run(doc_paths=None, options: dict | None = None, run_id: str | None = None):
    """main.py 当前调用签名：iter_run(doc_paths, body, run_id)。

    只信服务端传入的 doc_paths；不再从 options 读 doc_paths（防止调用方用 JSON 指定服务器文件）。
    """
    options = options or {}
    case = str(options.get("case", "t003"))
    note = str(options.get("note", ""))
    upload = options.get("upload") or {}
    upload_id = options.get("upload_id") or upload.get("upload_id")
    file_names = options.get("file_names") or upload.get("file_names")
    yield from _events(case, note, run_id or ("r-" + uuid.uuid4().hex[:8]), doc_paths, upload_id, file_names)


def run(case: str = "t003", note: str = "") -> dict:
    events = list(run_events(case, note))
    resources = [d for e, d in events if e == "resource"]
    artifacts = [d for e, d in events if e == "artifact"]
    done = next((d for e, d in events if e == "done"), {})
    return {
        "run_id": done.get("run_id"),
        "elapsed_ms": done.get("elapsed_ms"),
        "resources": resources,
        "artifacts": artifacts,
        "results": done.get("results", []),
        "events": [{"event": e, "data": d} for e, d in events],
    }


if __name__ == "__main__":
    import json

    out = run()
    print(json.dumps({
        "run_id": out["run_id"],
        "elapsed_ms": out["elapsed_ms"],
        "artifacts": [a["path"] for a in out["artifacts"]],
        "verdicts": [(r["company_id"], r["verdict"]) for r in out["results"]],
    }, ensure_ascii=False, indent=1))
