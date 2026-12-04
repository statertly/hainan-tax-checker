"""T003 主流水线：档案 PDF -> 解析 -> 三态规则 -> XLSX/DOCX 导出。

对外接口（给 app/main.py）：
    run_events(case: str, note: str) -> Iterator[(event_name, payload_dict)]
事件：stage / resource / notice / artifact / done
"""
from __future__ import annotations

import os
import re
import time
import uuid
from pathlib import Path

from .t003.archives import build_and_parse, parse_archive
from .t003.export import export_docx, export_xlsx
from .t003.fixtures import COMPANIES
from .t003.rules import evaluate_all

BASE = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = BASE / "samples" / "t003" / "archives"
ARTIFACT_DIR = BASE / "artifacts"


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
            parsed.append(build_and_parse(company, str(ARCHIVE_DIR), doc_id=doc_id))
        else:
            p = parse_archive(str(pdf_path), company["id"], doc_id=doc_id)
            p["name"] = company["name"]
            p["source_files"] = {"docx": str(docx_path), "pdf": str(pdf_path)}
            parsed.append(p)
    return parsed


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
        display = Path(file_names[idx]).stem if file_names and idx < len(file_names) else Path(path).stem
        if upload_id:
            display = re.sub(r"^\d+[-_]", "", display).strip() or display
        try:
            if upload_id:
                cid = chr(65 + idx) if idx < 26 else f"C{idx + 1}"
                doc_id = f"up-{upload_id}-{idx + 1}"
            else:
                cid = display.split("-")[0].strip().upper()
                doc_id = _doc_id(cid)
            p = parse_archive(path, cid, doc_id=doc_id)
            if p.get("raw_lines", 0) == 0:
                errors.append({
                    "name": display,
                    "path": path,
                    "error": "无文本层（疑似扫描件），需 OCR；本版本跳过",
                })
                continue
            p["name"] = display.split("-", 1)[1] if (not upload_id and "-" in display) else display
            p["source_files"] = {"pdf": path}
            parsed.append(p)
        except Exception as exc:
            errors.append({
                "name": display,
                "path": path,
                "error": f"{type(exc).__name__}: 无法解析该 PDF（可能损坏、加密或不是 PDF）",
            })
    return parsed, errors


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

    if upload_id:
        yield ("notice", {
            "level": "info",
            "message": f"已接收 {len(doc_paths or [])} 份文件，解析成功 {len(parsed)} 份；字段缺失项将标为待补证。",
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
    results = evaluate_all(parsed)
    yield stage(2, "rules", "done")

    for r in results:
        yield ("result", r)

    for r in results:
        yield ("resource", {
            "id": r["company_id"],
            "type": "company",
            "page": 1,
            "confidence": 1.0,
            "title": r["name"],
            "verdict": r["verdict"],
            "verdict_label": r["verdict_label"],
            "tax": r["tax"],
            "missing_evidence": r["missing_evidence"],
            "source_refs": _all_refs(r),
            "checks": r["checks"],
        })

    scope_text = "自查范围：假定为海南注册、无岛外分支的居民企业、实行查账征收；档案未载明企业类型/征收方式，结论仅按已提供材料自查。"
    yield ("notice", {
        "level": "info",
        "message": scope_text,
        "text": scope_text,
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
