"""Explicit-code daily acquisition without directory or higher-permission APIs."""
from dataclasses import asdict

from .client import TushareClient
from .models import StockScope, api_day, day, json_text, now
from . import normalize as norm
from .store import MarketKnowledgeBase


def validate_daily_scope(scope):
    if not isinstance(scope, StockScope):
        raise TypeError("scope 须为 StockScope")
    if not scope.symbols:
        raise ValueError("仅日线模式必须显式指定带交易所后缀的 --symbols")
    if (scope.exchanges or scope.industries or scope.code_start or scope.code_end
            or scope.statuses != ("L", "D", "P")):
        raise ValueError("仅日线模式不支持目录筛选（交易所、行业、代码范围、上市状态）")


def collect_daily_data(*, scope, start_date, end_date,
                       db_path="data/knowledge_base/tushare.sqlite3", client=None,
                       resume=False, strict=False):
    """Only call daily; success describes execution, not calendar completeness.

    Empty responses are partial: an unknown code, holiday, suspension or unavailable
    data cannot be distinguished without independently sourced reference data.
    """
    validate_daily_scope(scope)
    start, end = day(start_date), day(end_date)
    if start > end:
        raise ValueError("开始日期不能晚于结束日期")
    store = MarketKnowledgeBase(db_path)
    client = client or TushareClient(cache_dir=store.path.parent / "tushare_raw", resume=resume)
    config = dict(scope=asdict(scope), start_date=start, end_date=end,
                  market_mode="daily-only", resume=resume,
                  include_shareholders=False, include_actions=False, include_adjustments=False)
    run_id = store.start_run(config)
    summary = dict(run_id=run_id, status="running", database=str(store.path), config=config,
        selected_symbols=list(scope.symbols), requested_apis=["daily"], tasks=[], warnings=[],
        coverage={}, gaps=["trading_calendar_not_collected; session_completeness_unverified",
                           "adjustments_and_corporate_actions_not_collected"],
        limitations=["仅按调用者提供的证券代码查询，未在线核验证券名称、上市状态或上市区间。",
                     "只采未复权日线；不采证券目录、公司资料、日历、复权因子、股东和公司行动。",
                     "缺少独立交易日历与停复牌数据，不能确认交易日完整性或解释无行情日期。",
                     "未复权价格变化不等于含分红收益；成功仅表示日线请求及校验通过。"])
    for code in scope.symbols:
        params = dict(ts_code=code, start_date=api_day(start), end_date=api_day(end))
        received = written = 0
        unique: dict[str, tuple] = {}
        dates = set()
        error = None
        try:
            for result in client.pages("daily", params):
                store.add_request(run_id, result)
                received += len(result.rows)
                for row in result.rows:
                    if row.get("ts_code") != code:
                        raise ValueError("daily 返回范围外证券")
                    trade_date = day(row["trade_date"])
                    if not start <= trade_date <= end:
                        raise ValueError("daily 返回范围外交易日期")
                    record = norm.price(row, result)[0]
                    key = record[1]
                    if key in unique and unique[key][-1] != record[-1]:
                        raise ValueError("daily 返回同一交易日期的冲突记录")
                    unique.setdefault(key, record)
                    dates.add(trade_date)
            written = store.add_records(list(unique.values()))  # all pages atomic per security
            status = "success" if unique else "empty"
            if not unique:
                summary["warnings"].append(f"{code} 日线为空；无法区分无交易、无权限数据、无效代码或其他缺口")
                summary["gaps"].append(f"empty_daily_response:{code}")
        except Exception as exc:
            status = "failed"
            error = client.safe_message(exc) if hasattr(client, "safe_message") else type(exc).__name__
            dates.clear()
            summary["gaps"].append(f"daily_failed:{code}")
        key = "daily:" + json_text(params)
        store.task(run_id, key, status, received, written, error)
        summary["tasks"].append(dict(task=key, api="daily", status=status,
            rows_received=received, records_written=written, error=error))
        summary["coverage"][code] = dict(price_sessions=len(dates), observed_dates=sorted(dates),
            expected_sessions=None, missing_price_dates=None, missing_calendar_dates=None,
            completeness="unverified", price_basis="unadjusted")
    states = [task["status"] for task in summary["tasks"]]
    summary["status"] = ("success" if all(s == "success" for s in states) else
                         "failed" if all(s == "failed" for s in states) else "partial")
    summary["completed_at"] = now()
    summary["counts"] = store.run_counts(run_id)
    store.finish_run(run_id, summary)
    report_dir = store.path.parent / "tushare_runs"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"{run_id}.json"
    report_path.write_text(json_text(summary), encoding="utf-8")
    if strict and summary["status"] != "success":
        raise RuntimeError(f"Tushare 采集 {summary['status']}，详情：{report_path}")
    return summary
