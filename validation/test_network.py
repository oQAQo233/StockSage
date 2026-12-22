import unittest
import json
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.request import urlopen

from stocksage.analysis.network import build_network
from stocksage.workbench.server import make_handler


def report(code, aid, role="subject"):
    article = dict(ids=[aid], title="Title", source="Test", time="2026-11-01",
                   quotes=["Source excerpt"], events=[], relations=[dict(
                       subject=code if role=="subject" else "Shared name",
                       predicate="link", object="Shared name" if role=="subject" else code,
                       role=role, quote="Evidence")])
    return dict(name=code, code=code, news=[article])


class NetworkTests(unittest.TestCase):
    def test_global_routes(self):
        data = dict(label="test", stocks=[report("A", "1")])
        with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(None, data)) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                for path in ("/global", "/global.css", "/global.js", "/paths.js", "/research?code=A&aid=1",
                             "/compare", "/compare.css", "/compare.js",
                             "/topics", "/topics.css", "/topics.js", "/api/topics"):
                    with urlopen(base + path, timeout=4) as response:
                        self.assertEqual(response.status, 200)
                with urlopen(base + "/api/graph/global", timeout=4) as response:
                    self.assertEqual(json.load(response), build_network(data))
            finally:
                server.shutdown()
                worker.join(timeout=2)

    def test_shared_article_and_direction(self):
        data = dict(label="test", stocks=[report("A", "1"), report("B", "1", "object")])
        graph = build_network(data)
        self.assertEqual(graph["version"], build_network(data)["version"])
        self.assertEqual(sum(n["kind"] == "news" for n in graph["nodes"]), 1)
        claims = [e for e in graph["edges"] if e["kind"] == "claim"]
        self.assertEqual(claims[0]["a"], "stock:A")
        self.assertEqual(claims[0]["b"], claims[1]["a"])
        self.assertEqual(claims[1]["b"], "stock:B")
        self.assertEqual(claims[1]["evidence"][0]["quote"], "Evidence")

    def test_unresolved_names_and_titles_stay_separate(self):
        graph = build_network(dict(label="test", stocks=[report("A", "1"), report("B", "2")]))
        for kind in ("news", "entity"):
            self.assertEqual(sum(n["kind"] == kind for n in graph["nodes"]), 2)

    def test_event_participant_uses_code(self):
        stock = report("A", "1")
        stock["news"][0]["events"] = [dict(id="e", kind="financing", summary="Report",
            participants=[dict(name="Different alias", code="A", role="investor", quote="quote")])]
        graph = build_network(dict(label="test", stocks=[stock]))
        self.assertTrue(any(e["a"]=="stock:A" and e["b"]=="event:e" for e in graph["edges"]))
