# 智能体参与新闻事件融合

本入口将新闻正文、已有图谱关系和证券候选交给模型进行事件提取，再进行第二次模型证据复核。公司不必位于句首，支持融资参与名单、合作对手方和事件中的不同角色。原规则抽取器仍保留，旧结果不被覆盖。

## 融合流程

1. 冻结图谱、正文、证券目录和现有身份关联；按名称及图谱匹配结果检索证券候选。
2. 模型从正文提出事件摘要、事件类型/状态、参与方角色、原文时间、金额及其归属。
3. 程序把段落号和逐字引文转换为精确字符位置，检查引用、证券代码和姓名是否在候选范围内。
4. 第二次模型调用复核语义支持，输出 `accepted`、`needs_review` 或 `rejected`。待审公司名称不能因为模型同意而自动成为确定映射。程序另外检查摘要中的数字是否出现在所选引文中；未覆盖的数字会转入待审，这项检查不等于完整语义验证。
5. 结果保存到独立的融合记录，保留输入/输出哈希、逐文档检查点和调用用量；查询时再关联原有行情。复核失败不发布首轮结果。

`accepted` 表示通过机器文本复核的来源主张，不代表已独立核实的真实事实。两次调用目前使用同一个已配置模型，不构成独立专家共识。没有真实标注集时，不能据此宣称准确率提高。

## 配置与试运行

沿用现有模型配置。已声明支持原生工具调用时使用提交工具；否则需要显式声明支持 JSON 输出。不自动修改模型、凭据或能力配置。

从项目根目录运行（会调用已配置的模型服务并消耗额度）：

```powershell
# 为较长的结构化输出预留空间，仅作用于当前 PowerShell 会话。
$env:STOCKSAGE_LLM_MAX_TOKENS = '4096'

# 三篇已有新闻：比亚迪合作、柯力传感参与融资、光峰科技参与融资。
$fusion = .venv/Scripts/python.exe -X utf8 -m stocksage.research fuse-news --article-id 149f699154adf660 --article-id 1f105fdb5af593c5 --article-id 2ded0480c62993e5 --limit 3 | ConvertFrom-Json
$fusion.status
$fusion.counts
```

`--run-id` 在 `fuse-news` 中表示**来源图谱匹配批次 ID**。返回的 `id` 才是**融合批次 ID**，后续恢复和结果查询使用它。

```powershell
# 已完成的文章保留；继续处理 pending 中的文章。
$fusion = .venv/Scripts/python.exe -X utf8 -m stocksage.research resume-fusion $fusion.id --limit 3 | ConvertFrom-Json

# 查看某只股票的模型复核事件、待审项、拒绝项，以及已有行情。
.venv/Scripts/python.exe -X utf8 -m stocksage.research fusion-results 603662.SH --run-id $fusion.id --start 2026-10-26 --end 2026-11-20 --out output/fusion_kelichuangan.json

# 查看整个批次，省略股票代码。
.venv/Scripts/python.exe -X utf8 -m stocksage.research fusion-results --run-id $fusion.id --out output/fusion_results.json
```

省略 `--article-id` 会选择该图谱快照全部已披露、非重复的新闻，但每次仅处理 `--limit` 指定的数量，默认3篇，上限30篇。没有按证券关联预先排除其他新闻。每篇最多提出5个事件候选，超出范围或模型认为覆盖不足时返回 `coverage_notes`。单篇正文长度、单批主动时间和保守用量预算仍生效；可以通过现有 `STOCKSAGE_MAX_*` 配置调整。

失败、预算不足或未处理完时状态为 `partial`，查看 `pending` 和 `errors` 后恢复。`usage_total` 是请求字节数加输出预留的保守预算单位，包含失败尝试，不是账单 token 数；实际服务用量保存在模型调用日志的 `provider_usage` 中。

进程被外部强制中断且状态停留在 `running` 时，确认旧进程已停止，再执行 `recover-fusion 融合批次ID`，随后 `resume-fusion`。不要对正在运行的批次解锁。

## 接入现有分析智能体与报告

研究智能体新增 `get_fused_knowledge`，只查询当前会话股票、时间范围和可得时点。新生成的研究报告及数据快照自动包含通过复核的融合事件；待审和拒绝候选不会作为报告事实。即使使用本地研究模式也会纳入已保存的融合结果。

```powershell
# 融合完成后新建研究报告；已有行情时无需再次开启市场采集。
$session = .venv/Scripts/python.exe -X utf8 -m stocksage.research research 603662.SH --start 2026-10-26 --end 2026-11-20 --mode local --run-jobs | ConvertFrom-Json
Get-Content -LiteralPath $session.artifacts.markdown -Raw -Encoding UTF8
```

已完成的旧会话是原时点的报告，不会被新融合结果自动改写。报告中的 `supported_event_claims` 是旧事件路径数量，`model_reviewed_event_claims` 是新增模型融合路径数量。

## 仍然保留的边界

- 证券身份只能在检索候选中选择，不能凭模型常识创造股票代码或把子公司、品牌直接等同上市公司。
- 日期保留原文表达；不把新闻发布日期自动当成业务发生日期。
- 金额区分整项事件总额、参与方金额和归属不明；模型复核不能保证完全避免误判。
- 摘要可以做语义归纳，但每个参与方、金额、时间必须有原文引用，摘要及角色还需经过模型复核。
- 跨报道事件暂不自动合并，同一事件的多篇报道可能重复计数；跨来源矛盾保留，未自动裁定真假。
- 图谱只提供检索和理解线索，未被正文支持的图谱关系不应成为事件。
- 行情由原数据层提供，模型不生成价格、预测收益或新闻导致涨跌的结论。

相关实现：[融合智能体](../stocksage/knowledge_processing/fusion.py)、[回归测试](../validation/test_event_fusion.py)。
