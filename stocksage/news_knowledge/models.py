"""数据模型。

刻意分成两层：
- ArticleStub：源站只告诉我们「有这么一篇文章」，还没有正文；
- Article：正文抓下来、转换完、算好指纹之后的完整记录。

这样抓取失败时，stub 仍然可以记账，不会污染正文表。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def sha1_of(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class ArticleStub:
    """发现阶段的最小记录。"""

    source: str
    url: str
    title: str = ""
    published_at: str = ""
    lang: str = "en"
    license: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Article:
    """正文阶段的完整记录。article_id 由规范化 URL 决定，保证幂等。"""

    article_id: str
    source: str
    url: str
    canonical_url: str
    title: str
    published_at: str
    lang: str
    license: str
    authors: list[str]
    body: str
    content_sha1: str
    simhash: int
    raw_path: str
    markdown_path: str
    fetched_at: str = field(default_factory=now_iso)


@dataclass
class Triple:
    """一条带出处与时间的三元组。

    valid_from 取自文章发布时间——这是新闻图谱区别于通用 KG 的关键字段，
    没有它，去年的事实和今天的事实会混在同一条边上。
    """

    subject: str
    predicate: str
    object: str
    article_id: str
    published_at: str
    source: str
    extractor: str
    confidence: float = 1.0
