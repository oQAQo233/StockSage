"""Shared, provider independent contracts. Times are explicit, timezone aware UTC."""
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from stocksage.tushare.models import day, digest as digest, instant, json_text, symbol


def utc(value: str) -> str:
    return instant(value).astimezone(timezone.utc).isoformat()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class DataScope:
    symbols: tuple[str, ...]
    start_date: str
    end_date: str
    as_of: str
    availability: str = "observed"

    def __post_init__(self) -> None:
        object.__setattr__(self, "symbols", tuple(dict.fromkeys(symbol(s) for s in self.symbols)))
        object.__setattr__(self, "start_date", day(self.start_date))
        object.__setattr__(self, "end_date", day(self.end_date))
        object.__setattr__(self, "as_of", utc(self.as_of))
        if not self.symbols or self.start_date > self.end_date:
            raise ValueError("Nonempty securities and ordered dates required")
        from datetime import date
        if len(self.symbols) > 100 or (date.fromisoformat(self.end_date) - date.fromisoformat(self.start_date)).days > 3660:
            raise ValueError("Scope exceeds local batch limit (100 securities / 3661 days)")
        if self.availability not in {"observed", "disclosed_assumption"}:
            raise ValueError("Unknown availability policy")


@dataclass(frozen=True)
class DocumentVersion:
    version_id: str
    document_id: str
    source: str
    url: str
    title: str
    body_hash: str
    raw_hash: str
    raw_ref: str
    body_ref: str
    observed_at: str
    processed_at: str
    disclosed_at: str | None = None
    business_date: str | None = None
    media_type: str = "text/markdown"

    def __post_init__(self) -> None:
        if any(not isinstance(v,str) for v in (self.source,self.url,self.title,self.media_type)):
            raise ValueError("Invalid document metadata types")
        for value in (self.observed_at, self.processed_at, self.disclosed_at):
            if value:
                utc(value)
        if not self.source or not self.url or not self.body_ref or not self.raw_ref:
            raise ValueError("Document requires source, URL and immutable references")
        import re
        if any(not re.fullmatch(r"[a-f0-9]{64}", value) for value in (self.version_id,self.document_id,self.body_hash,self.raw_hash)):
            raise ValueError("Document requires SHA256 identities")


@dataclass(frozen=True)
class EvidenceRef:
    version_id: str
    paragraph: int
    start: int
    end: int
    quote: str
    page: int | None = None

    def __post_init__(self) -> None:
        if any(type(v) is not int for v in (self.paragraph,self.start,self.end)) or not isinstance(self.quote,str):
            raise ValueError("Invalid evidence types")
        if self.paragraph < 1 or self.start < 0 or self.end <= self.start or not self.quote:
            raise ValueError("Invalid evidence location")
        if self.page is not None and self.page < 1:
            raise ValueError("Invalid page")


@dataclass(frozen=True)
class EntityMention:
    surface: str
    start: int
    end: int
    candidates: tuple[str, ...]
    company_id: str | None
    resolution: str


EVENT_TYPES = {"performance", "contract", "cooperation", "investment", "buyback", "dividend", "suspension", "resumption"}
EVENT_STATES = {"unknown", "planned", "approved", "implementing", "completed", "denied", "terminated"}


@dataclass(frozen=True)
class Assertion:
    subject: str
    predicate: str
    object: str
    evidence: EvidenceRef
    verification: str = "source_claim_not_human_verified"


@dataclass(frozen=True)
class Event:
    event_id: str
    version_id: str
    company_id: str
    event_type: str
    state: str
    summary: str
    evidence: EvidenceRef
    processed_at: str
    business_date: str | None = None
    disclosed_at: str | None = None
    amount_text: str | None = None
    identity_key: str | None = None
    predecessor: str | None = None
    relation: str = "independent"
    verification: str = "source_claim_not_human_verified"
    extractor: str = "rule-v1"

    def __post_init__(self) -> None:
        if self.event_type not in EVENT_TYPES or self.state not in EVENT_STATES:
            raise ValueError("Unknown event type/state")
        if not self.company_id.startswith("issuer:") or not self.summary or self.version_id != self.evidence.version_id:
            raise ValueError("Invalid event identity/evidence")
        utc(self.processed_at)
        if self.business_date:
            day(self.business_date)


@dataclass(frozen=True)
class DatasetSnapshot:
    snapshot_id: str
    scope: dict
    created_at: str
    documents: list
    events: list
    market_observations: list
    gaps: list
    fused_events: list = field(default_factory=list)
    market_raw_hashes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class JobResult:
    job_id: str
    status: Literal["queued", "running", "success", "partial", "failed"]
    checkpoint: dict = field(default_factory=dict)
    gaps: list = field(default_factory=list)


@dataclass(frozen=True)
class ResearchReport:
    session_id: str
    scope: dict
    snapshot_id: str
    coverage: dict
    facts: list
    events: list
    relationships: list
    market_calculations: dict
    analysis: list
    uncertainties: list
    evidence: list
    generated_at: str


def encode(value: Any) -> dict[str, Any]:
    import json
    return json.loads(json_text(asdict(value)))
