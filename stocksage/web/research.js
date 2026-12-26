"use strict";
const $ = id => document.getElementById(id);
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const pressed = (button, active) => button.setAttribute("aria-pressed", String(active));
const stamp = item => item.time.slice(5,16).replace("T"," ");
const short = date => date.slice(5).replace("-","/");
let stocks = [], stock, selected, articles, volume = false;

function filter(preferred, target) {
  const query = $("search").value.trim().toLowerCase();
  const results = [];
  for (const s of stocks) {
    const matches = (s.name + s.code).toLowerCase().includes(query) ? s.news :
      s.news.filter(n => [n.title,...n.quotes,...n.relations.flatMap(t=>[t.subject,t.predicate,t.object]),
        ...n.events.map(e=>e.summary)].join(" ").toLowerCase().includes(query));
    if (matches.length || matches === s.news) results.push({s,matches});
  }
  $("count").textContent = results.length + " 家";
  $("stocks").replaceChildren();
  $("center").hidden = !results.length;
  $("detail").hidden = true;
  if (!results.length) {
    $("stocks").append(el("p","没有匹配结果，请换个关键词。"));
    return;
  }
  const current = results.find(r => r.s === preferred) || results[0];
  stock = current.s;
  articles = current.matches;
  for (const {s,matches} of results) {
    const button = el("button","");
    const name = el("span","");
    name.append(el("b",s.name),el("small",s.code));
    button.append(name,el("small",matches.length+" 篇"));
    pressed(button,s === stock);
    button.onclick = () => filter(s);
    $("stocks").append(button);
  }
  $("company").replaceChildren(stock.name," ",el("small",stock.code));
  const bars = stock.bars;
  $("range").textContent = bars.length ? bars[0][0]+" — "+bars.at(-1)[0] : "";
  $("price").replaceChildren(bars.length ? bars.at(-1)[1].toFixed(2) : "—", el("small","  末次收盘"));
  $("heading").textContent = "新闻时间线 · "+articles.length+" 篇";
  $("news").replaceChildren();
  articles.forEach(n => {
    const button = el("button","");
    button.append(el("small",stamp(n)),el("span",n.title),el("small","›"));
    button.onclick = () => select(n,true);
    $("news").append(button);
  });
  select(articles.includes(target) ? target : articles[0]);
}

function follow(company, article) {
  $("search").value = "";
  filter(company, article);
  $("stocks").querySelector('[aria-pressed=true]')?.scrollIntoView({block:"nearest"});
}

function select(item, reveal=false) {
  selected = item;
  const params = new URLSearchParams({code:stock.code, aid:item?.ids?.[0] || ""});
  $("locate").href = "/global?" + params;
  const peersHere=item?relatedStocks(item).map(p=>p.company.code):[];
  const codes=[stock.code,...peersHere].slice(0,6);
  $("compare").href="/compare?"+new URLSearchParams({codes:codes.join(","),aid:item?.ids?.[0]||""});
  if(new URLSearchParams(location.search).has("compare")){
    params.set("compare","1");
    $("compare").href="/compare";
    $("compare").textContent="返回对比";
  }
  history.replaceState(null,"","/research?" + params);
  [...$("news").children].forEach((node,i) => pressed(node,articles[i] === item));
  draw();
  renderNetwork();
  const panel = $("detail");
  panel.hidden = !item;
  if (!item) return;
  const status = item.reviewed == null ? "报告记录" : item.reviewed ? "模型审核事件" : "新闻实体匹配";
  panel.replaceChildren(el("h2","新闻证据"),el("small",status),el("h3",item.title),
    el("small",item.source+" · "+item.time.slice(0,16).replace("T"," ")),
    el("p","对齐日  "+(item.anchor || "暂无")));
  if (item.changes) {
    const metrics = el("div","","metrics");
    for (const i of [1,3,5]) {
      const v = item.changes[i];
      const cell = el("div","");
      cell.append(el("small","后 "+i+" 日线"),el("b",v == null ? "—" :
        (v>0?"+":"")+v.toFixed(2)+"%",v>0?"up":v<0?"down":""));
      metrics.append(cell);
    }
    panel.append(metrics,el("small","相对对齐日前一根日线收盘价的累计变化。仅含已有观测，时间重合不能证明因果。"));
  }
  const eventLink=el("a","分析事件关联与行情 ↗");
  eventLink.href="/events?"+new URLSearchParams({aid:item.ids[0]});
  panel.append(eventLink);
  sourceReady.then(meta=>{
    if(!meta.reports||selected!==item)return;
    for(const [label,args] of [["个股报告",{code:stock.code}],["新闻报告",{aid:item.ids[0]}]]){
      const a=el("a",label+" ↗");
      a.href="/reports?"+new URLSearchParams(args);
      panel.append(" · ",a);
    }
  });
  const peers = relatedStocks(item);
  if (peers.length) {
    const box = el("div","","peers");
    box.append(el("small","同篇提及 · 切换公司查看该报道"));
    for (const peer of peers) {
      const button = el("button",peer.company.name+" ↗");
      button.onclick = () => follow(peer.company,peer.article);
      box.append(button);
    }
    panel.append(box);
  }
  const evidence = el("details","");
  evidence.open = true;
  evidence.append(el("summary","原文摘录"));
  item.quotes.forEach(q => evidence.append(el("blockquote",q)));
  if (!item.quotes.length) evidence.append(el("p","暂无正文摘录"));
  if (/^https?:\/\//i.test(item.url)) {
    const link = el("a","查看文章来源 ↗");
    Object.assign(link,{href:item.url,target:"_blank",rel:"noopener noreferrer"});
    evidence.append(link);
  }
  panel.append(evidence);
  if (item.explanation) {
    const ai = el("details","");
    ai.append(el("summary","AI 解读 · 历史报告"),el("p",item.explanation));
    panel.append(ai);
  }
  panel.scrollTop = 0;
  if (reveal) {
    const focus = !$("network").hidden && matchMedia("(max-width:1080px)").matches ? $("network") :
      matchMedia("(max-width:1080px)").matches ? panel : $("center");
    focus.scrollIntoView({block:"nearest"});
  }
}

function draw() {
  window.studyDate=selected?.anchor||stock?.bars.at(-1)?.[0];
  const bars = stock.bars;
  const container = $("chart");
  container.replaceChildren();
  pressed($("volume"),volume);
  pressed($("line"),!volume);
  $("hover").textContent = selected?.anchor ? "选中 "+selected.anchor : "";
  if (!bars.length) return container.append("暂无行情");
  const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 680 278");
  container.append(svg);
  function add(tag,attrs,text="") {
    const node = document.createElementNS(svg.namespaceURI,tag);
    for (const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
    node.textContent = text;
    svg.append(node);
    return node;
  }
  const values = bars.map(b => volume ? b[2]/10000 : b[1]);
  const low = volume ? 0 : Math.min(...values);
  const high = Math.max(...values);
  const x = i => bars.length===1 ? 360 : 76+580*i/(bars.length-1);
  const y = i => 232-202*(values[i]-low)/(high-low||1);
  for (let i=0;i<=4;i++) {
    const h = 232-i*50.5;
    add("line",{x1:68,x2:661,y1:h,y2:h,stroke:"#e4ebee","stroke-dasharray":"4 4"});
    add("text",{x:62,y:h+4,"text-anchor":"end"},(low+(high-low)*i/4).toFixed(volume?0:2)+(volume?"万":""));
  }
  if (!volume) {
    const points = bars.map((_,i)=>x(i)+","+y(i)).join(" ");
    add("polygon",{points:x(0)+",232 "+points+" "+x(bars.length-1)+",232",fill:"#e8f7f3"});
    add("polyline",{points,stroke:"#008878","stroke-width":3,fill:"none","stroke-linejoin":"round"});
  }
  const width = Math.min(44,580/Math.max(1,bars.length-1));
  bars.forEach(([date,close,vol],i) => {
    if (volume) add("rect",{x:x(i)-width*.34,y:y(i),width:width*.68,height:232-y(i),fill:"#64bcac",rx:2});
    if (i%Math.ceil(bars.length/7)===0) add("text",{x:x(i),y:262,"text-anchor":"middle"},short(date));
    const area = add("rect",{x:x(i)-width/2,y:0,width,height:240,fill:"transparent"});
    area.onmouseenter = () => {
      window.studyDate=date;
      $("hover").textContent = short(date)+" · 收盘 "+close+" · "+(vol/10000).toFixed(1)+" 万股";
    };
    const group = articles.filter(n=>n.anchor===date);
    if (!group.length) return;
    const active = group.includes(selected);
    const marker = add("circle",{cx:x(i),cy:y(i),r:active?8:6,class:active?"active":"",
      role:"button",tabindex:0,"aria-label":date+" 新闻 "+group.length+" 篇，点击轮换"});
    marker.onclick = () => select(group[(group.indexOf(selected)+1)%group.length],true);
    marker.onkeydown = e => {
      if (["Enter"," "].includes(e.key)) {
        e.preventDefault();
        marker.onclick();
        container.querySelector(".active")?.focus();
      }
    };
    marker.onmouseenter = () => $("hover").textContent = date+" · "+group.length+" 篇，点击轮换";
  });
}

$("search").oninput = () => filter();
$("line").onclick = () => { volume=false; draw(); };
$("volume").onclick = () => { volume=true; draw(); };
datasetFetch("/api/research").then(r=>r.json()).then(data=>{
  stocks = data.stocks;
  initNetwork();
  $("label").textContent = data.label;
  const params = new URLSearchParams(location.search);
  const company = stocks.find(s=>s.code===params.get("code"));
  filter(company,company?.news.find(n=>n.ids.includes(params.get("aid"))));
}).catch(error => {
  $("label").textContent = "加载失败，请检查本地服务后刷新";
  console.error(error);
});

window.studyContext=()=>{
  if(!stock)return;
  const graph=!$("network").hidden;
  const mode=graph?"graph":volume?"volume":"price";
  return {page:"research",code:stock?.code,aid:selected?.ids[0],mode,
    date:graph?null:window.studyDate,relation:graph?window.studyRelation:null,
    label:[stock?.name,graph?"知识图谱":volume?"成交量":"收盘价",graph?window.studyRelation:window.studyDate,selected?.title].filter(Boolean).join(" · ")};
};
