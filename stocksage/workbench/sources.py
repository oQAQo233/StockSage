"""Local data source selection, refresh and revision checks."""
from hashlib import sha256
import json
from pathlib import Path
from threading import Lock

from ..analysis.network import build_network
from .data import database_snapshot, load_batches
from .views import normalize


class Sources:
    def __init__(self, config):
        self.config = config.resolve()
        self.cache = {}
        self.lock = Lock()

    def options(self):
        entries = json.loads(self.config.read_text(encoding="utf-8-sig"))["sources"]
        return {k: v for k, v in entries.items()
                if not v.get("optional") or (self.config.parent/v["path"]).is_file()}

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
                data = load_batches(path, database, include_cutoff=True)
            elif kind=="sqlite":
                data=database_snapshot(path,self.config.parent/entry["artifacts"] if entry.get("artifacts") else None,
                                       run_id=entry.get("run_id"))
            elif kind=="json":
                data=normalize(json.loads(path.read_text(encoding="utf-8-sig")))
            else:
                raise ValueError("Unknown source")
            if not data["stocks"] or stamp!=signature():
                raise ValueError("Empty or changing dataset")
            # 缓存前检查图谱所需字段，避免发布无法展示的数据版本。
            build_network(data)
            data["revision"]=sha256(json.dumps(data,sort_keys=True,allow_nan=False).encode()).hexdigest()[:16]
            self.cache[key]=(stamp,data)
            return data
