"""T003 主流水线：档案 PDF -> 解析 -> 三态规则 -> XLSX/DOCX 导出。

对外接口（给 app/main.py）：
    run_events(case: str, note: str) -> Iterator[(event_name, payload_dict)]
事件：stage / resource / notice / artifact / done
"""
from __future__ import annotations

import os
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


def _parse_inputs(doc_paths: list[str] | None) -> list[dict]:
    if not doc_paths:
        return _ensure_archives()
    parsed = []
    for path in doc_paths:
        stem = Path(path).stem
        cid = stem.split("-")[0].strip().upper()
        p = parse_archive(path, cid, doc_id=_doc_id(cid))
        p["name"] = stem.split("-", 1)[1] if "-" in stem else stem
        p["source_files"] = {"pdf": path}
        parsed.append(p)
    return parsed


def _all_refs(result: dict) -> list[dict]:
    seen, out = set(), []
    for check in result.get("checks", []):
        for ref in check.get("evidence_refs") or []:
            key = (ref.get("doc_id"), ref.get("page"), tuple(ref.get("bbox") or []))
            if key not in seen:
                seen.add(key)
                out.append(ref)
    return out


def _events(case: str, note: str, run_id: str):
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
    parsed = _parse_inputs(None)
    yield stage(1, "parse", "done")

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


def run_events(case: str = "t003", note: str = ""):
    run_id = "r-" + uuid.uuid4().hex[:8]
    yield from _events(case, note, run_id)


def iter_run(doc_paths=None, options: dict | None = None, run_id: str | None = None):
    """main.py 当前调用签名：iter_run(None, body, run_id)。"""
    options = options or {}
    case = str(options.get("case", "t003"))
    note = str(options.get("note", ""))
    yield from _events(case, note, run_id or ("r-" + uuid.uuid4().hex[:8]))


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
