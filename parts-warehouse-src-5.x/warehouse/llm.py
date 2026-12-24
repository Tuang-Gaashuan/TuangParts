# -*- coding: utf-8 -*-
"""全项目唯一的 LLM 客户端（OpenAI 兼容 /chat/completions；Ollama 走它的 OpenAI 兼容口）。"""
import json
import re

import httpx

NOT_CONFIGURED = "未配置 AI：请到「设置 → AI」填写接口地址与 API Key，或改用规则解析"
OLLAMA_URL = "http://localhost:11434/v1"


def ai_config(settings: dict):
    """从设置取 AI 配置；没配好返回 None。"""
    ai = settings.get("ai") or {}
    if ai.get("provider") == "ollama":
        return {"api_key": "ollama", "base_url": ai.get("base_url") or OLLAMA_URL,
                "model": ai.get("model") or "qwen2.5:7b"}
    if not ai.get("api_key"):
        return None
    return {"api_key": ai["api_key"], "base_url": ai.get("base_url", ""), "model": ai.get("model", "")}


def chat_url(base_url: str) -> str:
    """已带版本段（/v1、/api/paas/v4…）直接接 /chat/completions，否则补 /v1。"""
    b = (base_url or "").strip().rstrip("/")
    return b + ("/chat/completions" if re.search(r"/v\d+$", b) else "/v1/chat/completions")


def _http_error_message(r: httpx.Response) -> str:
    """尽量从非 2xx JSON 错误体中提取可读原因，避免只抛裸 HTTP 状态码。"""
    try:
        data = r.json()
    except ValueError:
        data = None
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"]).strip()[:300]
        if isinstance(err, str) and err.strip():
            return err.strip()[:300]
        if isinstance(data.get("message"), str) and data["message"].strip():
            return data["message"].strip()[:300]
    text = (r.text or "").strip()
    return text[:200] if text else ""


class Client:
    def __init__(self, cfg: dict):
        if not cfg:
            raise RuntimeError(NOT_CONFIGURED)
        self.cfg = cfg
        self.usage = {"prompt": 0, "completion": 0, "total": 0}

    def chat(self, prompt: str, system: str = "", temperature: float = 0.1, max_tokens: int = 0,
             timeout: float = 180) -> str:
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        body = {"model": self.cfg.get("model", ""), "messages": msgs, "temperature": temperature}
        if max_tokens:
            body["max_tokens"] = max_tokens
        r = httpx.post(chat_url(self.cfg.get("base_url", "")), json=body, timeout=timeout,
                       headers={"Authorization": f"Bearer {self.cfg.get('api_key', '')}"})
        if not r.is_success:
            detail = _http_error_message(r)
            if detail:
                raise RuntimeError(f"AI 接口返回 HTTP {r.status_code}：{detail}")
            r.raise_for_status()
        data = r.json()
        u = data.get("usage") or {}
        p, c = u.get("prompt_tokens") or 0, u.get("completion_tokens") or 0
        self.usage["prompt"] += p
        self.usage["completion"] += c
        self.usage["total"] += u.get("total_tokens") or (p + c)
        return ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


def extract_json(text: str):
    """从模型回复里抠出 JSON：去代码围栏；被 max_tokens 截断的数组尽量补全。"""
    full = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    m = re.search(r"\[.*\]|\{.*\}", full, re.DOTALL)
    try:
        return json.loads(m.group(0) if m else full)
    except json.JSONDecodeError:
        text = full
        start, end = text.find("["), max(text.rfind("}"), text.rfind("]"))
        if 0 <= start < end:
            frag = text[start:end + 1]
            try:
                return json.loads(frag + "]" if frag.endswith("}") else frag)
            except json.JSONDecodeError:
                pass
        raise ValueError("AI 返回的不是有效 JSON") from None


def ping(cfg: dict) -> str:
    return Client(cfg).chat("ping", max_tokens=8, timeout=30)


def ollama_models(base_url: str) -> dict:
    base = re.sub(r"/v1/?$", "", (base_url or OLLAMA_URL).rstrip("/"))
    try:
        r = httpx.get(base + "/api/tags", timeout=5)
        r.raise_for_status()
        return {"running": True, "models": [{"name": m.get("name", "")} for m in r.json().get("models") or []]}
    except Exception as e:  # noqa: BLE001
        return {"running": False, "models": [], "error": f"未检测到 Ollama：{e}"}
