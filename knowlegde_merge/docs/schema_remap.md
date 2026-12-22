# Schema.org 重映射程序（`newskg.remap`）

本程序把既有知识图谱里的**节点和三元组**重新标到 Schema.org 概念上。它不重新
运行 KGGen，不调用原 `entity_type` / `rel_family` 作映射，也不修改原
`out/kg.sqlite3`；所有结果写到独立目录，默认 `out/schema_remap/`。

## 1. 新词表

实体类（21 个，全部是 Schema.org 类）：

`Person`、`Organization`、`Corporation`、`GovernmentOrganization`、
`EducationalOrganization`、`NewsMediaOrganization`、`Project`、`ResearchProject`、
`Place`、`AdministrativeArea`、`CivicStructure`、`Product`、`ProductModel`、
`SoftwareApplication`、`Service`、`FinancialProduct`、`CreativeWork`、`Legislation`、
`Event`、`DefinedTerm`、`QuantitativeValue`。

静态关系（14 个 Schema.org 属性）：

`worksFor`、`memberOf`、`parentOrganization`、`owns`、`hasPart`、`location`、
`knowsAbout`、`about`、`mentions`、`creator`、`publisher`、`manufacturer`、
`provider`、`isBasedOn`。

动作关系（12 个 Schema.org Action 类）：

`CreateAction`、`UseAction`、`TradeAction`、`InteractAction`、`OrganizeAction`、
`JoinAction`、`CommunicateAction`、`ReplaceAction`、`UpdateAction`、
`AssessAction`、`ControlAction`，以及通用上位 `Action`。

动作关系的边会转成动作节点，动作节点再通过 Schema.org 角色属性
`agent` / `participant` / `object` / `result` / `provider` 连接原三元组的两端。
原谓词保存在动作节点的 `name` 中。时间、别名、参数、数字等写入
`attribute` 处置；别名等建议属性为 `alternateName`、`sameAs`、`startTime`、
`endTime`、`datePublished`、`PropertyValue`；无法解释或无效的旧三元组记为
`other`，不进入新关系边。

## 2. 环境与配置

程序使用 OpenCode Go 的 OpenAI 兼容端点。把以下变量放进本地 `.env`（`.env`
已被 `.gitignore` 忽略；不要把 key 提交到仓库）：

```dotenv
NEWSKG_REMAP_BASE_URL=https://opencode.ai/inference/go/openai/v1
NEWSKG_REMAP_API_KEY=你的key
NEWSKG_REMAP_MODEL=iceman-contributor-free
NEWSKG_REMAP_TIMEOUT=300
NEWSKG_REMAP_MAX_TOKENS=12000
```

`iceman-contributor-free` 是查询 Go `/models` 时返回的免费模型之一（费用为
0）；它可能随时调整或带有数据训练条款，正式使用前请确认套餐当前模型与隐私
政策，或改用 `NEWSKG_REMAP_MODEL` 指向其他可用模型。模型名、基址也可以分别用
`--model` 临时覆盖。Windows 上脚本默认通过系统 `curl.exe` 发请求（本机 Python
OpenSSL 对 OpenCode 端点握手失败）；API key 仅写入临时 header 文件，不出现在
命令行参数中。不同平台可用 `--workers` 控制并发；若遇限流，降低 `--workers` 或
稍后重跑，缓存和已写入项会保留。

需要 Python 3.10+，运行环境只依赖原项目已有的 `requests`（Windows 路径下实际
使用系统 curl）。

## 3. 运行

在项目根目录：

```powershell
$env:PYTHONPATH="src"

# 1) 初始化输出库（只读输入，复制 source_triples 供重建边）
.\.venv\Scripts\python.exe -m newskg.remap.cli init

# 2) 先给节点重新选 Schema.org 实体类
.\.venv\Scripts\python.exe -m newskg.remap.cli run --stage entities --entity-batch 24 --workers 4

# 3) 再给三元组选静态属性 / Action 类 / 属性项 / other
.\.venv\Scripts\python.exe -m newskg.remap.cli run --stage relations --relation-batch 16 --workers 4

# 或者顺序跑两个阶段
.\.venv\Scripts\python.exe -m newskg.remap.cli run --stage all

# 查看统计、导出 CSV 和 report.md
.\.venv\Scripts\python.exe -m newskg.remap.cli stats
.\.venv\Scripts\python.exe -m newskg.remap.cli export
```

试跑时用 `--limit 20`；改词表/提示词后可 `--force` 重新覆盖已写结果（相同提示词
仍命中 `llm_cache`）。默认 `--rounds 2`：一次响应里缺失或不合法的条目会重新
组批再问一次，最终仍缺的记为未完成，之后再次运行会继续补。`--input` 和
`--out-dir` 可换输入库和输出目录。

## 4. 程序做了什么

1. **读源数据**：从 `triples` 收集所有唯一主语/宾语作为节点，不读旧
   `entity_type` / `rel_family`；为每个节点取原文中出现的句子和邻接三元组、
   为每条三元组取包含两端或分别包含两端的原文句子。
2. **实体重标**：把节点名称与上下文、Schema.org 类定义交给模型，返回主类
   （或 `null` 表示不硬标）、可选额外类、置信度和原文引句。程序严格校验类名；
   无合适类的节点保持未标注，不设“其他”类。
3. **关系重标**：把三元组两端的新实体类、原文句子、谓词交给模型，让它选择
   `state`（14 个 Schema.org 静态属性，含方向 `rev`）、`action`（12 个 Schema.org
   Action 类及端点角色）、`attribute`（7 种属性位）或 `other`。模型不能输出
   词表外类名；无效条目不算完成，进入下一轮或下次继续。
4. **重建边和节点**：程序只按规范方向/角色从通过校验的结果生成
   `action_nodes` 与 `relation_edges`；不改原三元组。
5. **缓存与审计**：每次 HTTP 响应的 prompt/模型/原文进入 `llm_cache`；调用
   记录、失败记录、上下文、模型引句、置信度都在输出库里。

每个阶段都支持断点续跑；已完成的节点/三元组会跳过。同一输入、同一提示词和
模型下，重复执行不会重复请求模型。

## 5. 产物

输出目录默认 `out/schema_remap/`：

| 文件/表 | 内容 |
|---|---|
| `remap.sqlite3` | 主输出库：`entity_remap`、`triple_remap`、`action_nodes`、`relation_edges`、`llm_cache`、`llm_calls`、`remap_failures`、`source_triples` |
| `entity_remap.csv` | 节点 → Schema.org 主类/额外类、置信度、引句、上下文 |
| `triple_remap.csv` | 原三元组 + 处置、关系属性/Action/属性类、方向或角色、动作节点、证据 |
| `action_nodes.csv` | 每个动作节点的类型、原谓词、原三元组、文章 |
| `relation_edges.csv` | 新图谱的边：静态边 `subject-predicate-object`，以及动作节点到角色的边 |
| `report.md` | 类型/处置/动作类分布与运行信息 |

原 `out/kg.sqlite3` 不被修改；输出库可独立查询。相对旧库，`triple_remap`
保留每条旧三元组的 `triple_id`，每条新边都可按 `triple_id`/`action_id` 回到原
文章与原文证据。

## 6. 测试

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_remap.py" -v
```

测试覆盖模型输出校验、方向、Action 角色和派生边重建。
