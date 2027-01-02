"""Explicit OpenAI-compatible candidate transport; no requests until invoked."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .b_rule_generation import ModelReply, ProviderFailure
from .deepseek import DEFAULT_BASE_URL, DEFAULT_MODEL

MAX_PROVIDER_BYTES = 128_000


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class DeepSeekRuleProvider:
    """Use team-authorized existing campus key only; never auto-run or log key."""

    def __init__(self, *, key, base_url, model, direct=False, opener=None):
        if not key or not model or type(base_url) is not str:
            raise ProviderFailure("GEN_CONFIG")
        try:
            p = urlsplit(base_url)
        except ValueError:
            raise ProviderFailure("GEN_CONFIG") from None
        if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment:
            raise ProviderFailure("GEN_CONFIG")
        self._key = key
        self._url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        handlers = [_NoRedirect()]
        if direct:
            handlers.append(ProxyHandler({}))
        self._open = opener or build_opener(*handlers).open

    @classmethod
    def from_env(cls):
        return cls(key=os.environ.get("DEEPSEEK_API_KEY"),
                   base_url=os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL),
                   model=os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL),
                   direct=os.environ.get("DEEPSEEK_DIRECT") == "1")

    def __call__(self, messages):
        request = Request(self._url, method="POST",
                          headers={"Authorization": "Bearer " + self._key,
                                   "Content-Type": "application/json"},
                          data=json.dumps({"model": self.model, "messages": messages,
                                           "response_format": {"type": "json_object"},
                                           "stream": False, "max_tokens": 4096},
                                          ensure_ascii=False).encode())
        try:
            with self._open(request, timeout=25) as response:
                raw = response.read(MAX_PROVIDER_BYTES + 1)
        except HTTPError as exc:
            status = exc.code
            exc.close()
            # No response bodies, auth strings, request URLs or exception text.
            raise ProviderFailure({401:"GEN_AUTH",403:"GEN_ACCESS",429:"GEN_RATE_LIMIT"}.get(
                status, "GEN_HTTP")) from None
        except (URLError, TimeoutError, OSError):
            raise ProviderFailure("GEN_NETWORK") from None
        if len(raw) > MAX_PROVIDER_BYTES:
            raise ProviderFailure("GEN_RESPONSE_LIMIT")
        try:
            data = json.loads(raw)
            choice = data["choices"][0]
            if choice["finish_reason"] != "stop" or type(choice["message"]["content"]) is not str:
                raise ValueError("incomplete")
            reported_model = data.get("model") or self.model
            if type(reported_model) is not str or len(reported_model)>200:
                raise ValueError("model")
            usage = data.get("usage")
            return ModelReply(choice["message"]["content"], "deepseek-compatible",
                              reported_model, usage if type(usage) is dict else None)
        except (ValueError, KeyError, IndexError, TypeError, RecursionError):
            raise ProviderFailure("GEN_BAD_RESPONSE") from None
