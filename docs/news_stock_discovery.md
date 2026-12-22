# 从已有新闻搜索股票与检查关联

这两个入口读取已完成（或明确标注为部分完成）的实体关联任务，不重新采集新闻、不调用模型、不修改任何匹配判定。实现位于 [discovery.py](../stocksage/knowledge_processing/discovery.py)，命令入口位于 [research.py](../stocksage/research.py)。需要先按 [关联说明](graph_entity_linking.md)完成证券目录导入和图谱匹配。

## 按新闻主题找股票

在项目根目录执行：

```powershell
# 查找主题在标题、正文、实体或与公司相连的三元组中的字面命中。
.venv/Scripts/python.exe -X utf8 -m stocksage.research news-stocks 机器人 --start 2026-11-04 --end 2026-11-11

# 排除仅仅同篇新闻共同提及的结果。
.venv/Scripts/python.exe -X utf8 -m stocksage.research news-stocks 机器人 --related-only --start 2026-11-04 --end 2026-11-11

# 完整 JSON 保存到文件，终端只显示数量和任务信息。
.venv/Scripts/python.exe -X utf8 -m stocksage.research news-stocks 机器人 --limit 100 --out output/robotics_search.json
```

三个主要关联类别：

- `entity_name`：关键词命中已映射的公司实体名称。
- `graph_relation`：关键词命中该公司在该篇文章中的一个关系端点或谓词。输出保留原始主谓宾、端点角色和关系 ID；不会把图谱方向逆转成业务结论。
- `article_co_mention`：关键词出现在同一文章标题或正文中，但未命中这项公司实体及其相连关系。共同出现不证明供需、合作、受益关系。

`--related-only` 去掉第三类，但不等于“经过核实的股票”。当前关系仍是抽取声明，没有对每条业务关系做语义核验。若某关键词只存在于抽取三元组、不在原文，仍可显示该图谱命中，但 `query_evidence` 为 null，不能当成原文支持。

结果按上述类别优先级、不同文章数量、证券代码排序，不计算投资价值或预期收益分数。`stocks` 只收录身份状态为 `matched` 的结果，歧义和待核对身份放在独立的 `review` 列表。`matched` 也不是人工核验。

每只股票包含代码、目录中的简称、文章数、关联项数、关联类别和证据。证据分开保存：

- `identity_evidence`：已有名称匹配的原文引用。
- `query_evidence`：本次关键词在正文中的独立引用，带段落和字符位置。
- `graph_paths`：这项公司实体相连、且关键词命中的原始三元组。不是已验证的商业因果路径。

一篇文章中同名实体的多个词义项不会重复计为多篇新闻。每只股票默认展示 3 篇不同文章的证据，可用 `--evidence-limit 10` 增加，最多 20；`evidence_truncated` 表明是否省略了其他文章。未识别出的转载和同事件报道仍可能被分别计数。

## 按某篇新闻找股票

从检索结果取真实 `article_id`，替换下例占位符：

```powershell
.venv/Scripts/python.exe -X utf8 -m stocksage.research news-stocks --article-id ARTICLE_ID
```

这种查询返回该文章中已有映射的股票，类别为 `article_selection`。可同时提供关键词，要求在这篇文章中命中。不会把别的文章中一个同名实体的匹配自动传播到这篇新闻。

## 检查匹配质量

```powershell
# 默认查看 needs_review 和 ambiguous；当前真实任务共 71 项。
.venv/Scripts/python.exe -X utf8 -m stocksage.research review-links --limit 100 --out output/link_review.json

# 查看某个名称的待核对项。
.venv/Scripts/python.exe -X utf8 -m stocksage.research review-links --query 上汽集团

# 抽查已匹配结果，核对是否误把集团、品牌、地点认作上市主体。
.venv/Scripts/python.exe -X utf8 -m stocksage.research review-links --status matched --limit 100

# 查看未匹配的名称，检查别名或目录缺口。
.venv/Scripts/python.exe -X utf8 -m stocksage.research review-links --status unmatched --limit 20
```

检查列表保留候选公司及代码、目录来源、原文引用、实体类型/词义、原始关系、判定理由和模型建议（如已有）。该入口只用于查看与导出，**没有审核提交或自动升级匹配状态的功能**。

两种命令均可用 `--limit`（1—1000）和 `--offset` 分页。搜索中的股票列表和待核对列表分别使用同一个 offset/limit 分页，其总数单独报告。

## 可复现范围与时间

- 默认使用截止时点已发布的[新闻版本](news_updates.md)。首次发布前沿用最新普通关联任务，未完成时显示 `partial`。
- 可用 `--run-id` 固定任务。图谱正文及证券名称读取该任务冻结快照，不使用后来改动的源文件或新版目录。
- `--start`、`--end` 均按 **北京时间的新闻发布日期**筛选。
- `--as-of` 须为带时区时间，同时限制任务创建、身份处理与原文实际可用时间。若查询时间早于今天才建立的关联，不会返回今天才知道的匹配。
- 日期不明或尚未发表的文章不进入搜股结果；无日期的待核对项可在不指定日期范围的审核列表中查看。
- `article_total` 是标题/正文符合条件的非重复文章数；`associated_article_total` 是实际支撑返回股票集合的不同文章数。前者可能大于后者，图谱专有词命中也可能不计入前者。
- 返回数据不足时报告缺口，不推断“未匹配=未上市”。

## Python 调用

```python
from stocksage.foundation import AppConfig, Repository
from stocksage.knowledge_processing.discovery import discover_stocks, review_links

repo = Repository(AppConfig.from_env())
result = discover_stocks(
    repo, "机器人", start_date="2026-11-04", end_date="2026-11-11",
    include_co_mentions=False,
)
queue = review_links(repo, limit=100)
```

该函数是后续新闻发现智能体可调用的检索服务。目前已接入 CLI 和 Python，没有扩大原有单股票研究会话的权限，也没有自动改变报告或预测特征。

## 当前数据实测与边界

2026-11-29 使用任务 `9963624401da211c3e4b441c2cf1d209842427792fa76bed61b1c9370014f107` 查询 11 月 4—11 日的“机器人”：

- 标题或正文命中 116 篇文章。
- 包含同篇共同提及时返回 18 只已映射股票，由 14 篇不同文章支撑；另有 35 项待核对身份。
- 排除仅同篇提及后返回 5 只股票，由 4 篇文章支撑；另有 24 项待核对身份。
- 五只股票为国投智能、科沃斯、柯力传感、石头科技、上纬新材，均为原图谱一跳关系命中，未做原始新闻事实的外部核验。
- 全任务审核列表仍有 71 项；运行检索或查看不会修改它们。

这是一版字面关键词和一跳图谱检索。语义同义词、多跳推理、人工审核写回、事件归并及状态确认、事件窗口行情分析、网页界面、模型自主工具编排尚未包含。尤其不能将同篇共同提及或一条抽取边直接解释成“机器人概念受益股”。

针对性测试：

```powershell
.venv/Scripts/python.exe -X utf8 -m unittest validation.test_news_discovery.NewsDiscoveryTests -v
```

覆盖原文证据、图谱与共同提及的区分、复核候选隔离、重复文章/多义项去重、时间边界、北京时间日期、冻结数据完整性、分页、CLI 与导出。测试使用隔离的虚构样本，不访问外部服务。
