"""独立测试 LLM 接口。会真实访问模型服务，不进入 pytest。

pytest 默认不接模型。本程序走和对话相同的客户端：`aico_llm.AnthropicCompatible`，
按 `aico.yaml` 的 `max_tokens` 调 Messages API，不传 `temperature`。

在 backend 目录执行（三个环境变量需已设置，密钥不会打印）：

    uv run python ../test/llm_api.py

退出码：0 通过，1 调用失败或返回不符合约定，2 环境变量不全。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import anthropic

from app.agents.aico_agent import AICO
from app.agents.aico_llm import get, parse_json

SYSTEM = "只输出一个 JSON 对象，不要其它文字。字段只有 ok，值为 true。"
USER = "连通性检查"


def _redact(text: str) -> str:
    key = os.environ.get("IMC_LLM_API_KEY", "")
    if key:
        text = text.replace(key, "[密钥]")
    return text


def _request(model) -> dict:
    """与 AnthropicCompatible.complete 相同的请求字段。这段系统提示词不是配置里的步骤，所以不带工具。"""
    step = AICO.step_of(SYSTEM)
    kwargs = {
        "model": model.name,
        "max_tokens": AICO.completion.max_tokens,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": USER}],
    }
    if step is not None and step.tools:
        kwargs["tools"] = [tool.as_anthropic() for tool in step.tools]
    return kwargs


def main() -> int:
    print("LLM 接口测试")
    model = get()
    if model is None:
        print("结论：未通过。IMC_LLM_BASE_URL、IMC_LLM_API_KEY、IMC_LLM_MODEL 三个环境变量不全，客户端不会发起调用。")
        return 2

    kwargs = _request(model)
    print(f"根地址：{model.client.base_url}")
    print(f"模型：{model.name}")
    print(f"max_tokens：{kwargs['max_tokens']}")
    print(f"temperature：{'会发送' if 'temperature' in kwargs else '不发送'}")
    print(f"tools：{'会发送' if 'tools' in kwargs else '不发送'}")

    started = time.monotonic()
    try:
        message = model.client.messages.create(**kwargs)
    except anthropic.APIError as e:
        elapsed = time.monotonic() - started
        body = getattr(e, "body", None)
        detail = _redact(str(body if body is not None else e))
        print(f"耗时：{elapsed:.2f} 秒")
        print(f"错误：{type(e).__name__}，HTTP {getattr(e, 'status_code', None)}")
        print(f"响应：{detail}")
        print("结论：未通过。请求已发到模型服务，服务拒绝了这次调用。应用里同一次失败会被收成 LlmError，对话退回规则匹配，访问日志里看不到这条拒绝原因。")
        return 1
    except Exception as e:
        elapsed = time.monotonic() - started
        print(f"耗时：{elapsed:.2f} 秒")
        print(f"错误：{type(e).__name__}：{_redact(str(e))}")
        print("结论：未通过。请求没有得到模型服务的正常响应。")
        return 1

    elapsed = time.monotonic() - started
    blocks = getattr(message, "content", None) or []
    content = "".join(
        block.text for block in blocks if getattr(block, "type", None) == "text" and isinstance(getattr(block, "text", None), str)
    )
    print(f"耗时：{elapsed:.2f} 秒")
    print(f"原文：{_redact(content)}")
    try:
        data = parse_json(content)
    except Exception as e:
        print(f"解析：{e}")
        print("结论：未通过。服务有返回，但不是约定的 JSON 对象。")
        return 1
    print(f"解析：{json.dumps(data, ensure_ascii=False)}")
    if data.get("ok") is True:
        print("结论：通过。Messages 接口可用，返回的 JSON 符合约定。")
        return 0
    print("结论：未通过。服务返回了 JSON，但 ok 不是 true。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
