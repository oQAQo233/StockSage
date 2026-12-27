"""Split only after a provider signals a capacity limit. Never cut a document."""
import json
import re
from urllib.error import HTTPError


class CapacityError(RuntimeError):
    pass


def completion_text(response):
    choice = response["choices"][0]
    reason = choice.get("finish_reason")
    if reason in ("length","max_tokens"):
        raise CapacityError("模型输出达到长度限制")
    if reason != "stop":
        raise RuntimeError("模型未正常结束")
    content = choice["message"]["content"]
    if not isinstance(content,str) or not content.strip():
        raise RuntimeError("模型返回空内容")
    return content.strip()


def generate(model, prompt, request):
    """Yield (batch, text, problem). Keep global reference numbers across splits."""
    papers = request.get("articles", [])
    pending = [papers]
    while pending:
        batch = pending.pop()
        part = request
        system = prompt
        allowed = {n for doc in batch for n in doc["citations"]}
        if len(batch) != len(papers):
            part = dict(request, articles=batch)
            system += "本批仅回答当前 articles；引用必须使用本批 citations 的原编号，不概括批外内容。"
            if "evidence" in part:
                part["evidence"] = {str(i):entry for i,entry in enumerate(part["evidence"],1) if str(i) in allowed}
                part.pop("calculations", None)
        try:
            text = model([dict(role="system",content=system),
                          dict(role="user",content=json.dumps(part,ensure_ascii=False,separators=(",",":")))])
        except HTTPError as error:
            if error.code not in (400,413,422):
                raise
            detail = error.read(8192).decode("utf-8","replace").lower()
            if error.code != 413 and not re.search(
                r"context_length_exceeded|maximum context length|context window|input.{0,30}(?:too long|exceed|range of)|上下文.{0,12}(?:超|限制)", detail
            ):
                raise
            problem = "输入超过模型容量"
        except CapacityError as error:
            problem = str(error)
        else:
            if len(batch) != len(papers) and "evidence" in part and not set(re.findall(r"\[(\d+)\]",text)) <= allowed:
                yield batch, "", "分批引用越界"
            else:
                yield batch, text, ""
            continue
        if len(batch) < 2:
            yield batch, "", problem
        else:
            middle = len(batch)//2
            pending.extend((batch[middle:], batch[:middle]))
