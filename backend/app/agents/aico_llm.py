"""AICO 对话用的大模型（SPEC 第 9.6 节）。

循环、系统提示词和工具声明在 `aico.yaml`，由 `aico_agent` 读入。这里只负责按那份配置发请求：
理解（`understand`）和措辞（`compose`）各一次。模型读不到也写不了语义世界。

用 Anthropic 兼容的官方 SDK 调 Messages API。三个环境变量不全时 `get()` 返回 None，对话走确定性路径：

    IMC_LLM_BASE_URL   服务根地址，例如 https://api.anthropic.com ；SDK 在后面接 /v1/messages
    IMC_LLM_API_KEY    密钥，只从环境变量读，不写进代码、数据库和日志
    IMC_LLM_MODEL      模型名
    IMC_LLM_TIMEOUT    每次调用的超时秒数，默认 20
"""

from __future__ import annotations

import json
import os
from typing import Any, Protocol

import anthropic

from .aico_agent import AICO, COMPOSE_PROMPT, PRINCIPLE_PROMPT, REWRITE_PROMPT, ROUTE_PROMPT, UNDERSTAND_PROMPT


class LlmError(Exception):
    """调用失败、超时，或返回的不是约定的 JSON。调用方据此退到确定性路径。"""


class Model(Protocol):
    name: str

    def complete(self, system: str, user: str) -> dict[str, Any]:
        """发一次 Messages 调用，返回模型输出的 JSON 对象。失败时抛 LlmError。"""


class AnthropicCompatible:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 20.0):
        self.name = model
        self.client = anthropic.Anthropic(api_key=api_key, base_url=base_url.rstrip("/"), timeout=timeout)

    def complete(self, system: str, user: str) -> dict[str, Any]:
        # 提示词对应哪一步，工具和请求参数就用那一步的配置；对不上就不带工具
        step = AICO.step_of(system)
        call = AICO.completion
        kwargs: dict[str, Any] = {
            "model": self.name,
            "max_tokens": call.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if step is not None and step.tools:
            kwargs["tools"] = [tool.as_anthropic() for tool in step.tools]
        try:
            message = self.client.messages.create(**kwargs)
            blocks = getattr(message, "content", None) or []
            tool_blocks = [block for block in blocks if getattr(block, "type", None) == "tool_use"]
            if tool_blocks:
                block = tool_blocks[0]
                payload = dict(getattr(block, "input", None) or {})
                payload["tool"] = getattr(block, "name", "")
                return payload
            content = "".join(block.text for block in blocks if getattr(block, "type", None) == "text" and isinstance(getattr(block, "text", None), str))
        except anthropic.APIError as e:
            raise LlmError(type(e).__name__) from None
        return parse_json(content)


def parse_json(content: Any) -> dict[str, Any]:
    """从模型的输出里取出 JSON 对象；容忍前后的说明文字和代码块标记。"""
    if not isinstance(content, str):
        raise LlmError("模型没有返回文字")
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise LlmError("模型返回的不是 JSON")
    try:
        data = json.loads(content[start : end + 1])
    except ValueError:
        raise LlmError("模型返回的不是 JSON") from None
    if not isinstance(data, dict):
        raise LlmError("模型返回的不是 JSON 对象")
    return data


_UNSET: Any = object()
_override: Any = _UNSET


def use(model: Model | None) -> None:
    """指定用哪个模型，盖过环境变量。测试里用来换成假的模型；传 None 表示没有模型。"""
    global _override
    _override = model


def reset() -> None:
    """回到按环境变量配置。"""
    global _override
    _override = _UNSET


def get() -> Model | None:
    if _override is not _UNSET:
        return _override
    base, key, name = (os.environ.get(k, "").strip() for k in ("IMC_LLM_BASE_URL", "IMC_LLM_API_KEY", "IMC_LLM_MODEL"))
    if not (base and key and name):
        return None
    try:
        timeout = float(os.environ.get("IMC_LLM_TIMEOUT", "20"))
    except ValueError:
        timeout = 20.0
    return AnthropicCompatible(base, key, name, timeout)


def understand(model: Model, text: str, context: dict[str, Any]) -> dict[str, Any]:
    system = AICO.step("understand").system
    return model.complete(system, json.dumps(dict(context, text=text), ensure_ascii=False))


def compose(model: Model, text: str, materials: str) -> dict[str, Any]:
    system = AICO.step("compose").system
    return model.complete(system, json.dumps({"question": text, "materials": materials}, ensure_ascii=False))
