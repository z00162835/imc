# IMC 原型

设备管理云的原型：一个语义世界，八个 Agent。巡检、安全、故障、知识构建、风险、价值负责发现、评估、执行和复评；分析 Agent 按租户模板生成 PDF 报告；AICO 调度、归并、推送，并回答问题。这些步骤都是确定的。只有和 AICO 的对话可以接大模型，不接也能用。

设计文档：[docs/superpowers/specs/2026-11-15-imc-prototype-design.md](docs/superpowers/specs/2026-11-15-imc-prototype-design.md)（规格第 33 版）。给编码 Agent 的约定在 [AGENTS.md](AGENTS.md)。

## 概览

- **语义世界**：客户、租户、站点、设备、链路是事实。事态是一条预制定义在设备或站点上成立的证据。任务由事态归并，主体是站点（点状）或租户（模式）。种子：BIT公司 8 站、49 台、13 条事态、6 条任务、1 条线索；Joy公司 8 站、62 台、8 条事态、5 条任务、1 条线索。
- **人在回路**：待处理 → 处理中 → 已完成。工程师接手后审核；模式任务按站点分批。低分机会进线索池，经理转化或搁置。每一步都写事件。
- **七个入口**：Kanban、风险、价值、租户、站点、设备、Agent。除 Kanban 外都是主体、相关信息、建议三块。
- **AICO**：只回答问题、调整关注点，不改任务和网络事实。说出已有对象的名字会打开它；说「换成」会被拒绝。句首 `/report`，或句子里有「报告」，交给分析 Agent 生成 PDF。

三条不变量：

1. 界面不存业务数据。事态每次按当前事实拼出。
2. 改网络事实只有 `Gateway.apply_action`，且只在任务处理中、有人审核通过、调用者是发现者时放行。报告、模板和定时任务不是网络事实，走分析 Agent 的网关方法。
3. 对话只写轮次。世界句按当前事实重算；概念句留下，读取时不再调模型。事实变了会标「事实已变化」。

技术栈：后端 Python 3.12、FastAPI、SQLAlchemy、SQLite、fpdf2；前端 Vue 3、TypeScript、Vite、Pinia、Element Plus、Vue Flow。

```
backend/app/world/        语义世界：表、种子、只读视图、工具网关
backend/app/definitions/  风险和价值的定义、定级和评分、术语表
backend/app/agents/       八个成员。aico.yaml 只留路由和措辞，技能在 skills/
backend/app/services/     权限、任务流转、Kanban、事态拼装
backend/app/demo/         模拟事件
backend/app/api/          HTTP 接口
backend/tests/            按 SPEC 第 13 节写的测试
frontend/src/             四种界面、组件和状态
docs/superpowers/specs/   设计文档
```

## 启动

需要 [uv](https://docs.astral.sh/uv/) 和 Node 22.12 以上。首次运行 uv 会下载 Python 3.12。

```bash
# 终端一：后端
cd backend
uv sync
uv run uvicorn app.main:create_app --factory --port 8010

# 终端二：前端
cd frontend
npm install
npm run dev
```

打开 <http://localhost:5173>。`/api` 代理到 8010。

### 给 AICO 接大模型（可选）

不配置时按规则匹配，用模板文字回答。配置后，模型负责理解问法和组织语言，事实和数字仍由后端给。使用 Anthropic 兼容的官方 SDK，在启动后端的终端里设环境变量。`IMC_LLM_BASE_URL` 是服务根地址，SDK 会接上 `/v1/messages`。

```bash
export IMC_LLM_BASE_URL=https://api.anthropic.com   # 换成兼容该 SDK 的服务根地址
export IMC_LLM_API_KEY=...                           # 只放环境变量，不要提交
export IMC_LLM_MODEL=...
export IMC_LLM_TIMEOUT=20                            # 可选，单次调用超时秒数，默认 20
uv run uvicorn app.main:create_app --factory --port 8010
```

前三个缺一个就不接模型。标题旁显示模型名，未配置时显示「未接模型」。配置后，手打的、规则还没精确对上的话，先按当前事态改写成明确的问句，再回答。理解失败时这一轮标「规则匹配」；措辞对不上材料时标「模板回答」。对话循环在 `backend/app/agents/aico.yaml`，技能在 `backend/app/agents/skills/`。

## 和 AICO 对话

顶部是输入条。浮层点外侧或按 `Esc` 收起。改了页面的回答下面有「查看事态 ›」，看板上是「查看高亮 ›」。对话标题跟着当前焦点走：看板上问过先做什么，标题是「先处理 · 任务名」，接着问「怎么处理」会打开排在最前的那张卡片。没有接模型时用这句标题；接了模型时，只有在问原因、后果或处置时才总结一句，对不上材料就退回这句。接了模型时，像「固件是什么意思」这种规则对不上的话，会先说明这个词，再按当前页回答后果。

- 问当前页，例如「为什么是高风险」「BIA 是什么」。说明、高亮和建议跟着这个问题改。问「你是谁」或「AICO是什么意思」时，回答 AICO 自己是谁，当前任务的焦点不变。
- 直接说已有对象的名字会打开它。说「换成上海站点」会被拒绝。
- 业务领域以外，例如「给出华为公司的分析」，留在当前页，并给出可以改问的句子。看板上问「使用默认密码的风险是什么」，按已有定义说明，并写上当前还有多少台设备、多少条未完成任务。天气这类问题仍拒答。
- 报告有三种说法。句子里有「报告」，例如「给 Joy公司 出一份报告」。或者句首写 `report`、`/report`。先输入 `/` 时，列表里可以选 `report`，输入框变成 `/report `。`report 南京站点` 先读取所属租户的模板（还没另存时就是系统默认模板），再生成该站点的 PDF。回答下面有「查看报告 ›」，点进去打开这份 PDF。从左栏进入 Agent，选中分析 Agent，相关信息的「报告」里是同一份，点开也是这一处。
- `/report Joy公司` 打开该租户并生成 PDF，回答下面同样可以进入这份报告。在设备、站点或租户页只写 `/report`，给当前对象生成，不跳转。看板上只写 `/report`，会请你选一个租户。
- 配置了模型时，`/report` 进入报告循环：先读取该租户的模板和当前事实，再由模型按模板写成正文，保存为 PDF 后可以下载。正文里出现材料没有的数字，或没有配置模型时，改为按模板直接填值，同样可以下载。
- `/report 历史` 打开分析 Agent 里已有的报告，不新生成。`/report 定时` 不创建任务。历史、模板和定时在分析 Agent 上设置。
- `/lookup` 这类词不是内置技能，不会生成报告。

## 演示

1. **Kanban**：四组指标都能点。在管范围是 BIT公司 和超市集团 Joy公司。点「上联冗余失效」进入风险世界。
2. **审核**：接手后可退回，原因记在建议里。再审核通过：故障 Agent 执行，知识构建 Agent 更新事实，风险 Agent 复评。高风险少一条。
3. **分批**：进入「固件低于基线」。接手后默认勾着广州、杭州、武汉，通过只执行这一批，任务留在处理中。
4. **价值和线索**：接手「Wi-Fi 6 改造机会」，看商机得分，采纳或不采纳。广州站点的 C 级机会在线索池。切到「李经理」才能转化或搁置；陈工只能看。
5. **AICO**：按上一节问当前页、打开已有对象，或用 `/report Joy公司` 生成报告。
6. **顶栏**：模拟事件会推送新任务。「上海站点 SW-ACC-31 被恢复出厂设置」把默认口令并成模式任务；「武汉站点 AP-71-01 …」把 Wi-Fi 6 机会升成 A 级。陈工是工程师，李经理是经理，都是伙伴「岭南智网」的人，看到的内容相同，对话分开。重置演示回到种子。

## 测试

```bash
cd backend && uv run pytest                              # SPEC 第 13 节；不联网，不需要模型
cd backend && uv run python -m eval.replay               # 模型路径的固定例句；没配模型就退出，不读例句
cd backend && uv run python ../test/llm_api.py           # 真实调用模型；密钥只从环境变量读
cd frontend && npm run build                             # 类型检查和打包
cd frontend && node --experimental-strip-types --test *.test.ts
```
