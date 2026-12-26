# 融合图谱研究工作台

在 StockSage 根目录运行以下命令。

```powershell
.venv/Scripts/python.exe -m stocksage.workbench --sources configs/workbench.json
```

打开 http://127.0.0.1:8772/reports 。如果当前标签页以前选过其他数据源，在个股研究页切换到“融合图谱 · 科技新闻”，点击“融合报告”。第一次打开需要加载和校验快照。

- 在个股页按名称或证券代码查询。只有直接关联的三元组进入个股关系清单，间接路径单列。行情按未复权收盘计算，缺失时不填零。
- 在新闻页按标题、文章 ID、技术主题或图谱实体搜索。无证券匹配的文章也能打开。展开关系核查抽取方向、映射方向或动作角色以及共现段落。点击“导出 Markdown”保留批次及来源。
- 报告页点“问图谱”，可问“分析关联股票与行情”“甲公司和某产品的关系路径”，或输入“全图检索 机器人”。路径使用同篇中两个确切的实体名，按连通性查找至多三跳，展示原始关系方向。跨篇相同产品名仅产生待核查线索。
- 融合数据源默认本地查询。勾选启用模型时才发送问题、对话上下文、计算与摘录。工作台按问题检索后提供给模型，独立研究智能体可调用 query_news_graph，限定在会话股票、日期及其数据库当前激活的映射图谱内。
- 旧版个股图和事件行情页只展示直接匹配或已有审核数据。报告页的检索范围更大。行情、共现及未复核关系均不代表已确认的因果。

接口为 GET /api/reports、GET /api/report?code=600458.SH 或 GET /api/report?aid=51c4f76de6c141e2。加 format=md 下载。通过 /api/datasets 读取数据源及版本，接口可带 dataset=fusion 和 revision 绑定版本。

配置中的 fusion 使用 output/remap_linking/experiment.sqlite3 和 data/knowledge_base/research_artifacts，按 run_id 固定已完成的 remap 关联任务。从该快照构建内存索引，无需读取旧 all_news.json。实验库不随代码提交，缺库时隐藏此选项。换批次需同步更新数据库、图谱文件目录和关联任务 ID。
