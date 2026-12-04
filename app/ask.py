"""AI 问答：证据引擎的薄解释层（复用 app/llm.py 的 provider 配置）。

做法：
    1. 服务端先从已有 evidence_refs 里取出真实原文（clip 文本），编号 E1…En；
    2. 模型只能引用这些编号，回答 + eids；
    3. 服务端把 eid 还原成 {doc_id,page,quote,bbox}，quote 就是原文切片，不可能编造；
    4. 任何一步失败（无 key / 超时 / 数字越界 / 解析失败）→ 模板答案，同样带引用。
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import pymupdf

from app import llm

OFFLINE = os.environ.get("T003_OFFLINE", "") == "1"   # 离线：问答不调 LLM

CALL_TIMEOUT_S = 15.0
MAX_EVIDENCE = 10
MAX_QUOTE_CHARS = 90
_DEBUG: dict[str, str] = {}


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


class PageCache:
    def __init__(self, resolve):
        self.resolve = resolve
        self._docs: dict[str, pymupdf.Document] = {}
        self._text: dict[tuple[str, int], str] = {}
        self._quote: dict[tuple[str, int, str], str] = {}

    def doc(self, doc_id: str):
        if doc_id not in self._docs:
            path = self.resolve(doc_id)
            if not path:
                return None
            try:
                self._docs[doc_id] = pymupdf.open(stream=Path(path).read_bytes(), filetype="pdf")
            except Exception:
                return None
        return self._docs[doc_id]

    def text(self, doc_id: str, pno: int) -> str:
        key = (doc_id, pno)
        if key not in self._text:
            d = self.doc(doc_id)
            self._text[key] = (d[pno].get_text("text") or "") if (d and 0 <= pno < d.page_count) else ""
        return self._text[key]

    def quote_from_bbox(self, doc_id: str, page: int, bbox) -> str:
        if not bbox:
            return ""
        d = self.doc(doc_id)
        if d is None or not (0 <= page - 1 < d.page_count):
            return ""
        try:
            txt = d[page - 1].get_text("text", clip=pymupdf.Rect(*bbox)) or ""
            return re.sub(r"\s+", " ", txt).strip()
        except Exception:
            return ""


CHECK_PRIORITY = {"RATE": 0, "SUBSTANCE": 1, "CATALOG": 2, "RATIO": 3, "REG": 4,
                  "CAPITAL": 5, "PERSONNEL": 6, "ACCOUNTS": 7, "ASSETS": 8,
                  "NEGATIVE": 9, "ADDRESS": 10}

KEYWORD_BOOST = [(("税率", "所得税", "15%", "税"), ("RATE", "TAX")),
                 (("目录", "主营", "行业"), ("CATALOG", "RATIO")),
                 (("地址", "注册地", "海南"), ("REG", "ADDRESS")),
                 (("人员", "员工", "社保"), ("PERSONNEL",)),
                 (("资本", "增资", "验资"), ("CAPITAL",))]


def build_evidence(resources: list[dict], cache: PageCache, question: str = "") -> list[dict]:
    boost: set[str] = set()
    for words, ids in KEYWORD_BOOST:
        if any(w in (question or "") for w in words):
            boost.update(ids)
    items: list[dict] = []
    for comp in resources:
        checks = sorted(comp.get("checks") or [],
                        key=lambda c: (0 if c.get("id") in boost else 1,
                                       CHECK_PRIORITY.get(str(c.get("id")), 99)))
        for c in checks:
            used = 0
            for ref in c.get("evidence_refs") or []:
                if not isinstance(ref, dict) or used >= 2:
                    continue
                doc_id, page = ref.get("doc_id"), ref.get("page")
                if not doc_id or not page:
                    continue
                q = cache.quote_from_bbox(str(doc_id), int(page), ref.get("bbox"))
                if not q:
                    continue
                items.append({
                    "eid": f"E{len(items) + 1}",
                    "company": comp.get("title"),
                    "check": c.get("id"),
                    "doc_id": str(doc_id),
                    "page": int(page),
                    "quote": q[:MAX_QUOTE_CHARS],
                    "bbox": ref.get("bbox"),
                })
                used += 1
                if len(items) >= MAX_EVIDENCE:
                    return items
    return items


def _template(resources: list[dict], evidence: list[dict], question: str = "") -> dict:
    if not resources:
        return {"answer": "当前没有可回答的材料，请先上传并分析。", "citations": [], "mode": "template"}
    r = resources[0]
    parts = [f"{r.get('title') or '该主体'}：{r.get('decision_label') or ''}"]
    if r.get("probability") is not None:
        parts.append(f"可享受可能性 {r['probability']}%")
    if r.get("decision_confidence"):
        parts.append(f"证据强度 {r['decision_confidence']}")
    line = "，".join(parts) + "。"
    if r.get("decision_reason"):
        line += r["decision_reason"]
    disq = r.get("disqualifiers") or []
    if disq:
        line += "不能享受依据：" + "；".join(
            f"{d.get('label')}：{d.get('detail')}" for d in disq if d.get("detail")) + "。"
    follow = r.get("followups") or []
    if follow and r.get("decision") in ("eligible", "likely", "insufficient"):
        line += "建议留存备查：" + "；".join(str(x) for x in follow[:3]) + "。"
    cits = [{"doc_id": e["doc_id"], "page": e["page"], "quote": e["quote"],
             "bbox": e["bbox"], "space": "pdf_pt"} for e in evidence[:3]]
    return {"answer": line, "citations": cits, "mode": "template"}


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d[\d,]*\.?\d*", text or ""))


def _system_prompt() -> str:
    return (
        "你是海南自贸港 15% 企业所得税自查工具的解释层。"
        "只能使用给定的核验结果和证据条目（E1…En），不得推测、不得补充材料外的事实。"
        "证据条目里的 quote 是原文切片，回答涉及事实时必须挂在某个 eid 上。"
        "中文，直给，不写免责声明。"
        "只输出一个 JSON：{\"answer\":\"...\",\"eids\":[\"E1\",\"E3\"]}；没有可用证据就输出空 eids。"
    )


def agent_answer(resources: list[dict], evidence: list[dict],
                 history: list[dict] | None = None) -> dict | None:
    if OFFLINE:
        _DEBUG["error"] = "offline mode"
        return None
    if not llm.available() or not resources:
        _DEBUG["error"] = "llm unavailable or no resources"
        return None
    ctx = {
        "companies": [{k: r.get(k) for k in ("id", "title", "decision", "decision_label",
                                             "probability", "decision_confidence", "decision_reason",
                                             "disqualifiers", "followups")} for r in resources],
        "checks": [{"company": r.get("title"), "id": c.get("id"),
                    "status": c.get("status"), "detail": (c.get("detail") or "")[:160]}
                   for r in resources for c in (r.get("checks") or [])],
        "evidence": [{k: e[k] for k in ("eid", "company", "check", "page", "quote")} for e in evidence],
    }
    messages = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": "核验结果：\n" + json.dumps(ctx, ensure_ascii=False)},
    ]
    if history:
        for turn in history[-6:]:
            role = str(turn.get("role") or "")
            content = str(turn.get("content") or "")[:1200]
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
    try:
        cfg = llm.config()
        msg = llm.chat_messages(messages, timeout=CALL_TIMEOUT_S, max_tokens=2000,
                                model=cfg.get("ask_model") or cfg.get("model"))
    except Exception as exc:
        _DEBUG["error"] = f"{type(exc).__name__}: {exc}"
        return None
    got = _parse(msg.get("content") or "", evidence, resources)
    if got is None:
        _DEBUG["raw"] = (msg.get("content") or "")[:400]
    return got


def _parse(content: str, evidence: list[dict], resources: list[dict]) -> dict | None:
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    answer = str(data.get("answer") or "").strip()
    if not answer:
        return None
    ctx_text = json.dumps(resources, ensure_ascii=False) + json.dumps(evidence, ensure_ascii=False)
    ctx_nums = _numbers(ctx_text)
    for n in _numbers(answer):
        if n not in ctx_nums and len(n) > 2:
            return None  # 出现上下文外数字 → 不可信，退回模板
    by_id = {e["eid"]: e for e in evidence}
    cits, seen = [], set()
    for eid in data.get("eids") or data.get("citations") or []:
        key = eid if isinstance(eid, str) else str((eid or {}).get("eid") or "")
        e = by_id.get(key)
        if not e or e["eid"] in seen:
            continue
        seen.add(e["eid"])
        cits.append({"doc_id": e["doc_id"], "page": e["page"], "quote": e["quote"],
                     "bbox": e["bbox"], "space": "pdf_pt"})
        if len(cits) >= 3:
            break
    if not cits:
        return None
    return {"answer": answer, "citations": cits, "mode": "llm"}


def _pick(resources: list[dict], question: str) -> list[dict]:
    """按问题里的公司名选卡；选不到按 id 顺序取第一张。"""
    if not resources:
        return []
    q = question or ""
    for r in resources:
        title = (r.get("title") or "").strip()
        if len(title) >= 4 and (title in q or title[:4] in q):
            return [r]
    return [sorted(resources, key=lambda r: str(r.get("id") or ""))[0]]


def answer(question: str, resources: list[dict], resolve,
           history: list[dict] | None = None) -> dict:
    chosen = _pick(resources, question)
    cache = PageCache(resolve)
    evidence = build_evidence(chosen, cache, question)
    t0 = time.time()
    got = agent_answer(chosen, evidence, history)
    if got:
        got["elapsed_ms"] = int((time.time() - t0) * 1000)
        return got
    out = _template(chosen, evidence, question)
    out["elapsed_ms"] = int((time.time() - t0) * 1000)
    out["mode"] = "template"
    if _DEBUG:
        out["fallback_detail"] = dict(_DEBUG)
    return out
