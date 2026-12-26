# 全量新闻离线分析

从已完成的 `link-graph --remap` 快照读取全部文章。以下命令在项目根目录复用本次实验库，换批次时替换库路径、运行 ID 和输出路径。

```powershell
.venv/Scripts/python.exe -X utf8 -m stocksage.research --database output/remap_linking/experiment.sqlite3 --artifacts data/knowledge_base/research_artifacts event-candidates --run-id 8ca5441a89c46c1af88b50d43cc208f4604f010eb27b40e69a924eaf776e7b4c --out output/remap_linking/all_news.json
```

先看同目录的 `all_news.md`，再按文章 ID 在 `all_news.json` 的 `documents` 中查找证据。此命令不调用模型，不写入已复核事件。

- 标题和正文均参与多主题检索。查看 `topics` 中的命中词和段落，标题记为 0，正文按非空行从 1 计数。未命中、无三元组的文章也保留。重复稿和日期不可用或超过截止时间的文章不进入汇总。
- `claims` 保留原始方向和映射标记，段落共现只用于定位。`leads` 收集动作，同段同一标的的投资动作可合并。金额未确定归属，不应直接汇总。
- `windows` 仅包含上游图谱直接匹配的证券。直接匹配也不能证明某条动作影响了股价。按三元组端点检查 `securities`。
- `name_candidates` 是全称或代码字面命中，`ambiguous_names` 是简称命中。`indirect_candidates` 通过相同技术或产品名称回溯更早的公司动作，`topic_neighbors` 仅共享词表中的主题词。四者均需核查，不引入行情。`no_security_path` 统计缺少直接匹配、全称或代码命中及间接候选的文章。
- 主题和各类线索可重叠。科技词频反映报道覆盖，不能直接作为个股事件数量或预测指标。
