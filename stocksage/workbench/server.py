"""本地只读展示服务；静态资源白名单，无任意文件访问接口。"""
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from .. import visualization
from ..analysis.impact import analyze
from ..analysis.fusion_reports import catalog, markdown, report as fusion_report
from ..analysis.network import build_network
from ..analysis.topics import build_topics
from . import chat as assistant
from .sources import Sources
from .views import from_dashboard

WEB = Path(__file__).parents[1] / "web"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/reports": ("reports.html", "text/html; charset=utf-8"),
          "/reports.js": ("reports.js", "text/javascript; charset=utf-8"),
          "/reports.css": ("reports.css", "text/css; charset=utf-8"),
          "/chat.js": ("chat.js", "text/javascript; charset=utf-8"),
          "/marked.umd.js": ("marked.umd.js", "text/javascript; charset=utf-8"),
          "/chat.css": ("chat.css", "text/css; charset=utf-8"),
          "/dataset.js": ("dataset.js", "text/javascript; charset=utf-8"),
          "/events": ("events.html", "text/html; charset=utf-8"),
          "/events.js": ("events.js", "text/javascript; charset=utf-8"),
          "/events.css": ("events.css", "text/css; charset=utf-8"),
          "/topics": ("topics.html", "text/html; charset=utf-8"),
          "/topics.css": ("topics.css", "text/css; charset=utf-8"),
          "/topics.js": ("topics.js", "text/javascript; charset=utf-8"),
          "/compare": ("compare.html", "text/html; charset=utf-8"),
          "/compare.js": ("compare.js", "text/javascript; charset=utf-8"),
          "/compare.css": ("compare.css", "text/css; charset=utf-8"),
          "/global": ("global.html", "text/html; charset=utf-8"),
          "/global.css": ("global.css", "text/css; charset=utf-8"),
          "/global.js": ("global.js", "text/javascript; charset=utf-8"),
          "/paths.js": ("paths.js", "text/javascript; charset=utf-8"),
          "/research": ("research.html", "text/html; charset=utf-8"),
          "/research.css": ("research.css", "text/css; charset=utf-8"),
          "/research.js": ("research.js", "text/javascript; charset=utf-8"),
          "/relations.js": ("relations.js", "text/javascript; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8")}


def make_handler(report, workbench=None):
    model = assistant.configured_model()

    class Handler(BaseHTTPRequestHandler):
        server: ThreadingHTTPServer

        def log_message(self, fmt, *args):
            pass

        def send(self, status, body, content_type="application/json; charset=utf-8", inline_graph=False):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            policy = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
            if inline_graph:
                policy = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
            self.send_header("Content-Security-Policy", policy)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if urlsplit(self.path).path != "/api/chat":
                return self.send(404,dict(error="资源不存在"))
            host = self.headers.get("Host","")
            if (host not in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}
                    or self.headers.get("Origin") != "http://" + host
                    or self.headers.get_content_type() != "application/json"):
                return self.send(403,dict(error="请从本机工作台提问"))
            try:
                size = int(self.headers.get("Content-Length","0"))
                if not 0 < size <= 32768:
                    return self.send(413,dict(error="消息过长，请缩短问题"))
                payload = json.loads(self.rfile.read(size))
                if (not isinstance(payload,dict) or not isinstance(payload.get("context"),dict)
                        or not isinstance(payload.get("question"),str)
                        or not 0 < len(payload["question"].strip()) <= 800):
                    raise ValueError
            except (TypeError,ValueError):
                return self.send(400,dict(error="问题或页面信息无效"))
            # An already-open legacy tab may still promise local-only processing.
            if payload.get("ai") is False:
                return self.send(409,dict(error="助手已改为直接调用大模型，请刷新页面后重新提问"))
            self.handle_data(payload)

        def do_GET(self):
            self.handle_data()

        def handle_data(self, chat=None):
            url = urlsplit(self.path)
            if chat is not None or url.path in {"/api/research", "/api/graph/global", "/api/topics", "/api/events", "/api/datasets",
                                               "/api/reports", "/api/report"}:
                query = parse_qs(url.query)
                names = {}
                try:
                    if isinstance(workbench, Sources):
                        options = workbench.options()
                        key = query.get("dataset", [next(iter(options))])[0]
                        names = {k:v["name"] for k,v in options.items()}
                        if key not in options:
                            return self.send(404,dict(error="数据源不在清单中",names=names))
                        data = workbench.get(key)
                    else:
                        data = workbench if workbench is not None else from_dashboard(report)
                        key, names = "local", {"local":data["label"]}
                    revision = data.get("revision","local")
                    if url.path == "/api/datasets":
                        return self.send(200,dict(names=names,key=key,revision=revision,chat_model=bool(model),
                                                  reports="fusion" in data))
                    if chat is not None:
                        if query.get("dataset")!=[key] or query.get("revision")!=[revision]:
                            return self.send(409,dict(error="数据已更新，请刷新后重新提问"))
                        active_model = model
                        if "fusion" in data and chat.get("use_model") is not True:
                            active_model = None
                        elif "fusion" in data and active_model and chat.get("full_graph") is not True:
                            return self.send(409,dict(error="模型输入已扩展为新闻全文和图谱，请刷新并核对发送范围"))
                        return self.send(200,assistant.answer(data,chat,active_model))
                    if query.get("revision",[revision])[0]!=revision:
                        return self.send(409,dict(error="数据版本已变更，请刷新"))
                    if url.path in {"/api/reports", "/api/report"}:
                        if "fusion" not in data:
                            return self.send(404, dict(error="请切换到融合图谱数据源"))
                        if url.path == "/api/reports":
                            return self.send(200, catalog(data["fusion"]))
                        if len(query.get("aid", [])) + len(query.get("code", [])) != 1:
                            return self.send(400, dict(error="请选择一篇新闻或一只股票"))
                        try:
                            value = fusion_report(data["fusion"], code=query.get("code", [None])[0],
                                                  aid=query.get("aid", [None])[0])
                        except KeyError:
                            return self.send(404, dict(error="未找到对应的股票或新闻"))
                        if query.get("format") == ["md"]:
                            return self.send(200, markdown(value).encode(), "text/markdown; charset=utf-8")
                        return self.send(200, value)
                    if url.path == "/api/events":
                        return self.send(200,analyze(data,query.get("aid",[""])[0]))
                except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration, sqlite3.Error):
                    return self.send(422,dict(error="无法读取数据，请检查格式、关联任务和数据文件",
                                              names=names))
                if url.path == "/api/topics":
                    return self.send(200, build_topics(data))
                if url.path == "/api/research":
                    return self.send(200, {k:v for k,v in data.items() if k != "fusion"})
                return self.send(200, build_network(data))
            if report is None:
                asset = "/research" if url.path == "/" else url.path
                if asset not in {"/reports", "/reports.js", "/reports.css",
                                 "/research", "/research.css", "/research.js", "/relations.js", "/chat.js", "/chat.css",
                                 "/marked.umd.js", "/dataset.js", "/events", "/events.js", "/events.css",
                                 "/global", "/global.css", "/global.js", "/paths.js",
                                 "/compare", "/compare.js", "/compare.css",
                                 "/topics", "/topics.css", "/topics.js"}:
                    return self.send(404, dict(error="资源不存在"))
                filename, mime = ASSETS[asset]
                return self.send(200, (WEB / filename).read_bytes(), mime)
            if url.path == "/graph/interactive":
                symbol = parse_qs(url.query).get("symbol", [None])[0]
                if symbol and symbol not in report["reports"]:
                    return self.send(404, dict(error="未知股票代码"))
                try:
                    graph = visualization.select_graph(visualization.report_graph(report, symbol),limit=1000)
                    with TemporaryDirectory() as folder:
                        path = visualization.render_graph(graph,Path(folder)/"graph.html")
                        body = path.read_bytes()
                except ImportError:
                    return self.send(503,dict(error="交互图谱需要 PyVis，请运行 python -m pip install pyvis"))
                return self.send(200,body,"text/html; charset=utf-8",inline_graph=True)
            if url.path in ASSETS:
                filename, mime = ASSETS[url.path]
                return self.send(200, (WEB / filename).read_bytes(), mime)
            if url.path == "/api/health":
                return self.send(200, dict(status="ok", synthetic=report["dataset"]["synthetic"]))
            if url.path == "/api/stocks":
                return self.send(200, dict(stocks=report["stocks"], dataset=report["dataset"], quality=report["quality"], knowledge=report.get("knowledge", {}), agents=report["agents"], limitations=report["limitations"]))
            if url.path in {"/api/dashboard", "/api/graph"}:
                symbol = parse_qs(url.query).get("symbol", [report["stocks"][0]["symbol"]])[0]
                if symbol not in report["reports"]:
                    return self.send(404, dict(error="未知股票代码"))
                return self.send(200, report["reports"][symbol]["graph"] if url.path == "/api/graph" else report["reports"][symbol])
            return self.send(404, dict(error="资源不存在"))
    return Handler


def serve(report, host="127.0.0.1", port=8765, *, workbench=None):
    with ThreadingHTTPServer((host, port), make_handler(report, workbench)) as server:
        print(f"打开 http://{host}:{port}  查看演示，按 Ctrl+C 停止。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStockSage 已停止。", flush=True)
