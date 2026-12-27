"""Resolve dated product launches conservatively, independently of market timestamps."""
from datetime import date
import re


def launch_evidence(doc, issuer, publication):
    title = re.sub(r"\s+", "", doc["title"] or "")
    if not issuer or issuer not in title or "上市" not in title or re.search("将|拟|预计|传闻|尚未|计划", title):
        return None
    models = set()
    sentences = [doc["excerpt"].removeprefix("# " + doc["title"])]
    for claim in doc["claims"]:
        for side in ("subject", "object"):
            if claim.get(side+"_type") != "ProductModel":
                continue
            model = re.sub(r"^(全新|第[一二三四五六七八九十0-9]+代)", "", re.sub(r"\s+", "", claim[side]))
            if len(model) >= 3 and model in title.split("上市", 1)[0]:
                models.add(model)
                sentences.append(claim["quote"])
    if len(models) != 1:
        return None
    model = next(iter(models))
    evidence = {}
    for sentence in re.split(r"(?<=[。！？])|\n", "\n".join(dict.fromkeys(sentences))):
        text = re.sub(r"\s+", "", sentence)
        if model not in text or "上市" not in text or re.search("将|计划|预计|尚未|有望|拟于|传闻", text):
            continue
        dates = re.findall(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日", text)
        if len(dates) == 1:
            year, month, day = dates[0]
            try:
                occurred = date(int(year or publication.year), int(month), int(day))
            except ValueError:
                continue
            if occurred > publication or (not year and re.search("去年|前年|往年", text)):
                continue
        elif not dates and re.search("今[日天晚](?:正式)?上市", text):
            occurred = publication
        else:
            continue
        evidence.setdefault(occurred, sentence.strip())
    if len(evidence) != 1:
        return None
    occurred, quote = next(iter(evidence.items()))
    return model, occurred, quote
