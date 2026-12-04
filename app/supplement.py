"""补证检索：对「待确认」检查项去公开渠道找可补的材料。

原则：
    · 只服务 missing 项；已判定 not_eligible / not_applicable 直接跳过；
    · 返回链接与标题，不下结论；
    · 先走确定性检索（巨潮公告），LLM 只做归纳；超时就用原始结果。
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request

from app import llm
from app import prompts
from app import qcc

CNINFO = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
BUDGET_S = 6.0


def _cninfo(name: str, timeout: float = 3.0) -> list[dict]:
    """巨潮资讯公告检索（公开接口，无需登录）。"""
    out: list[dict] = []
    for column in ("szse", "sse"):
        body = urllib.parse.urlencode({
            "pageNum": 1, "pageSize": 6, "column": column, "tabName": "fulltext",
            "plate": "", "stock": "", "searchkey": name, "secid": "",
            "category": "", "trade": "", "seDate": "",
            "sortName": "", "sortType": "", "isHLtitle": "true",
        }).encode()
        req = urllib.request.Request(
            CNINFO, data=body,
            headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded",
                     "Referer": "https://www.cninfo.com.cn/new/fulltextSearch"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            continue
        for a in (data.get("announcements") or [])[:3]:
            title = re.sub(r"<[^>]+>", "", a.get("announcementTitle") or "").strip()
            adj = a.get("adjunctUrl") or ""
            ts = a.get("announcementTime")
            date = ""
            if isinstance(ts, (int, float)):
                date = time.strftime("%Y-%m-%d", time.localtime(ts / 1000))
            if not title or not adj:
                continue
            out.append({"site": "巨潮资讯", "title": title, "date": date,
                        "url": f"https://static.cninfo.com.cn/{adj}"})
    return out[:4]


CHECK_HINTS = {
    "REG": "注册地址、注册资本、成立日期",
    "ADDRESS": "注册地址与实际经营地址",
    "CATALOG": "主营业务、所属行业",
    "RATIO": "营业收入构成、主营收入占比",
    "PERSONNEL": "员工人数、社保缴纳、海南本地发薪",
    "ACCOUNTS": "基本存款账户、账务核算地",
    "ASSETS": "固定资产、财产所在地",
    "PRODUCTION": "生产经营场所、分支机构",
    "NEGATIVE": "行政处罚、诉讼、经营异常",
    "SUBSTANCE": "实际经营情况、对外投资",
    "CAPITAL": "历次增资、验资报告",
}


def pick_company(resources: list[dict], company_id: str = "") -> dict | None:
    if not resources:
        return None
    if company_id:
        for r in resources:
            if str(r.get("id")) == company_id:
                return r
    return resources[0]


def missing_checks(company: dict) -> list[dict]:
    out = []
    for c in company.get("checks") or []:
        if c.get("status") == "missing":
            out.append(c)
    return out


CHECK_KEYWORDS = {
    "REG": ("注册", "住所", "迁址", "设立", "股本", "股东"),
    "ADDRESS": ("注册", "住所", "迁址", "地址"),
    "CATALOG": ("年报", "营业收入", "主营", "行业", "经营"),
    "RATIO": ("年报", "营业收入", "主营", "财务"),
    "PERSONNEL": ("人员", "员工", "激励", "薪酬", "社保"),
    "ACCOUNTS": ("财务", "会计", "审计", "报告", "账户"),
    "ASSETS": ("资产", "担保", "购买", "出售", "租赁"),
    "PRODUCTION": ("经营", "生产", "项目", "投资"),
    "NEGATIVE": ("处罚", "诉讼", "仲裁", "担保", "风险", "进展", "监管"),
    "SUBSTANCE": ("经营", "投资", "设立", "子公司"),
    "CAPITAL": ("增资", "设立", "验资", "股本", "发行"),
}


def _relevant(hits: list[dict], cid: str) -> list[dict]:
    words = CHECK_KEYWORDS.get(cid) or ()
    if not words:
        return hits[:2]
    return [h for h in hits if any(w in (h.get("title") or "") for w in words)][:2]


def supplement(company: dict, use_llm: bool = True) -> dict:
    t0 = time.time()
    if not company:
        return {"items": [], "links": [], "skipped": "no_company"}
    decision = str(company.get("decision") or "")
    if decision in ("not_eligible", "not_applicable"):
        return {"items": [], "links": [], "skipped": decision,
                "note": "已判定不能享受，无需补证"}

    name = str(company.get("title") or "")
    todo = missing_checks(company)[:6]
    hits = _cninfo(name) if name else []
    real_urls = {h["url"] for h in hits}
    links = prompts.search_links(name) if name else []

    items = []
    for c in todo:
        cid = str(c.get("id") or "")
        matched = _relevant(hits, cid)
        items.append({
            "check": cid,
            "label": c.get("label"),
            "hint": CHECK_HINTS.get(cid, ""),
            "found": bool(matched),
            "sources": matched,
            "note": "公开渠道有相关公告，可作补充材料" if matched else "公开渠道未检索到与该检查项直接相关的材料",
            "links": [l for l in links if l["site"] in ("国家企业信用信息公示系统", "巨潮资讯")][:2],
            "_urls": {h["url"] for h in matched},
        })

    # 企查查当前事实优先：只补 missing，不改 decision；来源单独标 qcc。
    qcc_by = {}
    if qcc.available():
        try:
            qcc_by = {x["check"]: x for x in qcc.supplement_for_checks(todo, name)}
        except Exception:
            qcc_by = {}
    for it in items:
        q = qcc_by.get(it["check"])
        if q:
            it.update({
                "found": True,
                "sources": q.get("sources") or [],
                "note": q.get("note") or "",
                "value": q.get("value") or "",
                "source": "qcc",
            })

    if use_llm and llm.available() and items:
        left = BUDGET_S - (time.time() - t0)
        if left > 2:
            try:
                payload = {
                    "company": name,
                    "decision": decision,
                    "missing": [{"check": i["check"], "label": i["label"], "hint": i["hint"]} for i in items],
                    "cninfo_hits": hits,
                    "source_directory": prompts.SOURCE_DIRECTORY,
                }
                cfg = llm.config()
                msg = llm.chat_messages(
                    [{"role": "system", "content": prompts.SUPPLEMENT_SYSTEM},
                     {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                    timeout=max(2.0, left), max_tokens=900,
                    model=cfg.get("ask_model") or cfg.get("model"))
                parsed = _parse(msg.get("content") or "")
                if parsed:
                    by_check = {str(x.get("check")): x for x in parsed.get("items") or []}
                    for it in items:
                        if it.get("source") == "qcc":
                            continue
                        got = by_check.get(it["check"])
                        if not got:
                            continue
                        # 只允许真实命中的 URL（防 LLM 编造链接）
                        allowed = it.get("_urls") or set()
                        srcs = [s for s in (got.get("sources") or [])
                                if isinstance(s, dict) and str(s.get("url") or "") in allowed]
                        if srcs:
                            it["found"] = True
                            it["sources"] = [{"site": str(s.get("site") or "巨潮资讯"),
                                              "title": str(s.get("title") or "")[:80],
                                              "date": str(s.get("date") or ""),
                                              "url": str(s.get("url"))} for s in srcs[:2]]
                            if got.get("note"):
                                it["note"] = str(got["note"])[:160]
                        else:
                            it["found"] = False
                            it["sources"] = []
                            it["note"] = str(got.get("note") or "")[:160] or "公开渠道未检索到可直接补齐的材料"
            except Exception:
                pass

    for it in items:
        it.pop("_urls", None)
    return {"company": name, "decision": decision, "items": items, "links": links,
            "elapsed_ms": int((time.time() - t0) * 1000)}


def _parse(content: str) -> dict | None:
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
