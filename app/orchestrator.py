"""编排器：entity anchor → 三线并行（QCC facts ∥ PDF parse ∥ LLM extract）→ join → rules → reviewer。

边界：
    · QCC 只读缓存（QCC_LIVE=0），不联网；
    · LLM extract 只在非离线且配置可用时跑，且不给 decision；
    · 规则仍由 pipeline 计算，LLM 不写 decision；
    · 返回 stages，供前端/MCP 展示并行轨迹。
"""
from __future__ import annotations

import json
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymupdf

from app import facts as facts_mod
from app import llm
from app import qcc
from app.pipeline import iter_run

OFFLINE = __import__("os").environ.get("T003_OFFLINE", "") == "1"
NAME_RE = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9（）()·]{4,40}?(?:股份有限公司|有限责任公司|有限公司|集团))")


def _guess_name(path: Path) -> str:
    try:
        doc = pymupdf.open(stream=Path(path).read_bytes(), filetype="pdf")
        text = "\n".join(doc[i].get_text("text") for i in range(min(3, doc.page_count)))
    except Exception:
        return ""
    hits = [m.group(1) for m in NAME_RE.finditer(text or "")]
    if not hits:
        return ""
    # 取出现次数最多、长度最长的候选
    hits.sort(key=lambda s: (-hits.count(s), -len(s)))
    return hits[0]


def _pipeline(paths: list[str], run_id: str) -> dict:
    t0 = time.time()
    resources, artifacts = [], {}
    options = {"file_names": [Path(p).name for p in paths]}
    for name, data in iter_run(paths, options, run_id):
        if name in ("resource", "result") and (data.get("id") or data.get("title")):
            for i, old in enumerate(resources):
                if (old.get("document_id"), old.get("id")) == (data.get("document_id"), data.get("id")):
                    resources[i] = data
                    break
            else:
                resources.append(data)
        elif name == "artifact":
            artifacts[str(data.get("kind") or "")] = str(data.get("path") or "")
    return {"resources": resources, "artifacts": artifacts,
            "ms": int((time.time() - t0) * 1000)}


def _llm_extract(path: str) -> dict:
    t0 = time.time()
    if OFFLINE or not llm.available():
        return {"items": [], "ms": 0, "status": "offline"}
    try:
        from app.t003.ai_extract import extract_fields
        items = extract_fields(path, "doc-1", ["rate", "main_business", "employees_total"])
        return {"items": items, "ms": int((time.time() - t0) * 1000), "status": "ok"}
    except Exception as exc:
        return {"items": [], "ms": int((time.time() - t0) * 1000),
                "status": f"error:{type(exc).__name__}"}


def _join_facts(resource: dict, qcc_out: dict) -> dict:
    """同 key 多源保留；缺值标 missing。"""
    index: dict[str, list[dict]] = {}
    for f in (qcc_out.get("facts") or []):
        index.setdefault(str(f.get("key")), []).append({
            "value": f.get("value"), "source": f.get("source"),
            "period": f.get("period") or "", "as_of": f.get("as_of") or "",
            "url": f.get("url") or "", "page": f.get("page"), "bbox": f.get("bbox")})
    missing = [k for k, v in index.items() if all(x.get("value") in (None, "") for x in v)]
    resource["facts"] = index
    resource["facts_missing"] = missing
    resource["entity"] = qcc_out.get("entity")
    resource["conflicts"] = qcc_out.get("conflicts") or []
    return resource


def run_parallel(paths: list[str], year: str | None = None, name_hint: str = "") -> dict:
    t0 = time.time()
    run_id = "mcp-" + uuid.uuid4().hex[:8]
    stages: list[dict] = []

    # 1) entity anchor
    ta = time.time()
    name = (name_hint or "").strip() or _guess_name(Path(paths[0]))
    anchor = {"name": name, "credit_code": "", "status": "name_only", "candidates": 0}
    if name:
        hit = qcc.search(name)  # 只读缓存
        cands = hit.get("搜索结果") or hit.get("企业信息") or []
        if isinstance(cands, list) and cands:
            anchor["candidates"] = len(cands)
            first = cands[0] if isinstance(cands[0], dict) else {}
            anchor["credit_code"] = str(first.get("统一社会信用代码") or "")
            anchor["status"] = "ok" if anchor["credit_code"] else "name_only"
            if len(cands) > 1:
                anchor["status"] = "ambiguous"
    stages.append({"name": "anchor", "status": anchor["status"],
                   "ms": int((time.time() - ta) * 1000), "entity_name": anchor.get("name"),
                   "candidates": anchor.get("candidates")})
    if anchor["status"] == "ambiguous":
        return {"run_ref": run_id, "status": "anchor_ambiguous", "stages": stages,
                "companies": [], "error": "多家同名候选，需指定 credit_code"}

    # 2) 三线并行
    qcc_out, pipe, llm_out = {}, {}, {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        fq = pool.submit(facts_mod.qcc_facts, name or "", year) if name else None
        fp = pool.submit(_pipeline, paths, run_id)
        fl = pool.submit(_llm_extract, paths[0])
        qcc_out = fq.result() if fq else {}
        pipe = fp.result()
        llm_out = fl.result()
    stages += [
        {"name": "qcc_facts", "status": "ok" if qcc_out.get("facts") else "cache_miss",
         "ms": 0, "count": len(qcc_out.get("facts") or [])},
        {"name": "pdf_parse", "status": "ok", "ms": pipe["ms"], "count": len(pipe["resources"])},
        {"name": "llm_extract", "status": llm_out["status"], "ms": llm_out["ms"],
         "count": len(llm_out["items"])},
    ]

    # 3) join
    tj = time.time()
    companies = []
    for r in pipe["resources"]:
        title = str(r.get("title") or "")
        matched = bool(name and title and (name[:4] in title or title[:4] in name))
        # QCC 事实只属于锚定主体；同一批里的其他公司/税表子卡不继承
        r = _join_facts(dict(r), qcc_out if matched else {})
        if matched:
            r["entity"] = qcc_out.get("entity")
        companies.append(r)
    stages.append({"name": "join", "status": "ok", "ms": int((time.time() - tj) * 1000),
                   "companies": len(companies)})

    # 4) rules：有 facts 的先用 fact_v1 合入并重算
    applied = 0
    for c in companies:
        bundle = c.get("facts") or {}
        if not bundle:
            continue
        try:
            from app.t003 import facts_apply
            facts_apply.apply_facts(c, bundle, year)
            applied += 1
        except Exception:
            pass
    stages.append({"name": "rules", "status": "fact_v1" if applied else "pipeline",
                   "ms": 0, "applied": applied,
                   "note": "decision/probability 由规则层计算，LLM 不参与"})

    # 5) reviewer（离线跳过）
    tr = time.time()
    review_status = "offline"
    if not OFFLINE and llm.available() and companies:
        try:
            from app.t003 import review as review_mod

            def resolve(doc_id: str):
                try:
                    idx = int(str(doc_id).rsplit("-", 1)[1]) - 1
                    if 0 <= idx < len(paths):
                        return paths[idx]
                except (ValueError, IndexError):
                    pass
                for p in paths:
                    stem = Path(p).stem
                    if doc_id == stem or doc_id == Path(p).name or doc_id in stem:
                        return p
                return None
            rv = review_mod.review_result(companies[0], resolve)
            review_status = rv.get("status", "ok")
            companies[0]["review"] = rv
        except Exception as exc:
            review_status = f"error:{type(exc).__name__}"
    stages.append({"name": "review", "status": review_status,
                   "ms": int((time.time() - tr) * 1000)})

    return {"run_ref": run_id, "status": "ok", "anchor": anchor, "stages": stages,
            "companies": companies, "artifacts": pipe["artifacts"],
            "elapsed_ms": int((time.time() - t0) * 1000)}
