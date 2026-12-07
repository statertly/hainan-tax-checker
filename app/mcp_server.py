"""MCP stdio server：同一引擎的第二接口（骨架）。

传输：stdio，JSON-RPC 2.0（initialize / tools/list / tools/call / ping）。
工具（5 个）：
    check_file(paths|path, year?)  -> run_ref + companies[]      [已接]
    ask(run_ref, question)         -> answer + citations[]        [已接]
    supplement(run_ref, company_id?)-> items[] + sources[]        [已接]
    export(run_ref, kind)          -> path                        [等 H1 产线]
    verify_company(name, year?)    -> facts + decision + citations[等 fact schema]

约束：
    · 不复制规则，全部调用现有 pipeline / ask / supplement；
    · LLM 不参与 decision / probability；
    · 所有引用带 doc_id + page + bbox；fact 必须带 source + as_of。
"""
from __future__ import annotations

import json
import os
import sys
import traceback
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import ask as ask_mod          # noqa: E402
from app import supplement as sup_mod   # noqa: E402
from app import facts as facts_mod      # noqa: E402
from app.pipeline import iter_run       # noqa: E402

PROTOCOL = "2024-11-05"
ARCHIVES = ROOT / "samples" / "t003" / "archives"
OFFLINE = os.environ.get("T003_OFFLINE", "") == "1"   # 离线模式：不烧 LLM / QCC 积分

# run_ref -> {"paths": [...], "resources": [...], "artifacts": {kind: path}}
_RUNS: dict[str, dict] = {}
_EXTERNAL_LOOKUP = None   # 由 main.py 注册，复用 Web 侧的 RUNS


def set_run_lookup(fn) -> None:
    global _EXTERNAL_LOOKUP
    _EXTERNAL_LOOKUP = fn


def _get_run(run_ref: str) -> dict:
    rec = _RUNS.get(run_ref)
    if rec is None and _EXTERNAL_LOOKUP:
        rec = _EXTERNAL_LOOKUP(run_ref)
    if rec is None:
        raise KeyError(f"unknown run_ref: {run_ref}")
    return rec

TOOLS = [
    {
        "name": "check_file",
        "description": "核验 1–3 份企业材料（PDF），返回结论、可享受可能性、检查项与页码引用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "paths": {"type": "array", "items": {"type": "string"},
                          "description": "PDF 绝对路径，1–3 份"},
                "year": {"type": "string", "description": "限定报告期年份，缺省用材料披露年份"},
            },
            "required": ["paths"],
        },
    },
    {
        "name": "verify_company",
        "description": "按公司名核查（企查查当前事实 + PDF 历史披露 + 规则），返回 facts 与结论。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "year": {"type": "string"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "ask",
        "description": "对已核验结果提问，回答必须引用已核验证据（page + bbox）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_ref": {"type": "string"},
                "question": {"type": "string"},
                "company_id": {"type": "string", "description": "可选：多主体结果中指定 company_id 提问"},
            },
            "required": ["run_ref", "question"],
        },
    },
    {
        "name": "supplement",
        "description": "对待确认项找公开补充材料（企查查/巨潮），只给线索，不改结论。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_ref": {"type": "string"},
                "company_id": {"type": "string"},
            },
            "required": ["run_ref"],
        },
    },
    {
        "name": "export",
        "description": "导出 XLSX/DOCX 台账，返回文件路径。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_ref": {"type": "string"},
                "kind": {"type": "string", "enum": ["xlsx", "docx"]},
            },
            "required": ["run_ref", "kind"],
        },
    },
]


def _resolve(doc_id: str):
    """doc_id -> 本地 PDF 路径（up-<ref>-n、A/B/C 或 MCP 文件名）。"""
    for rec in _RUNS.values():
        paths = rec.get("paths") or []
        if doc_id.startswith("up-"):
            try:
                idx = int(doc_id.rsplit("-", 1)[1]) - 1
            except (ValueError, IndexError):
                continue
            if 0 <= idx < len(paths):
                return Path(paths[idx])
        if doc_id.startswith("file-"):
            try:
                idx = int(doc_id.rsplit("-", 1)[1]) - 1
            except (ValueError, IndexError):
                idx = -1
            if 0 <= idx < len(paths):
                return Path(paths[idx])
        if doc_id in ("A", "B", "C"):
            hits = sorted(ARCHIVES.glob(f"{doc_id}-*.pdf"))
            if hits:
                return hits[0]
        # MCP 直接传路径时，ref.doc_id 可能是 PDF stem（如“海南航空”）
        for path in paths:
            stem = Path(path).stem
            if doc_id == stem or doc_id == Path(path).name or doc_id in stem:
                return Path(path)
    return None


def _trim(d: dict) -> dict:
    keys = ("id", "title", "decision", "decision_label", "probability",
            "decision_confidence", "decision_reason", "disqualifiers", "followups",
            "basis", "document_type", "facts", "facts_missing", "entity", "conflicts", "review")
    out = {k: d.get(k) for k in keys if k in d}
    checks = []
    for c in d.get("checks") or []:
        refs = c.get("evidence_refs") or []
        checks.append({
            "id": c.get("id"), "label": c.get("label"), "status": c.get("status"),
            "detail": c.get("detail"),
            "citations": [{"doc_id": r.get("doc_id"), "page": r.get("page"), "bbox": r.get("bbox")}
                          for r in refs if isinstance(r, dict)][:3],
        })
    out["checks"] = checks
    return out


def tool_check_file(args: dict) -> dict:
    paths = args.get("paths") or []
    if isinstance(paths, str):
        paths = [paths]
    paths = [str(Path(p)) for p in paths if p]
    if not paths or len(paths) > 3:
        raise ValueError("paths 需要 1–3 份 PDF")
    missing = [p for p in paths if not Path(p).exists()]
    if missing:
        raise FileNotFoundError(missing[0])
    from app import orchestrator

    out = orchestrator.run_parallel(paths, str(args.get("year") or "") or None,
                                    str(args.get("name") or ""))
    _RUNS[out["run_ref"]] = {"paths": paths,
                             "resources": out.get("companies") or [],
                             "artifacts": out.get("artifacts") or {}}
    return {"run_ref": out["run_ref"], "status": out.get("status"),
            "anchor": out.get("anchor"), "stages": out.get("stages"),
            "companies": [_trim(r) for r in out.get("companies") or []],
            "count": len(out.get("companies") or []),
            "elapsed_ms": out.get("elapsed_ms")}


def tool_ask(args: dict) -> dict:
    run_id = str(args.get("run_ref") or "")
    question = str(args.get("question") or "").strip()
    rec = _get_run(run_id)
    if not question:
        raise ValueError("question 不能为空")
    resources = rec["resources"]
    company_id = str(args.get("company_id") or "").strip()
    if company_id:
        company = sup_mod.pick_company(resources, company_id)
        resources = [company] if company else []
        if not resources:
            raise ValueError(f"unknown company_id: {company_id}")
    if OFFLINE:  # 只走模板，不调 LLM
        out = ask_mod._template(resources, ask_mod.build_evidence(
            resources, ask_mod.PageCache(_resolve)), question)
    else:
        out = ask_mod.answer(question, resources, _resolve)
    return {"answer": out.get("answer"), "mode": "offline" if OFFLINE else out.get("mode"),
            "citations": [c for c in out.get("citations") or []]}


def tool_supplement(args: dict) -> dict:
    run_id = str(args.get("run_ref") or "")
    rec = _get_run(run_id)
    company = sup_mod.pick_company(rec["resources"], str(args.get("company_id") or ""))
    if OFFLINE:  # 不查企查查 / 巨潮，不烧积分
        return {"company": (company or {}).get("title"), "skipped": "offline",
                "items": [], "links": []}
    out = sup_mod.supplement(company)
    return {"company": out.get("company"), "skipped": out.get("skipped"),
            "items": out.get("items") or [], "links": out.get("links") or []}


def tool_export(args: dict) -> dict:
    run_id = str(args.get("run_ref") or "")
    kind = str(args.get("kind") or "")
    rec = _get_run(run_id)
    path = (rec.get("artifacts") or {}).get(kind)
    if not path:
        raise RuntimeError("export_pending: 该工具等 H1 产线接入后开放")
    return {"kind": kind, "path": path}


def tool_verify_company(args: dict) -> dict:
    """当前事实（QCC 缓存）+ 若已有 run 命中，则附带规则层结论。"""
    name = str(args.get("name") or "").strip()
    if not name:
        raise ValueError("name 不能为空")
    year = str(args.get("year") or "").strip() or None
    out = facts_mod.qcc_facts(name, year)
    decision = None
    for rec in list(_RUNS.values()):
        for r in rec.get("resources") or []:
            title = str(r.get("title") or "")
            if title and (name in title or title in name):
                decision = {"decision": r.get("decision"), "label": r.get("decision_label"),
                            "probability": r.get("probability"),
                            "reason": r.get("decision_reason")}
                break
        if decision:
            break
    out["decision"] = decision
    if not out.get("facts"):
        out["status"] = "cache_miss"
        out["note"] = "待暖机：QCC 缓存未命中（QCC_LIVE=0，不联网）"
    else:
        out["status"] = "ok"
        if decision is None:
            out["note"] = "事实已取；结论需先跑 check_file 让规则层裁决"
    return out


HANDLERS = {
    "check_file": tool_check_file,
    "verify_company": tool_verify_company,
    "ask": tool_ask,
    "supplement": tool_supplement,
    "export": tool_export,
}


def dispatch(msg: dict) -> dict | None:
    """JSON-RPC 分发；notification 返回 None。"""
    method = msg.get("method")
    mid = msg.get("id")
    if mid is None:
        return None
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "hainan-tax-checker", "version": "1.0.0"}}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params") or {}
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        fn = HANDLERS.get(name)
        if not fn:
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32601, "message": f"unknown tool: {name}"}}
        try:
            out = fn(args)
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                "isError": False}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(
                    {"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False)}],
                "isError": True}}
    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"unknown method: {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": "parse error"}}), flush=True)
            continue
        try:
            resp = dispatch(msg)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                    "error": {"code": -32603, "message": "internal error"}}
        if resp is not None:
            print(json.dumps(resp, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
