"""CodeLand 赛道二 · T003 主应用（海南 15% 企业所得税自查）

启动：
    Windows 双击 start.bat 或运行 ./start.ps1
    macOS / Linux 运行 ./start.sh
    手动：python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

边界：
    · 本文件只做壳与接口接线；业务规则在 app/pipeline.py（H1 写）。
    · 壳与样式：app/web/shell.html、app/static/styles.css（AG1 写）。
    · 适配层：app/static/adapter.js（H2 写）。
    · pipeline 不可用时**不静默降级**：所有事件带 mode=mock 并先发 notice。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

import pymupdf
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from app import ask as ask_mod
from app import llm
from app import mcp_server
from app import prompts
from app import supplement as supplement_mod
from app.t003 import ai_extract

BASE = Path(__file__).resolve().parent          # .../entry/app
ROOT = BASE.parent                              # .../entry
SAMPLES = ROOT.parent / "assets" / "samples"    # .../codeland-20261204/assets/samples
T003_ARCHIVES = ROOT / "samples" / "t003" / "archives"
ARTIFACTS = ROOT / "artifacts"
UPLOADS_DIR = ROOT / "uploads"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_UPLOAD_FILES = 3

STATIC_DOCS = {
    "mixed": SAMPLES / "synthetic" / "mixed_report.pdf",
    "paper": SAMPLES / "codex-reviewed" / "plos-vr-paper.pdf",
    "warn": SAMPLES / "codex-reviewed" / "ca-warn-report.pdf",
    "usgs": SAMPLES / "codex-reviewed" / "usgs-2026-rare-earths.pdf",
    "scanned": SAMPLES / "synthetic" / "scanned_contract.pdf",
}

try:  # H1 的 pipeline（兼容两种接口：iter_run 旧版 / run_events 新版）
    from app.pipeline import iter_run as _iter_run  # type: ignore
    _run_events = None
    PIPELINE_STATUS = "ok"
    PIPELINE_ERROR = ""
except Exception:
    try:
        from app.pipeline import run_events as _run_events  # type: ignore

        _iter_run = None
        PIPELINE_STATUS = "ok"
        PIPELINE_ERROR = ""
    except Exception as exc:  # pragma: no cover - 仅在 pipeline 缺失/损坏时
        _iter_run = None
        _run_events = None
        PIPELINE_STATUS = "unavailable"
        PIPELINE_ERROR = f"{type(exc).__name__}: {exc}"

app = FastAPI(title="CodeLand T003")
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

RUNS: dict[str, dict[str, Any]] = {}
mcp_server.set_run_lookup(lambda rid: RUNS.get(rid))
_MODELS_CACHE: dict[str, Any] = {}
UPLOADS: dict[str, dict[str, Any]] = {}
UPLOADS_INDEX = UPLOADS_DIR / "index.json"


def _save_uploads() -> None:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    data = {}
    for uid, up in UPLOADS.items():
        metas = []
        for s in up.get("meta", []):
            item = {k: v for k, v in s.items() if k != "path"}
            item["file"] = Path(s.get("path", "")).name or s.get("file", "")
            metas.append(item)
        data[uid] = {"created": up.get("created"), "meta": metas}
    tmp = UPLOADS_INDEX.with_name(UPLOADS_INDEX.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, UPLOADS_INDEX)  # 原子替换，避免半写文件


def _load_uploads() -> None:
    """重启后仍能按 upload_id 复查已上传文件（恢复 path，避免下一批覆盖名字）。"""
    if not UPLOADS_INDEX.exists():
        return
    try:
        data = json.loads(UPLOADS_INDEX.read_text(encoding="utf-8"))
    except Exception:
        return
    for uid, up in data.items():
        folder = UPLOADS_DIR / uid
        files: dict[int, str] = {}
        metas: list[dict[str, Any]] = []
        for s in up.get("meta", []):
            p = folder / str(s.get("file", ""))
            if s.get("n") is None or not p.exists():
                continue
            files[int(s["n"])] = str(p)
            metas.append({**s, "path": str(p)})
        if files:
            UPLOADS[uid] = {"files": files, "meta": metas, "created": up.get("created", 0)}


_load_uploads()


def _upload_filename(file: UploadFile, number: int) -> str:
    name = file.filename or f"file{number}.pdf"
    disposition = file.headers.get("content-disposition", "")
    try:
        disposition.encode("latin-1").decode("utf-8")
    except UnicodeDecodeError:
        # Multipart parsers may fall back to Latin-1 for legacy GBK clients.
        try:
            name = name.encode("latin-1").decode("gbk")
        except UnicodeError:
            pass
    return name.replace("\\", "/").rsplit("/", 1)[-1]


def _resolve_doc(doc_id: str) -> Path | None:
    if doc_id in STATIC_DOCS:
        p = STATIC_DOCS[doc_id]
        return p if p.exists() else None
    # 用户上传：up-<upload_id>-<n>
    m = re.match(r"^up-([0-9a-f]{6,})-(\d+)$", doc_id)
    if m:
        up = UPLOADS.get(m.group(1))
        n = int(m.group(2))
        if not up or n not in up["files"]:
            return None
        p = Path(up["files"][n])
        return p if p.exists() else None
    # T003 档案：只允许 A/B/C（兼容 t003-A 前缀），不接受任意 glob
    cid = doc_id.split("-")[-1] if doc_id.lower().startswith("t003-") else doc_id
    if cid not in {"A", "B", "C"}:
        return None
    hits = sorted(T003_ARCHIVES.glob(f"{cid}-*.pdf"))
    return hits[0] if hits else None


def _mock_events() -> Iterator[tuple[str, dict]]:
    """占位事件流：只在 pipeline 不可用时使用，所有载荷带 mode=mock。"""
    yield "stage", {"step": 1, "name": "mock", "status": "running", "mode": "mock"}
    yield "resource", {"id": "mock-A", "type": "company", "page": 1, "confidence": 1.0, "mode": "mock"}
    yield "artifact", {"id": "mock", "kind": "txt", "bytes": 0, "mode": "mock"}
    yield "done", {"elapsed_ms": 10, "mode": "mock"}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE / "web" / "shell.html", media_type="text/html")


@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "pipeline": PIPELINE_STATUS,
        "pipeline_api": "iter_run" if _iter_run else ("run_events" if _run_events else "none"),
        "pipeline_error": PIPELINE_ERROR,
        "docs": {k: v.exists() for k, v in STATIC_DOCS.items()},
        "t003_archives": sorted(p.name for p in T003_ARCHIVES.glob("*.pdf")),
    }


@app.post("/api/upload")
async def api_upload(files: list[UploadFile] = File(...)) -> dict:
    """收 1–3 个 PDF（单个 ≤20MB），落 entry/uploads/<upload_id>/，返回 sha256。

    只存不执行；不可解析的 PDF 直接拒收（400），不留半成品。
    """
    if not 1 <= len(files) <= MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"需要 1–{MAX_UPLOAD_FILES} 个 PDF")
    upload_id = uuid.uuid4().hex[:10]
    folder = UPLOADS_DIR / upload_id
    folder.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []
    try:
        for i, f in enumerate(files, start=1):
            raw_name = _upload_filename(f, i)
            if not raw_name.lower().endswith(".pdf"):
                raise HTTPException(status_code=400, detail=f"{raw_name}: 只接受 PDF")
            safe_name = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", raw_name)[:80]
            target = folder / f"{i}-{safe_name}"
            digest = hashlib.sha256()
            size = 0
            with target.open("wb") as out:
                while True:
                    chunk = await f.read(1 << 20)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail=f"{raw_name}: 单文件超过 20MB")
                    digest.update(chunk)
                    out.write(chunk)
            try:
                # 用内存流校验：避免原生库持有磁盘句柄，导致 Windows 清理失败
                blob = target.read_bytes()
                doc = pymupdf.open(stream=blob, filetype="pdf")
                is_pdf = bool(doc.is_pdf)
                pages = doc.page_count
                doc.close()
            except Exception:
                raise HTTPException(status_code=400, detail=f"{raw_name}: 不是可解析的 PDF")
            if not is_pdf:
                raise HTTPException(status_code=400, detail=f"{raw_name}: 不是真正的 PDF 文件")
            saved.append({"n": i, "name": raw_name, "size": size, "pages": pages,
                          "sha256": digest.hexdigest(), "path": str(target)})
            await f.close()
    except Exception:
        for leftover in folder.glob("*"):
            try:
                leftover.unlink()
            except OSError:
                pass  # 清理失败不掩盖原始错误
        try:
            folder.rmdir()
        except OSError:
            pass
        raise
    UPLOADS[upload_id] = {"files": {s["n"]: s["path"] for s in saved}, "meta": saved, "created": time.time()}
    _save_uploads()
    return {
        "upload_id": upload_id,
        "files": [{k: v for k, v in s.items() if k != "path"} for s in saved],
    }


@app.post("/api/run")
async def api_run(req: Request) -> dict:
    try:
        body = await req.json()
    except Exception:
        raise HTTPException(status_code=400, detail="body must be UTF-8 JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    upload_id = str(body.get("upload_id") or "").strip()
    doc_paths = None
    upload_meta = None
    if upload_id:
        up = UPLOADS.get(upload_id)
        if not up:
            raise HTTPException(status_code=404, detail=f"unknown upload_id: {upload_id}")
        doc_paths = [up["files"][k] for k in sorted(up["files"])]
        upload_meta = [{k: v for k, v in s.items() if k != "path"} for s in up.get("meta", [])]
    run_id = "r-" + uuid.uuid4().hex[:8]
    if upload_id:
        body["file_names"] = [s.get("name") for s in (upload_meta or [])]
    RUNS[run_id] = {"input": body, "doc_paths": doc_paths,
                    "upload": {"upload_id": upload_id, "files": upload_meta} if upload_id else None,
                    "artifacts": {}, "created": time.time()}
    return {
        "run_id": run_id,
        "snapshot_version": body.get("snapshot_version", "snap_v1"),
        "mode": "pipeline" if _iter_run else "mock",
        "upload_id": upload_id or None,
    }


@app.get("/api/events/{run_id}")
def api_events(run_id: str) -> StreamingResponse:
    rec = RUNS.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"unknown run_id: {run_id}")
    body = rec["input"]
    doc_paths = rec.get("doc_paths")
    options = dict(body)
    if rec.get("upload"):
        options["upload"] = rec["upload"]

    def gen() -> Iterator[str]:
        t0 = time.time()

        def pack(name: str, data: dict) -> str:
            payload = dict(data)
            payload.setdefault("run_id", run_id)
            if name == "stage" and "latency" in payload and "latency_ms" not in payload:
                payload["latency_ms"] = int(float(payload["latency"]) * 1000)
            if name == "notice":
                if "text" in payload and "message" not in payload:
                    payload["message"] = payload["text"]
                if "message" in payload and "text" not in payload:
                    payload["text"] = payload["message"]
            if name == "done":
                sec = payload.get("elapsed")
                payload.setdefault("elapsed_ms", int(float(sec) * 1000) if sec else int((time.time() - t0) * 1000))
            return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        if not _iter_run and not _run_events:
            yield pack("notice", {
                "level": "warn",
                "mode": "mock",
                "message": f"pipeline 不可用（{PIPELINE_ERROR}），以下为 mock 事件，不是业务结果",
            })
            for name, data in _mock_events():
                if name == "artifact":
                    continue
                yield pack(name, data)
            return

        try:
            events = (_iter_run(doc_paths, options, run_id) if _iter_run
                      else _run_events(str(body.get("case", "t003")), str(body.get("note", ""))))
            for name, data in events:
                if name in ("resource", "result") and (data.get("id") or data.get("title")):
                    lst = rec.setdefault("resources", [])
                    for i, old in enumerate(lst):
                        if old.get("id") == data.get("id"):
                            lst[i] = data
                            break
                    else:
                        lst.append(data)
                if name == "artifact":
                    path = Path(data.get("path", ""))
                    kind = str(data.get("kind") or path.suffix.lstrip("."))
                    rec["artifacts"][kind] = str(path)
                    rec["artifacts"][path.name] = str(path)
                    data = {k: v for k, v in data.items() if k != "path"}
                    data["name"] = path.name
                    data["url"] = f"/api/artifact/{run_id}/{kind}"
                yield pack(name, data)
        except Exception as exc:
            yield pack("notice", {"level": "error", "message": f"{type(exc).__name__}: {exc}"})
            yield pack("done", {"error": True, "elapsed_ms": int((time.time() - t0) * 1000)})

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/settings/llm")
def api_llm_get() -> dict:
    """返回当前 LLM 配置（不含明文 key）。"""
    return llm.public_config()


@app.get("/api/settings/llm/models")
def api_llm_models() -> dict:
    """暴露可选模型列表（代理 /models，5 分钟缓存）；默认推荐 DS1017。"""
    cfg = llm.config()
    fallback = {"models": [], "default": llm.DEFAULT_MODEL,
                "recommended": ["deepseek-v4.1-flash-1017"], "configured": bool(cfg)}
    if not cfg.get("api_key") or not cfg.get("base_url"):
        return fallback
    now = time.time()
    cached = _MODELS_CACHE.get("data")
    if cached and now - _MODELS_CACHE.get("ts", 0) < 300:
        return cached
    try:
        import httpx
        with httpx.Client(timeout=8) as client:
            resp = client.get(f"{cfg['base_url']}/models",
                              headers={"Authorization": f"Bearer {cfg['api_key']}"})
        ids = [str(m.get("id")) for m in (resp.json().get("data") or []) if m.get("id")]
        out = {"models": ids, "default": llm.DEFAULT_MODEL,
               "recommended": [m for m in ids if "deepseek" in m.lower()][:5] or [llm.DEFAULT_MODEL],
               "configured": True}
        _MODELS_CACHE["data"] = out
        _MODELS_CACHE["ts"] = now
        return out
    except Exception as exc:
        fallback["error"] = f"{type(exc).__name__}"
        return fallback


@app.post("/api/settings/llm")
async def api_llm_set(req: Request) -> dict:
    """BYOK 设置口：写入 .runtime/llm.json（gitignore，不入库）。"""
    try:
        body = await req.json()
    except Exception:
        raise HTTPException(status_code=400, detail="body must be UTF-8 JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    return llm.save_config(str(body.get("base_url") or ""),
                           str(body.get("api_key") or ""),
                           str(body.get("model") or ""))


def _ask_response(run_id: str, question: str, company_id: str,
                  history: list[dict] | None = None) -> StreamingResponse:
    rec = RUNS.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"unknown run_id: {run_id}")
    resources = list(rec.get("resources") or [])
    cid = (company_id or "").strip()
    if cid:
        picked = [r for r in resources if str(r.get("id")) == cid]
        resources = picked or resources

    async def gen():
        t0 = time.time()

        def pack_(name: str, data: dict) -> str:
            payload = dict(data)
            payload.setdefault("run_id", run_id)
            return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        yield pack_("stage", {"name": "retrieve", "status": "done"})
        try:
            out = await run_in_threadpool(ask_mod.answer, question, resources, _resolve_doc, history)
        except Exception as exc:  # 问答失败不影响主流程
            yield pack_("answer", {"text": f"问答暂不可用（{type(exc).__name__}）。", "mode": "error"})
            yield pack_("citations", {"items": []})
            yield pack_("done", {"error": True, "elapsed_ms": int((time.time() - t0) * 1000)})
            return
        yield pack_("answer", {"text": out.get("answer") or "", "mode": out.get("mode", "template"),
                               "fallback_detail": out.get("fallback_detail")})
        yield pack_("citations", {"items": out.get("citations") or []})
        yield pack_("done", {"elapsed_ms": out.get("elapsed_ms") or int((time.time() - t0) * 1000),
                             "mode": out.get("mode", "template")})

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/api/ask")
async def api_ask(req: Request) -> StreamingResponse:
    """对某次 run 的结果提问：answer + citations（带 bbox）。"""
    try:
        body = await req.json()
    except Exception:
        raise HTTPException(status_code=400, detail="body must be UTF-8 JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    question = str(body.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question is required")
    hist = body.get("history")
    history = [h for h in hist if isinstance(h, dict)][-6:] if isinstance(hist, list) else None
    return _ask_response(str(body.get("run_id") or "").strip(), question,
                         str(body.get("company_id") or ""), history)


@app.get("/api/ask")
def api_ask_get(run_id: str = "", question: str = "", company_id: str = "") -> StreamingResponse:
    """EventSource 友好入口（GET，参数在 query）。"""
    if not question.strip():
        raise HTTPException(status_code=400, detail="question is required")
    return _ask_response(run_id.strip(), question.strip(), company_id)


@app.post("/api/ai/extract")
async def api_ai_extract(req: Request) -> dict:
    """工具补齐：只在确定性解析 missing 时，用 LLM 从候选页兜底抽字段。"""
    try:
        body = await req.json()
    except Exception:
        raise HTTPException(status_code=400, detail="body must be UTF-8 JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    doc_id = str(body.get("doc_id") or "").strip()
    if not doc_id:
        raise HTTPException(status_code=400, detail="doc_id is required")
    path = _resolve_doc(doc_id)
    if path is None:
        raise HTTPException(status_code=404, detail=f"unknown doc_id: {doc_id}")
    if not llm.available():
        return {"available": False, "mode": "disabled", "items": []}
    fields = body.get("fields") or [
        "revenue", "profit", "income_tax", "rate", "main_business",
        "registered_address", "registered_capital", "employees",
    ]
    fields = [str(f) for f in fields if isinstance(f, str)][:8]
    try:
        items = await run_in_threadpool(
            ai_extract.extract_fields, str(path), doc_id, fields)
    except Exception as exc:
        return {"available": True, "mode": "error", "items": [],
                "error": f"{type(exc).__name__}"}
    return {"available": True, "mode": "ai" if items else "empty", "items": items}


@app.get("/api/prompt/supplement")
def api_prompt_supplement() -> dict:
    """导出补证 prompt 与公开来源手册（可复制到别处用）。"""
    return {"system": prompts.SUPPLEMENT_SYSTEM, "directory": prompts.SOURCE_DIRECTORY,
            "ask_system": prompts.ASK_SYSTEM}


def _supplement_response(run_id: str, company_id: str) -> StreamingResponse:
    rec = RUNS.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"unknown run_id: {run_id}")
    resources = list(rec.get("resources") or [])
    company = supplement_mod.pick_company(resources, company_id)

    async def gen():
        t0 = time.time()

        def pack_(name: str, data: dict) -> str:
            payload = dict(data)
            payload.setdefault("run_id", run_id)
            return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        yield pack_("supplement_stage", {"name": "search", "status": "running"})
        try:
            out = await run_in_threadpool(supplement_mod.supplement, company)
        except Exception as exc:
            yield pack_("supplement_done", {"items": [], "links": [], "error": f"{type(exc).__name__}"})
            return
        for item in out.get("items") or []:
            yield pack_("supplement_item", item)
        yield pack_("supplement_done", {
            "items": out.get("items") or [], "links": out.get("links") or [],
            "skipped": out.get("skipped"), "note": out.get("note"),
            "company": out.get("company"),
            "elapsed_ms": out.get("elapsed_ms") or int((time.time() - t0) * 1000)})

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/supplement")
def api_supplement_get(run_id: str = "", company_id: str = "") -> StreamingResponse:
    """对某次 run 的待确认项补证（EventSource 友好）。"""
    return _supplement_response(run_id.strip(), company_id.strip())


@app.post("/api/supplement")
async def api_supplement_post(req: Request) -> StreamingResponse:
    try:
        body = await req.json()
    except Exception:
        raise HTTPException(status_code=400, detail="body must be UTF-8 JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    return _supplement_response(str(body.get("run_id") or "").strip(),
                                str(body.get("company_id") or "").strip())


@app.post("/mcp")
async def api_mcp(req: Request):
    """MCP JSON-RPC（HTTP 传输），与 stdio 共用 dispatch。"""
    try:
        body = await req.json()
    except Exception:
        raise HTTPException(status_code=400, detail="body must be JSON-RPC")
    msg = body[0] if isinstance(body, list) and body else body
    if not isinstance(msg, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON-RPC object")
    return await run_in_threadpool(mcp_server.dispatch, msg) or {}


@app.post("/api/rerun")
async def api_rerun(req: Request) -> dict:
    try:
        body = await req.json()
    except Exception:
        raise HTTPException(status_code=400, detail="body must be UTF-8 JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    recipe = body.get("recipe") or {}
    upload_id = str(body.get("upload_id") or recipe.get("upload_id") or "").strip()
    doc_paths = None
    upload_meta = None
    if upload_id:
        up = UPLOADS.get(upload_id)
        if not up:
            raise HTTPException(status_code=404, detail=f"unknown upload_id: {upload_id}")
        doc_paths = [up["files"][k] for k in sorted(up["files"])]
        upload_meta = [{k: v for k, v in s.items() if k != "path"} for s in up.get("meta", [])]
    run_id = "r-" + uuid.uuid4().hex[:8]
    file_names = [s.get("name") for s in (upload_meta or [])]
    RUNS[run_id] = {
        "input": {"snapshot_version": recipe.get("snapshot_version"), "upload_id": upload_id,
                  "recipe": recipe, "file_names": file_names},
        "doc_paths": doc_paths,
        "upload": {"upload_id": upload_id, "files": upload_meta} if upload_id else None,
        "artifacts": {},
        "created": time.time(),
    }
    return {"accepted": True, "run_id": run_id, "mode": recipe.get("template", "rerun"),
            "recipe": recipe, "upload_id": upload_id or None}


@app.get("/api/artifact/{run_id}/{name}")
def api_artifact(run_id: str, name: str) -> FileResponse:
    rec = RUNS.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"unknown run_id: {run_id}")
    stored = rec["artifacts"].get(name)
    if not stored:
        raise HTTPException(status_code=404, detail=f"unknown artifact: {name}")
    path = Path(stored).resolve()
    base = ARTIFACTS.resolve()
    if base not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail="artifact not found")
    media = {
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media, filename=path.name)


@app.get("/api/download/{run_id}/{kind}")
def api_download(run_id: str, kind: str) -> FileResponse:
    """按 pipeline 自己的 run_id 取产物（pipeline 事件里的 download 字段指向这里）。"""
    base = (ARTIFACTS / run_id).resolve()
    if ARTIFACTS.resolve() not in base.parents or not base.exists():
        raise HTTPException(status_code=404, detail="artifact not found")
    ext = {"xlsx": ".xlsx", "docx": ".docx"}.get(kind.lower())
    if not ext:
        raise HTTPException(status_code=404, detail=f"unknown artifact kind: {kind}")
    hits = sorted(base.glob(f"*{ext}"))
    if not hits:
        raise HTTPException(status_code=404, detail=f"artifact not found: {kind}")
    path = hits[0]
    media = {
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media, filename=path.name)


@app.get("/api/source")
def api_source(
    doc_id: str = Query(...),
    page: int = Query(..., ge=1),
    bbox: str = Query(...),
    space: str = Query("pdf_pt"),
    dpi: int | None = Query(None, ge=72, le=300),
):
    path = _resolve_doc(doc_id)
    if not path:
        raise HTTPException(status_code=404, detail=f"unknown doc_id: {doc_id}")
    if space not in ("pdf_pt", "img_px"):
        raise HTTPException(status_code=400, detail=f"space must be pdf_pt or img_px, got {space}")
    if space == "img_px" and dpi is None:
        raise HTTPException(status_code=400, detail="img_px requires explicit dpi")
    if dpi is None:
        dpi = 144
    try:
        x0, y0, x1, y1 = (float(v) for v in bbox.split(","))
    except ValueError:
        raise HTTPException(status_code=400, detail="bbox must be x0,y0,x1,y1")

    if space == "img_px":
        k = 72.0 / dpi
        x0, y0, x1, y1 = x0 * k, y0 * k, x1 * k, y1 * k

    doc = pymupdf.open(str(path))
    try:
        if page > doc.page_count:
            raise HTTPException(status_code=400, detail=f"page out of range 1..{doc.page_count}")
        pg = doc[page - 1]
        rect = pymupdf.Rect(x0, y0, x1, y1)
        tol = 0.5
        outside = (
            rect.x0 < pg.rect.x0 - tol
            or rect.y0 < pg.rect.y0 - tol
            or rect.x1 > pg.rect.x1 + tol
            or rect.y1 > pg.rect.y1 + tol
            or rect.x1 <= rect.x0
            or rect.y1 <= rect.y0
        )
        if outside:
            msg = "bbox outside page raster" if space == "img_px" else "bbox outside page"
            raise HTTPException(status_code=400, detail=msg)
        rect = rect & pg.rect
        pix = pg.get_pixmap(clip=rect, dpi=dpi, alpha=False)
        png = pix.tobytes("png")
        w, h = pix.width, pix.height
    finally:
        doc.close()

    return Response(
        content=png,
        media_type="image/png",
        headers={
            "X-Doc-Id": doc_id,
            "X-Page": str(page),
            "X-Space": space,
            "X-BBox": bbox,
            "X-DPI": str(dpi),
            "X-Px": f"{w}x{h}",
        },
    )
