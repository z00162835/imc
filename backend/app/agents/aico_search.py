"""外网搜索（SPEC 第 9.7 节）。

未配置 `IMC_SEARCH_URL` 时 `get()` 返回 None，对话只做世界检索。测试用 `use()` 换成假的搜索，不联网。
搜索词里出现口令、凭证或 IP 地址时整条不发出。
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Protocol

_SECRET = re.compile(r"(口令|密码|password|credential|默认凭证)", re.IGNORECASE)
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def clean_query(query: str) -> str | None:
    """去掉不能离开本机的搜索词。含口令、凭证或地址时整条不搜。"""
    text = (query or "").strip()
    if not text or _SECRET.search(text) or _IP.search(text):
        return None
    return text


class Search(Protocol):
    def search(self, query: str) -> list[dict[str, str]]:
        """返回若干 `{title, url, excerpt}`。摘录只交给模型，不进界面。"""


class HttpSearch:
    """向 `IMC_SEARCH_URL` 发 GET，查询参数 `q`。响应当是 `{title, url, excerpt}` 的数组。"""

    def __init__(self, url: str, timeout: float = 10.0):
        self.url = url
        self.timeout = timeout

    def search(self, query: str) -> list[dict[str, str]]:
        target = self.url + ("&" if "?" in self.url else "?") + urllib.parse.urlencode({"q": query})
        with urllib.request.urlopen(target, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode())
        hits = []
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict):
                continue
            title, url = str(item.get("title") or ""), str(item.get("url") or "")
            if title and url:
                hits.append({"title": title, "url": url, "excerpt": str(item.get("excerpt") or "")})
        return hits


_UNSET: Any = object()
_override: Any = _UNSET
_clock = time.monotonic


def use(search: Search | None) -> None:
    global _override
    _override = search


def use_clock(clock) -> None:
    """测试用假时钟。`None` 恢复真实时间。"""
    global _clock
    _clock = clock or time.monotonic


def now() -> float:
    return _clock()


def reset() -> None:
    global _override, _clock
    _override = _UNSET
    _clock = time.monotonic


def get() -> Search | None:
    if _override is not _UNSET:
        return _override
    url = os.environ.get("IMC_SEARCH_URL", "").strip()
    if not url:
        return None
    return HttpSearch(url)
