"""Executable offline protocol acceptance. All securities, news and model outputs fictional."""
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from types import SimpleNamespace
from urllib.request import Request, build_opener

from stocksage.agent_app.runtime import ResearchRuntime
from stocksage.domain import EvidenceRef, encode, json_text
from stocksage.foundation import AppConfig, ModelConfig, Repository
from stocksage.foundation.acquisition import MarketAdapter, NewsAdapter, SourceCapabilities
from stocksage.foundation.jobs import JobService
from stocksage.foundation.snapshots import verify_snapshot
from stocksage.knowledge_processing import Processor
from stocksage.llm import ModelClient
from stocksage.news_knowledge.models import ArticleStub
from stocksage.tushare import TushareClient


NEWS = [
    dict(body="测试甲拟回购100万元。", kind="buyback", state="planned", amount="100万元"),
    dict(body="测试甲与测试乙拟签订合同，合同编号:A001，金额200万元。", kind="contract", state="planned", amount="200万元", identity="合同编号:A001"),
    dict(body="测试甲与测试乙已签订合同，合同编号:A001，金额200万元。", kind="contract", state="completed", amount="200万元", identity="合同编号:A001"),
    dict(body="测试甲否认与测试乙签订合同，合同编号:A001，金额200万元。", kind="contract", state="denied", amount="200万元", identity="合同编号:A001"),
    dict(body="测试甲审议通过分红方案，每股派息1元。", kind="dividend", state="approved", amount="1元"),
    dict(body="测试甲2026-01-05开始实施停牌。", kind="suspension", state="implementing", business_date="2026-01-05"),
    dict(body="测试甲完成投资300万元。", kind="investment", state="completed", amount="300万元"),
    dict(body="测试甲净利润同比增长。", kind="performance", state="unknown"),
    dict(body="某机构讨论了测试甲和测试乙的市场表现。", kind=None),
    dict(body="测试甲拟回购100万元。", kind="buyback", state="planned", amount="100万元"),
    dict(body="测试甲2026-01-05复牌。", kind="resumption", state="unknown", business_date="2026-01-05"),
    dict(body="测试甲与测试乙合作。", kind="cooperation", state="unknown"),
]


def market_response(payload):
    api, p = payload["api_name"], payload["params"]
    code = p.get("ts_code", "000001.SZ")
    rows = []
    if api == "stock_basic" and p["exchange"] == "SZSE" and p["list_status"] == "L":
        rows = [dict(ts_code=code,name="测试甲",fullname="测试甲股份有限公司",exchange="SZSE",industry="测试",list_status="L",list_date="20000101",delist_date=None)]
    elif api == "stock_company":
        rows = [dict(ts_code=code,com_name="测试甲股份有限公司",com_id="FICTIONAL",main_business="虚构样本")]
    elif api == "trade_cal":
        rows = [dict(exchange="SZSE",cal_date=d,is_open=int(d in {"20260102","20260105"})) for d in ["20260102","20260103","20260104","20260105"]]
    elif api == "daily":
        rows = [dict(ts_code=code,trade_date=d,open=10,high=12,low=9,close=c,vol=10,amount=100,pre_close=10,pct_chg=0) for d,c in [("20260102",10),("20260105",11)]]
    elif api == "adj_factor":
        rows = [dict(ts_code=code,trade_date=d,adj_factor=1) for d in ["20260102","20260105"]]
    elif api not in {"stock_basic", "namechange", "top10_holders", "dividend", "suspend_d"}:
        raise ValueError("Unknown mock market API")
    rows = rows[p.get("offset",0):p.get("offset",0)+p.get("limit",1000)]
    fields = list(dict.fromkeys(k for r in rows for k in r))
    return dict(code=0,data=dict(fields=fields, items=[[r.get(k) for k in fields] for r in rows]))


class FrozenNews:
    name = "fictional-frozen-news"
    license = "synthetic test data"

    def discover(self, query, limit, days):
        return [ArticleStub(self.name, "fixture://news/"+str(i), title="虚构事件样本"+str(i),
            published_at=f"2026-01-0{2 + min(i,3)}T08:00:00+00:00", lang="zh", extra={"index":i}) for i in range(len(NEWS))][:limit]


def mock_model(payload):
    if "tools" in payload:
        done = [m for m in payload["messages"] if m["role"] == "tool"]
        sequence = [("search_securities",dict(query="000001.SZ")), ("get_market_context",{}),
                    ("search_documents",{}), ("get_stock_knowledge",{}),
                    ("submit_data_job",dict(components=["market","news","knowledge"])),
                    ("get_stock_knowledge",{}), ("finish_research",{})]
        name, args = sequence[min(len(done),len(sequence)-1)]
        message = dict(role="assistant",content=None,tool_calls=[dict(id="call_"+str(len(done)),type="function",function=dict(name=name,arguments=json_text(args)))])
    else:
        # Frozen outputs independent of extraction implementation; locate the supplied fixture body.
        import ast
        data = ast.literal_eval(payload["messages"][-1]["content"])
        item = next(n for n in NEWS if n["body"] == data["body"])
        events = []
        if item["kind"]:
            quote = item["body"]
            events.append(dict(company_id="issuer:000001.SZ",event_type=item["kind"],state=item["state"],summary=quote,
                evidence=encode(EvidenceRef(data["document"]["version_id"],1,0,len(quote),quote)),
                business_date=item.get("business_date"),amount_text=item.get("amount"),identity_key=item.get("identity")))
        message = dict(role="assistant",content=json_text(dict(events=events)))
    return dict(choices=[dict(message=message)],usage=dict(total_tokens=100))


@contextmanager
def mock_server():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                value = market_response(payload) if self.path == "/market" else mock_model(payload)
                raw = json_text(value).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except Exception:
                self.send_error(500, "Invalid synthetic fixture request")
    server = ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run_demo(output):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with mock_server() as url:
        config = AppConfig(database=output/"research.sqlite3", artifacts=output/"artifacts",
            model=ModelConfig(base_url=url+"/v1",model="fictional-local-mock",json_output=True,tool_calling=True),
            max_usage_tokens=500000, max_seconds=120)
        repo = Repository(config)
        opener = build_opener()
        def transport(payload):
            with opener.open(Request(url+"/market",data=json_text(payload).encode(),headers={"Content-Type":"application/json"}),timeout=5) as response:
                return json.loads(response.read())
        market = MarketAdapter(repo,TushareClient("FICTIONAL-LOCAL-ONLY",cache_dir=output/"market_raw",resume=True,min_interval=0,transport=transport))
        news = NewsAdapter(repo,FrozenNews(),SourceCapabilities(historical_search=True,exact_dates=True),
            fetch=lambda stub: NEWS[stub.extra["index"]]["body"],
            convert=lambda raw,url:SimpleNamespace(title="虚构样本",published_at="",body_markdown=raw,body_text=raw))
        model = ModelClient(repo)
        jobs = JobService(repo,market,news,Processor(repo,model,"llm"))
        runtime = ResearchRuntime(repo,jobs,model)
        session = runtime.create("000001.SZ","2026-01-02","2026-01-05",mode="model")
        waiting = runtime.run(session["id"])
        if waiting["status"] != "waiting":
            raise AssertionError("Expected durable waiting checkpoint: " + str(waiting.get("gaps")))
        job = jobs.run(waiting["job_id"])
        # Reconstruct the application objects to prove persisted session recovery.
        resumed = ResearchRuntime(Repository(config),jobs,model).run(session["id"])
        if resumed["status"] != "success" or job["status"] != "success":
            raise AssertionError("Protocol acceptance failed: " + str(dict(session=resumed["status"],job=job)))
        report = resumed["report"]
        verify_snapshot(repo,report["snapshot_id"])
        assert report["market_calculations"]["rows"] == 2
        assert abs(report["market_calculations"]["close_change_fraction"] - .1) < 1e-12
        assert any(e["relation"] == "conflict" for e in report["events"])
        assert any(e["relation"] == "update" for e in report["events"])
        historical = repo.knowledge("2026-01-06T00:00:00+00:00")
        assert not historical
        acceptance = dict(status="passed", session_id=session["id"], job_id=job["id"],
            scope="fictional frozen market/news plus local HTTP mock LLM, native tools, worker and resume",
            report=resumed["artifacts"], snapshot_id=report["snapshot_id"], facts=len(report["facts"]),
            historical_leakage=False, real_services_tested=False,
            extraction_quality="canned protocol fixtures only; no independent quality or prediction claim")
        (output/"acceptance.json").write_text(json.dumps(acceptance,ensure_ascii=False,indent=2),encoding="utf-8")
        return acceptance
