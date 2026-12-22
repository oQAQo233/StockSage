"""Shared OpenAI-compatible JSON and native tool-call client, explicitly configured."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from stocksage.domain import digest, json_text


class ModelUnavailable(RuntimeError):
    usage: int


class ModelBudgetExceeded(ModelUnavailable):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ModelUnavailable("Model redirect refused")


def chat_request(config, opener, payload, timeout=None):
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = "Bearer " + config.api_key
    if config.session_id:
        headers["x-opencode-session"] = config.session_id
    req = Request(config.base_url.rstrip("/") + "/chat/completions", data=json_text(payload).encode(), headers=headers)
    with opener.open(req, timeout=timeout or config.timeout) as response:
        return json.loads(response.read().decode())

class ModelClient:
    def __init__(self, repo, transport=None):
        self.repo, self.config, self.transport = repo, repo.config.model, transport
        self.opener = build_opener(NoRedirect())

    def capabilities(self):
        return dict(configured=self.config.configured, json_output=self.config.json_output,
                    tool_calling=self.config.tool_calling, basis="explicit_configuration_not_probe")

    def _http(self, payload, timeout=None):
        return chat_request(self.config, self.opener, payload, timeout)

    def complete(self, messages, *, document_hash="", prompt_version="v1", schema_version="v1",
                 validator=None, tools=None, remaining_tokens=None, remaining_seconds=None):
        cfg = self.config
        if not cfg.configured:
            raise ModelUnavailable("Model endpoint/model/authentication unconfigured")
        if tools and not cfg.tool_calling:
            raise ModelUnavailable("Native tool calling not declared")
        if not tools and not cfg.json_output:
            raise ModelUnavailable("JSON output not declared")
        payload = dict(model=cfg.model, temperature=0, messages=messages, max_tokens=cfg.max_tokens)
        if tools:
            payload.update(tools=tools, tool_choice="auto")
        else:
            payload["response_format"] = {"type": "json_object"}
        cache_key = digest([cfg.base_url, cfg.model, document_hash, prompt_version, schema_version, payload])
        cached = self.repo.get("model_cache", cache_key)
        # Conservative reservation bounds both input characters and max output per attempt.
        reserve = len(json_text(payload).encode("utf-8")) + cfg.max_tokens
        if cached:
            value = cached["value"]
            if validator:
                validator(value)
            self.repo.log("model", dict(cache_key=cache_key, model=cfg.model, status="cache_hit", usage=0))
            return dict(value=value, usage=0, cache_key=cache_key, cached=True)
        used = 0
        deadline = time.monotonic() + remaining_seconds if remaining_seconds is not None else None
        error: ModelUnavailable
        for attempt in range(cfg.retries + 1):
            if remaining_tokens is not None and used + reserve > remaining_tokens:
                error = ModelBudgetExceeded("Model token budget exhausted before request")
                error.usage = used
                raise error
            if deadline is not None and time.monotonic() >= deadline:
                error = ModelBudgetExceeded("Model time budget exhausted before request")
                error.usage = used
                raise error
            used += reserve
            try:
                response = self.transport(payload) if self.transport else self._http(payload, min(cfg.timeout,max(.001,deadline-time.monotonic())) if deadline else cfg.timeout)
                message = response["choices"][0]["message"]
                value = message if tools else json.loads(message["content"])
                if not isinstance(value, dict):
                    raise ValueError("Expected JSON object")
                if validator:
                    validator(value)
                self.repo.log("model", dict(cache_key=cache_key, model=cfg.model, status="success", attempt=attempt,
                    usage=used, provider_usage=response.get("usage", {})))
                with self.repo.transaction() as db:
                    db.execute("INSERT OR IGNORE INTO ss_model_cache VALUES (?,?)", (cache_key, json_text(dict(value=value))))
                return dict(value=value, usage=used, cache_key=cache_key, cached=False)
            except Exception as exc:
                status = exc.code if isinstance(exc, HTTPError) else None
                transient = isinstance(exc, (TimeoutError, URLError)) and not isinstance(exc, HTTPError) or status in {429, 500, 502, 503, 504}
                self.repo.log("model", dict(cache_key=cache_key, model=cfg.model, status="failed", attempt=attempt,
                                           error=type(exc).__name__, http_status=status, usage=reserve))
                if not transient or attempt == cfg.retries:
                    error = ModelUnavailable("Model request failed: " + ("HTTP " + str(status) if status else type(exc).__name__))
                    error.usage = used
                    raise error from None
                time.sleep(min(2 ** attempt, 4, max(0,deadline-time.monotonic()) if deadline else 4))


__all__ = ["ModelClient", "ModelUnavailable", "ModelBudgetExceeded"]
