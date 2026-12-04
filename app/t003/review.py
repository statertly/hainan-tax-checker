"""独立复核：让 LLM 检查工具结论是否有原文依据。

边界：
    · 只产出 agree/conflict，不直接改 decision/probability；
    · conflict 必须带 quote + page，quote 回查 PDF 失败则丢弃；
    · 无 key / 超时返回 unavailable，不影响主链。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pymupdf

from ..llm import LLMUnavailable, chat_json

REVIEW_SYSTEM = """你是海南自贸港 15% 企业所得税核验工具的独立复核员。
任务：检查工具给出的每条检查项是否有原文依据，找出取错主体、期间、单位、比例、状态的情况。
只输出 JSON：
{"issues":[{"check":"检查项 id","verdict":"agree|conflict","issue":"一句话问题","corrected_value":"可选","quote":"该页原文连续片段","page":1}]}
硬规则：
1. 只有原文明确支持时才标 conflict；没有原文依据就标 agree，不要凭常识改结论。
2. quote 必须是页面原文的连续片段，不能改写；page 从 1 开始。
3. 不修改 decision / probability，不计算新结论；只指出工具哪里读错。
4. 每条检查最多一条 issue。"""


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _quote_from_ref(resolve, ref: dict) -> tuple[str, int, str]:
    doc_id = str(ref.get("doc_id") or "")
    try:
        page_no = int(ref.get("page"))
    except Exception:
        return "", 0, ""
    path = resolve(doc_id) if doc_id else None
    if not path:
        return "", page_no, ""
    try:
        with pymupdf.open(path) as doc:
            if not (1 <= page_no <= doc.page_count):
                return "", page_no, ""
            page = doc[page_no - 1]
            bbox = ref.get("bbox")
            if bbox:
                quote = page.get_text("text", clip=pymupdf.Rect(*bbox)) or ""
            else:
                quote = page.get_text("text") or ""
            return re.sub(r"\s+", "", quote)[:240], page_no, doc_id
    except Exception:
        return "", page_no, doc_id


def _check_payload(result: dict, resolve) -> list[dict]:
    out = []
    for c in result.get("checks") or []:
        quotes = []
        for ref in (c.get("evidence_refs") or [])[:2]:
            q, pno, doc_id = _quote_from_ref(resolve, ref)
            if q:
                quotes.append({"page": pno, "doc_id": doc_id, "quote": q})
        out.append({
            "id": c.get("id"),
            "label": c.get("label"),
            "status": c.get("status"),
            "detail": (c.get("detail") or "")[:500],
            "evidence": quotes,
        })
    return out


def review_result(result: dict, resolve) -> dict:
    checks = _check_payload(result, resolve)
    if not checks:
        return {"status": "empty", "issues": [], "checked": 0}
    payload = {
        "company": result.get("name"),
        "decision": result.get("decision"),
        "checks": checks,
    }
    try:
        data = chat_json(REVIEW_SYSTEM, json.dumps(payload, ensure_ascii=False),
                         timeout=12.0, max_tokens=1400)
    except LLMUnavailable:
        return {"status": "unavailable", "issues": [], "checked": len(checks)}
    except Exception as exc:
        return {"status": "error", "issues": [], "checked": len(checks),
                "error": f"{type(exc).__name__}: {exc}"}

    by_id = {c["id"]: c for c in checks}
    issues = []
    for item in data.get("issues") or []:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("check") or "")
        if cid not in by_id or item.get("verdict") not in ("agree", "conflict"):
            continue
        if item.get("verdict") == "agree":
            continue
        page = item.get("page")
        quote = str(item.get("quote") or "").strip()
        try:
            page = int(page)
        except Exception:
            continue
        if not quote or page < 1:
            continue
        # quote 必须在对应页原文中出现；不信任模型自述。
        ref_quotes = by_id[cid].get("evidence") or []
        if not any(q.get("page") == page and _norm(quote) in _norm(q.get("quote", "")) for q in ref_quotes):
            continue
        issues.append({
            "check": cid,
            "label": by_id[cid].get("label"),
            "verdict": "conflict",
            "issue": str(item.get("issue") or "")[:240],
            "corrected_value": str(item.get("corrected_value") or "")[:120],
            "quote": quote[:240],
            "page": page,
        })
    return {
        "status": "conflict" if issues else "agree",
        "issues": issues,
        "checked": len(checks),
    }
