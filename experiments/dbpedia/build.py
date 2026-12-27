"""Build a standalone SQLite research snapshot and an RDF N-Triples projection."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from urllib.parse import quote

if __package__:
    from .freeze import DEFAULT, readonly
    from .mapping import BROAD, DBO, OWL_SHA, Ontology, classify, relation
else:
    from freeze import DEFAULT, readonly
    from mapping import BROAD, DBO, OWL_SHA, Ontology, classify, relation


def news_nodes(db):
    senses = {}
    counts = Counter()
    for name, sid, label in db.execute("SELECT entity,sense_id,label FROM sense"):
        counts[name] += 1
        senses[name, sid] = label
    assigned = {(tid, role): sid for tid, role, sid in db.execute(
        "SELECT triple_id,role,sense_id FROM assignment")}
    aliases = dict(db.execute("SELECT alias,canonical FROM alias"))
    nodes = {}
    context = defaultdict(lambda: (set(), set()))
    for tid, s, p, o, aid in db.execute("SELECT triple_id,subject,predicate,object,article_id FROM fact"):
        pair = []
        for i, (name, role) in enumerate(((s, "subject"), (o, "object"))):
            sid = assigned.get((tid, role))
            # A sense annotation is local to one endpoint. Do not propagate it by name.
            label = senses[name, sid] if sid else ("未决" if counts[name] > 1 else None)
            scope = sid or (aid if label == "未决" else "")
            key = "news/" + sha256(json.dumps([name, scope], ensure_ascii=False).encode()).hexdigest()
            nodes[key] = (name, aliases.get(name, name), sid, label)
            context[key][i].add(p)
            pair.append(key)
        db.execute("INSERT INTO endpoint VALUES(?,?,?)", (tid, *pair))
    return nodes, context


def build(db, ontology, mapper=None):
    db.executescript("""
        CREATE TABLE term(name,kind,label,PRIMARY KEY(name,kind));
        CREATE TABLE hierarchy(child,parent,PRIMARY KEY(child,parent));
        CREATE TABLE restriction(property,side,uri);
        CREATE TABLE endpoint(triple_id TEXT PRIMARY KEY,subject_id,object_id);
        CREATE TABLE entity(id TEXT PRIMARY KEY,name,canonical,sense_id,sense_label,type,method);
        CREATE TABLE alignment(entity_id,issuer_id,method,PRIMARY KEY(entity_id,issuer_id));
        CREATE TABLE mapping(triple_id TEXT PRIMARY KEY,property,reverse,status);
        CREATE TABLE node(id TEXT PRIMARY KEY,label,type);
        CREATE TABLE edge(src,property,dst,literal,origin,CHECK((dst IS NULL)!=(literal IS NULL)));
        CREATE INDEX outgoing ON edge(src,property);
        CREATE INDEX incoming ON edge(dst,property);
        CREATE INDEX named ON entity(name);
        CREATE VIEW claim AS SELECT f.*,e.subject_id,e.object_id,m.property,m.reverse,m.status
          FROM fact f JOIN endpoint e USING(triple_id) JOIN mapping m USING(triple_id);
    """)
    db.executemany("INSERT INTO term VALUES(?,?,?)",
                   [(name, kind, label) for (name, kind), label in ontology.terms.items()])
    db.executemany("INSERT INTO hierarchy VALUES(?,?)",
                   [(c, p) for c, parents in ontology.parents.items() for p in sorted(parents)])
    db.executemany("INSERT INTO restriction VALUES(?,?,?)",
                   [(p, side, uri) for p, rules in ontology.constraints.items() for side, uri in rules])
    catalog = defaultdict(set)
    names = defaultdict(set)
    types = {}
    for issuer, full, short, props in db.execute("""
            SELECT c.id,c.label,s.label,s.props FROM stock_edge e JOIN stock c ON c.id=e.src
            JOIN stock s ON s.id=e.dst WHERE e.rel='issues' ORDER BY c.id"""):
        catalog[full].add(issuer)
        names[short].add(issuer)
        types[issuer] = "Bank" if full.endswith("银行股份有限公司") else "Company"
        db.execute("INSERT INTO node VALUES(?,?,?)", (issuer, full, types[issuer]))
        exchange = json.loads(props).get("exchange")
        if exchange:
            db.execute("INSERT INTO edge VALUES(?,?,NULL,?,?)",
                       (issuer, "stockExchange", exchange, issuer))
    if not catalog:
        raise ValueError("No issuer catalog")
    for industry, label in db.execute("SELECT id,label FROM stock WHERE kind='Industry'"):
        db.execute("INSERT INTO node VALUES(?,?,?)", (industry, label, "TopicalConcept"))
    db.execute("""INSERT INTO edge SELECT src,'industry',dst,NULL,src FROM stock_edge
                  WHERE rel='inIndustry'""")
    nodes, context = news_nodes(db)
    if mapper is not None:
        decisions = mapper.entities(db, nodes, catalog)
    target = {}
    for key, (name, canonical, sid, label) in nodes.items():
        if mapper is None:
            kind, method = classify(name, label, context[key], catalog)
        elif name in catalog and not label:
            kind, method = "Company", "catalog_fullname"
        else:
            kind = decisions[key]
            method = "llm" if kind else "llm_unmapped"
        target[key] = key
        # A catalog match is a snapshot-level hypothesis, never a global sameAs.
        for issuer in sorted(catalog.get(name, set()) | names.get(name, set())):
            exact = len(catalog.get(name, ())) == 1 and issuer in catalog[name] and method == "catalog_fullname"
            db.execute("INSERT INTO alignment VALUES(?,?,?)",
                       (key, issuer, "full_name" if exact else "review"))
            if exact:
                kind = types[issuer]
                target[key] = issuer
        db.execute("INSERT INTO entity VALUES(?,?,?,?,?,?,?)",
                   (key, name, canonical, sid, label, kind, method))
        types[key] = kind
        if target[key] == key:
            db.execute("INSERT INTO node VALUES(?,?,?)", (key, name, kind))
    if mapper is not None:
        properties = mapper.relations(db)
    for tid, p, left, right, obj in db.execute("""
            SELECT triple_id,predicate,subject_id,object_id,object FROM fact JOIN endpoint USING(triple_id)
            ORDER BY triple_id"""):
        if mapper is None:
            prop, rev, status = relation(ontology, p, types[left], types[right])
        else:
            prop, rev, status = properties[tid]
        db.execute("INSERT INTO mapping VALUES(?,?,?,?)", (tid, prop, rev, status))
        if prop:
            a, b = (right, left) if rev else (left, right)
            literal = status == "literal"
            db.execute("INSERT INTO edge VALUES(?,?,?,?,?)",
                       (target[a], prop, None if literal else target[b], obj if literal else None, tid))
    for kind, in db.execute("SELECT DISTINCT type FROM node WHERE type IS NOT NULL"):
        if (kind, "Class") not in ontology.terms:
            raise ValueError(kind)
    for prop, left, right, literal in db.execute("""
            SELECT DISTINCT property,l.type,r.type,literal IS NOT NULL FROM edge
            LEFT JOIN node l ON l.id=src LEFT JOIN node r ON r.id=dst"""):
        if literal:
            if (prop, "DatatypeProperty") not in ontology.terms:
                raise ValueError(prop)
            if prop == "stockExchange" and not ontology.isa(left, "Company"):
                raise ValueError(left)
        elif not ontology.allows(prop, left, right):
            raise ValueError((prop, left, right))
    if db.execute("""SELECT 1 FROM edge e LEFT JOIN node l ON l.id=src LEFT JOIN node r ON r.id=dst
                     WHERE l.id IS NULL OR (dst IS NOT NULL AND r.id IS NULL) LIMIT 1""").fetchone():
        raise ValueError("Dangling endpoint")


def uri(key):
    return "<https://example.org/stocksage/id/" + quote(key) + ">"


def export(db, dest):
    with dest.open("w", encoding="utf-8", newline="\n") as f:
        for key, kind in db.execute("SELECT id,type FROM node WHERE type IS NOT NULL ORDER BY id"):
            f.write(f"{uri(key)} <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{DBO}{kind}> .\n")
        for src, prop, dst, literal in db.execute(
                "SELECT DISTINCT src,property,dst,literal FROM edge ORDER BY 1,2,3,4"):
            obj = uri(dst) if dst else json.dumps(literal, ensure_ascii=False)
            if prop == "alias":
                obj += "@zh" if any('\u4e00' <= c <= '\u9fff' for c in literal) else "@und"
            f.write(f"{uri(src)} <{DBO}{prop}> {obj} .\n")


def metrics(db):
    kinds = Counter(t for t, in db.execute("SELECT type FROM entity"))
    pending = kinds.pop(None, 0)
    return {
        "terms": dict(db.execute("SELECT kind,count(*) FROM term GROUP BY kind")),
        "raw_names": db.execute("SELECT count(DISTINCT name) FROM entity").fetchone()[0],
        "news_instances": sum(kinds.values()) + pending,
        "typed": sum(kinds.values()), "broad": sum(kinds[t] for t in BROAD),
        "pending": pending, "types": dict(kinds),
        "methods": dict(db.execute("SELECT method,count(*) FROM entity GROUP BY method")),
        "relations": dict(db.execute("SELECT status,count(*) FROM mapping GROUP BY status")),
        "properties": dict(db.execute("SELECT property,count(*) FROM edge GROUP BY property")),
        "alignment": dict(db.execute("SELECT method,count(*) FROM alignment GROUP BY method")),
        "stock": dict(db.execute("SELECT kind,count(*) FROM stock GROUP BY kind")),
    }


def write_graph(db, source, out, metadata=None):
    db.commit()
    out.mkdir(parents=True, exist_ok=False)
    export(db, out / "graph.nt")
    with closing(sqlite3.connect(out / "graph.sqlite3")) as dest:
        db.backup(dest)
    report = metrics(db)
    if metadata:
        report["model"] = metadata
    report["sha256"] = {"ontology": OWL_SHA, "source": sha256(source.read_bytes()).hexdigest(),
                        "graph_nt": sha256((out / "graph.nt").read_bytes()).hexdigest()}
    text = json.dumps(report, indent=2, sort_keys=True)
    (out / "metrics.json").write_text(text + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT / "source.sqlite3")
    parser.add_argument("--owl", type=Path, default=DEFAULT / "dbpedia.owl")
    parser.add_argument("--out", type=Path, default=DEFAULT / "offline")
    args = parser.parse_args()
    ontology = Ontology(args.owl)
    with closing(readonly(args.source)) as source, closing(sqlite3.connect(":memory:")) as db:
        source.backup(db)
        build(db, ontology)
        print(json.dumps(write_graph(db, args.source, args.out), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
