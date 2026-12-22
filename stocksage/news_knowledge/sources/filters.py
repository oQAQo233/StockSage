"""新闻发现时按发布时间筛选候选，正文抓取在筛选后执行。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..models import ArticleStub
from .base import Source

# --------------------------------------------------------------------------- #
# 时间窗
# --------------------------------------------------------------------------- #

#: 允许的「未来偏差」：部分源的时区标注有误，可能比本地时钟快几分钟。
FUTURE_TOLERANCE = timedelta(hours=6)


def parse_iso(raw: str) -> datetime | None:
    """解析 ISO 8601（含 Z 结尾）；失败返回 None。"""
    if not raw:
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def within_window(published_at: str, days: float, now: datetime | None = None) -> bool | None:
    """发布时间是否落在「距现在 days 天以内」。

    返回 True/False；无法解析时间时返回 None，由调用方决定保留还是丢弃
    （不同源的元数据质量差别很大，把选择权留给调用方比默默猜更安全）。
    """
    pub = parse_iso(published_at)
    if pub is None:
        return None
    now = now or datetime.now(timezone.utc)
    age = now - pub
    if age < -FUTURE_TOLERANCE:
        return False  # 明显来自未来的时间戳，通常是解析错误
    return age <= timedelta(days=days)


def discover_recent(source: Source, query: str | None, limit: int, days: int) -> list[ArticleStub]:
    # 多取候选元数据，避免时间过滤后剩余数量不足。
    candidates = source.discover(query, limit * 8, days)
    recent = []
    undated = 0
    for stub in candidates:
        ok = within_window(stub.published_at, days)
        if ok is None:
            undated += 1
        elif ok:
            recent.append(stub)
    expired = len(candidates) - len(recent) - undated
    print(f"[filter] 时间窗 ≤ {days:g} 天：候选 {len(candidates)} 篇 → 保留 {len(recent)} 篇"
          f"（超窗丢弃 {expired}，无发布时间 {undated}，已丢弃）")
    return recent[:limit]
