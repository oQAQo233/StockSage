# 120 积分账号：指定代码、仅采日线

此模式只请求 `daily`，不先请求 `stock_basic`，也不请求公司资料、交易日历、复权因子、曾用名、股东或公司行动。按官方权限表，120 积分对应日线每分钟 50 次、每天 8000 次请求；默认请求间隔 1.3 秒。权限仍需账号实际调用确认，本地测试通过不代表真实服务可用。

## 直接采集

在项目根目录运行，Token 仍来自原环境变量 `TUSHARE_TOKEN` 或 `.env`：

```powershell
.venv/Scripts/python.exe -m stocksage.tushare collect --daily-only --symbols 000977.SZ,688111.SH,688012.SH --start 2026-11-01 --end 2026-11-18

# 失败后重放已有缓存，只重新请求尚未成功的请求
.venv/Scripts/python.exe -m stocksage.tushare collect --daily-only --symbols 000977.SZ,688111.SH,688012.SH --start 2026-11-01 --end 2026-11-18 --resume
```

必须显式指定带后缀的代码，不接受 `--all`、行业、交易所、代码范围或自定义上市状态筛选。不自动探测权限，不在权限失败后切换其他来源。日期包含起止两天，支持 `YYYYMMDD` 和 `YYYY-MM-DD`。

默认沿用 `data/knowledge_base/tushare.sqlite3`，可用 `--db` 覆盖。原始响应、SHA256、任务、运行报告和价格版本沿用相同的 `kb_*` 表及缓存，不复制一套行情。相同缓存重放保持首次观测时间且不重复入库；不加 `--resume` 可追加供应商新观测/修订版本。每只证券所有分页校验完再原子写入，范围外股票/日期、数值错误和同日冲突会使该证券任务失败，已成功证券保留。

`success` 只表示指定代码的日线请求及结构校验成功。`coverage` 中 `expected_sessions`、`missing_price_dates`、`missing_calendar_dates` 为 `null`，`completeness=unverified`；不能把未知缺口表示为空列表。空响应标记 `empty`、总体为 `partial`，不推断是休市、停牌、代码无效或数据缺失。所有证券失败为 `failed`，混合成功/失败为 `partial`，非成功 CLI 退出码为 2。行情仍为未复权，不能将跨除权日的价格变化直接当作含分红收益。

```python
from stocksage.tushare import StockScope, collect_daily_data

result = collect_daily_data(
    scope=StockScope(symbols=("000977.SZ", "688111.SH", "688012.SH")),
    start_date="2026-11-01", end_date="2026-11-18",
    db_path="data/knowledge_base/tushare.sqlite3", resume=True,
)
# 兼容统一入口：collect_market_data(..., daily_only=True)
```

## 可选：离线导入证券名称用于新闻关联

仅采日线不会伪造证券目录，只有股票代码也无法可靠将名称出现在正文的新闻关联到公司。如已有可信名称清单，可自行核对后保存为 JSON（以下名称为**虚构测试样本**，不要用于真实研究）：

```json
{
  "source": "fictional local catalog",
  "securities": [
    {"ts_code": "000001.SZ", "name": "测试甲", "fullname": "测试甲股份有限公司"}
  ]
}
```

```powershell
.venv/Scripts/python.exe -m stocksage.tushare import-securities securities.json --db data/knowledge_base/tushare.sqlite3
```

清单仅接受 `source`、`securities`，每条接受 `ts_code`、`name`、可选 `fullname`；同代码冲突名称拒绝导入。保存原始文件、来源、哈希和真实导入观测时间，以 `local_security_import` 标记证据，不调用网络且无需 Token。导入证券标记 `verification=user_supplied_unverified`，行业、上市状态和日期保持未知，不构造公司资料或公司关系。`name` 用于现有名称关联；`fullname` 作为原始字段保留。同文件重放不重复写入或改动观测时间；新内容追加版本。清单不能指定或回填历史观测时间。没有名称清单时依然可以采集价格并生成带目录缺口的报告。

Python 入口为 `from stocksage.tushare import import_securities`，调用 `import_securities("securities.json", db_path=...)`。证券清单和行情必须写入同一数据库。

## 三层研究入口

```powershell
.venv/Scripts/python.exe -m stocksage.research --market --market-mode daily-only research 688012.SH --start 2026-11-01 --end 2026-11-18 --run-jobs

# 分步运行：先 prepare，再把返回的真实 job_id 传给 run-job
.venv/Scripts/python.exe -m stocksage.research --market --market-mode daily-only prepare 688012.SH --start 2026-11-01 --end 2026-11-18
.venv/Scripts/python.exe -m stocksage.research --market --market-mode daily-only run-job JOB_ID
```

可在 `.env` 中设置 `STOCKSAGE_MARKET_MODE=daily-only`；CLI 的 `--market-mode` 优先。`--market` 仍是显式采集开关。`prepare`、`worker/run-job` 和研究进程使用同一数据库及模式；任务持久保存模式，重启不能偷偷换成完整采集。模式不匹配返回 `market_mode_mismatch` 且不调用行情接口。此前完整模式失败的任务应保留，新建 daily-only 任务；不要拿旧 job_id 直接改变模式。

此模式不解除新闻来源的历史范围限制，也不自动配置 LLM。历史新闻仍需支持相应能力的来源或文档导入；报告分别列出行情、目录、交易日历和新闻/事件缺口。

## 验证

```powershell
.venv/Scripts/python.exe -m unittest validation.test_daily_collection -v
.venv/Scripts/python.exe -m validation.run_all --result output/daily_only_acceptance/regression.json
```

测试使用冻结响应，不访问外网或真实凭据，覆盖只调用日线、单位转换、原始证据、真实时点、缓存重放、修订追加、失败恢复、无权限、空结果、异常数据原子性、本地目录导入、CLI 和研究任务/报告恢复。

官方参考：[权限总表](https://tushare.pro/document/1?doc_id=290)、[日线](https://tushare.pro/document/2?doc_id=27)，核对日期 2026-11-19。
