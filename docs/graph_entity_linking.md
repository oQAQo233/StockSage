# 新闻图谱与证券目录关联智能体

匹配完成后，可以直接使用新增的 `news-stocks` 按主题或文章检索股票，以及 `review-links` 查看待核对项。运行命令和结果含义见 [新闻搜股与关联检查](news_stock_discovery.md)。

本模块实现总体架构中 D「统一实体识别与关联」的一个可运行入口：读取 NewsKG 图谱、本地 Tushare 证券/公司/历史名称记录，产出带证据的公司—证券映射，供后续分析查询。默认规则模式离线运行；可选大模型对疑难候选提供复核建议。

实现位于 [entity_linking.py](../stocksage/knowledge_processing/entity_linking.py)，入口为 [research.py](../stocksage/research.py)。现有 [Tushare 采集器](../stocksage/tushare/collector.py)负责获取市场数据；关联任务读取已入库的记录，不会自行改用其他数据源或生成证券名称。

```mermaid
flowchart LR
    A[Tushare 证券、公司、历史名称] --> D[候选检索与实体消歧]
    B[NewsKG 实体、词义、关系与原文] --> D
    D --> E[已匹配身份与证据]
    D --> F[歧义与待核对候选]
    E --> G[按证券代码与截止时点查询]
    F --> G
```

## 输入与输出

- 图谱：`articles`、`triples`；可选 `entity_type`、`entity_merge`、`entity_sense`、`triple_sense`。SQLite 以只读方式打开，并在同一读事务中冻结表数据。
- 正文：指定目录下的 `<article_id>.md`。不跟随数据库里保存的任意文件路径；缺失正文会使匹配进入待核对。
- 目录：现有 `kb_records` 中 `security`、`company`、`alias` 三类记录，按目录截止时点取已观测版本。
- 关联粒度：**文章 + 实体名称 + 词义**。同一文章内、同一名称和词义的多个关系端点归为一项；不同文章分别判断。不会将一次成功匹配传播到所有同名实体。
- 输出：实体名称、文章、原始关系 ID/端点、公司 ID、证券代码、候选、匹配方法、目录观测来源、正文段落与字符位置、处理时间及可选模型建议。

公司 ID 沿用现有 `issuer:<ts_code>`，证券 ID 沿用 `security:<ts_code>`。这不是全球公司注册实体库；首版不合并跨市场上市主体。

| 状态 | 含义 | 后续使用 |
| --- | --- | --- |
| `matched` | 唯一目录精确名称/代码匹配，有原文提及，类型或词义支持公司解释 | 可按证券检索相关图谱声明；仍不是事实人工核验 |
| `ambiguous` | 对应多个目录主体 | 仅进入复核候选 |
| `needs_review` | 图谱别名、近似名称、法律后缀变化、未消歧词义、缺正文或日期等 | 仅进入复核候选 |
| `unmatched` | 本目录无可用候选，或未知类型无候选 | 不代表该公司未上市 |
| `non_company` | 已有类型/词义指向非公司对象 | 不作为发行主体绑定 |

历史名称按文章日期检查有效区间；日期缺失不能自动确认。当前证券简称和公司名称是目录快照，不具备完整历史名称有效区间，因此不能据此证明过去某日的公司名称。已知多义但未指定词义的实体进入复核，例如公司和水果两种含义的“苹果”。

图谱别名、去掉公司法律后缀、近似名称只用于找候选。子公司、品牌、股东、合作伙伴不因名称相近或存在关系而合并成上市发行主体。名称匹配本身仍可能出错，尤其是同名但未进入目录的公司；首版没有测得真实精确率或召回率。

## 合并读取 NewsKG 与 Schema.org 映射

`link-graph --remap` 接受同一批新闻的两个 SQLite 文件。源库和映射库均只读，程序不依赖上游 Python 包。未传该参数时仍按原始 NewsKG 处理。以下命令在 StockSage 根目录运行，需预先有证券目录。关联任务会在所选研究库中新增任务和证据；如在已有库的副本上实验，需通过全局参数 `--artifacts` 指向原库使用的证据根目录。恢复和查询时使用相同配置。

```powershell
$python = '.venv/Scripts/python.exe'
$research = @('-X','utf8','-m','stocksage.research','--database','data/knowledge_base/tushare.sqlite3')
$run = & $python @research link-graph knowlegde_merge/out/kg.sqlite3 --documents knowlegde_merge/data/md --remap knowlegde_merge/out/schema_remap/remap.sqlite3 --limit 10000 | ConvertFrom-Json
while ($run.status -eq 'partial' -and !$run.errors) {
    $previous = $run.processed
    $run = & $python @research resume-linking $run.id --limit 10000 | ConvertFrom-Json
    if ($run.processed -le $previous) { break }
}
if ($run.status -eq 'complete') {
    & $python @research link-coverage --run-id $run.id --out output/remap_linking/coverage.json
} else {
    $run
}
```

### 数据检查和身份规则

- 要求映射库结构版本为 2。按 triple_id 校对文章、原主语、谓词和宾语，检查所有端点标签、动作、属性值节点及派生边。缺项或结构冲突中止导入。允许已处理但未分类的实体和 other 关系。结构一致不能证明原模型语义正确。
- 关联快照保存实际使用的映射内容和版本，按内容识别任务。恢复不重读上游文件。原主体、宾语和义项保留在原位置。普通属性的规范方向位于 `remap.source/target`，不要再次反转。动作记录含动作 ID 和原两端角色，附加属性保留原名和值。
- Corporation、Organization 扩展近似名称检索范围。仅有类型或近似名称不会自动匹配。原图标为公司企业但新版主类型冲突、又无明确公司义项或证券代码支持时，将有候选的记录送审。非公司义项仍优先。未上市或未解析的对手方保留在三元组中。

### 如何读覆盖报告

`link-coverage` 只接受完整的映射批次，可用 `--as-of` 指定带时区的查询截止时刻。报告只统计当时可见的匹配和已观测行情，未调用模型。

| 字段 | 统计口径 |
|---|---|
| linking_run.counts | 每篇文章中的实体及义项决策数，同一家公司可出现多次 |
| counts.all、counts.direct | 全图及至少一端匹配证券的三元组，按 triple_id 去重。两端均匹配仍只算一条 |
| counts.direct_trade_predicates | 与证券直接关联的 TradeAction 原始谓词分布。采购、销售等不宜全部解释成投资 |
| counts.context_only_actions | 同一报道中两端都未匹配证券的动作，不能据此将动作归给文章提及的上市公司 |
| direct_claims | 原始三元组、两端类型、标准化映射及已匹配端点的证据、证券和义项 |
| windows | 每个文章 ID 与证券代码组合的锚点、可用日线数量和缺口 |
| counts.window_pairs、counts.action_window_pairs | 分别统计全部组合、直接关联动作的组合中具备基准价和至少 1、3、5 根响应日线的数量 |

文章和证券组合可能共享同一行情窗口，也可能是重复报道。报告供筛选候选使用，不能替代事件聚合、原文复核或独立样本计数。

## 使用

默认市场数据库为 `data/knowledge_base/tushare.sqlite3`。若使用其他数据库，`--database` 必须放在子命令前，并在运行、恢复、查询时保持一致。

```powershell
# 离线运行一批，最多处理 1000 个文章实体项。
.venv/Scripts/python.exe -X utf8 -m stocksage.research link-graph knowlegde_merge/out/kg.sqlite3 --documents knowlegde_merge/data/md

# 用返回的真实 id 替换 RUN_ID；继续同一冻结输入，每批最多 10000 项。
.venv/Scripts/python.exe -X utf8 -m stocksage.research resume-linking RUN_ID --limit 10000

# 查询股票的已匹配声明和待核对候选。
.venv/Scripts/python.exe -X utf8 -m stocksage.research graph-links 002594.SZ --start 2026-11-01 --end 2026-11-24 --limit 30
```

运行状态为 `queued`、`partial`、`complete` 或 `blocked_catalog`。`partial` 表示达到批量/时间预算或有模型错误，检查 `pending`、`errors` 后续跑；`complete` 只表示所有输入项已判定，不表示都匹配成功。`counts` 给出各状态数量。

同一图谱/正文/目录快照及规则或模型配置复用同一任务，不重复写结果。来源变化后再次执行 `link-graph` 会创建新任务；`resume-linking` 始终使用旧任务的冻结数据，不会偷偷换成更新后的图谱或目录。使用 [update-news](news_updates.md) 后默认取截止时点已发布的版本，首次发布前取最新普通关联任务。也可用 `--run-id` 固定一个任务。

### 目录缺失

没有证券目录时返回 `blocked_catalog`；仅有日线无法提供证券名称映射。补齐目录后重新执行 `link-graph`，而不是恢复空目录的旧任务。

可以使用原有 Tushare 完整采集流程取得证券目录、公司档案与历史名称，具体权限和命令见 [Tushare 使用说明](Tushare市场数据与知识库.md)。若账号只能采集日线，可使用原有的本地名称清单导入接口，清单必须写明真实来源：

```powershell
.venv/Scripts/python.exe -X utf8 -m stocksage.tushare import-securities path/to/actual_catalog.json
```

清单格式和限制见 [仅日线模式](daily_only_collection.md)。本地导入记录保留 `user_supplied_unverified`，不会变成供应商已核验记录。公司档案/历史名称为空时会另外报告缺口；有证券简称时可以先做有限匹配。

### 可选模型辅助

```powershell
.venv/Scripts/python.exe -X utf8 -m stocksage.research link-graph knowlegde_merge/out/kg.sqlite3 --documents knowlegde_merge/data/md --mode llm
```

需配置 `STOCKSAGE_LLM_BASE_URL`、`STOCKSAGE_LLM_MODEL`、相应认证，以及 `STOCKSAGE_LLM_JSON_OUTPUT=true`，复用现有共享模型客户端。只对有证据的歧义/待核对项调用模型；每批受时间与 token 预算约束。

模型只能从给定公司 ID 中选择，返回 `same_entity`、`related_entity` 或 `unknown`，并引用给定原文中的字面片段。建议保存在 `model_recommendation`，**不会自动将待核对结果升级为 `matched`**。编造 ID、伪造引用、模型不可用等错误使该项保持待处理，错误类型写入任务，不回退为成功。恢复模型任务须使用同一端点和模型。

本阶段没有人工审核提交界面，也没有自动采信模型建议的开关；复核结果是供下一阶段消歧完善使用的材料。

## 与分析层衔接

Python 接口：

```python
from stocksage.foundation import AppConfig, Repository
from stocksage.knowledge_processing.entity_linking import LinkingAgent, linked_graph

repo = Repository(AppConfig.from_env())
agent = LinkingAgent(repo)
run = agent.start("knowlegde_merge/out/kg.sqlite3", documents="knowlegde_merge/data/md")
run = agent.run(run["id"], limit=1000)
result = linked_graph(repo, "002594.SZ", repo.time(), run_id=run["id"])
```

[研究工具注册表](../stocksage/agent_app/tools.py)新增 `get_linked_graph`，固定使用当前会话的证券、日期范围和截止时点，不能通过工具参数任意切换数据库路径或证券。可将返回结果与同一证券、截止时点的 `get_market_context` 联用。

这里只做身份关联和查询，原始图谱关系仍是新闻来源的声明。它不会自动把“拟合作”改成“已签约”，也不会直接把这些关系加入预测特征、现有报告快照或旧网页。后续事件归并、状态确认、特征评估应消费这些映射并继续保留证据。

新表 `ss_link_runs`、`ss_entity_links` 追加在现有市场数据库；输入快照和被引用正文按 SHA256 存储。匹配项只有在实际处理时间以及正文可用时间不晚于查询截止时点时可见，今天补做的匹配不会倒填进历史回测。查询不会泄露在截止时点之后才完成的任务状态。

## 验证与本机运行

[验收测试](../validation/test_entity_linking.py)使用独立临时数据库、虚构证券和冻结模型响应，覆盖精确匹配、证据坐标、同名冲突、历史名称、词义歧义、子公司/别名、缺失正文、重复文章、断点恢复、输入篡改、时点隔离、模型输出校验及 CLI/研究工具接入。没有调用真实模型服务。

```powershell
.venv/Scripts/python.exe -X utf8 -m unittest validation.test_entity_linking -v
.venv/Scripts/python.exe -X utf8 -m validation.run_all --result output/entity_linking_20261124/regression.json
```

2026-11-24 对当前真实图谱执行了规则模式入口：去掉被标记为重复的文章后形成 **14,262 个文章实体/词义项**，不是 14,262 条公司关系。实际本地市场库的证券目录、公司档案和历史名称均为空，任务如实返回 `blocked_catalog`，尚未产生真实证券绑定。没有用测试数据或模型生成名称补齐真实市场库。任务 ID：`c1ddff2b33d1aa1cb64efe7d9887b3e0ef6ba9e4c438ad93b30b267b9192a9f3`。
