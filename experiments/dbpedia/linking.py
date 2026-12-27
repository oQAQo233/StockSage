"""Article-scoped issuer decisions over an unchanged DBpedia graph."""
from collections import defaultdict
import re
import unicodedata

from stocksage.knowledge_processing.entity_linking import COMPANY_SENSES
from .mapping import EMPLOYMENT


SUBJECT_ACTIONS = {
    "投资", "领投", "跟投", "参投", "增资", "收购", "研发", "生产", "量产", "制造", "供应",
    "签署战略合作协议", "签署合作协议", "参与设立", "共同设立合资公司", "建设", "打造", "推出",
    "捐赠", "发布财报", "回购", "签订合同", "合作", "展出", "展示",
}
OBJECT_ACTIONS = EMPLOYMENT | {
    "is_executive_of", "曾任职于", "离职", "领投", "投资", "参投", "电池供应商", "制造商",
    "应用于",
}
BUSINESS = re.compile(
    r"公司|企业|厂商|运营商|董事|总裁|总经理|首席|财报|上市|供应商|出货|量产|产线|合作|"
    r"投资|融资|收购|研发|生产|签署|签订|参与设立|组建|联合|发布|推出|打造|建设|创立|共建"
)
TICKER = re.compile(r"^\s*[（(]\s*(\d{6}(?:\.(?:SH|SZ|BJ))?)\s*[)）]", re.I)


def paragraphs(body):
    # Markdown front matter contains titles and URLs, not evidence.
    header = re.match(r"\A---\r?\n.*?\r?\n---\r?\n", body, re.S)
    return [m.group() for m in re.compile(r"[^\r\n]+").finditer(body, header.end() if header else 0)
            if m.group().strip() and not m.group().startswith("# ")]


def decide(name, kind, sense, code, method, unique, claims, lines, *, use_types=True):
    hits = [(number, line) for number, line in enumerate(lines, 1) if name in line]
    if not hits:
        return "missing_text", None
    if not unique:
        return "ambiguous", None
    if sense and sense not in COMPANY_SENSES:
        return "sense_conflict", None
    codes = set()
    for number, line in hits:
        for match in re.finditer(re.escape(name), line):
            ticker = TICKER.match(line[match.end():])
            if ticker:
                codes.add(ticker[1].upper())
                code_line = number
    if codes - {code, code[:6]}:
        return "code_conflict", None
    if method == "full_name":
        return method, hits[0][0]
    if codes:
        return "explicit_code", code_line
    if use_types and kind and kind not in {"Company", "Bank", "Organisation"}:
        return "type_conflict", None
    standalone = re.compile(re.escape(name) + r"(?!子公司|旗下子公司|分公司|分行)")
    hits = [(number, line) for number, line in hits if standalone.search(line)]
    if not hits:
        return "subsidiary_context", None
    if use_types and kind in {"Company", "Bank"}:
        return "company_name", hits[0][0]
    company_context = re.compile(
        re.escape(name) + r"(?:、[\w·]{2,12})*等\d+家[\u4e00-\u9fff]{0,6}企业|"
        + re.escape(name) + r"(?:披露|签订|回购|发布财报|一季报|半年报|三季报|年报|"
        r"(?:前?三季度|上半年|一季度)?(?:营收|营业收入|净利润))")
    for number, line in hits:
        if company_context.search(line):
            return "company_context", number
    for side, predicate, other in claims:
        if side == "subject" and predicate == "属于":
            for number, line in hits:
                if re.search(re.escape(other) + "旗下的?" + re.escape(name), line):
                    return "business_context", number
        actions = SUBJECT_ACTIONS if side == "subject" else OBJECT_ACTIONS
        if predicate not in actions:
            continue
        for number, line in hits:
            if predicate == "应用于" and name + "产线" not in line:
                continue
            if (unicodedata.normalize("NFKC", other) in unicodedata.normalize("NFKC", line)
                    and (BUSINESS.search(line) or predicate in EMPLOYMENT)):
                return "business_context", number
    return "insufficient_context", None


def link_articles(db, *, use_types=True):
    candidates = defaultdict(list)
    for key, name, kind, sense, issuer, code, method in db.execute("""
        SELECT e.id,e.name,e.type,e.sense_label,a.issuer_id,json_extract(s.props,'$.code'),a.method
        FROM alignment a JOIN entity e ON e.id=a.entity_id
        JOIN stock_edge i ON i.src=a.issuer_id AND i.rel='issues'
        JOIN stock s ON s.id=i.dst AND s.kind='Security' ORDER BY e.id,s.id"""):
        candidates[key].append((name, kind, sense, issuer, code, method))
    context = defaultdict(list)
    for aid, subject, predicate, obj, left, right in db.execute("""
        SELECT article_id,subject,predicate,object,subject_id,object_id FROM claim ORDER BY triple_id"""):
        if left in candidates:
            context[aid, left].append(("subject", predicate, obj))
        if right in candidates:
            context[aid, right].append(("object", predicate, subject))
    bodies = {aid: paragraphs(body) for aid, body in db.execute(
        "SELECT article_id,body FROM article WHERE coalesce(duplicate_of,'')='' AND published_at!=''")}
    for (aid, key), claims in sorted(context.items()):
        if aid not in bodies:
            continue
        for name, kind, sense, issuer, code, method in candidates[key]:
            reason, paragraph = decide(name, kind, sense, code, method, len(candidates[key]) == 1,
                                       claims, bodies[aid], use_types=use_types)
            yield dict(article_id=aid, entity_id=key, issuer_id=issuer, name=name, code=code,
                       status="matched" if paragraph else "needs_review", method=reason,
                       paragraph=paragraph, quote=bodies[aid][paragraph-1] if paragraph else None)
