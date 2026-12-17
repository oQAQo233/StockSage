"""Public application service composition; legacy entry points remain independent."""
from stocksage.foundation import AppConfig, Repository
from stocksage.foundation.acquisition import MarketAdapter
from stocksage.foundation.jobs import JobService
from stocksage.knowledge_processing import Processor
from stocksage.llm import ModelClient
from .runtime import ResearchRuntime


def application(config=None, *, market_client=None, news=None, backend="rule", market_enabled=False):
    repo = Repository(config or AppConfig.from_env())
    model = ModelClient(repo)
    processor = Processor(repo, model, backend)
    market = MarketAdapter(repo, market_client) if market_enabled or market_client else None
    jobs = JobService(repo, market, news, processor)
    return ResearchRuntime(repo, jobs, model)


__all__ = ["ResearchRuntime", "application"]
