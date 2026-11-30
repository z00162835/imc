"""对话观察工具的参数。技能文件只引用 id，执行在 `aico_dialog._tool_text`。"""

from __future__ import annotations

from .aico_agent import Tool

TOOLS: dict[str, Tool] = {
    "look": Tool("look", "读取当前主体的标题、说明和页面上已有的事实。只读。", {"type": "object", "properties": {}}),
    "glossary": Tool(
        "glossary",
        "读取术语表里的一条解释。只读。",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    ),
    "definition": Tool("definition", "读取当前主体所用定义的说明、依据和建议。只读，不含动作参数。", {"type": "object", "properties": {}}),
    "formula": Tool("formula", "读取当前主体已经存下的算式。只读。", {"type": "object", "properties": {}}),
    "find": Tool(
        "find",
        "按名字或别名在语义世界里查找设备、站点或租户。只读。",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    ),
    "describe": Tool(
        "describe",
        "读取一个已经找到的对象在页面上已有的字段。只读。",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
    ),
    "template": Tool(
        "template",
        "读取当前报告对象所属租户的模板，以及按当前事实填好的字段。只读。",
        {"type": "object", "properties": {}},
    ),
    "web": Tool(
        "web",
        "搜索外网，只补充概念解释。query 不要包含口令、凭证和地址。",
        {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    ),
}
