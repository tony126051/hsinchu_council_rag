"""本機 OpenAI-compatible 模型客戶端（只用標準庫）。"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class ModelError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class _RetryWithoutFormat(Exception):
    pass


class OpenAIClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: float = 600.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.last_model: str | None = None

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/chat/completions"

    def complete(self, messages: list[dict]) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        try:
            return self._post(payload)
        except _RetryWithoutFormat:
            payload.pop("response_format")
            return self._post(payload)

    def _post(self, payload: dict) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            if exc.code == 400 and "response_format" in payload:
                raise _RetryWithoutFormat() from exc
            raise ModelError("model_http_error", f"HTTP {exc.code}：{detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ModelError("model_unavailable", f"無法連線模型服務：{exc}") from exc
        except json.JSONDecodeError as exc:
            raise ModelError("model_bad_response", "模型服務回應不是 JSON") from exc

        self.last_model = body.get("model")
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("model_bad_response", str(body)[:300]) from exc
        if isinstance(content, dict):
            content = content.get("text")
        if isinstance(content, list):
            # 部分供應商回傳 content parts，例如 [{"type": "text", "text": "..."}]
            content = "".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict)
            )
        if not isinstance(content, str):
            message = body["choices"][0].get("message")
            raise ModelError(
                "model_bad_response",
                f"message.content 不是字串：{str(message)[:300]}",
            )
        return content
