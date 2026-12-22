import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from http.server import ThreadingHTTPServer
from urllib.request import urlopen
from urllib.error import HTTPError
import unittest

from stocksage.workbench.server import make_handler
from stocksage.workbench.sources import Sources
from stocksage.workbench.views import normalize
from stocksage.analysis.impact import analyze


class DynamicData(unittest.TestCase):
    def setUp(self):
        self.raw=json.loads((Path(__file__).parents[1]/"configs/example_market.json").read_text("utf8"))

    def test_windows(self):
        rows=analyze(normalize(self.raw),"contract-1")["results"]
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0]["anchor"],"2026-01-12")
        self.assertEqual(rows[0]["roles"][0]["role"],"采购方")
        self.assertAlmostEqual(rows[0]["post"]["1"],.952381)
        self.assertEqual(rows[2]["paths"][0]["via"],"EX2")
        self.raw["stocks"][0]["bars"]=self.raw["stocks"][0]["bars"][:7]
        row=analyze(normalize(self.raw),"contract-1")["results"][0]
        self.assertIsNone(row["post"]["3"])

    def test_reject_conflicts(self):
        self.raw["stocks"][0]["news"][0]["title"]="changed"
        with self.assertRaises(ValueError):
            normalize(self.raw)

    def test_live_replacement(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            config=root/"config.json"
            config.write_text(json.dumps(dict(sources={"live":dict(name="live",kind="json",path="data.json")})))
            path=root/"data.json"
            path.write_text(json.dumps(self.raw))
            with ThreadingHTTPServer(("127.0.0.1",0),make_handler(None,Sources(config))) as server:
                thread=Thread(target=server.serve_forever,daemon=True)
                thread.start()
                def read(url):
                    with urlopen(f"http://127.0.0.1:{server.server_port}"+url, timeout=5) as response:
                        return json.load(response)
                try:
                    rev=read("/api/datasets")["revision"]
                    query="/api/events?dataset=live&aid=contract-1"
                    self.assertAlmostEqual(read(query)["results"][0]["post"]["1"],.952381)
                    self.raw["stocks"][0]["bars"][6][1]=21
                    new=root/"new.json"
                    new.write_text(json.dumps(self.raw))
                    new.replace(path)
                    self.assertEqual(read(query)["results"][0]["post"]["1"],100)
                    with self.assertRaises(HTTPError) as error:
                        read(query+"&revision="+rev)
                    self.assertEqual(error.exception.code,409)
                    with self.assertRaises(HTTPError) as error:
                        read("/api/datasets?dataset=../config.json")
                    self.assertEqual(error.exception.code,404)
                    path.write_text("invalid")
                    with self.assertRaises(HTTPError) as error:
                        read("/api/research")
                    self.assertEqual(error.exception.code,422)
                finally:
                    server.shutdown()
                    thread.join(timeout=2)
