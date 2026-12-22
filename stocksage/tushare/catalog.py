"""Explicit local security-name imports with raw evidence and real observation time."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from .models import EXCHANGES, QueryResult, json_text, now, symbol
from .normalize import issuer_id, record
from .store import MarketKnowledgeBase


def import_securities(manifest, *, db_path="data/knowledge_base/tushare.sqlite3"):
    """Import caller-supplied names; never label them as provider-verified master data."""
    raw = Path(manifest).read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict) or set(data) != {"source", "securities"}:
        raise ValueError("证券清单必须包含 source 和 securities，且不能指定观测时间")
    source, entries = data["source"], data["securities"]
    if not isinstance(source, str) or not source.strip() or len(source) > 500:
        raise ValueError("source 须为非空来源说明（最多500字符）")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 10000:
        raise ValueError("securities 须含1到10000条证券记录")
    rows: dict[str, dict] = {}
    for row in entries:
        if not isinstance(row, dict) or set(row) - {"ts_code", "name", "fullname"} or not {"ts_code", "name"} <= set(row):
            raise ValueError("证券仅接受 ts_code、name 和可选 fullname")
        code = symbol(row["ts_code"])
        for field in ("name", "fullname"):
            if field in row and (not isinstance(row[field], str) or not row[field].strip() or len(row[field]) > 300):
                raise ValueError(f"{field} 须为非空名称（最多300字符）")
        normalized = {**row, "ts_code": code}
        if code in rows and rows[code] != normalized:
            raise ValueError("证券清单包含同代码冲突名称")
        rows[code] = normalized
    store = MarketKnowledgeBase(db_path)
    sha = hashlib.sha256(raw).hexdigest()
    path = store.path.parent / "tushare_raw" / "security_imports" / f"{sha}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as output:
            output.write(raw)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ValueError("证券清单原始证据校验失败")
    params = dict(source=source, sha256=sha)
    with closing(store.connect()) as db:
        prior = db.execute("SELECT request_id,observed_at FROM kb_requests WHERE api_name='local_security_import' AND params_json=? ORDER BY observed_at LIMIT 1",
                           (json_text(params),)).fetchone()
    result = QueryResult(prior["request_id"] if prior else uuid4().hex, "local_security_import", params,
                         list(rows.values()), prior["observed_at"] if prior else now(), str(path), sha)
    run_id = store.start_run(dict(market_mode="local-security-import", **params))
    store.add_request(run_id, result)
    records = []
    for code, row in rows.items():
        payload = dict(security_id=f"security:{code}", ts_code=code, symbol=code,
            company_id=issuer_id(code), security_name=row["name"], exchange=EXCHANGES[code.split(".")[1]],
            industry=None, industry_scheme=None, currency="CNY", list_status=None,
            list_date=None, delist_date=None, source_fields=row, source=source,
            verification="user_supplied_unverified")
        records.append(record("security", code, code, result, payload))
    written = store.add_records(records)
    store.task(run_id, "local_security_import", "success", len(rows), written)
    summary = dict(run_id=run_id, status="success", database=str(store.path), source=source,
        securities=len(rows), records_written=written, observed_at=result.observed_at,
        request_id=result.request_id, raw_ref=str(path), sha256=sha,
        verification="user_supplied_unverified",
        limitations=["名称由调用者提供，未经供应商在线核验；不包含行业、上市日期或公司关系。"])
    store.finish_run(run_id, summary)
    return summary
