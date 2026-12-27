"""Extract source facts only. Never load the old entity or predicate classifications."""
import argparse
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3

NEWS = Path("knowlegde_merge")
STOCK = Path("output/Stage3/StockSage_Stage3/graph/graph.sqlite3")
DEFAULT = Path("output/dbpedia")


def readonly(path):
    return sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)


def extract(out, news, old, stock, root):
    facts = "triple_id,subject,predicate,object,article_id,published_at,source"
    rows = list(old.execute(f"SELECT {facts} FROM source_triples ORDER BY triple_id"))
    if not rows or rows != list(news.execute(f"SELECT {facts} FROM triples ORDER BY triple_id")):
        raise ValueError("Source and remap triples differ")
    out.executescript("""
        CREATE TABLE article(article_id TEXT PRIMARY KEY,title,url,published_at,duplicate_of,
                             markdown_path,body_sha256,body);
        CREATE TABLE fact(triple_id TEXT PRIMARY KEY,subject,predicate,object,article_id,published_at,source);
        CREATE TABLE alias(alias TEXT PRIMARY KEY,canonical,method,score);
        CREATE TABLE sense(entity,sense_id,label,definition,PRIMARY KEY(entity,sense_id));
        CREATE TABLE assignment(triple_id,role,entity,sense_id,PRIMARY KEY(triple_id,role));
        CREATE TABLE stock(id TEXT PRIMARY KEY,kind,label,props);
        CREATE TABLE stock_edge(src,rel,dst,PRIMARY KEY(src,rel,dst));
    """)
    out.executemany("INSERT INTO fact VALUES(?,?,?,?,?,?,?)", rows)
    for *meta, path in news.execute("""
            SELECT article_id,title,url,published_at,duplicate_of,markdown_path
            FROM articles JOIN (SELECT DISTINCT article_id FROM triples) USING(article_id)
            ORDER BY article_id"""):
        file = (root / path).resolve()
        if not file.is_relative_to(root.resolve()):
            raise ValueError(path)
        body = file.read_text(encoding="utf-8-sig")
        out.execute("INSERT INTO article VALUES(?,?,?,?,?,?,?,?)",
                    (*meta, path, sha256(body.encode()).hexdigest(), body))
    if out.execute("SELECT count(*) FROM article").fetchone()[0] != len({r[4] for r in rows}):
        raise ValueError("Missing article")
    for table, query in [
        ("alias", "SELECT alias,canonical,method,score FROM entity_merge ORDER BY alias"),
        ("sense", "SELECT entity,sense_id,label,definition FROM entity_sense ORDER BY entity,sense_id"),
        ("assignment", "SELECT triple_id,role,entity,sense_id FROM triple_sense ORDER BY triple_id,role"),
    ]:
        out.executemany(f"INSERT INTO {table} VALUES(?,?,?,?)", news.execute(query))
    if out.execute("""
        SELECT 1 FROM assignment a LEFT JOIN fact f USING(triple_id)
        LEFT JOIN sense s USING(entity,sense_id)
        WHERE s.entity IS NULL OR a.entity IS NOT CASE a.role
        WHEN 'subject' THEN f.subject WHEN 'object' THEN f.object END LIMIT 1""").fetchone():
        raise ValueError("Invalid sense assignment")
    # Exclude all historical news links, event reviews and derived windows.
    out.executemany("INSERT INTO stock VALUES(?,?,?,?)", stock.execute("""
        SELECT id,kind,label,props FROM node
        WHERE kind IN ('Company','Security','Industry','Observation') ORDER BY id"""))
    out.executemany("INSERT INTO stock_edge VALUES(?,?,?)", stock.execute("""
        SELECT src,rel,dst FROM edge WHERE rel IN ('issues','inIndustry','pricedSecurity')
        ORDER BY src,rel,dst"""))
    if out.execute("""SELECT 1 FROM stock_edge e LEFT JOIN stock a ON e.src=a.id
                      LEFT JOIN stock b ON e.dst=b.id WHERE a.id IS NULL OR b.id IS NULL""").fetchone():
        raise ValueError("Broken stock edge")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--news", type=Path, default=NEWS)
    parser.add_argument("--stock", type=Path, default=STOCK)
    parser.add_argument("--out", type=Path, default=DEFAULT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "source.sqlite3"
    if path.exists():
        raise FileExistsError("Select a fresh --out for a new snapshot")
    with (closing(readonly(args.news / "out/kg.sqlite3")) as news,
          closing(readonly(args.news / "out/schema_remap/remap.sqlite3")) as old,
          closing(readonly(args.stock)) as stock,
          closing(sqlite3.connect(":memory:")) as out):
        extract(out, news, old, stock, args.news)
        out.commit()
        for table in ("article", "fact", "alias", "sense", "assignment", "stock", "stock_edge"):
            print(table, out.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        with closing(sqlite3.connect(path)) as dest:
            out.backup(dest)


if __name__ == "__main__":
    main()
