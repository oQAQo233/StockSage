"""Schema.org 重映射命令行。

    python -m newskg.remap.cli init
    python -m newskg.remap.cli run --stage entities --entity-batch 24 --workers 4
    python -m newskg.remap.cli run --stage relations --relation-batch 16 --workers 4
    python -m newskg.remap.cli run --stage all
    python -m newskg.remap.cli stats
    python -m newskg.remap.cli export

重复执行同一命令是幂等的：已写入的节点/三元组会跳过，模型响应按批缓存在
输出库中，缺失或失败的条目才重新请求；--force 才会重跑并覆盖。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from .. import config
from . import store
from . import pipeline


def _default_out() -> Path:
    return pipeline._default_out_dir()


def _open_out(out_dir: Path) -> sqlite3.Connection:
    conn = store.connect(out_dir / "remap.sqlite3")
    store.ensure_schema(conn)
    return conn


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="newskg.remap", description="将既有新闻知识图谱按 Schema.org 重新标注")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("init", "run", "stats", "export"):
        p = sub.add_parser(name)
        p.add_argument("--input", default=str(config.DB_PATH), help="源知识图谱 SQLite（只读）")
        p.add_argument("--out-dir", default=str(_default_out()), help="输出目录（默认 out/schema_remap）")
        if name == "run":
            p.add_argument("--stage", choices=["all", "entities", "relations"], default="all")
            p.add_argument("--model", default=None, help="覆盖 NEWSKG_REMAP_MODEL")
            p.add_argument("--entity-batch", type=int, default=24)
            p.add_argument("--relation-batch", type=int, default=16)
            p.add_argument("--workers", type=int, default=4)
            p.add_argument("--limit", type=int, default=None, help="本轮最多处理多少条待标项（试跑用）")
            p.add_argument("--rounds", type=int, default=2, help="对缺失/无效项最多重试几个回合并保留有效项")
            p.add_argument("--force", action="store_true", help="忽略已有 remap 表重新标注并覆盖（缓存仍生效）")
        if name == "export":
            p.add_argument("--stats", action="store_true", help="同时打印统计 JSON")
    args = ap.parse_args(argv)
    in_path = Path(args.input)
    out_dir = Path(args.out_dir)

    if args.cmd == "init":
        out_dir.mkdir(parents=True, exist_ok=True)
        conn = _open_out(out_dir)
        in_conn = pipeline._open_input(in_path)
        store.set_meta(conn, "input_db", str(in_path.resolve()))
        pipeline.sync_source(conn, in_conn, in_path)
        entities, triples = pipeline.load_source_items(in_conn)
        in_conn.close()
        _print(
            {
                "output_db": str(out_dir / "remap.sqlite3"),
                "input": str(in_path.resolve()),
                "source_nodes": len(entities),
                "source_triples": len(triples),
            }
        )
        conn.close()
        return 0

    if args.cmd == "run":
        result = pipeline.run_remap(
            input_db=in_path,
            out_dir=out_dir,
            stage=args.stage,
            model=args.model,
            entity_batch=args.entity_batch,
            relation_batch=args.relation_batch,
            workers=args.workers,
            limit=args.limit,
            force=args.force,
            rounds=args.rounds,
        )
        summary = {
            "output_db": result["output_db"],
            "model": result["model"],
            "stage": result["stage"],
            "source_nodes": result["nodes"],
            "source_triples": result["triples"],
        }
        for key in ("entities", "relations", "derived", "files"):
            if key in result:
                summary[key] = result[key]
        st = result["stats"]
        summary["totals"] = {
            "entities_remapped": st["entities"]["total_nodes"],
            "entity_types": st["entities"]["distinct_entity_types"],
            "triples_remapped": st["relations"]["total_triples"],
            "triple_dispositions": st["relations"]["by_disposition"],
        }
        _print(summary)
        return 0

    # stats / export
    conn = _open_out(out_dir)
    stats = pipeline.compute_stats(conn)
    if args.cmd == "export":
        files = pipeline.write_report(conn, out_dir, stats)
        if args.stats:
            _print({"stats": stats, "files": files})
        else:
            _print(files)
    else:
        _print(stats)
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
