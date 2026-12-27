# DBpedia 统一概念层实验

从项目根目录执行，Python 3.10+，仅标准库。实验以 `output/dbpedia/offline/graph.sqlite3` 为研究入口。单独复制这个文件即可查询，包含正文、来源、端点义项、证券与行情、DBpedia 词表和规则映射。原有 Schema.org 流程未改动。不要将实验文件作为旧版 `--remap` 的输入，两者契约不同。

## 本轮结论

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
