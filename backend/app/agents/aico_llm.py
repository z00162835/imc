"""AICO 对话用的大模型（SPEC 第 9.6 节）。

模型只做两件事：理解用户这句话在问什么（`understand`），把后端给的材料组织成文字（`compose`）。
它没有工具，读不到也写不了语义世界；事实、数字、等级和动作都由后端给。

用 OpenAI 兼容的对话补全接口，由三个环境变量配置；三者不全时 `get()` 返回 None，对话走确定性路径：

    IMC_LLM_BASE_URL   例如 https://api.openai.com/v1
    IMC_LLM_API_KEY    密钥，只从环境变量读，不写进代码、数据库和日志
    IMC_LLM_MODEL      模型名
    IMC_LLM_TIMEOUT    每次调用的超时秒数，默认 20
"""

from __future__ import annotations

import json
import os
from typing import Any, Protocol

import httpx


class LlmError(Exception):
    """调用失败、超时，或返回的不是约定的 JSON。调用方据此退到确定性路径。"""


class Model(Protocol):
    name: str

    def complete(self, system: str, user: str) -> dict[str, Any]:
        """发一次对话补全，返回模型输出的 JSON 对象。失败时抛 LlmError。"""


class OpenAICompatible:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 20.0):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.name = model
        self.timeout = timeout

    def _post(self, body: dict[str, Any]) -> httpx.Response:
        return httpx.post(self.url, json=body, headers={"Authorization": f"Bearer {self.api_key}"}, timeout=self.timeout)

    def complete(self, system: str, user: str) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.name,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        try:
            r = self._post(body)
            if r.status_code == 400:
                # 有的服务不支持 response_format 或固定了 temperature：去掉再试一次，JSON 由提示词约束
                r = self._post({"model": body["model"], "messages": body["messages"]})
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as e:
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
    return OpenAICompatible(base, key, name, timeout)


UNDERSTAND_PROMPT = """你是 IMC 工作台里 AICO 的语义理解模块。你只判断用户这句话在问什么，不回答问题，也不执行任何操作。

输入是一个 JSON：当前的世界和主体、这个世界里允许的问题类型（intents）、可以被点名的对象（objects）、术语表（terms）、当前的焦点（focus）和用户的话（text）。

只输出一个 JSON 对象，字段：
- kind：ask（在问当前主体的事）、reset（要恢复默认、清除焦点）、out_of_scope（要求更换主体，新建、删除、关闭任务，修改事实或替他执行操作）、unclear（和当前主体无关，或归不到任何一个问题类型）
- intent：kind 为 ask 时必填，只能是 intents 里的一个 id
- objects：句子里点名的对象，只能原样取自 objects；没有点名就是空数组。用户用简称（例如「南京」指「南京站点」）时填 objects 里的全名
- term：intent 为 term 时必填，只能原样取自 terms
- direction：用户说上联填 up，下联填 down，泛指端口、链路、连接填 both，否则填 null
- category：用户说安全填 security，可用性填 availability，版本填 version，否则填 null
- high：用户要看高风险时为 true
- value：用户要看价值、机会时为 true

规则：
- 既点名了对象又问了别的问题时，intent 取那个问题，对象只放进 objects。只有单纯想看某个对象时 intent 才是 object。
- 「主备切换有什么影响」这类是在问影响，不是要求切换，不算 out_of_scope。
- 拿不准时用 unclear，不要猜。"""

COMPOSE_PROMPT = """你是 IMC 工作台里的 AICO，帮网络服务商的工程师和经理看懂当前的任务或对象。

输入是一个 JSON：用户的问题（question）和后端给的材料（materials）。材料是这个问题的全部依据。

只输出一个 JSON 对象，字段：
- reply：直接回答用户的问题，一到三句
- summary：把主体的说明按这个问题重写，一到两句，先说和问题最相关的内容。materials 里没有「说明要点」时填空字符串
- advice：建议栏的第一段，说清楚结论和依据，一到三句

要求：
- 只能用材料里的事实、数字、等级、动作和对象名。不要补充材料里没有的内容，不要改动数字，不要自己推算新的数字。
- 用自然、简洁的中文，像同事之间说话。不用列表、标题和 Markdown。
- 不要说「根据材料」「材料显示」这类话，不要提到 JSON 和字段名。
- 你不能执行任何操作，也不要承诺去执行。"""


def understand(model: Model, text: str, context: dict[str, Any]) -> dict[str, Any]:
    return model.complete(UNDERSTAND_PROMPT, json.dumps(dict(context, text=text), ensure_ascii=False))


def compose(model: Model, text: str, materials: str) -> dict[str, Any]:
    return model.complete(COMPOSE_PROMPT, json.dumps({"question": text, "materials": materials}, ensure_ascii=False))
