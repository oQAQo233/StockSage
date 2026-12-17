"""Thin adapters: existing market collector and unlinked news document ingestion."""
from dataclasses import asdict, dataclass
from datetime import date
import json
from pathlib import Path
import time

from stocksage.domain import DataScope, day, utc
from stocksage.tushare import StockScope, collect_market_data


@dataclass(frozen=True)
class SourceCapabilities:
    historical_search: bool = False
    exact_dates: bool = False
    full_text: bool = True
    rolling_days: int = 2


class MarketAdapter:
    def __init__(self, repo, client=None):
        self.repo, self.client = repo, client

    def acquire(self, scope):
        return collect_market_data(scope=StockScope(symbols=scope.symbols),
            start_date=scope.start_date, end_date=scope.end_date, db_path=self.repo.config.database,
            client=self.client, resume=True, daily_only=self.repo.config.market_mode == "daily-only")


class NewsAdapter:
    def __init__(self, repo, source, capabilities=None, fetch=None, convert=None):
        self.repo, self.source = repo, source
        self.capabilities = capabilities or SourceCapabilities()
        self.fetch, self.convert = fetch, convert

    def acquire(self, scope, query=None, limit=None):
        started = time.monotonic()
        caps = self.capabilities
        today = date.fromisoformat(self.repo.time()[:10])
        start, end = date.fromisoformat(scope.start_date), date.fromisoformat(scope.end_date)
        result = dict(source=self.source.name, capabilities=asdict(caps), documents=[], gaps=[], status="success")
        if (not caps.historical_search and ((today - start).days > caps.rolling_days or end < today)) or not caps.full_text:
            result.update(status="partial", gaps=["unsupported_news_range_or_body: import archived documents/snapshot"])
            return result
        days = max(1, (today - start).days + 1)
        limit = min(limit or self.repo.config.max_documents, self.repo.config.max_documents)
        stubs = self.source.discover(query=query, limit=limit, days=days)
        for stub in stubs[:limit]:
            if time.monotonic() - started >= self.repo.config.max_seconds:
                result["gaps"].append("news_time_budget_exhausted")
                break
            raw_hash = raw_ref = None
            try:
                if self.fetch:
                    raw = self.fetch(stub)
                elif stub.extra.get("file"):
                    from stocksage.news_knowledge.config import FIXTURES
                    path = (FIXTURES / stub.extra["file"]).resolve()
                    if not path.is_relative_to(FIXTURES.resolve()):
                        raise ValueError("Fixture path escape")
                    raw = path.read_text(encoding="utf-8")
                else:
                    from stocksage.news_knowledge.convert import fetch_html
                    raw = fetch_html(stub.url)
                raw_hash, raw_ref = self.repo.blob(raw)  # preserve before conversion
                if self.convert:
                    parsed = self.convert(raw, stub.url)
                else:
                    from stocksage.news_knowledge.convert import extract_article
                    parsed = extract_article(raw, stub.url)
                published = parsed.published_at or stub.published_at or None
                if published:
                    published = utc(published)  # reject guessed timezone/date precision
                    if not start.isoformat() <= published[:10] <= end.isoformat():
                        continue
                else:
                    result["gaps"].append("unknown_publication_time:" + stub.url)
                doc = self.repo.ingest_document(source=stub.source, url=stub.url,
                    title=parsed.title or stub.title, body=parsed.body_markdown or parsed.body_text,
                    raw=raw, disclosed_at=published, media_type="text/html")
                result["documents"].append(doc["version_id"])
            except Exception as error:
                # Do not persist arbitrary provider error text (may contain credentials).
                result["gaps"].append(dict(url=stub.url, error=type(error).__name__, raw_hash=raw_hash, raw_ref=raw_ref))
        if not caps.exact_dates:
            result["gaps"].append("source_does_not_guarantee_exact_date_coverage")
        if len(stubs) >= limit:
            result["gaps"].append("document_limit_reached; coverage_not_exhaustive")
        if not result["documents"]:
            result["gaps"].append("no_documents_in_requested_range")
        if result["gaps"]:
            result["status"] = "partial"
        return result


def import_documents(repo, manifest):
    """Import a JSON list of inline text/HTML documents; observation is always now."""
    items = json.loads(Path(manifest).read_text(encoding="utf-8-sig"))
    if not isinstance(items, list):
        raise ValueError("Import manifest must be a list")
    ids = []
    for item in items:
        if not isinstance(item, dict) or set(item) - {"source", "url", "title", "body", "raw", "disclosed_at", "business_date", "media_type"}:
            raise ValueError("Unknown document manifest fields (observation time is not importable)")
        ids.append(repo.ingest_document(**item)["version_id"])
    return ids
