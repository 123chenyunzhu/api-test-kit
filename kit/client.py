"""HTTP 客户端。

只做三件事：拼地址、带 token、把「这次请求长什么样」留一份给报告。
断言写在用例里，客户端不做隐式校验——失败时才能看见真实的响应。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import allure
import requests


@dataclass
class Exchange:
    """一次请求/响应的快照，供 Allure 报告与失败排查使用。"""

    method: str
    url: str
    request_body: str | None
    status: int
    elapsed_ms: int
    response_body: str
    response_headers: dict[str, str] = field(default_factory=dict)

    def as_text(self) -> str:
        parts = [
            f"{self.method} {self.url}",
            f"-> {self.status}  ({self.elapsed_ms} ms)",
        ]
        if self.request_body:
            parts.append(f"request: {self.request_body}")
        parts.append(f"response: {self.response_body}")
        return "\n".join(parts)


class ApiClient:
    """一个会话一个 token。并发用例里各建各的实例，避免共用 Session。"""

    def __init__(self, base_url: str, timeout: float = 20.0, token: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.token = token
        self.last: Exchange | None = None
        self._session = requests.Session()
        if token:
            self._session.headers["Authorization"] = f"Bearer {token}"

    # ---- 生命周期 ----

    def with_token(self, token: str) -> "ApiClient":
        return ApiClient(self.base_url, self.timeout, token)

    def clone(self) -> "ApiClient":
        return ApiClient(self.base_url, self.timeout, self.token)

    def close(self) -> None:
        self._session.close()

    def wait_healthy(self, timeout_seconds: int) -> None:
        """等服务起来。托管环境冷启动慢，这里只等不猜。"""
        deadline = time.time() + timeout_seconds
        last_error = ""
        while time.time() < deadline:
            try:
                resp = self._session.get(f"{self.base_url}/actuator/health", timeout=5)
                if resp.status_code == 200:
                    return
                last_error = f"HTTP {resp.status_code}"
            except requests.RequestException as exc:  # 还在启动/连不上
                last_error = str(exc)
            time.sleep(2)
        raise RuntimeError(f"被测服务在 {timeout_seconds}s 内未就绪：{self.base_url}（{last_error}）")

    # ---- 请求 ----

    def request(self, method: str, path: str, **kwargs) -> requests.Response:
        url = f"{self.base_url}{path}"
        kwargs.setdefault("timeout", self.timeout)
        body = kwargs.get("json")
        started = time.time()
        resp = self._session.request(method, url, **kwargs)
        elapsed = int((time.time() - started) * 1000)
        self.last = Exchange(
            method=method.upper(),
            url=url,
            request_body=json.dumps(body, ensure_ascii=False) if body is not None else None,
            status=resp.status_code,
            elapsed_ms=elapsed,
            response_body=self._body_snippet(resp),
            response_headers=dict(resp.headers),
        )
        return resp

    def get(self, path: str, **kwargs) -> requests.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs) -> requests.Response:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs) -> requests.Response:
        return self.request("PUT", path, **kwargs)

    @staticmethod
    def _body_snippet(resp: requests.Response, limit: int = 4000) -> str:
        content_type = resp.headers.get("Content-Type", "")
        if "json" in content_type or "text" in content_type:
            text = resp.text
            return text if len(text) <= limit else text[:limit] + "…"
        return f"<{content_type or 'binary'} {len(resp.content)} bytes>"

    def attach(self, title: str = "最后一次请求/响应") -> None:
        if self.last is not None:
            allure.attach(self.last.as_text(), name=title, attachment_type=allure.attachment_type.TEXT)


def error_code(resp: requests.Response) -> int | None:
    """统一取业务码。返回体不是 JSON 时给 None，让用例自己报错。"""
    try:
        return resp.json().get("code")
    except ValueError:
        return None
