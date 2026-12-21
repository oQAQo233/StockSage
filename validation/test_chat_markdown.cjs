const assert=require("node:assert/strict");
const marked=require("../stocksage/web/marked.umd.js");
const {renderChatMarkdown}=require("../stocksage/web/chat.js");

// Exercise the actual browser lexer and DOM construction without requiring a browser.
class Element {
  constructor(tag){
    this.tag=tag;
    this.children=[];
    this.ownerDocument={createElement:tag=>new Element(tag)};
  }
  append(child){this.children.push(child);}
  set textContent(value){this.children=[value];}
  get textContent(){return this.children.map(n=>typeof n==="string"?n:n.textContent).join("");}
  find(tag){
    return this.children.flatMap(n=>typeof n==="string"?[]:[...(n.tag===tag?[n]:[]),...n.find(tag)]);
  }
}
function render(text,parser=marked){
  const root=new Element("div");
  renderChatMarkdown(root,text,parser);
  return root;
}
const reply=render([
  "## 结论", "**上涨** [1]，*观察*，~~修订~~，`close`", "次行", "",
  "3. 第一项", "   - 子项", "4. 第二项", "", "> 对齐日", "",
  "| 公司 | 变化 |", "| --- | ---: |", "| 甲 | **+1.25%** |", "",
  "```html", "<div>abc</div>", "```"
].join("\n"));
assert.equal(reply.find("h2")[0].textContent,"结论");
assert.deepEqual(reply.find("strong").map(n=>n.textContent),["上涨","+1.25%"]);
assert.ok(reply.textContent.includes("[1]"));
for(const tag of ["em","del","br","blockquote","ul","ol","table","thead","tbody","pre"]){
  assert.equal(reply.find(tag).length,1,tag);
}
assert.equal(reply.find("ol")[0].start,3);
assert.equal(reply.find("li").length,3);
assert.equal(reply.find("td")[1].className,"align-right");
assert.deepEqual(reply.find("code").map(n=>n.textContent),["close","<div>abc</div>"]);

const links=render("[正常](https://example.org) [不安全](javascript:alert(1)) [数据](data:text/html,abc) ![描述](https://example.org/img)");
assert.deepEqual(links.find("a").map(a=>a.href),["https://example.org"]);
assert.equal(links.find("a")[0].rel,"noopener noreferrer");
assert.equal(links.find("img").length,0);
assert.ok(links.textContent.includes("描述"));
const raw=render("<script>alert(1)</script>\n\n<img src=x onerror=alert(2)>");
assert.equal(raw.find("script").length+raw.find("img").length,0);
assert.ok(raw.textContent.includes("<script>"));
assert.equal(render("**原文**",null).textContent,"**原文**");
