# Schema.org 重映射程序（`newskg.remap`）

本程序把既有知识图谱里的**节点和三元组**重新标到 Schema.org 概念上。输出只使用
Schema.org 的类、Property 与 Action 类，不设本地自造的属性或关系类别。它不重新
运行 KGGen，不调用原 `entity_type` / `rel_family` 作映射，也不修改原
`out/kg.sqlite3`；所有结果写到独立目录，默认 `out/schema_remap/`。

## 1. 新词表

实体类（21 个，全部是 Schema.org 类）：

`Person`、`Organization`、`Corporation`、`GovernmentOrganization`、
`EducationalOrganization`、`NewsMediaOrganization`、`Project`、`ResearchProject`、
`Place`、`AdministrativeArea`、`CivicStructure`、`Product`、`ProductModel`、
`SoftwareApplication`、`Service`、`FinancialProduct`、`CreativeWork`、`Legislation`、
`Event`、`DefinedTerm`、`QuantitativeValue`。

Schema.org Property（20 个，统一词表；schema.org 不区分“数据属性”和“对象关系”，
它们都是 Property）：

- 方向性二元关系（14 个）：`worksFor`、`memberOf`、`parentOrganization`、`owns`、
  `hasPart`、`location`、`knowsAbout`、`about`、`mentions`、`creator`、`publisher`、
  `manufacturer`、`provider`、`isBasedOn`。原三元组方向与规范方向相反时由模型给出
  `rev=true`，程序交换 subject/object。
- 取值型属性（5 个）：`alternateName`（别名/简称/英文名等）、`sameAs`（同一实体
  的不同标识）、`startTime`、`endTime`、`datePublished`。直接生成主体→值的边，
  不做反向。
- 附加属性（1 个）：`additionalProperty`。用于规格、参数、数值、金额、比例、状态
  等“属性名→值”。它指向一个由程序生成的 Schema.org `PropertyValue` 节点：
  节点类型为 `https://schema.org/PropertyValue`（这是 Class，不是 Property），
  节点的 `name` 保存旧谓词，`value` 保存原宾语；同时生成三条边：
  主语 —`additionalProperty`→ PropertyValue 节点、节点 —`name`→ 旧谓词、
  节点 —`value`→ 原宾语。

动作关系（12 个 Schema.org Action 类）：

`CreateAction`、`UseAction`、`TradeAction`、`InteractAction`、`OrganizeAction`、
`JoinAction`、`CommunicateAction`、`ReplaceAction`、`UpdateAction`、
`AssessAction`、`ControlAction`，以及通用上位 `Action`。

动作关系的边会转成动作节点，动作节点再通过 Schema.org 角色属性
`agent` / `participant` / `object` / `result` / `provider` 连接原三元组的两端。
原谓词保存在动作节点的 `name` 中。

无法解释、无效、噪声或泛泛相关的旧三元组记为 `other`。`other` 只是未映射项的
内部记录，不生成边，也不是 Schema.org 类；有效但无法归入上述 20 个 Property 的
旧三元组留在 `other`，不硬造属性。

> 旧版 v1 曾把 `attribute`（属性/限定）单列为第四种处置，并把 `PropertyValue`
> 当作属性名放进同一张表。这违反“全用 Schema.org”的约束。v2 已删掉 `attribute`
> 处置、`attribute_class/attribute_uri` 字段和本地 `other` 属性类；已有 v1 输出库
> 在打开时自动迁移（`state`→`property`，并保留原 `reverse` 方向；`attribute` 中 5 个取值型属性→`property`；
> `PropertyValue`→`additionalProperty` 并生成 PropertyValue 节点；`attribute` 中的
> `other`→`other`），不重新调用模型。新提示词版本为 `schema-remap-v2`，只在今后
> 继续请求或 `--force` 重跑时使用。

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

# 3) 再给三元组选 Schema.org Property / Action 类 / other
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
   `property`（20 个 Schema.org Property 之一，含方向 `rev`）、`action`（12 个
   Schema.org Action 类及端点角色）或 `other`。模型不能输出词表外类名；无效条目
   不算完成，进入下一轮或下次继续。
4. **重建边和节点**：`property` 直接按规范方向/角色从通过校验的结果生成
   `relation_edges`（边类型 `property`）；`additionalProperty` 生成
   `property_value_nodes` 与三条 `property_value` / `property_value_field` 边；
   `action` 生成 `action_nodes` 与 `action_role` 边；`other` 不生成边。
   原三元组不改。
5. **缓存与审计**：每次 HTTP 响应的 prompt/模型/原文进入 `llm_cache`；调用
   记录、失败记录、上下文、模型引句、置信度都在输出库里。

每个阶段都支持断点续跑；已完成的节点/三元组会跳过。同一输入、同一提示词和
模型下，重复执行不会重复请求模型。

## 5. 产物

输出目录默认 `out/schema_remap/`：

| 文件/表 | 内容 |
|---|---|
| `remap.sqlite3` | 主输出库：`entity_remap`、`triple_remap`、`action_nodes`、`property_value_nodes`、`relation_edges`、`llm_cache`、`llm_calls`、`remap_failures`、`source_triples` |
| `entity_remap.csv` | 节点 → Schema.org 主类/额外类、置信度、引句、上下文 |
| `triple_remap.csv` | 原三元组 + 处置（property/action/other）、Schema.org Property 或 Action 名、URI、方向/角色、置信度与证据 |
| `action_nodes.csv` | 每个动作节点的类型、原谓词、原三元组、文章 |
| `property_value_nodes.csv` | `additionalProperty` 生成的 PropertyValue 节点：类型 URI、name（旧谓词）、value（原宾语）与证据 |
| `relation_edges.csv` | 新图谱的边：`property` 直接边、`action_role` 角色边、`property_value` 附加属性边与 `property_value_field` 的 name/value 边；每条连接上都写有 Schema.org IRI |
| `report.md` | Schema.org Property/Action 分布、处置统计与运行信息 |

原 `out/kg.sqlite3` 不被修改；输出库可独立查询。相对旧库，`triple_remap`
保留每条旧三元组的 `triple_id`，每条新边都可按 `triple_id`/`action_id`/PropertyValue
节点回到原文章与原文证据。

## 6. 测试

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_remap.py" -v
```

测试覆盖模型输出校验、方向、Action 角色、PropertyValue 节点/边重建，以及 v1
输出库到 v2 的无模型迁移。
