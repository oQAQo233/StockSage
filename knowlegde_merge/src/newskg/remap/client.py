"""OpenCode Go OpenAI-compatible chat client.

Windows 上 Python/OpenSSL 对部分端点的 TLS 握手可能失败，因此 Windows 默认走
系统 curl；其他平台优先 requests。API key 只写入临时文件供 curl 读取，不出现在
命令行参数或日志里。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from ..config import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")


class RemapLLMError(RuntimeError):
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class RemapSettings:
    base_url: str = _env("NEWSKG_REMAP_BASE_URL", "https://opencode.ai/inference/go/openai/v1")
    api_key: str = _env("NEWSKG_REMAP_API_KEY")
    model: str = _env("NEWSKG_REMAP_MODEL", "iceman-contributor-free")
    timeout: int = int(_env("NEWSKG_REMAP_TIMEOUT", "300"))
    max_tokens: int = int(_env("NEWSKG_REMAP_MAX_TOKENS", "12000"))
    retries: int = int(_env("NEWSKG_REMAP_RETRIES", "5"))
    session_id: str = _env("NEWSKG_REMAP_SESSION_ID", "newskg-schema-remap-v2")
    user_agent: str = _env("NEWSKG_REMAP_USER_AGENT", "newskg-remap/1.0")


@dataclass
class ChatReply:
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    raw_usage: dict | None = None


def _extract_json_block(text: str) -> str:
    """从模型回复里取文本内容；兼容正文包围代码围栏的情况。"""
    s = (text or "").strip()
    if not s:
        return ""
    return s


class OpenCodeGoClient:
    def __init__(self, settings: RemapSettings | None = None, backend: str | None = None):
        self.settings = settings or RemapSettings()
        self._backend = backend or (
            "curl" if os.name == "nt" and (shutil.which("curl.exe") or shutil.which("curl")) else "requests"
        )
        self._switch_lock = threading.Lock()
        self._curl = shutil.which("curl.exe") or shutil.which("curl")
        self._requests = None

    @property
    def configured(self) -> bool:
        return bool(self.settings.api_key and self.settings.base_url and self.settings.model)

    def _endpoint(self) -> str:
        return self.settings.base_url.rstrip("/") + "/chat/completions"

    def _payload(self, system: str, user: str) -> dict:
        return {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "max_tokens": self.settings.max_tokens,
        }

    def _chat_curl(self, payload: dict) -> tuple[int, str, str]:
        if not self._curl:
            raise RemapLLMError("curl 不可用，无法调用 OpenCode Go")
        tmp_dir = Path(tempfile.mkdtemp(prefix="newskg-remap-"))
        header_file = tmp_dir / "headers.txt"
        payload_file = tmp_dir / "payload.json"
        try:
            # -H @file 每行一个 header；密钥不进入 curl 的命令行参数。
            headers = [
                f"Authorization: Bearer {self.settings.api_key}",
                "Content-Type: application/json",
                f"User-Agent: {self.settings.user_agent}",
                f"x-opencode-session: {self.settings.session_id}",
            ]
            header_file.write_text("\n".join(headers) + "\n", encoding="ascii")
            payload_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            marker = "\n__HTTP_CODE__:"
            cmd = [
                self._curl,
                "-sS",
                "--max-time",
                str(self.settings.timeout),
                "-H",
                f"@{header_file}",
                "-X",
                "POST",
                self._endpoint(),
                "--data-binary",
                f"@{payload_file}",
                "-w",
                marker + "%{http_code}",
            ]
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.settings.timeout + 15,
            )
            out = proc.stdout.decode("utf-8", "replace")
            err = proc.stderr.decode("utf-8", "replace")
            if marker not in out:
                raise RemapLLMError(f"curl 返回异常: {err[:300] or out[:300]}")
            body, code_text = out.rsplit(marker, 1)
            code = int(code_text.strip() or "0")
            if proc.returncode != 0 and code == 0:
                raise RemapLLMError(f"curl 失败: {err[:300]}")
            return code, body, err
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _chat_requests(self, payload: dict) -> tuple[int, str, str]:
        import requests  # 延迟导入，Windows curl 路径不依赖它

        resp = requests.post(
            self._endpoint(),
            json=payload,
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
                "User-Agent": self.settings.user_agent,
                "x-opencode-session": self.settings.session_id,
            },
            timeout=self.settings.timeout,
        )
        return resp.status_code, resp.text, ""

    def chat(self, system: str, user: str) -> ChatReply:
        if not self.configured:
            raise RemapLLMError("未配置 NEWSKG_REMAP_API_KEY / NEWSKG_REMAP_BASE_URL / NEWSKG_REMAP_MODEL")
        payload = self._payload(system, user)
        last = ""
        for attempt in range(self.settings.retries):
            try:
                if self._backend == "curl":
                    code, text, _ = self._chat_curl(payload)
                else:
                    code, text, _ = self._chat_requests(payload)
            except Exception as exc:  # noqa: BLE001 - 网络层异常统一重试
                last = f"{type(exc).__name__}: {exc}"
                if not (isinstance(exc, subprocess.TimeoutExpired)):
                    # requests 的 SSL 错误可切 curl；curl 自身失败不切换
                    if self._backend == "requests" and self._curl and "SSL" in last:
                        with self._switch_lock:
                            self._backend = "curl"
                time.sleep(min(2**attempt, 20))
                continue

            if code == 200:
                try:
                    data = json.loads(text)
                    message = ((data.get("choices") or [{}])[0].get("message") or {})
                    content = _extract_json_block(message.get("content") or "")
                    if not content:
                        raise ValueError("空 content")
                    usage = data.get("usage") or {}
                    return ChatReply(
                        content=content,
                        prompt_tokens=int(usage.get("prompt_tokens") or 0),
                        completion_tokens=int(usage.get("completion_tokens") or 0),
                        cost=float(usage.get("cost") or 0.0),
                        raw_usage=usage,
                    )
                except Exception as exc:  # noqa: BLE001
                    last = f"响应解析失败: {type(exc).__name__}: {exc}; body={text[:300]}"
            elif code in (401, 403):
                raise RemapLLMError(
                    f"OpenCode Go 拒绝请求（HTTP {code}）：检查 NEWSKG_REMAP_API_KEY 与套餐权限；{text[:300]}"
                )
            elif code in (400, 404, 422):
                raise RemapLLMError(f"OpenCode Go 请求无效（HTTP {code}）：{text[:500]}")
            else:
                last = f"HTTP {code}: {text[:300]}"
            time.sleep(min(2 ** attempt, 20))
        raise RemapLLMError(f"调用免费模型失败，已重试 {self.settings.retries} 次：{last}")
