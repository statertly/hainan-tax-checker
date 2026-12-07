"""企查查 MCP 客户端：把当前工商/年报/开票/分支数据补进待确认项。

Token 只从环境变量或 entry/.runtime/qcc.json 读取；不写入仓库、不回显。
所有结果只做“补证材料”，不改 decision/probability。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import httpx

BASE = "https://agent.qcc.com/mcp"
SERVERS = {
    "company": f"{BASE}/company/stream",
    "risk": f"{BASE}/risk/stream",
}
TIMEOUT = 8.0
CACHE_DIR = Path(__file__).resolve().parents[1] / ".runtime" / "qcc_cache"

# 真调次数上限（进程级）。0 = 不限。缓存命中不计。用于演示时防止一次跑分烧掉大量积分。
_MAX_LIVE = int(os.environ.get("QCC_LIVE_MAX_CALLS", "0") or "0")
_live_used = 0


def _token() -> str:
    token = os.environ.get("QCC_TOKEN", "").strip()
    if token:
        return token
    path = Path(__file__).resolve().parents[1] / ".runtime" / "qcc.json"
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("token") or "").strip()
    except Exception:
        return ""


def available() -> bool:
    return bool(_token())


def _cache_path(server: str, name: str, args: dict) -> Path:
    raw = json.dumps([server, name, args], ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]
    return CACHE_DIR / f"{server}-{name}-{digest}.json"


def _call(server: str, name: str, args: dict) -> dict:
    cache = _cache_path(server, name, args)
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except Exception:
            pass
    # 演示/开发默认不打真实请求；显式 QCC_LIVE=1 才调用，避免烧积分。
    if os.environ.get("QCC_LIVE", "0").strip() != "1":
        return {}
    token = _token()
    if not token:
        return {}
    global _live_used
    if _MAX_LIVE and _live_used >= _MAX_LIVE:
        return {}
    payload = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": name, "arguments": args},
    }
    try:
        _live_used += 1
        with httpx.Client(timeout=TIMEOUT) as client:
            resp = client.post(
                SERVERS[server],
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
                json=payload,
            )
        if resp.status_code >= 400:
            return {}
        for line in resp.text.splitlines():
            if not line.startswith("data: "):
                continue
            data = json.loads(line[6:])
            content = (data.get("result") or {}).get("content") or []
            for block in content:
                if block.get("type") == "text":
                    try:
                        result = json.loads(block.get("text") or "{}")
                    except Exception:
                        result = {"raw": block.get("text", "")}
                    CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    tmp = cache.with_suffix(".tmp")
                    tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
                    tmp.replace(cache)
                    return result
    except Exception:
        return {}
    return {}


def search(name: str) -> dict:
    return _call("company", "get_company_by_query", {"searchKey": name})


def registration(name: str) -> dict:
    return _call("company", "get_company_registration_info", {"searchKey": name})


def annual_reports(name: str) -> dict:
    return _call("company", "get_annual_reports", {"searchKey": name})


def tax_invoice(name: str) -> dict:
    return _call("company", "get_tax_invoice_info", {"searchKey": name})


def branches(name: str) -> dict:
    return _call("company", "get_branches", {"searchKey": name})


def _qcc_url(credit: str) -> str:
    return f"https://www.qcc.com/firm/{credit}.html" if credit else "https://www.qcc.com/"


def _latest_annual(annual: dict) -> dict:
    reports = annual.get("企业年报信息") or []
    return reports[0] if reports else {}


def _source(reg: dict, title: str) -> list[dict]:
    credit = str(reg.get("统一社会信用代码") or "")
    return [{"site": "企查查", "title": title, "date": str(reg.get("核准日期") or ""),
             "url": _qcc_url(credit)}]


def supplement_for_checks(checks: list[dict], name: str) -> list[dict]:
    """只返回企查查能直接补的检查项；不判定，不改结论。"""
    if not available() or not name:
        return []
    ids = {str(c.get("id")) for c in checks}
    reg = registration(name)
    if not reg:
        return []
    credit = str(reg.get("统一社会信用代码") or "")
    base_source = _source(reg, f"{reg.get('企业名称') or name} · 工商登记")
    out = []

    def add(check: str, label: str, note: str, value: str = "", sources=None):
        if check not in ids:
            return
        out.append({
            "check": check, "label": label, "found": True,
            "note": note[:240], "value": value[:240],
            "sources": (sources or base_source)[:2],
        })

    if ids & {"REG", "ADDRESS"}:
        addr = str(reg.get("注册地址") or "")
        add("REG", "注册在海南自贸港", f"企查查当前登记状态：{reg.get('登记状态')}；注册地址：{addr}", addr)
        add("ADDRESS", "注册地址与实际经营地址", f"企查查注册地址：{addr}", addr)
    if "CAPITAL" in ids:
        add("CAPITAL", "注册资本沿革",
            f"企查查注册资本 {reg.get('注册资本')}，实缴 {reg.get('实缴资本')}，成立 {reg.get('成立日期')}")
    if "PRODUCTION" in ids:
        br = branches(name)
        text = str(br.get("搜索结果") or "")
        add("PRODUCTION", "实质性运营·生产经营在海南",
            f"注册地址在海南；分支机构：{text or '企查查未返回分支记录'}")
    if "PERSONNEL" in ids:
        ann = _latest_annual(annual_reports(name))
        social = (ann.get("社保信息") or {}).get("城镇职工基本养老保险") or ""
        basic = ann.get("企业基本信息") or {}
        add("PERSONNEL", "人员在海南（183 天阶梯）",
            f"企查查 {ann.get('年报年度') or '最新年报'}：从业人数 {basic.get('从业人数') or '未公示'}；养老参保 {social or '未公示'}",
            str(social or ""))
    if "ACCOUNTS" in ids:
        tax = tax_invoice(name)
        bank = str(tax.get("开户行") or "")
        add("ACCOUNTS", "账务/基本户在海南",
            f"企查查开票信息：开户行 {bank or '未返回'}；地址 {tax.get('地址') or reg.get('注册地址') or ''}", bank)
    return out
