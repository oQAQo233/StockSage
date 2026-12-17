"""本地只读展示服务；静态资源白名单，无任意文件访问接口。"""
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

WEB = Path(__file__).parent / "web"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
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
    class Handler(BaseHTTPRequestHandler):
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

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path in {"/api/research", "/api/graph/global", "/api/topics", "/api/events", "/api/datasets"}:
                from .workbench import from_dashboard
                from .network import build_network
                from .sources import Sources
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
                        return self.send(200,dict(names=names,key=key,revision=revision))
                    if query.get("revision",[revision])[0]!=revision:
                        return self.send(409,dict(error="数据版本已变更，请刷新"))
                    if url.path == "/api/events":
                        from .impact import analyze
                        return self.send(200,analyze(data,query.get("aid",[""])[0]))
                except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration, sqlite3.Error):
                    return self.send(422,dict(error="无法读取数据，请检查格式、关联任务和数据文件",
                                              names=names))
                if url.path == "/api/topics":
                    from .topics import build_topics
                    return self.send(200, build_topics(data))
                return self.send(200, data if url.path == "/api/research" else build_network(data))
            if report is None:
                asset = "/research" if url.path == "/" else url.path
                if asset not in {"/research", "/research.css", "/research.js", "/relations.js",
                                 "/dataset.js", "/events", "/events.js", "/events.css",
                                 "/global", "/global.css", "/global.js", "/paths.js",
                                 "/compare", "/compare.js", "/compare.css",
                                 "/topics", "/topics.css", "/topics.js"}:
                    return self.send(404, dict(error="资源不存在"))
                filename, mime = ASSETS[asset]
                return self.send(200, (WEB / filename).read_bytes(), mime)
            if url.path == "/graph/interactive":
                from . import visualization
                symbol = parse_qs(url.query).get("symbol", [None])[0]
                if symbol and symbol not in report["reports"]:
                    return self.send(404, dict(error="未知股票代码"))
                try:
                    visualizer = visualization
                    graph = visualizer.select_graph(visualizer.report_graph(report, symbol),limit=1000)
                    with TemporaryDirectory() as folder:
                        path = visualizer.render_graph(graph,Path(folder)/"graph.html")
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
