"""Compare frozen mappings after inference. Export audit queues, not gold labels."""
import argparse
from collections import Counter
from contextlib import closing
import csv
from hashlib import sha256
import json
from pathlib import Path

from freeze import DEFAULT, NEWS, readonly


def write_csv(path, columns, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns.split())
        writer.writerows(rows)


def compare(db, old, out):
    facts = "triple_id,subject,predicate,object,article_id"
    if list(db.execute(f"SELECT {facts} FROM fact ORDER BY 1")) != list(
            old.execute(f"SELECT {facts} FROM source_triples ORDER BY 1")):
        raise ValueError("Different source facts")
    current = dict(db.execute("SELECT name,count(type) FROM entity GROUP BY name"))
    baseline = {name: (kind, json.loads(extra or "[]")) for name, kind, extra in
                old.execute("SELECT entity,primary_type,secondary_types FROM entity_remap")}
    legacy = dict(old.execute("SELECT triple_id,disposition FROM triple_remap"))
    mapped = dict(db.execute("SELECT triple_id,property FROM mapping"))
    if current.keys() != baseline.keys() or mapped.keys() != legacy.keys():
        raise ValueError("Different evaluation populations")
    by_type = Counter()
    for name, (kind, extra) in baseline.items():
        group = "multiple" if extra else ("single" if kind else "none")
        by_type[group, bool(current[name])] += 1
    by_relation = Counter((mode, bool(mapped[tid])) for tid, mode in legacy.items())
    result = {"names": {key: [by_type[key, False], by_type[key, True]]
                        for key in ("none", "single", "multiple")},
              "facts": {key: [by_relation[key, False], by_relation[key, True]]
                        for key in sorted(set(legacy.values()))}}
    # Sampling is independent of row order. Include every former multi-type and untyped name.
    def ranking(value):
        return sha256(("stocksage-dbo:" + value).encode()).digest()

    selected = set(sorted(current, key=ranking)[:500])
    selected.update(n for n, (kind, extra) in baseline.items() if extra or not kind)
    audit = []
    seen = {}
    for tid, a, b in db.execute("SELECT * FROM endpoint ORDER BY triple_id"):
        seen.setdefault(a, tid)
        seen.setdefault(b, tid)
    for key, name, canonical, sid, label, kind, method in db.execute("SELECT * FROM entity ORDER BY id"):
        if name in selected:
            audit.append((key, name, canonical, sid, label, seen[key], kind, method))
    write_csv(out / "entities.csv", "id name canonical sense_id sense_label example_triple type method", audit)
    sample = set(sorted(mapped, key=ranking)[:500])
    rows = db.execute("""SELECT triple_id,article_id,subject,predicate,object,property,reverse,status
                         FROM claim ORDER BY triple_id""")
    write_csv(out / "relations.csv", "triple_id article_id subject predicate object property reverse status",
              (row for row in rows if row[0] in sample))
    write_csv(out / "gaps.csv", "predicate status count", db.execute("""
        SELECT predicate,status,count(*) FROM claim WHERE property IS NULL
        GROUP BY predicate,status ORDER BY 3 DESC,1,2"""))
    write_csv(out / "alignment.csv", "id name type issuer_id issuer method example_triple",
              ((*row, seen[row[0]]) for row in db.execute("""
        SELECT e.id,e.name,e.type,a.issuer_id,s.label,a.method FROM alignment a
        JOIN entity e ON a.entity_id=e.id JOIN stock s ON s.id=a.issuer_id ORDER BY 1,4""")))
    write_csv(out / "stock_fields.csv", "record field count dbpedia_property", db.execute("""
        SELECT kind,j.key,count(*),CASE WHEN kind='Security' AND j.key='exchange'
        THEN 'stockExchange (issuer)' END FROM stock,json_each(stock.props) j
        GROUP BY kind,j.key ORDER BY 1,2"""))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=DEFAULT / "offline")
    parser.add_argument("--baseline", type=Path, default=NEWS / "out/schema_remap/remap.sqlite3")
    args = parser.parse_args()
    with closing(readonly(args.run / "graph.sqlite3")) as graph, closing(readonly(args.baseline)) as base:
        report = compare(graph, base, args.run)
        text = json.dumps(report, indent=2)
        (args.run / "comparison.json").write_text(text + "\n", encoding="utf-8")
        print(text)
