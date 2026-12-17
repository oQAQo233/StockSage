"""Local, reloadable workbench sources. Paths come only from the operator."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Lock

from .knowledge_processing.trends import align_window
from .workbench import load_batches


def window(stock, published, cutoff):
    prices = [dict(trade_date=d, close=c, volume_shares=v, price_basis="unadjusted",
                   _provenance=dict(observed_at=cutoff)) for d, c, v in stock["bars"]]
    return align_window(published, prices, cutoff)


def normalize(raw):
    cutoff = raw.get("as_of") or datetime.now(timezone.utc).isoformat()
    limit = datetime.fromisoformat(cutoff)
    if not limit.tzinfo:
        raise ValueError("Timezone required")
    stocks, articles = {}, {}
    for entry in raw["stocks"]:
        code = entry["code"]
        if not code or code in stocks:
            raise ValueError("Invalid code")
        bars = []
        seen = set()
        for day, close, volume in sorted(entry["bars"]):
            if day in seen or close <= 0 or volume < 0 or not all(map(math.isfinite, (close, volume))):
                raise ValueError("Invalid bar")
            seen.add(day)
            if datetime.fromisoformat(day+"T15:00:00+08:00") <= limit:
                bars.append([day, close, volume])
        stock = stocks[code] = dict(code=code, name=entry["name"], bars=bars, news=[])
        for item in entry.get("news", []):
            when = datetime.fromisoformat(item["time"])
            if not when.tzinfo:
                raise ValueError("Timezone required")
            if when > limit:
                continue
            aid = item["id"]
            if not isinstance(aid,str) or not aid or any(aid in n["ids"] for n in stock["news"]):
                raise ValueError("Missing or repeated article ID")
            if articles.setdefault(aid,(when,item["title"])) != (when,item["title"]):
                raise ValueError("Conflicting article IDs")
            w = window(stock, item["time"], cutoff)
            news = dict(ids=[item["id"]], title=item["title"], time=w["published_local"],
                        source=item.get("source", ""), url=item.get("url"), quotes=item.get("quotes", []),
                        relations=item.get("relations", []), events=item.get("events", []),
                        anchor=w["anchor_date"], changes=w["post_close_change_pct"],
                        reviewed=item.get("reviewed"))
            stock["news"].append(news)
        stock["news"].sort(key=lambda n:n["time"], reverse=True)
    return dict(label=raw["label"], stocks=list(stocks.values()), as_of=cutoff)


def database_snapshot(path, artifacts=None):
    from .foundation import AppConfig, Repository
    from .knowledge_processing.discovery import _load
    from .knowledge_processing.fusion import fusion_view
    artifacts = artifacts or path.parent/"research_artifacts"
    if not artifacts.is_dir():
        raise ValueError("Missing artifacts")
    with TemporaryDirectory() as tmp:
        copied = Path(tmp)/"snapshot.db"
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(copied)) as dst:
            src.backup(dst)
        repo = Repository(AppConfig(database=copied,artifacts=artifacts.resolve()))
        cutoff, run, snapshot, rows = _load(repo,None,None)
        if not run or run["run_status"] != "complete":
            raise ValueError("Linking incomplete")
        names = {r["ts_code"]:r["security_name"] for r in repo.market.records("security",as_of=cutoff)}
        bars = defaultdict(list)
        for p in repo.market.records("price",as_of=cutoff):
            bars[p["ts_code"]].append([p["trade_date"],p["close"],p["volume_shares"]])
        articles = {a["article_id"]:a for a in snapshot["graph"]["articles"] if not a.get("duplicate_of")}
        items = defaultdict(dict)
        def collect(code, row, evidence):
            aid = row["article_id"]
            if aid not in articles or not row.get("published_at"):
                return None
            article = articles[aid]
            item = items[code].setdefault(aid,dict(id=aid,title=article.get("title") or row.get("source_title") or aid,
                source=article.get("source") or "", url=article.get("url") or row.get("source_url"),
                time=row["published_at"],quotes=[],relations=[],events=[],reviewed=False))
            for ref in evidence:
                repo.evidence(ref,cutoff)
                if ref["quote"] not in item["quotes"]:
                    item["quotes"].append(ref["quote"])
            return item
        for row in rows:
            if row["status"]!="matched" or not row["evidence"]:
                continue
            for code in row["ts_codes"]:
                item = collect(code,row,[row["evidence"]])
                if item:
                    for t in row["triples"]:
                        item["relations"].append(dict(subject=t["subject"],predicate=t["predicate"],
                            object=t["object"],role=t["role"],quote=row["evidence"]["quote"]))
        for event in fusion_view(repo,as_of=cutoff)["accepted"]:
            participants = [dict(name=p["name"],role=p["role"],code=p.get("ts_code"),
                quote=event["evidence"][p["evidence_index"]]["quote"]) for p in event["participants"]]
            for code in {p["code"] for p in participants if p["code"]}:
                item = collect(code,event,event["evidence"])
                if item:
                    item["reviewed"]=True
                    item["events"].append(dict(id=event["event_id"],kind=event["event_type"],
                                               summary=event["summary"],participants=participants))
        stocks = [dict(code=c,name=names.get(c,c),bars=bars[c],news=list(news.values()))
                  for c,news in sorted(items.items())]
        return normalize(dict(label="知识库 · 未复权",stocks=stocks,as_of=cutoff))


class Sources:
    def __init__(self, config):
        self.config = config.resolve()
        self.cache = {}
        self.lock = Lock()

    def options(self):
        return json.loads(self.config.read_text(encoding="utf-8-sig"))["sources"]

    def get(self, key=None):
        with self.lock:
            options = self.options()
            key = key or next(iter(options))
            entry = options[key]
            path = self.config.parent/entry["path"]
            kind = entry["kind"]
            database = self.config.parent/entry["database"] if entry.get("database") else None
            files = [self.config,path]
            if kind=="batches":
                files += [path/"summary.json",*sorted((path/"batches").glob("*.json"))]
            for db in [database, path if kind=="sqlite" else None]:
                if db:
                    files += [db]
                    wal = Path(str(db)+"-wal")
                    if wal.exists():
                        files.append(wal)
            def signature():
                return [(str(f),s.st_mtime_ns,s.st_size,s.st_ino) for f in files for s in [f.stat()]]
            stamp = signature()
            if key in self.cache and self.cache[key][0]==stamp:
                return self.cache[key][1]
            if kind=="batches":
                data=load_batches(path,database)
                data["as_of"]=json.loads((path/"summary.json").read_text(encoding="utf8"))["as_of"]
            elif kind=="sqlite":
                data=database_snapshot(path,self.config.parent/entry["artifacts"] if entry.get("artifacts") else None)
            elif kind=="json":
                data=normalize(json.loads(path.read_text(encoding="utf-8-sig")))
            else:
                raise ValueError("Unknown source")
            if not data["stocks"] or stamp!=signature():
                raise ValueError("Empty or changing dataset")
            from .network import build_network
            build_network(data)
            data["revision"]=sha256(json.dumps(data,sort_keys=True,allow_nan=False).encode()).hexdigest()[:16]
            self.cache[key]=(stamp,data)
            return data
