"""Evidence for review. These roles are local to a report, never ontology properties."""
from collections import defaultdict
import re
import unicodedata

from stocksage.knowledge_processing.event_candidates import locate_investments
from .linking import paragraphs


INVEST = {"投资", "领投", "跟投", "参投", "增资"}
PARTNER = {"合作", "签署合作协议", "签署战略合作协议", "签署战略协议", "深化合作", "共同设立合资公司"}
ROUND = r"(?:[Pp]re-?)?(?:[A-Z]\+?|天使|种子|战略)轮融资"
AMOUNT = r"(?:约|近|超)?(?:\d+(?:\.\d+)?|数)?[亿万](?:美|港|欧)?元"
FINANCING = re.compile(r"完成(?P<amount>" + AMOUNT + r")?(?P<round>" + ROUND + ")")
HISTORICAL = re.compile(r"此前|曾投资|早在|去年|今年\d+月")


def normalized(text):
    return unicodedata.normalize("NFKC", text)


def finance_terms(target, line):
    # Only a total next to the recipient's round is attributable. Never divide it among investors.
    if re.search(r"拟|计划|累计完成|尚未", line):
        return None, None
    start = re.escape(normalized(target)) + r"(?:有限公司)?(?:\([^()]{1,40}\))?(?:宣布)?"
    match = re.search(start + FINANCING.pattern, line)
    if match:
        return match["round"], match["amount"]
    amount = re.search(start + r"的(" + AMOUNT + r")融资名单", line)
    return None, amount[1] if amount else None


def article_events(aid, body, claims, codes):
    lines = paragraphs(body)
    texts = {i: normalized(line) for i, line in enumerate(lines, 1)}
    groups = defaultdict(list)
    investments = []
    for row in claims:
        p = row["predicate"]
        if p not in INVEST | PARTNER | {"参与设立"}:
            continue
        left, right = normalized(row["subject"]), normalized(row["object"])
        hits = [i for i, line in texts.items() if left in line and right in line
                and not re.search(r"否认|辟谣|并未|未曾|没有|传闻|不实|未签|未投资", line)]
        if p in INVEST:
            hits = [i for i in hits if re.search("投资|融资|参投|领投|跟投|增资", texts[i])]
            anchored = [i for i in hits if any(finance_terms(right, texts[i]))]
            investments.append(dict(row, paragraphs=anchored or hits))
            continue
        if p == "参与设立":
            kind, target = "establishment", row["object"]
        else:
            kind, target = "partnership", tuple(sorted((row["subject"], row["object"])))
        cue = "合作|携手|联手" if p == "合作" else p
        confirmed = [i for i in hits if re.search(cue, texts[i])]
        if confirmed:
            groups[kind, confirmed[0], target].append(row)

    located = list(locate_investments(investments))
    recipients = defaultdict(set)
    for i, row in located:
        if not row["object"].endswith("轮融资"):
            recipients[i].add(row["object"])
    for i, row in located:
        target = row["object"]
        if len(re.findall(ROUND, texts[i])) > 1:
            continue
        if target.endswith("轮融资"):
            if len(recipients[i]) != 1:
                continue
            target = next(iter(recipients[i]))
            if finance_terms(target, texts[i])[0] != row["object"]:
                continue
        groups["investment", i, target].append(row)

    for (kind, i, target), group in groups.items():
        members = {}
        for row in group:
            roles = {"investment": ("investor", "financing_recipient"),
                     "partnership": ("partner", "partner"),
                     "establishment": ("founder", "organization")}[kind]
            for side, role in zip(("subject", "object"), roles):
                name = row[side]
                if kind == "investment" and side == "object" and name != target:
                    continue
                code = codes.get(row[side + "_id"])
                if code or (name, role) not in members:
                    members[name, role] = dict(name=name, role=role, code=code, quote=lines[i-1])
        if not any(m["code"] for m in members.values()):
            continue
        line = texts[i]
        if kind != "investment":
            clauses = [s for s in re.split("[。;]", line)
                       if all(normalized(name) in s for name, _ in members)]
            if not clauses:
                continue
            line = clauses[0]
        state = "proposed" if re.search("拟|计划", line) else "reported"
        if HISTORICAL.search(line) or any(int(y) < int(group[0]["published_at"][:4])
                                          for y in re.findall(r"(20\d\d)年", line)):
            state = "historical" if state == "reported" else state
        round_name, total = finance_terms(target, line) if kind == "investment" else (None, None)
        ids = [r["triple_id"] for r in group]
        label = "与".join(target) if kind == "partnership" else target
        action = {"investment": "获投资", "partnership": "合作", "establishment": "设立"}[kind]
        phase = {"proposed": "拟议", "historical": "历史", "reported": "报道"}[state]
        yield dict(id=aid + "/" + min(ids), article_id=aid, kind=kind, status="needs_review",
                   state=state, paragraph=i, quote=lines[i-1], triple_ids=ids, participants=list(members.values()),
                   target=label, round=round_name, event_total=total,
                   summary=f"待复核 · {phase} · {label} {round_name or action}" + (f"（本轮总额{total}）" if total else ""))
