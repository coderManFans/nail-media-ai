"""本地编辑模型能力（EDIT2-BR-001）：Ollama 地址 allowlist、模型 digest、受控调用。

约束：
- 默认只允许本机 loopback 地址（127.0.0.1 / localhost / ::1）；
  容器/验收环境用 `NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS`（逗号分隔）显式放行如 `host.docker.internal`；
- 拒绝任意模型 URL（路径/查询串/凭据）与重定向；
- 模型可用性以 `/api/tags` 为准，并要求 64 位 hex digest；拿不到 digest 视为不可用；
- 每次调用带 90 秒超时、固定 num_ctx=8192、num_predict=1200、temperature=0；
- 不保存、不返回隐藏推理（thinking/context），只返回文本和计数。
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5vl:7b"
# 额外允许的模型主机白名单（逗号分隔）。默认只允许 loopback；
# 容器部署时宿主机 Ollama 只能通过 host.docker.internal 访问，需显式配置。
ALLOWED_HOSTS_ENV = "NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS"
_HOST_TOKEN_RE = re.compile(r"^[a-z0-9]([a-z0-9._-]*[a-z0-9])?$")
DEFAULT_TIMEOUT_SECONDS = 90
DEFAULT_NUM_CTX = 8192
DEFAULT_OUTPUT_TOKENS = 1200
DEFAULT_INPUT_TOKENS = 5000
DEFAULT_IMAGE_MAX_SIDE = 1024
MAX_IMAGES = 2
DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")

Transport = Callable[[str, str, Mapping[str, Any] | None, float], Mapping[str, Any]]


class EditingProviderError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _loopback_host(host: str) -> bool:
    lowered = host.lower().strip("[]")
    if lowered in ("localhost", "ip6-localhost"):
        return True
    try:
        return ipaddress.ip_address(lowered).is_loopback
    except ValueError:
        return False


def parse_allowed_hosts(raw: str | None) -> frozenset[str]:
    """解析额外主机白名单（逗号/空白分隔），非法项直接丢弃。"""
    if not raw:
        return frozenset()
    hosts = set()
    for token in raw.replace(";", ",").replace(" ", ",").split(","):
        host = token.strip().lower().strip("[]")
        if host and _HOST_TOKEN_RE.fullmatch(host):
            hosts.add(host)
    return frozenset(hosts)


def allowed_hosts_from_env(env: Mapping[str, str] | None = None) -> frozenset[str]:
    source = os.environ if env is None else env
    return parse_allowed_hosts(source.get(ALLOWED_HOSTS_ENV))


def _allowed_host(host: str, allowed_hosts: frozenset[str] | set[str] | None) -> bool:
    lowered = host.lower().strip("[]")
    if _loopback_host(lowered):
        return True
    return bool(allowed_hosts) and lowered in {h.lower().strip("[]") for h in allowed_hosts}


def validate_loopback_url(url: str, allowed_hosts: frozenset[str] | set[str] | None = None) -> str:
    """规范化并校验模型 URL：默认仅 loopback，可额外放行显式配置的主机白名单。

    任何情况下都拒绝凭据、查询串、路径与非法协议（EDIT2-BR-001）。
    """
    if not isinstance(url, str) or not url.strip():
        raise EditingProviderError("MODEL_URL_NOT_ALLOWED", "模型地址不能为空")
    raw = url.strip()
    if "%" in raw or "@" in raw:
        raise EditingProviderError("MODEL_URL_NOT_ALLOWED", "模型地址不允许包含凭据或编码")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise EditingProviderError("MODEL_URL_NOT_ALLOWED", "模型地址只支持 http/https")
    if parts.username is not None or parts.password is not None:
        raise EditingProviderError("MODEL_URL_NOT_ALLOWED", "模型地址不允许包含凭据")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise EditingProviderError("MODEL_URL_NOT_ALLOWED", "模型地址只能是本机服务根地址")
    host = parts.hostname or ""
    if not _allowed_host(host, allowed_hosts):
        raise EditingProviderError(
            "MODEL_URL_NOT_ALLOWED",
            f"模型地址必须是本机 loopback 或 {ALLOWED_HOSTS_ENV} 白名单主机（收到 {host or '空'}）")
    try:
        port = parts.port
    except ValueError as error:
        raise EditingProviderError("MODEL_URL_NOT_ALLOWED", "模型端口不合法") from error
    if port is not None and not 1 <= port <= 65535:
        raise EditingProviderError("MODEL_URL_NOT_ALLOWED", "模型端口超出范围")
    if port == 0 or (port is None and parts.scheme == "http"):
        host_part = f"[{host}]" if ":" in host else host
        return f"{parts.scheme}://{host_part}:11434"
    host_part = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{host_part}" + (f":{port}" if port is not None else "")


def _default_transport(method: str, url: str, payload: Mapping[str, Any] | None,
                       timeout: float) -> Mapping[str, Any]:
    import httpx

    try:
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
            if method == "GET":
                response = client.get(url)
            else:
                response = client.post(url, json=payload)
    except httpx.TimeoutException as error:
        raise EditingProviderError("TIMEOUT", "本地模型服务响应超时") from error
    except httpx.HTTPError as error:
        raise EditingProviderError("OLLAMA_UNREACHABLE", "无法连接本地模型服务") from error
    if response.status_code >= 400:
        raise EditingProviderError(
            "OLLAMA_HTTP_ERROR", f"本地模型服务返回 HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError as error:
        raise EditingProviderError("INVALID_RESPONSE", "本地模型服务返回内容不是 JSON") from error
    if not isinstance(data, dict):
        raise EditingProviderError("INVALID_RESPONSE", "本地模型服务返回结构不合法")
    return data


def _match_model(models: list[dict], wanted: str) -> dict | None:
    names = {wanted}
    if ":" not in wanted:
        names.add(f"{wanted}:latest")
    elif wanted.endswith(":latest"):
        names.add(wanted[: -len(":latest")])
    for entry in models:
        if not isinstance(entry, dict):
            continue
        label = str(entry.get("name") or entry.get("model") or "")
        if label in names:
            return entry
    return None


class EditingProvider:
    """本地 Ollama adapter：能力探测、digest 与受控生成。"""

    def __init__(self, *, base_url: str | None = None, model: str | None = None,
                 timeout: float = DEFAULT_TIMEOUT_SECONDS,
                 transport: Transport | None = None):
        configured_url = base_url if base_url is not None else os.environ.get(
            "NAIL_MEDIA_EDITING_OLLAMA_URL", DEFAULT_OLLAMA_URL)
        self.base_url = validate_loopback_url(configured_url, allowed_hosts_from_env())
        self.model = (model or os.environ.get("NAIL_MEDIA_EDITING_MODEL") or DEFAULT_MODEL).strip()
        if not self.model:
            raise EditingProviderError("INVALID_MODEL", "模型标识不能为空")
        self.timeout = float(timeout)
        self._transport = transport or _default_transport

    def _request(self, method: str, path: str, payload: Mapping[str, Any] | None = None,
                 timeout: float | None = None) -> Mapping[str, Any]:
        result = self._transport(method, self.base_url + path, payload, timeout or self.timeout)
        if not isinstance(result, Mapping):
            raise EditingProviderError("INVALID_RESPONSE", "本地模型服务返回结构不合法")
        return result

    def list_tags(self) -> list[dict]:
        try:
            data = self._request("GET", "/api/tags", None, min(self.timeout, 10.0))
        except EditingProviderError as error:
            if error.code == "OLLAMA_HTTP_ERROR":
                raise
            raise
        models = data.get("models")
        if not isinstance(models, list):
            raise EditingProviderError("INVALID_RESPONSE", "模型列表结构不合法")
        return [entry for entry in models if isinstance(entry, dict)]

    def probe(self, model: str | None = None) -> dict[str, Any]:
        target = (model or self.model).strip()
        try:
            models = self.list_tags()
        except EditingProviderError as error:
            return {"id": target, "available": False, "digest": None,
                    "code": error.code, "reason": error.message}
        entry = _match_model(models, target)
        if entry is None:
            return {"id": target, "available": False, "digest": None,
                    "code": "MODEL_NOT_FOUND", "reason": f"本机未找到模型 {target}"}
        digest = str(entry.get("digest") or "").strip().lower()
        if not DIGEST_RE.fullmatch(digest):
            return {"id": target, "available": False, "digest": None,
                    "code": "INVALID_MODEL_DIGEST", "reason": "模型 digest 缺失或不合法"}
        return {"id": target, "available": True, "digest": digest,
                "code": None, "reason": None}

    def capabilities(self) -> dict[str, Any]:
        probe = self.probe()
        return {
            "models": [{
                "id": probe["id"],
                "role": "planner",
                "available": probe["available"],
                "digest": probe["digest"],
                "reason": probe["reason"],
                "code": probe["code"],
            }],
            "manual_fallback": True,
            "local_only": True,
            "budget": {
                "num_ctx": DEFAULT_NUM_CTX,
                "input_tokens": DEFAULT_INPUT_TOKENS,
                "output_tokens": DEFAULT_OUTPUT_TOKENS,
                "image_max_side": DEFAULT_IMAGE_MAX_SIDE,
                "max_images": MAX_IMAGES,
                "timeout_seconds": DEFAULT_TIMEOUT_SECONDS,
            },
        }

    def generate(self, prompt: str, *, images: list[str] | None = None,
                 schema: Mapping[str, Any] | None = None, model: str | None = None,
                 num_ctx: int = DEFAULT_NUM_CTX,
                 max_output: int = DEFAULT_OUTPUT_TOKENS) -> dict[str, Any]:
        target = (model or self.model).strip()
        if not isinstance(prompt, str) or not prompt.strip():
            raise EditingProviderError("INVALID_PARAMS", "提示词不能为空")
        encoded_images = list(images or [])
        if len(encoded_images) > MAX_IMAGES:
            raise EditingProviderError("INVALID_PARAMS", f"最多传入 {MAX_IMAGES} 张图片")
        payload: dict[str, Any] = {
            "model": target,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": 0,
                "num_ctx": int(num_ctx),
                "num_predict": int(max_output),
            },
        }
        if schema is not None:
            payload["format"] = schema
        else:
            payload["format"] = "json"
        if encoded_images:
            payload["images"] = encoded_images
        data = self._request("POST", "/api/generate", payload, self.timeout)
        text = data.get("response")
        if not isinstance(text, str):
            raise EditingProviderError("INVALID_RESPONSE", "本地模型响应缺少文本内容")
        result: dict[str, Any] = {"text": text}
        for key in ("prompt_eval_count", "eval_count"):
            value = data.get(key)
            result[key] = int(value) if isinstance(value, int) and not isinstance(value, bool) else None
        # 只保留文本与计数：thinking/context 等隐藏推理字段一律丢弃。
        return result


def default_provider() -> EditingProvider:
    return EditingProvider()
