"""Tushare 协议、范围、时间、证据和部分失败测试；全部数据为虚构，不访问外网。"""
from contextlib import closing
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, build_opener

from stocksage.tushare import MarketKnowledgeBase, StockScope, TushareClient, TushareError, collect_market_data


def response(rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    return dict(code=0, data=dict(fields=fields, items=[[r.get(k) for k in fields] for r in rows]))


class Provider:
    """同时模拟分页、股票过滤和权限失败。"""
    def __init__(self):
        self.calls = []
        self.fail = set()
        self.invalid_prices = False
        self.holder_override = None
        self.missing_prices = False

    def __call__(self, payload):
        self.calls.append(payload)
        api, p = payload["api_name"], payload["params"]
        if api in self.fail:
            return dict(code=2002, msg="当前账号没有该接口权限")
        code = p.get("ts_code", "000001.SZ")
        rows = []
        if api == "stock_basic":
            rows = [dict(ts_code="000001.SZ",name="测试甲",fullname="测试甲股份有限公司",exchange="SZSE",industry="银行",list_status="L",list_date="19910403",delist_date=None),
                    dict(ts_code="600000.SH",name="测试乙",fullname="测试乙股份有限公司",exchange="SSE",industry="银行",list_status="L",list_date="19991110",delist_date=None),
                    dict(ts_code="000002.SZ",name="已退市样例",exchange="SZSE",industry="银行",list_status="D",list_date="19910101",delist_date="20250101")]
            rows = [r for r in rows if r["exchange"] == p["exchange"] and r["list_status"] == p["list_status"]]
        elif api == "stock_company":
            rows = [dict(ts_code=code,com_name="测试甲股份有限公司" if code=="000001.SZ" else "测试乙股份有限公司",com_id="TEST-USCC",main_business="测试业务")]
        elif api == "trade_cal":
            first=date.fromisoformat("2026-01-02")
            rows = [dict(exchange=p["exchange"],cal_date=(first+timedelta(days=i)).strftime("%Y%m%d"),
                         is_open=int(i in {0,3}),pretrade_date="20251231") for i in range(4)]
        elif api == "daily":
            rows = [dict(ts_code=code,trade_date=d,open=10,high=12,low=9,close=11,vol=1.23,amount=2.5,pre_close=10,pct_chg=10) for d in ("20260102","20260105")]
            if self.invalid_prices:
                rows[-1]["high"] = 8
            if self.missing_prices:
                rows = rows[:1]
        elif api == "adj_factor":
            rows = [dict(ts_code=code,trade_date=d,adj_factor=1.2) for d in ("20260102","20260105")]
        elif api == "namechange":
            rows = [dict(ts_code=code,name="历史名称",start_date="20200101",end_date=None,ann_date="20191231",change_reason="测试更名")]
        elif api == "top10_holders":
            rows = [dict(ts_code=code,end_date="20250930",ann_date="20251031",holder_name="旧股东",hold_amount=20,hold_ratio=20,holder_type="个人"),
                    dict(ts_code=code,end_date="20251231",ann_date="20260103",holder_name="测试乙股份有限公司",hold_amount=50,hold_ratio=50,holder_type="一般法人"),
                    dict(ts_code=code,end_date="20251231",ann_date="20260201",holder_name="未来股东",hold_amount=40,hold_ratio=40,holder_type="个人")]
            if self.holder_override:
                rows = self.holder_override
            if "period" in p:
                rows = [r for r in rows if r["end_date"] == p["period"]]
        elif api == "dividend":
            rows = [dict(ts_code=code,end_date="20241231",ann_date="20251220",imp_ann_date="20251225",record_date="20260102",ex_date="20260105",pay_date="20260105",div_listdate=None,div_proc="实施",cash_div_tax=.5,cash_div=None,stk_div=.1),
                    dict(ts_code=code,end_date="20231231",ann_date="20240401",ex_date="20240501",div_proc="实施",cash_div_tax=.3,stk_div=0)]
        elif api == "suspend_d":
            rows = [dict(ts_code=code,trade_date="20260105",suspend_type="S",suspend_timing="10:00-10:30")]
        else:
            raise AssertionError(f"未知 API: {api}")
        return response(rows[p.get("offset",0):p.get("offset",0)+p.get("limit",1000)])


class TushareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.provider = Provider()
        self.client = TushareClient("SECRET-FOR-TEST", cache_dir=self.root/"raw", min_interval=0,
                                    transport=self.provider)
        self.db = self.root / "market.sqlite3"

    def collect(self, **kwargs):
        defaults = dict(scope=StockScope(symbols=("000001.SZ",)), start_date="2026-01-02",
                        end_date="2026-01-05", db_path=self.db, client=self.client)
        defaults.update(kwargs)
        return collect_market_data(**defaults)

    def test_scope_intersection_status_and_listing_dates(self):
        rows = self.provider({"api_name":"stock_basic","params":{"exchange":"SZSE","list_status":"L"}})
        raw = self.client._rows(rows)
        scope = StockScope(exchanges=("SZSE",),industries=("银行",),code_start="000001",code_end="000001")
        self.assertEqual([r["ts_code"] for r in scope.select(raw,"2026-01-01","2026-12-31")],["000001.SZ"])
        with self.assertRaises(ValueError):
            StockScope(symbols=("000001",))
        with self.assertRaises(ValueError):
            StockScope(code_start="999999",code_end="000001")

    def test_pagination_and_ignored_offset_fail_explicitly(self):
        calls = []
        def paged(payload):
            calls.append(payload)
            return response([dict(n=i) for i in range(payload["params"]["offset"],min(5,payload["params"]["offset"]+2))])
        self.client._transport = paged
        self.assertEqual(sum(len(p.rows) for p in self.client.pages("demo",page_size=2)),5)
        self.assertEqual([r["params"]["offset"] for r in calls],[0,2,4])
        self.client._transport = lambda p: response([dict(n=1),dict(n=2)])
        with self.assertRaisesRegex(TushareError,"重复"):
            list(self.client.pages("broken",page_size=2))

    def test_permission_is_not_retried_and_token_not_logged(self):
        self.client._transport = lambda p: dict(code=2002,msg="没有权限 SECRET-FOR-TEST")
        with self.assertRaises(TushareError) as error:
            self.client.query("daily")
        self.assertNotIn("SECRET-FOR-TEST",str(error.exception))
        self.assertFalse(list((self.root/"raw").rglob("*.json")))

    def test_transient_network_error_retries(self):
        responses = iter([TimeoutError("timed out"),response([dict(ok=1)])])
        def transport(payload):
            value = next(responses)
            if isinstance(value,Exception):
                raise value
            return value
        self.client._transport = transport
        with patch("stocksage.tushare.client.time.sleep"):
            self.assertEqual(self.client.query("demo").rows,[dict(ok=1)])

    def test_bad_protocol_is_not_empty_success(self):
        self.client._transport = lambda p: dict(code=0,data=dict(fields=["one"],items=[[1,2]]))
        with self.assertRaisesRegex(TushareError,"不匹配"):
            self.client.query("demo")

    def test_http_json_protocol_against_local_server(self):
        class Server(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                self.server.payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                raw=json.dumps(response([dict(value="测试响应")])).encode()
                self.send_response(200)
                self.send_header("Content-Length",str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        server=ThreadingHTTPServer(("127.0.0.1",0),Server)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        wire=TushareClient("WIRE-SECRET",cache_dir=self.root/"wire",min_interval=0)
        opener=build_opener()
        def local_route(request, timeout):
            self.assertEqual(request.full_url,"https://api.tushare.pro")
            return opener.open(Request(f"http://127.0.0.1:{server.server_port}",data=request.data,
                                       headers=dict(request.headers)),timeout=timeout)
        try:
            with patch.object(wire._opener,"open",side_effect=local_route):
                result=wire.query("demo",dict(ts_code="000001.SZ"),"value")
            self.assertEqual(result.rows,[dict(value="测试响应")])
            self.assertEqual(server.payload["token"],"WIRE-SECRET")
            self.assertEqual(server.payload["fields"],"value")
            self.assertNotIn("WIRE-SECRET",Path(result.raw_ref).read_text(encoding="utf-8"))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_cached_response_preserves_receipt_and_integrity(self):
        first = self.client.query("stock_company",dict(ts_code="000001.SZ"))
        self.client.resume = True
        self.client._transport = lambda p: self.fail("缓存重放不应联网")
        second = self.client.query("stock_company",dict(ts_code="000001.SZ"))
        self.assertEqual(first,second)
        self.assertNotIn("SECRET-FOR-TEST",Path(first.raw_ref).read_text(encoding="utf-8"))
        content=json.loads(Path(first.raw_ref).read_text(encoding="utf-8"))
        content["response"]["data"]["items"][0][1]="被修改"
        Path(first.raw_ref).write_text(json.dumps(content),encoding="utf-8")
        with self.assertRaisesRegex(TushareError,"校验失败"):
            self.client.query("stock_company",dict(ts_code="000001.SZ"))

    def test_end_to_end_scope_units_actions_and_provenance(self):
        report = self.collect()
        self.assertEqual(report["status"],"success",report)
        self.assertEqual(report["selected_symbols"],["000001.SZ"])
        kb = MarketKnowledgeBase(self.db)
        context = kb.stock_context("000001.SZ",start_date="2026-01-02",end_date="2026-01-05")
        self.assertEqual(len(context["prices"]),2)
        self.assertEqual(context["prices"][0]["volume_shares"],123)
        self.assertEqual(context["prices"][0]["turnover_cny"],2500)
        self.assertEqual(context["prices"][0]["price_basis"],"unadjusted")
        self.assertEqual(len(context["corporate_actions"]),2)
        dividend=next(r for r in context["corporate_actions"] if r["action_type"]=="dividend_and_bonus")
        self.assertEqual(dividend["ann_date"],"2025-12-20")
        self.assertIsNone(dividend["cash_per_share_after_tax"])
        self.assertEqual([r["holder_name"] for r in context["shareholdings"]],["测试乙股份有限公司"])
        holding=next(r for r in context["graph"]["edges"] if r["predicate"]=="holds_shares")
        self.assertEqual(holding["hold_ratio"],.5)
        self.assertEqual(holding["identity_resolution"],"unresolved_holder_name")
        self.assertTrue(holding["_provenance"]["request_id"])
        self.assertEqual(kb.verify_raw()["status"],"passed")
        with closing(kb.connect()) as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(),[])
        self.assertFalse(kb.records("price",ts_code="600000.SH"))

    def test_multi_stock_exact_legal_name_link_is_not_control(self):
        report=self.collect(scope=StockScope(symbols=("000001.SZ","600000.SH")))
        self.assertEqual(report["status"],"success")
        edges=MarketKnowledgeBase(self.db).stock_context("000001.SZ")["graph"]["edges"]
        relation=next(r for r in edges if r["predicate"]=="holds_shares")
        self.assertEqual(relation["subject"],"issuer:600000.SH")
        self.assertEqual(relation["identity_resolution"],"exact_provider_legal_name")
        self.assertFalse(any(r["predicate"]=="controls" for r in edges))

    def test_as_of_and_conservative_disclosure_date(self):
        self.collect()
        kb=MarketKnowledgeBase(self.db)
        old=kb.stock_context("000001.SZ",as_of="2026-01-03T12:00:00+08:00")
        self.assertFalse(old["prices"])
        self.assertFalse(old["companies"])
        historical=kb.stock_context("000001.SZ",as_of="2026-01-03T12:00:00+08:00",availability="disclosed_assumption")
        self.assertEqual(len(historical["prices"]),1)
        self.assertEqual(historical["shareholdings"][0]["holder_name"],"旧股东")
        self.assertFalse(historical["companies"])
        later=kb.stock_context("000001.SZ",as_of="2026-01-04T00:00:00+08:00",availability="disclosed_assumption")
        self.assertEqual([r["holder_name"] for r in later["shareholdings"]],["测试乙股份有限公司"])
        with self.assertRaises(ValueError):
            kb.stock_context("000001.SZ",as_of="2026-01-04")

    def test_partial_permission_does_not_hide_other_success(self):
        self.provider.fail.add("adj_factor")
        report=self.collect()
        self.assertEqual(report["status"],"partial")
        self.assertTrue(any(t["api"]=="adj_factor" and t["status"]=="failed" for t in report["tasks"]))
        self.assertEqual(report["counts"]["price"],2)
        self.assertNotIn("adjustment",report["counts"])
        with self.assertRaisesRegex(RuntimeError,"partial"):
            self.collect(strict=True)

    def test_missing_symbol_stops_before_prices(self):
        report=self.collect(scope=StockScope(symbols=("999999.SZ",)))
        self.assertEqual(report["status"],"failed")
        self.assertFalse(any(c["api_name"]=="daily" for c in self.provider.calls))

    def test_resume_is_idempotent_and_keeps_failed_tasks_retryable(self):
        first=self.collect()
        with closing(sqlite3.connect(self.db)) as connection:
            count=connection.execute("SELECT COUNT(*) FROM kb_records").fetchone()[0]
        self.client.resume=True
        self.client._transport=lambda p:self.fail("成功缓存不应重复请求")
        second=self.collect(resume=True)
        self.assertEqual(second["status"],"success",second)
        self.assertEqual(first["counts"],second["counts"])
        with closing(sqlite3.connect(self.db)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM kb_records").fetchone()[0],count)
        self.assertNotEqual(first["run_id"],second["run_id"])

    def test_invalid_price_task_is_atomic_and_raw_remains(self):
        self.provider.invalid_prices=True
        report=self.collect()
        self.assertEqual(report["status"],"partial")
        kb=MarketKnowledgeBase(self.db)
        self.assertFalse(kb.records("price"))
        self.assertTrue(list((self.root/"raw").rglob("*.json")))
        self.assertEqual(kb.verify_raw()["status"],"passed")

    def test_corrupt_raw_file_detected_by_knowledge_base(self):
        self.collect()
        path=next((self.root/"raw").rglob("*.json"))
        path.write_bytes(path.read_bytes()+b" ")
        self.assertEqual(MarketKnowledgeBase(self.db).verify_raw()["status"],"failed")

    def test_revised_shareholder_batch_removes_old_names(self):
        self.collect()
        self.provider.holder_override=[dict(ts_code="000001.SZ",end_date="20251231",ann_date="20260103",
            holder_name="修订后的新股东",hold_amount=30,hold_ratio=30,holder_type="个人")]
        self.collect()
        context=MarketKnowledgeBase(self.db).stock_context("000001.SZ")
        self.assertEqual([r["holder_name"] for r in context["shareholdings"]],["修订后的新股东"])
        edges=[e for e in context["graph"]["edges"] if e["predicate"]=="holds_shares"]
        self.assertEqual(len(edges),1)

    def test_coverage_missing_trading_day_is_partial(self):
        self.provider.missing_prices=True
        report=self.collect()
        self.assertEqual(report["status"],"partial")
        self.assertEqual(report["coverage"]["000001.SZ"]["missing_price_dates"],["2026-01-05"])

    def test_resume_retries_previous_permission_failure(self):
        self.provider.fail.add("adj_factor")
        self.assertEqual(self.collect()["status"],"partial")
        self.provider.fail.clear()
        self.provider.calls.clear()
        self.client.resume=True
        report=self.collect(resume=True)
        self.assertEqual(report["status"],"success",report)
        self.assertEqual({r["api_name"] for r in self.provider.calls},{"adj_factor"})


if __name__ == "__main__":
    unittest.main()
