# 更新新闻知识库与切换版本

在 StockSage 根目录执行。上游提供**完整快照**，包括新旧新闻、图谱和对应的 Markdown 正文。StockSage 只读取交付物，自动增量执行规则关联。命令不会抓取新闻、调用模型、补采行情或修改上游工程。

## 日常更新

准备已停止写入、已合并 WAL 的 SQLite 快照和同批正文。每次交付使用独立目录，更新期间不要替换文件。默认位置如下。

```text
data/news_knowledge/
├── kg.sqlite3
└── md/
    └── <article_id>.md
```

主库默认使用 `data/knowledge_base/tushare.sqlite3`，需要已有证券目录。仅有日线时先[导入或采集证券名称](graph_entity_linking.md)。其他主库使用 `--database`，配套证据库使用 `--artifacts`，所有命令及工作台配置须一致。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m stocksage update-news
& $py -m stocksage update-news --list
```

也可从指定交付目录读取，无需复制到默认目录。

```powershell
& $py -m stocksage update-news --graph data/delivery/kg.sqlite3 --documents data/delivery/md
```

默认连续处理至完成，校验关联快照、可见证据和工作台图谱后发布。工作台升级代码后需重启一次，此后刷新「本地知识库」即可。历史报告、JSON 示例不受切换影响。可在 `/api/research?dataset=database` 核对 `news_version`。全局图谱的 `version` 是展示内容摘要，切换命令使用完整的关联任务 ID。

## 先检查再发布

```powershell
$previous = (& $py -m stocksage update-news --list | ConvertFrom-Json).active
$candidate = & $py -m stocksage update-news --stage-only | ConvertFrom-Json
$candidate.changes
$candidate.counts
& $py -m stocksage research graph-links 000063.SZ --run-id $candidate.id
& $py -m stocksage update-news --activate $candidate.id

# 需要回滚时，在已有旧版的情况下执行
& $py -m stocksage update-news --activate $previous
```

- `--list` 返回当前 ID、各任务清单和切换历史。首次发布前默认使用最新普通关联任务。首次发布后，普通 `research link-graph` 不会自动覆盖已发布版本，仍可按 ID 查询或显式启用已完成任务。
- `--limit 1000` 只运行一批，限制本次待计算实体数，受单批时间预算约束。`partial` 不发布。用 `update-news --resume ID` 从冻结输入继续，若只想检查请再次带上 `--stage-only`。中断后也可从 `--list` 找到 ID。
- 若交付缺少旧文章，先排除误传了差量包。确认删除时，在新建更新命令中添加 `--allow-removals --stage-only` 并检查 `changes.removed`。不会删除旧版本或证据。缺少非重复报道正文、空图谱、无可展示证券新闻、校验失败均不会替换已发布版本。
- 自动发布时若当前版本已偏离候选的父版本，需重新检查后显式启用。相同输入和规则沿用已有任务，反复激活同一版本不会新增切换记录。

## 版本范围

`ss_link_runs` 保存版本清单及冻结输入的哈希和引用，`ss_entity_links` 保存每版的完整关联结果，`ss_news_switches` 以事务追加生效时间及版本 ID。按截止时点查询会选择当时已发布的版本。保留数据库和原路径下的 `research_artifacts/`，单独复制 SQLite 文件不足以复现。

更新会扫描完整交付。按文章元数据、正文和解析后的关联项比较变化，包括三元组、实体类型、规范名和词义。未变化的文章在证券目录和规则一致时复用判定，可通过 `reused` 与记录的 `reused_from` 审计。证券目录或关联策略变动时全量重算，以免漏掉同名证券与新候选。清单的 `changes` 记录相对于创建时父版本的新增、修改和删除 ID。

切换范围是新闻和证券关联。工作台与研究查询只继承沿版本链持续未变且目录、规则一致的报道事件。新稿和改稿可另行[执行事件融合](news_event_fusion.md)，将新关联 ID 传给 `fuse-news --run-id`。显式按融合批次查询仍可审计历史结果。行情和后续补充的事件按查询时点读取，回滚新闻不会回滚市场数据库或撤销模型调用。
