# StockSage 三层研究应用

首版提供本地 Python/CLI 闭环。指定带交易所的证券代码与日期区间，先查询已有数据，按需提交采集和知识加工任务，任务结束后生成带证据的报告。默认 `local` 是明确标识的确定性单智能体策略；`model` 模式由配置的模型选择原生工具调用。模型模式失败不会自动切换策略或服务商。

## 分层与存储

| 阶段 | 实现 | 责任 |
| --- | --- | --- |
| P1 | [domain](../stocksage/domain/__init__.py)、[config](../stocksage/foundation/config.py)、[repositories](../stocksage/foundation/repositories.py) | 共享契约、时区、统一证券/发行主体 ID、追加迁移、原文版本与证据 |
| P2 | [acquisition](../stocksage/foundation/acquisition.py)、[jobs](../stocksage/foundation/jobs.py)、[snapshots](../stocksage/foundation/snapshots.py) | 适配现有 Tushare/新闻能力，本地任务与检查点，不可变数据集 |
| P3/P4 | [knowledge_processing](../stocksage/knowledge_processing/__init__.py)、[llm](../stocksage/llm/__init__.py) | 消歧、保守事件候选、校验、归并/更新/冲突、模型缓存与版本 |
| P5 | [agent_app](../stocksage/agent_app/runtime.py) | 受控工具、单智能体、会话恢复、引用和行情计算校验 |
| P6 | [research CLI](../stocksage/research.py)、[协议演示](../stocksage/research_demo.py)、[验收测试](../validation/test_research_architecture.py) | 使用入口、冻结样本验收与旧入口回归 |

默认数据库沿用 `data/knowledge_base/tushare.sqlite3`，原 `kb_*` 表保留，新增 `ss_*` 表。没有复制第二份市场数据，没有调用演示快照的清表/重写函数。新应用与旧 demo 存储独立。

`security:000001.SZ` 与 `issuer:000001.SZ` 沿用既有市场层 ID。公司统一社会信用代码另存；不会仅凭简称把多家主体合并。前十大股东仍只是报告快照，不推断控制或供应链关系。

原始 JSON/HTML/Markdown 与转换正文按 SHA256 保存为内容寻址 blob，数据库引用具体版本。相同请求/文档/加工配置重放不重复写入，修改内容生成新版本。文档的业务日期、披露时点、真实观测时点、转换/知识加工时点分别保留；事件和实体关联还有各自加工版本。

## 直接运行

```powershell
.venv/Scripts/python.exe -m stocksage.research --help
.venv/Scripts/python.exe -m stocksage.research config-status
.venv/Scripts/python.exe -m stocksage.research demo --output output/research_acceptance
```

演示含固定虚构行情、12 篇虚构新闻及固定模型响应。Tushare 协议适配和共享模型客户端均通过本地 HTTP；模型选择工具、任务暂停、worker 加工、重建应用后恢复会话、生成报告、快照与历史隔离均实际执行。它不调用真实服务，也不代表模型抽取质量。

配置真实 Tushare 凭据后，可明确启用行情采集：

只有 120 积分时，使用 `--market --market-mode daily-only`；该模式仅请求日线，可配合本地名称清单做新闻关联。参见[仅日线模式使用说明](daily_only_collection.md)，包括直接采集、清单格式、研究命令与恢复边界。

```powershell
.venv/Scripts/python.exe -m stocksage.research --market research 000001.SZ --start 2026-11-16 --end 2026-11-17 --run-jobs
```

不加 `--market` 只读取已有行情；缺失能力会进入覆盖缺口。安装原新闻可选依赖后，用 `--news-source cn-finance` 启用现有财经新闻源。默认新闻适配器声明为相对当前时间、最多两天的发现窗口，不承诺完整性、精确日期或任意历史检索。历史请求超出能力时直接返回缺口，绝不代入当前新闻。

要启用模型决策，设置现有 `NEWSKG_LLM_BASE_URL`、`NEWSKG_LLM_MODEL`、`NEWSKG_LLM_API_KEY`（也支持对应 `STOCKSAGE_LLM_*` 覆盖），明确声明 `STOCKSAGE_LLM_TOOL_CALLING=true`，再选 `research ... --mode model`。抽取使用模型时另加全局 `--backend llm`，并声明 `STOCKSAGE_LLM_JSON_OUTPUT=true`。本机 HTTP 兼容端点可无密钥，远程须 HTTPS 与认证。能力来自显式配置，不会偷偷探测或切换付费服务。

模型客户端统一认证、超时、有限重试、结构校验、调用记录和缓存。401/402/403 以及无效 JSON 不重试、不当作空成功；瞬时网络、429/部分 5xx 才有限重试。缓存包含端点、模型、文档哈希、完整提示、提示版本与 schema 版本。日志只记错误类型/HTTP 状态，不记录认证或服务端错误正文。

## 工具调用兼容性

模型单次响应可包含多个原生 `tool_calls`。运行器保存整批响应，每个步骤只执行一个工具并分别计入轮次；重启后继续待执行队列，不重复请求模型。遇到准备任务时暂停，worker 完成后先补齐同批工具响应再继续模型对话。未知工具和非法参数仍受注册器约束；普通文本不会被解析成工具调用。API 日志中的 `success` 表示模型响应已收到，研究会话状态还包含工具与业务校验结果，二者应分别检查。

## 历史文档导入

准备 JSON 数组，例如下列**虚构**文档（证券关联要求数据库已有对应目录）：

```json
[
  {
    "source": "fictional-archive",
    "url": "fixture://archive/one",
    "title": "虚构回购样本",
    "body": "测试甲拟回购100万元。",
    "raw": "测试甲拟回购100万元。",
    "disclosed_at": "2026-01-02T09:00:00+08:00"
  }
]
```

```powershell
.venv/Scripts/python.exe -m stocksage.research import-documents documents.json
.venv/Scripts/python.exe -m stocksage.research research 000001.SZ --start 2026-01-02 --end 2026-01-05 --run-jobs
```

`raw` 可为原始 HTML 字符串，`body` 是对应正文或 Markdown；两者分别哈希。正文允许尚未关联证券，业务时间/披露时间可未知。导入者不能指定 `observed_at` 或 `processed_at`，它们取实际执行时间。新来源可通过 `NewsAdapter` 注入 `Source.discover`、抓正文与转换函数，并显式声明 `SourceCapabilities`；已知冻结档案可声明历史能力，网络滚动源不会自动获得此能力。

## 时点语义

`--start/--end` 定义业务研究区间，新闻窗口按规范化 UTC 披露日期筛选；它们不等于“当时已经知道”。`--as-of` 必须包含时区，例如 `2026-11-17T18:00:00+08:00`。省略时，报告在准备结束后使用真实当前时点；显式传入则绝不向后移动截止时间。

今天导入的旧新闻与行情不会进入过去已知视图；较晚消歧、关联或修订也不会回填早期。披露时间未知不会被填成抓取时间，报告保留缺口。正文证据定位使用版本 ID、从 1 开始的非空行段落号、从 0 开始且右端不含的字符范围与逐字引用。首版无 PDF 页映射，带页码的引用会被拒绝，不能伪造页码。

`--availability disclosed_assumption` 显式启用原市场层的披露日上界回顾假设（日期精度按次日零点保守处理），不证明历史首次可得。新文档加工和知识关联的真实时间过滤仍然生效；因此该假设不会让今天的新闻加工结果出现在过去。

## 任务、预算与恢复

### Windows PowerShell 的 JSON 管道

命令行标准输出使用 ASCII 安全的 JSON（中文编码为 `\uXXXX`），可直接通过 `ConvertFrom-Json` 还原中文。这样避免 Windows PowerShell 5.1 按 CP936 解码 Python UTF-8 输出时出现乱码及“传入的对象无效，应为 ':' 或 '}'”。导出的报告和 JSON 文件仍采用 UTF-8，读取文件时应使用 `Get-Content -Raw -Encoding UTF8`。

如果报错发生在 `ConvertFrom-Json`，研究可能已经成功并保存。先用原会话 ID 读取结果，无需再次执行 `research` 或调用模型：

```powershell
$session = .venv/Scripts/python.exe -X utf8 -m stocksage.research session SESSION_ID | ConvertFrom-Json
$session.status
Get-Content -LiteralPath $session.artifacts.markdown -Raw -Encoding UTF8
```

这里的 `SESSION_ID` 必须替换成上次输出中的真实会话 `id`。`success` 表示报告已生成；仍应检查 `$session.report.coverage` 与 `$session.report.gaps`，数据准备任务可以是 `partial`。

```powershell
.venv/Scripts/python.exe -m stocksage.research --market prepare 000001.SZ --start 2026-01-02 --end 2026-01-05
.venv/Scripts/python.exe -m stocksage.research jobs --limit 10
.venv/Scripts/python.exe -m stocksage.research job JOB_ID
.venv/Scripts/python.exe -m stocksage.research --market run-job JOB_ID
.venv/Scripts/python.exe -m stocksage.research worker
.venv/Scripts/python.exe -m stocksage.research resume SESSION_ID
.venv/Scripts/python.exe -m stocksage.research retry-session SESSION_ID
```

所有进程必须使用相同数据库、artifact 根目录和后端配置。用 `--database` / `--artifacts` 或环境变量配置，不通过模型工具传递文件路径或凭据。任务返回 `job_id`，状态为 queued→running→success/partial/failed。工具看到 pending 后暂停会话，等待期间不调用模型、不消耗轮次。

上述 `JOB_ID`、`SESSION_ID` 是占位符，执行前必须替换成真实值。`job` 使用 `prepare/research` 返回的 `job_id`，不能使用研究会话的 `id` 或市场采集的 `run_id`。忘记 ID 时先运行 `jobs`，它显示当前数据库绝对路径以及最近任务的 ID、状态、证券和日期。若创建任务时指定了其他数据库，查询时也要在子命令前加相同的 `--database`。找不到任务会给出提示并以退出码 2 结束；查询错误数据库路径不会创建新空库。

本地 worker 用 SQLite 原子领取，不引入分布式组件。只重试失败/部分完成组件，成功请求复用现有原始缓存。采集重试会使知识检查点失效，从而纳入新数据；已经成功的逐文档加工仍保持幂等。冻结待处理文档清单、成功知识 ID 和余下文档均持久保存，单次达到文档上限后 `run-job` 可继续下一批。失败文档保留在清单中，返回错误类型和缺口。

进程意外中断后，先确认旧 worker 已停止，再运行 `recover-job JOB_ID`，将 running 改回 queued，随后 `run-job`。不会自动抢占仍在运行的任务。模型或工具失败会话可显式 `retry-session`；轮次/用量保留，预算不足须调整应用配置或创建新会话。

默认上限：20 工具轮次、每个 worker 加工批次/报告最多 30 文档或事件、单正文 12000 字符、每次模型循环或加工批次 20000 保守预算单位、120 秒主动执行时间。等待 worker 的时长不计入模型主动时间。预算可用 `STOCKSAGE_MAX_ROUNDS/MAX_DOCUMENTS/MAX_CHARS/MAX_USAGE_TOKENS/MAX_SECONDS` 或 `AppConfig` 配置。预算单位按请求 UTF-8 字节数加最大输出 token 预留，覆盖重试；它是保守限额，不是账单或精确 tokenizer 统计。模型输出长度另由配置的 `max_tokens` 控制。

市场适配器保留原 collector 自身的分页、超时、限速和接口范围边界，市场大任务按其原子任务检查点及缓存恢复；应用的主动时间限额在组件边界检查，不强行杀死正在提交数据库的 collector。

## 事件、归并与报告

事件类型覆盖业绩、合同、合作、投资、回购、分红、停牌与复牌。状态区分 unknown/planned/approved/implementing/completed/denied/terminated。规则和 LLM 都经过同一严格校验：句首明确且唯一的证券主体、逐字证据、合法日期、原文金额片段、可支持的事件类型/状态。跨分句归属、混合完成/计划、未完成、拟终止等保留未知或拒绝候选。此规则有意偏保守，不是完整中文语义理解。

文章精确重复/转载单独记录，不因为两家主体共现就建立关系。合同/项目编号作为同事件归并的明确锚点；没有锚点保持独立，避免仅凭同类事件强行合并。后续披露的状态变化形成更新，否认或金额冲突保留冲突，旧证据不删除。处理顺序不确定、缺披露时间时也不会静默覆盖。关系是带状态的原文主张，不能把否认/计划关系当成已发生事实。

报告分别列出覆盖/截止时间、有证据的来源主张、事件与关系、程序计算行情、分析判断、不确定与缺失。来源主张注明 `source_claim_not_human_verified`，没有“启发置信度等于真实概率”的字段。行情按未复权收盘价计算区间变化，给出公式和原始 observation ID，不冒充总回报。生成后再次检查原文、快照、事件、价格数值与引用。报告/快照文件按内容哈希命名，复跑不会覆盖旧证据。

## Python 批量接入

```python
from stocksage.domain import DataScope, now
from stocksage.foundation import AppConfig
from stocksage.agent_app import application

app = application(AppConfig.from_env(), market_enabled=True, backend="rule")
scope = DataScope(("000001.SZ", "600000.SH"), "2026-01-02", "2026-01-05", now())
job = app.jobs.submit(scope)          # 多证券批量复用同一基础层
result = app.jobs.run(job["id"])     # partial 的缺口必须保留

session = app.create("000001.SZ", "2026-01-02", "2026-01-05")
state = app.run(session["id"])
if state["status"] == "waiting":
    app.jobs.run(state["job_id"])
    state = app.run(session["id"])
```

`ResearchRuntime.step()`、`ToolRegistry.schemas/execute()`、注入式 `ModelClient`/`NewsAdapter` 是框架适配边界。批量任务最多 100 证券、3661 个自然日；新闻批量查询依赖来源语法，不承诺全证券覆盖，必要时按证券分别提交。首版只针对一个明确证券生成一份研究报告。

## 验收与质量边界

```powershell
.venv/Scripts/python.exe -m validation.run_all --result output/research_acceptance/regression.json
```

新测试放在可审阅的 `validation` 中，因为项目现有忽略规则排除了整个 `tests`；旧测试仍从原目录执行。原 demo、新闻和 Tushare 的 60 项本地测试仍纳入统一 runner。

协议测试与冻结模拟输出只证明工程闭环；真实抽取质量需要独立人工标注与真实服务验证。预测器保持独立实验，本次未改预测逻辑，也未声称图谱提高预测效果。
