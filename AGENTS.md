# IMC 原型：给编码 Agent 的说明

设计依据是 `docs/superpowers/specs/2026-11-15-imc-prototype-design.md`（SPEC）。改行为之前先改 SPEC，再改代码和测试。交付物（文档、界面文案、注释）一律用中文。

## 命令

```bash
# 后端（Python 3.12，由 uv 管理）
cd backend
uv sync
uv run uvicorn app.main:create_app --factory --reload --port 8010
uv run pytest

# 前端
cd frontend
npm install
npm run dev      # http://localhost:5173，/api 代理到 127.0.0.1:8010
npm run build    # vue-tsc 类型检查 + 打包
```

- 后端没有模块级的 `app`，必须带 `--factory`。
- 后端端口是 8010；改端口要同时改 `frontend/vite.config.ts` 的代理和 SPEC 第 12 节。
- 数据库在 `backend/data/imc.db`，不进版本库；为空时启动会建种子并跑首轮评估。测试用内存库。

## 目录

```
backend/app/world/        语义世界：表、种子、只读视图（query）、工具网关（tools）
backend/app/definitions/  风险和价值的预制定义、讲解内容、严重度和评分；术语表
backend/app/agents/       八个成员：registry 登记，aico 调度，aico_dialog 管对话和焦点，aico.yaml 是对话循环，技能在 skills/，aico_llm 按配置接模型。分析 Agent 生成 PDF 报告
backend/app/services/     权限、任务流转、Kanban、事态拼装
backend/app/demo/         模拟事件
backend/app/api/routes.py SPEC 第 11 节的全部接口
backend/tests/            按 SPEC 第 13 节的验收项（AC-1…AC-14、AC-17…AC-26、AC-28）写的测试
frontend/src/views/       四种界面：Kanban、任务流、维度世界、Agent 世界
frontend/src/components/  左栏、顶栏、AICO 对话条、三块内容、图
frontend/src/stores/      workbench（身份、当前世界和主体）、aico（对话）
```

## 三条不变量

1. **语义世界先于功能。** 界面和 Agent 只读写同一个语义世界。界面不保存业务数据，事态每次都由后端按当前事实拼出来。
2. **改变事实只有一个入口。** `Gateway.apply_action` 是唯一的业务写入口，只在任务处于处理中、已有人审核通过、调用者就是发现者时放行，并且只对批准的站点批次执行。不要绕过网关直接改表；新成员、新工具都要在 `agents/registry.py` 登记。
3. **AICO 只回答问题、调整关注点。** 对话不改任务（标题、目标、成员、状态），不改世界事实，只写对话轮。顺着问题可以打开已经存在的设备或租户。说明、焦点、相关信息和建议可以随问题改写。焦点只存问题类型、参数和范围，读取时按当前事实重算世界句，已存的概念句留下，读取时不调用模型。

## 约定

- 发现、评估、归并、执行、复评是确定性的，不调用 LLM。只有 AICO 的对话用模型理解问法和措辞（循环、提示词和工具在 `agents/aico.yaml`，调用在 `agents/aico_llm.py`，SPEC 第 9.6 节）：
  - 配置了模型时，每一句都先让模型选择走规则还是走模型循环，重置和越界也不跳过这次路由。选模型循环时先用规则；规则已经给出类型时，循环只补充观察，不能改类型。默认技能 `task` 在规则已经锁定时不再调用 `look`，世界句写好后可以再写一段一般原理；检查不过只丢掉原理段。选技能的请求不带工具；循环里只有该技能的只读工具（`look`、`glossary`、`definition`、`formula`、`find`、`describe`）。评估模型不进分类循环，概念句最多 1 次 `web`，且只在路由选了模型循环时写；其余技能的 `web` 最多 8 次。整轮工具不超过 12 次、墙钟不超过 45 秒。模型不能写世界。回答里的数字和对象名由 `services/situation.py` 或世界检索拼出，模型的文字要通过 `aico_dialog.grounded` 的检查。概念句另写，检查不过只丢掉概念句。等待时 `POST /api/aico/stream` 把固定说法的步骤推到界面上，回答正文仍一次返回。
  - 没有配置模型、调用出错或检查不过时，退到规则匹配（`aico_dialog._match`）和模板文字。新增问题类型必须先有这条确定性路径和测试。
  - 模型由环境变量 `IMC_LLM_BASE_URL`、`IMC_LLM_API_KEY`、`IMC_LLM_MODEL` 配置。密钥只从环境变量读，不写进代码、数据库、日志和接口响应，不进版本库。
  - 测试不联网：`conftest.py` 默认 `aico_llm.use(None)`，测模型路径时换成假的模型。
- 问题类型是封闭的，登记在 `aico_dialog.INTENTS`；术语表在 `definitions/glossary.py`。
- 事态落在设备或站点上作证据；任务的主体只有站点（点状）和租户（模式）。归并规则在 `aico._converge`，定级和评分在 `agents/risk.py`、`agents/value.py`，不要把等级写回定义里。
- 两个身份（陈工是工程师，李经理是经理）都是伙伴一侧的角色，看到的内容相同。线索池是还成立、没有任务的价值事态，不另外存表；转化和搁置只有经理能做，走 `services/tasks.py`，任务仍由 AICO 经网关推送。
- 每一步都写事件（`log_event`），时间线靠它追溯。
- 新增行为要有对应的验收项和测试。
