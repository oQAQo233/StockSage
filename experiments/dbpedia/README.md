# DBpedia 统一概念层实验

从项目根目录执行，Python 3.10+，仅标准库。实验以 `output/dbpedia/offline/graph.sqlite3` 为研究入口。单独复制这个文件即可查询，包含正文、来源、端点义项、证券与行情、DBpedia 词表和规则映射。原有 Schema.org 流程未改动。不要将实验文件作为旧版 `--remap` 的输入，两者契约不同。

## 证券对齐与事件融合

默认从 `output/dbpedia/offline/graph.sqlite3` 读取证据，向新目录发布副本。融合在实例层执行，保留 DBpedia 词表、类层级、定义域、值域、原始类型和映射。旧的 `alignment` 表依然是候选及全称基线。按文章查询新结果请使用 `article_link` 和 `linked_claim`。不要把某个简称在一篇报道中的判断推广到全部报道。

```powershell
# 首次构建。只读本地日线缓存，缺行情会保留空窗口和缺口
.venv/Scripts/python.exe -m experiments.dbpedia.fuse

# 可选联网补采。需要配置 Tushare，只发送缺行情的证券代码与日期
.venv/Scripts/python.exe -m experiments.dbpedia.fuse --collect --out output/dbpedia/recheck

# 用项目已有的两组人工正例检查文本匹配
.venv/Scripts/python.exe -m experiments.dbpedia.evaluate_links --out output/dbpedia/check.json

.venv/Scripts/python.exe -m stocksage.workbench --sources configs/workbench.json --port 8772
```

生成目录和评估文件禁止覆盖。首次需要联网时可直接在第一条命令加 `--collect`。复跑请用新的 `--out`，并按需更新工作台清单。默认清单在存在 `output/dbpedia/fusion/workbench.json` 时优先加载该文件，保留原「融合图谱 · 科技新闻」。已打开的标签页可能记住旧数据源。使用 `--graph` 可指定其他同结构的 DBpedia 快照。

### 同一批 530 篇报道的实测结果

2026-12-27 本地运行。86 个新闻实体与发行主体候选在 90 篇报道中形成 121 个不同的报道与证券组合。每个组合只算一次。全称基线沿用原图的确认方式。消融只关闭 DBpedia 类型支持与冲突检查，保留义项、证券代码、正文和角色判断。

| 方法 | 有匹配的候选实体 / 86 | 报道 | 证券 | 报道与证券组合 / 121 | 前 6 后 5 根日线齐备 | 不同证券与锚点日组合 |
|---|---:|---:|---:|---:|---:|---:|
| DBpedia 全称基线 | 11 | 9 | 11 | 12 | 2 | 2 |
| 关闭类型检查，原行情 | 49 | 46 | 46 | 65 | 52 | 44 |
| 启用类型检查，原行情 | 52 | 58 | 49 | 83 | 68 | 52 |
| 启用类型检查，补采后 | 52 | 58 | 49 | 83 | 83 | 65 |

候选覆盖率从 12.79% 升至 60.47%。分母固定为已有证券候选，不能外推为全部 11,204 个新闻实例的对齐率或预测准确率。还有 38 个报道与证券组合未匹配。旧 Stage 3 的 71 个窗口来自另一条流程，覆盖 51 篇报道、40 只证券。按报道 ID 和代码取交集，新流程保留 67 个，新增 16 个。江淮汽车两篇因原类型 Automobile 冲突，中国平安和航天科技各一篇因证据不足留待复核。此处包含可能漏配。

补采缓存 `output/dbpedia/market/daily.sqlite3` 包含 12 只证券的 240 条 Tushare 未复权日线，原始响应校验通过。新快照保留原行情，缓存只补缺失日期。窗口按北京收盘时刻对齐，连续可用观测不能证明中间从未缺交易日。同一证券同一锚点的多篇报道共享行情，不能当作独立样本。补采在报道之后完成，结果仅供回顾分析。

### 如何核对融合证据

可在 `output/dbpedia/fusion/graph.sqlite3` 上执行以下查询。运行指标也保存在同目录的 `metrics.json` 和库内 `fusion_run`。跨图查询保留原始断言方向，`linked_claim` 有 214 条不同的原始断言，其中 30 条有 DBpedia 属性。未映射的断言继续保留原谓词。

```sql
SELECT article_id, code, name, method, paragraph, quote
FROM article_link WHERE status='matched' ORDER BY code, article_id;

SELECT article_id, state, json_extract(payload,'$.summary') AS summary,
       json_extract(payload,'$.triple_ids') AS triples, json_extract(payload,'$.quote') AS quote
FROM event_lead ORDER BY article_id;

SELECT code, anchor_date, count(*) AS reports
FROM price_window WHERE anchor_date IS NOT NULL GROUP BY code,anchor_date HAVING count(*)>1;
```

10 篇报道中的 39 条断言归并为 14 条待复核线索，涉及 12 只证券。28 条投资断言形成 5 条投资线索，另有 8 条合作和 1 条共同设立线索。参与方按断言端点绑定，仅归并同篇且有段落依据的内容。Sand.ai 的 A+ 轮为 2 亿美元，累计 3 亿美元不计入本轮。优理奇的 5 亿元未分摊给柯力传感。光峰科技对量引科技和微玖光电的投资分别保留。5 条历史线索、1 条拟议线索、8 条报道线索均为 `needs_review`，时间和角色依赖文本规则，不计入已审核事件，也不改变下文的本体属性覆盖率。

### 额外正例检查

`evaluate_links` 在每个数据集限定的证券范围内按图中全称、简称、类型和标题或正文匹配，预测函数不接收新闻的证券标注。缺少三元组的样本不启用谓词角色规则。结果单列，避免混合不同来源、复权口径和时间段。

| 样本 | 篇数 | 人工正例 | 全称命中 | 文本规则命中 | 命中且窗口齐备 |
|---|---:|---:|---:|---:|---:|
| real_sample，2025 年白酒标题 | 5 | 5 | 0 | 3 | 1 |
| fresh_energy_20261108，2026 年新能源摘要 | 15 | 16 | 0 | 14 | 11 |

21 个已有正例命中 17 个，漏配 4 个。另有 1 个未标注的宁德时代比较性提及。样本小，规则开发时查阅过样本，且没有完整负例，不能作为盲测或据此计算主图谱精确率。下一轮应独立标注新增、保留和暂缓组合，同时核对事件角色、金额和时态。

## 外部模型构建生产图谱

在项目根目录运行。生产入口从冻结的 source.sqlite3 重新映射，独立于 offline 目录。股票目录和无义项冲突的发行主体全称继续按确定性规则处理，其余新闻实例和全部原始断言交给模型。每个实体最多提供三条局部三元组。模型可返回 null，不自动用离线分类补齐。生产图谱沿用下方 SQLite 和 RDF 接口，不会替换线上服务或旧版 Schema.org 数据。

```powershell
# 预检不请求模型，也不创建生产目录
.venv/Scripts/python.exe -X utf8 -m experiments.dbpedia.production --run production

# 发送数据并产生模型费用。中断后重复同一命令即可续跑
.venv/Scripts/python.exe -X utf8 -m experiments.dbpedia.production --run production --execute

# 发布成功后可与旧映射比较
.venv/Scripts/python.exe -X utf8 experiments/dbpedia/evaluate.py --run output/dbpedia/models/production/graph
```

沿用 StockSage 的环境变量和本地 .env。配置 STOCKSAGE_LLM_BASE_URL（客户端追加 /chat/completions）、STOCKSAGE_LLM_MODEL、STOCKSAGE_LLM_API_KEY，兼容已有 NEWSKG_LLM_*。启用 STOCKSAGE_LLM_TOOL_CALLING=true 或 STOCKSAGE_LLM_JSON_OUTPUT=true，优先工具调用。请求包括词表、新闻实体名、义项、局部三元组及预测类型。不会附加文章全文或整份证券目录。局部断言本身可能含人名、金额及其他敏感内容。

本快照共 11,193 个待分型实例、13,346 条断言，每批最多 32 项，共 768 批。每次进程受 STOCKSAGE_MAX_USAGE_TOKENS 和 STOCKSAGE_MAX_SECONDS 限制。客户端按请求 UTF-8 字节数加最大输出保守预留额度，重试单独计算。全量模拟空映射时约预留 1,407 万单位，实际账单以服务商为准。单次 20 万预算无法完成全量。遇到预算或时间上限后进程以非零状态停止，已验证批次会保存在本次运行的 cache.sqlite3。复用缓存不扣模型额度。若单批都超限，应先检查预算及模型上下文限制。

每个运行名使用独立的 `output/dbpedia/models/<运行名>/`。不要并发写同一运行名。manifest.json 固定来源指纹、本体、模型配置及提示版本。更换输入、模型、输出上限或调用格式时另取运行名。仅在所有批次校验通过后才发布 graph/，已发布目录不可覆盖。失败重跑不会缓存格式非法的响应。图中 model_decision 按 stage 和 item 保留模型选择及缓存键，关联 entity.id 或 claim.triple_id。关系只开放可验证的 DBpedia 对象属性和 alias 文字属性，方向或类型违反定义域、值域的建议留在 constraint_review。模型语义仍需要人工抽查。

模拟测试不调用外部服务，需本地已有 dbpedia.owl。

```powershell
.venv/Scripts/python.exe -X utf8 -m unittest experiments.dbpedia.test_production -v
```

## 冻结快照的本体映射基线

本轮验证了剥离旧分类后可单独重建 DBpedia 图。**当前规则投影不足以单独支撑金融事件研究。** 从 530 篇含三元组的报道提取 13,346 条原始断言，全部可查。新闻与股票侧共用同一个 DBpedia 词表。没有添加自定义金融类，也没有将原有实体类型、关系族、Action、PropertyValue 或旧链接输入映射器。

| 评价对象 | 全量 | 已映射 | 比例 |
|---|---:|---:|---:|
| 新闻名称，至少一个义项有类型 | 10,760 | 3,026 | 28.12% |
| 新闻实例，按名称、义项或未决文章区分 | 11,204 | 3,054 | 27.26% |
| 原始断言，含 189 条别名文字属性 | 13,346 | 2,672 | 20.02% |
| 旧版 Action 对应的断言 | 6,455 | 441 | 6.83% |
| 投资、领投、跟投、参投、融资、收购、增资 | 81 | 0 | 0% |

本轮按离线词表、词尾、局部谓词及已有端点义项直接分配单个主类。1,344 个命中预设宽泛类，8,150 个实例未分型。400 个实例因已知多义但缺少该端点的义项而按文章隔离。原始别名通过 canonical 保存，仅作线索。不同名称即使规范名相同也不自动合并。原始义项是上游处理产物，可能仍带有上游分类偏差。抽取正文可供核对，规则没有做全文语义理解。

对照仅在映射完成后读取旧结果。旧版单类型 10,578 个名称中有 2,997 个获新类型，双类型 119 个中有 26 个，空类型 63 个中有 3 个。不能把未标注视为消歧成功。旧版 property、action、other 对应的新属性命中数分别为 2,201、441、30。原系统与本轮使用不同的映射方法，无法据此估计本体的覆盖上限、准确率或融合增益。没有运行外部 LLM，也没有独立人工金标。

股票侧按来源目录每个代码建档，5,581 条发行主体记录分配 Company 或 Bank，交易所代号映射为发行主体的 stockExchange 字符串，另有 3 个行业条目。11 个新闻节点在该快照按唯一公司全称投影至发行主体 ID，75 个简称候选只供复核。没有断言跨期身份或使用 owl:sameAs。原始 5,581 条证券和 1,101 条行情记录在 stock 及 stock_edge 中保留，未把它们错误归入 Company 或 dbo:security。该版本的 security 是建筑安全措施属性。

## 复现

使用 [DBpedia 2016-10 官方 OWL](https://downloads.dbpedia.org/2016-10/dbpedia_2016-10.owl) 的固定发布版。选择此版本便于核验归档和复现实验，结论只适用于该文件。760 类、1,105 个对象属性、1,760 个数据属性。文件头声明 [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) 和 GNU FDL。脚本校验 SHA-256。保留类与属性层级、直接定义域和值域，按 DBpedia 类继承验证所用属性，未执行完整 OWL 推理。

首次构建需要上游 `knowlegde_merge/out/kg.sqlite3`、`knowlegde_merge/data/md/`、`knowlegde_merge/out/schema_remap/remap.sqlite3` 和本地 Stage 3 的 `output/Stage3/StockSage_Stage3/graph/graph.sqlite3`。若已有 source.sqlite3 和 dbpedia.owl，可跳过下载与冻结。代码、文档和小型指标归 Git 管理，正文、目录、行情及派生图留在本机 output，不随 Git 分发。

```powershell
New-Item -ItemType Directory -Force output/dbpedia
curl.exe -fLsS https://downloads.dbpedia.org/2016-10/dbpedia_2016-10.owl -o output/dbpedia/dbpedia.owl
.venv/Scripts/python.exe -X utf8 experiments/dbpedia/freeze.py
.venv/Scripts/python.exe -X utf8 experiments/dbpedia/build.py
.venv/Scripts/python.exe -X utf8 experiments/dbpedia/evaluate.py
.venv/Scripts/python.exe -X utf8 experiments/dbpedia/test_snapshot.py -v
```

已有快照和构建目录不会被覆盖。重复实验可在 build.py 后加 `--out output/dbpedia/repeat`，evaluate.py 使用同一路径的 `--run`，测试前设置 `$env:DBO_RUN='output/dbpedia/repeat'`。测试从冻结输入完整重建并逐字节比较 RDF。更换源数据时用 freeze.py 的 `--out` 和 build.py 的 `--source`，并相应调整验收数据路径。

## 研究接口

- `graph.sqlite3` 中 `claim` 是全量断言视图，subject、object、predicate 始终保留原方向。property 为 NULL 的记录仍可参与后续映射研究。reverse=1 表示 DBpedia 边应反向读取。
- `entity` 为新闻实例，`node`、`edge` 为跨源投影。edge.origin 保存原三元组 ID 或股票侧来源 ID。属性和类型为局部名，统一前缀为 `http://dbpedia.org/ontology/`。类型为空的端点也可参与无相应类型约束的关系。
- `graph.nt` 仅导出类型和规范边，去重后 16,758 条 RDF 语句。仅有未映射断言的无类型实例不会出现在 RDF 中。标签、原文和未映射股票记录请从 SQLite 查询。
- `metrics.json` 保存统计和输入输出指纹，`comparison.json` 的数组依次表示新映射未命中、命中。两份结果也收录在本目录的 results.json。
- `entities.csv` 按固定哈希抽取 500 个名称，并补入旧版全部双类型与空类型名称，按义项展开。`relations.csv` 抽取 500 条断言。两份均为复核材料。若用来调参，需要另取独立测试集。
- `alignment.csv`、`gaps.csv`、`stock_fields.csv` 分别列出跨源候选、未映射谓词和股票字段投影情况。CSV 中的新闻文本按纯文本导入。

查询未映射的金融断言及对应原文：

```sql
SELECT c.triple_id, c.subject, c.predicate, c.object, c.status, a.title, a.body
FROM claim c JOIN article a USING(article_id)
WHERE c.property IS NULL
  AND c.predicate IN ('投资','领投','跟投','参投','融资','收购','增资');
```

查询新闻与股票目录的候选，并区分已采用的全称和待核对简称：

```sql
SELECT e.name, e.sense_id, e.type, a.method, c.label, s.label, s.id
FROM alignment a JOIN entity e ON e.id=a.entity_id
JOIN stock c ON c.id=a.issuer_id
JOIN stock_edge x ON x.src=c.id AND x.rel='issues'
JOIN stock s ON s.id=x.dst;
```
