# 金融概念的行情反馈实验

研究问题是，在同一类已复核事件内，区分证券参与角色或事件状态后，历史行情分组能否更好地描述留出期的收盘价变化。实验复用[新闻事件融合](news_event_fusion.md)和[新闻行情窗口](news_price_fusion.md)，离线运行，无需数据库连接、密钥或模型服务。

## 运行

先用 `news-trends --out` 导出各证券的行情报告。使用同一批抽取配置、证券范围、估值口径和数据截止时点。可传多个文件或加引号的通配符。只读取完整行情 JSON，模型解释和报告摘要不参与匹配。

下例使用本地已有的 40 份历史输入。分界日仅用于冒烟测试，不能据此开展正式检验。

```powershell
.venv/Scripts/python.exe -X utf8 -m stocksage.research concept-feedback 'output/multi_stock_analysis_20261130/companies/*.input.json' --validation-start 2026-11-07 --test-start 2026-11-16 --out output/concept_feedback/real.json
```

输出同名 JSON 与 Markdown。只需 JSON 标准输出时省略 `--out`。上述快照共 71 个窗口，69 个没有通过复核的事件，1 个含多个事件，仅余 1 个融资样本。预期结果为 `insufficient_data`，没有可采纳的反馈结论。

## 预先固定实验方案

1. 选择观察长度 `--horizon`（1、3 或 5 根日线，默认 3），指定验证与测试首日。北京时间发布日早于验证首日为训练期，验证首日至测试首日前为验证期，余下为测试期。末根响应日线跨越分期边界的记录排除。
2. 每个证券和新闻窗口只取一条有证据、身份确定、角色唯一的 accepted 事件。校验源报告哈希，排除不完整窗口、来源或发布时间冲突。同证券响应日期重叠时保留先发布的记录。不同报道仍可能描述同一事项，跨证券样本也可能相关。
3. **C** 使用上游已给出的 event_type，取该类型训练期价格变化中位数。训练未见类型回退到训练总体中位数。这里不重新执行 Schema.org 或 FIBO 匹配，C 衡量的是固定输入下的事件层基线。
4. **D** 对每个父类型分别尝试按 role 或 state 细分。每个子组在训练和验证期各需至少 `--minimum` 条（默认 5，下限 2），至少两个子组满足条件才比较。unknown、other 和未满足门槛的值保留父类。只在该类型全部验证样本的平均绝对误差严格下降时采用细分。两方案同样改善时优先 role。每个类型最多细分一层。
5. 固定规则后对同一测试样本分别计算 C 和 D 的误差。目标为 `post_close_change_pct`，即从响应前一根收盘至第 N 根响应收盘的累计价格变化百分比。误差为样本实际值与训练中位数之差的绝对值。平均误差减少量为 C 减 D，单位为百分点，负值表示退化。
6. 预先确定样本范围、日期、门槛和观察长度。禁止根据留出期表现调参后重复宣布同一段是独立测试。后续迭代需要新的留出期。默认门槛仅防止极小分组，不保证统计显著性。

## 结果与复用

| 字段 | 用途 |
|---|---|
| samples | 输入哈希、事件与窗口 ID、分期、响应日期、实际变化和排除统计 |
| snapshot、snapshot_hash | C、D 规则、训练统计、分期和拟合样本哈希，不使用测试期响应拟合 |
| validation_candidates | 每种候选划分的支持情况及验证误差 |
| refinements | 通过验证门槛的细分建议，仍需人工核实语义 |
| paired_test | 同一批测试记录的 C/D 标签及绝对误差 |
| metrics | 通过样本门槛后的总体误差，缺失时为 null |

`insufficient_data` 表示某个时期样本不足，`insufficient_support` 表示缺少可比较的子组，`insufficient_changed_test` 表示命中细分的测试记录不足。三者均不发布总体分数。`no_improvement` 表示验证未支持候选，D 保留 C。`evaluated` 只表示完成测试，不能据此断言 D 更优。

下游可在隔离的实验环境加载快照。调用时只传既有语义字段，原始事件类型保持不变。

```python
import json
from pathlib import Path
from stocksage.domain import digest
from stocksage.knowledge_processing.feedback import match_concept

report = json.loads(Path("output/concept_feedback/real.json").read_text("utf-8"))
snapshot = report["snapshot"]
if digest(snapshot) != report["snapshot_hash"]:
    raise ValueError("快照内容与记录不一致")
if report["status"] == "evaluated":
    print(match_concept(snapshot["D"], "financing", "investor", "completed"))
```

细分标签如 `financing/role=investor` 只对当前证券的事件观察有效。行情无法确认某人是否为投资方，不能据此覆盖上游角色、主张或标准本体。

## 解释边界

当前使用原始窗口的收盘价变化，未扣除行业和市场基准，也未检验显著性。来源数据可能在报道后才采集或复核，日内披露也可能包含披露前价格变化。日期隔离能避免跨期使用响应标签，不能证明当时已知所有特征。若要检验语义准确率，还需独立标注集和固定的角色、类型评价口径。

运行 `.venv/Scripts/python.exe -m unittest discover -s tests -p test_concept_feedback.py -v` 可在无真实数据的环境验证完整路径，包括人为反转测试期结果时快照不变且能够报告退化。
