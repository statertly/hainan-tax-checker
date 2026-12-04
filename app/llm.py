"""OpenAI-compatible LLM client for the T003 AI layer.

Key stays in env or the local Hermes config; never in the repo.
If no provider is configured, `available()` is false and callers degrade.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx

DEFAULT_MODEL = "deepseek-v4.1-flash-1017"
DEFAULT_ASK_MODEL = "qwen-flash-2025-07-28"  # 问答/补证走快模型；抽取仍用默认模型


class LLMUnavailable(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


def _from_runtime_file() -> dict[str, str]:
    # BYOK 设置口写入 entry/.runtime/llm.json；该目录已 gitignore。
    path = Path(__file__).resolve().parents[1] / ".runtime" / "llm.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    base = str(data.get("base_url") or "").strip().rstrip("/")
    key = str(data.get("api_key") or "").strip()
    model = str(data.get("model") or "").strip() or DEFAULT_MODEL
    if base and key:
        return {"base_url": base, "api_key": key, "model": model}
    return {}


def config() -> dict[str, str]:
    base = os.environ.get("T003_LLM_BASE_URL", "").strip().rstrip("/")
    key = os.environ.get("T003_LLM_API_KEY", "").strip()
    model = os.environ.get("T003_LLM_MODEL", "").strip() or DEFAULT_MODEL
    ask_model = os.environ.get("T003_ASK_MODEL", "").strip() or DEFAULT_ASK_MODEL
    if base and key:
        return {"base_url": base, "api_key": key, "model": model, "ask_model": ask_model}
    cfg = _from_runtime_file()
    if cfg:
        cfg["ask_model"] = ask_model
    return cfg


def available() -> bool:
    return bool(config())


def _parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    try:
        data = json.loads(text)
    except Exception as exc:
        raise LLMError(f"LLM 返回不是 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMError("LLM 返回 JSON 不是对象")
    return data


def chat_json(system: str, user: str, timeout: float = 8.0,
              max_tokens: int = 800) -> dict[str, Any]:
    cfg = config()
    # 默认模型支持关闭思考；JSON 任务不需要 reasoning。
    model = cfg.get("model") or cfg.get("ask_model")
    msg = chat_messages(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        timeout=timeout, max_tokens=max_tokens, model=model,
        enable_thinking=False,
    )
    return _parse_json(msg.get("content") or "")


def chat_messages(messages: list[dict], tools: list[dict] | None = None,
                  timeout: float = 6.0, max_tokens: int = 800,
                  model: str | None = None,
                  enable_thinking: bool | None = None) -> dict[str, Any]:
    """原始对话调用（供 agent 循环用）：返回 message dict，可能含 tool_calls。"""
    cfg = config()
    if not cfg:
        raise LLMUnavailable("未配置 T003_LLM_BASE_URL / T003_LLM_API_KEY")
    payload: dict[str, Any] = {
        "model": model or cfg["model"],
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    if enable_thinking is not None:
        payload["enable_thinking"] = bool(enable_thinking)
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(
            f"{cfg['base_url']}/chat/completions",
            headers={"Authorization": f"Bearer {cfg['api_key']}",
                     "Content-Type": "application/json"},
            json=payload,
        )
    if resp.status_code >= 400:
        raise LLMError(f"LLM HTTP {resp.status_code}")
    return (resp.json().get("choices") or [{}])[0].get("message") or {}


SETTINGS_PATH = Path(__file__).resolve().parents[1] / ".runtime" / "llm.json"


def save_config(base_url: str, api_key: str, model: str) -> dict[str, Any]:
    """写入 .runtime/llm.json（gitignore，不入库）；空 key 表示不改动已有 key。"""
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    old = {}
    if SETTINGS_PATH.exists():
        try:
            old = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:
            old = {}
    cfg = {
        "base_url": (base_url or old.get("base_url") or "").strip().rstrip("/"),
        "api_key": (api_key or old.get("api_key") or "").strip(),
        "model": (model or old.get("model") or DEFAULT_MODEL).strip(),
    }
    tmp = SETTINGS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)
    return public_config()


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return key[:3] + "…" + key[-4:]


def public_config() -> dict[str, Any]:
    cfg = config()
    return {
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", DEFAULT_MODEL),
        "ask_model": cfg.get("ask_model", DEFAULT_ASK_MODEL),
        "has_key": bool(cfg.get("api_key")),
        "key_mask": _mask(cfg.get("api_key", "")),
        "configured": bool(cfg.get("base_url") and cfg.get("api_key")),
        "source": "env" if os.environ.get("T003_LLM_API_KEY") else ("file" if cfg else "none"),
    }
