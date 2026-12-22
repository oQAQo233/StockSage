"use strict";
const $=id=>document.getElementById(id);
function add(parent,tag,text="",cls=""){
  const n=document.createElement(tag);
  n.textContent=text;n.className=cls;parent.append(n);return n;
}
function button(parent,text,fn,chosen){
  const b=add(parent,"button",text);
  b.onclick=fn;
  if(chosen!==undefined)b.setAttribute("aria-pressed",String(chosen));
  return b;
}
const unique=values=>[...new Set(values)];
const direct=r=>r.evidence.some(e=>["抽取关系","审核事件"].includes(e.source));
const count=rows=>unique(rows.map(r=>r.aid)).length;
let topics,stocks,current,selected,article,checked;
function trend(codes){
  window.topicDate=null;
  const box=$("trend");
  box.replaceChildren();
  const prices=codes.map(c=>new Map(stocks.get(c).bars.filter(b=>b[1]>0).map(b=>[b[0],b[1]])));
  const dates=[...prices[0].keys()].filter(d=>prices.every(p=>p.has(d))).sort();
  if(dates.length<2){
    add(box,"small","共同观测日期不足，无法计算同期变化。可勾选部分公司进入行情对比。");
    return;
  }
  const values=dates.map(d=>prices.reduce((s,p)=>s+(p.get(d)/p.get(dates[0])-1)*100,0)/prices.length);
  const last=values.at(-1);
  const row=add(box,"div","","row");
  add(row,"b","样本等权变化");
  add(row,"b",(last>0?"+":"")+last.toFixed(2)+"%",last>0?"up":last<0?"down":"");
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 540 110");
  svg.setAttribute("preserveAspectRatio","none");box.append(svg);
  const lo=Math.min(...values),hi=Math.max(...values);
  const points=values.map((v,i)=>[6+i*528/(dates.length-1),96-(v-lo)*82/(hi-lo||1)]);
  function mark(tag,attrs){
    const n=document.createElementNS(svg.namespaceURI,tag);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
    svg.append(n);return n;
  }
  mark("line",{x1:0,x2:540,y1:points[0][1],y2:points[0][1],stroke:"#aabbc5","stroke-dasharray":"4 4"});
  mark("polyline",{points:points.join(" "),fill:"none",stroke:"#008979","stroke-width":2.5});
  const caption=add(box,"div");
  const describe=i=>{
    window.topicDate=dates[i];
    caption.textContent=dates[i]+"  ·  "+values[i].toFixed(2)+"%";
  };
  describe(values.length-1);
  points.forEach(([cx,cy],i)=>{
    const dot=mark("circle",{cx,cy,r:4,fill:"#008979",tabindex:0});
    dot.onpointerenter=dot.onfocus=dot.onclick=()=>describe(i);
  });
  add(box,"small",dates[0]+" 至 "+dates.at(-1)+" · "+dates.length+" 个共同观测日。按上述全部 "+codes.length+" 家公司相对首日的收盘价变化取算术平均。仅反映报告样本。");
}
function detail(rows){
  const panel=$("detail");
  panel.replaceChildren();
  if(!rows.length){panel.hidden=true;return;}
  panel.hidden=false;
  add(panel,"h2",stocks.get(selected).name+" · 关联依据");
  add(panel,"small","下方列出主题关键词及其出处。报道提及该主题不代表它是公司的主营业务。");
  for(const r of rows.slice().sort((a,b)=>Number(b.aid===article)-Number(a.aid===article)||b.time.localeCompare(a.time))){
    const section=add(panel,"section");
    add(section,"small",r.time.slice(0,16).replace("T"," "));
    add(section,"h3",r.title);
    const evidence=(parent,e)=>{
      const source=e.source==="抽取关系"?"新闻抽取关系":e.source;
      add(parent,"span",source+" · "+e.terms.join("、"),"tag");
      add(parent,"blockquote",e.text);
    };
    evidence(section,r.evidence[0]);
    if(r.evidence.length>1){
      const more=add(section,"details");
      add(more,"summary","其余 "+(r.evidence.length-1)+" 条依据");
      r.evidence.slice(1).forEach(e=>evidence(more,e));
    }
    add(section,"a","事件分析 ↗").href="/events?"+new URLSearchParams({aid:r.aid});
    add(section,"a","进入个股查看该报道 ↗").href="/research?"+new URLSearchParams({code:selected,aid:r.aid});
    add(section,"a","在图谱中定位新闻 ↗").href="/global?"+new URLSearchParams({code:selected,aid:r.aid});
  }
  panel.scrollTop=0;
}
function render(){
  const strict=$("strict").checked;
  const query=$("search").value.trim().toLowerCase();
  const list=topics.filter(t=>t.name.includes(query)||t.matches.some(r=>
    [stocks.get(r.code).name,r.code,r.title,...r.evidence.flatMap(e=>e.terms)].join(" ").toLowerCase().includes(query)));
  if(!list.includes(current)) {current=list[0];checked=null;selected=null;}
  $("topics").replaceChildren();
  for(const t of list){
    const b=button($("topics"),t.name,()=>{current=t;checked=null;selected=null;article=null;render();},t===current);
    add(b,"small",count(t.matches.filter(r=>!strict||direct(r)))+" 篇");
  }
  const rows=current?.matches.filter(r=>!strict||direct(r))||[];
  $("message").hidden=!!rows.length;
  $("content").hidden=$("detail").hidden=!rows.length;
  if(!rows.length){
    $("message").textContent=current?"此主题没有匹配的关系或事件，可关闭严格筛选。":"没有匹配主题，请尝试其他关键词。";
    return;
  }
  const members=new Map();
  for(const r of rows){
    if(!members.has(r.code))members.set(r.code,[]);
    members.get(r.code).push(r);
  }
  const codes=[...members.keys()].sort((a,b)=>members.get(b).filter(direct).length-members.get(a).filter(direct).length||
    members.get(b).length-members.get(a).length||a.localeCompare(b));
  if(!members.has(selected)) selected=codes[0];
  checked=new Set((checked?[...checked]:codes.slice(0,6)).filter(c=>members.has(c)));
  $("title").textContent=current.name;
  const params=new URLSearchParams({topic:current.name});
  if(strict)params.set("strict","1");
  $("stats").replaceChildren();
  for(const [title,n] of [["相关公司",codes.length],["不同报道",count(rows)],["关系或事件命中",count(rows.filter(direct))]]){
    const stat=add($("stats"),"div");
    add(stat,"b",String(n));add(stat,"small",title);
  }
  $("tags").replaceChildren();
  unique(rows.flatMap(r=>r.evidence.flatMap(e=>e.terms))).forEach(t=>add($("tags"),"span",t));
  trend(codes);
  function update(){
    const n=checked.size;
    $("compare").textContent=n>=2?"对比 "+n+" 家 ↗":"至少选择两家";
    if(n>=2)$("compare").href="/compare?"+new URLSearchParams({codes:[...checked].join(",")});
    else $("compare").removeAttribute("href");
    $("companies").querySelectorAll("input").forEach(c=>c.disabled=n>=6&&!c.checked);
    params.set("selected",selected);params.set("codes",[...checked].join(","));
    if(article)params.set("aid",article);
    $("graph").href="/global?"+params;
    history.replaceState(null,"","/topics?"+params);
    try{sessionStorage.setItem("stocksage.topics."+datasetVersion(),params.toString());}catch{}
  }
  function choose(r){
    selected=r.code;article=r.aid;render();
    $("detail").scrollIntoView({block:"nearest"});
  }
  $("companies").replaceChildren();
  for(const code of codes){
    const stock=stocks.get(code),items=members.get(code);
    const row=add($("companies"),"div");
    const cb=add(row,"input");
    cb.type="checkbox";cb.checked=checked.has(code);
    cb.setAttribute("aria-label","对比"+stock.name);
    cb.onchange=()=>{if(cb.checked)checked.add(code);else checked.delete(code);update();};
    const b=button(row,"",()=>choose(items[0]),code===selected);
    add(b,"span",stock.name);add(b,"small",code);
    add(b,"em",items.some(direct)?"关系或事件":"报道文字");
    add(b,"small",count(items)+" 篇");
  }
  $("groups").replaceChildren();
  const clusters=current.clusters.map(g=>g.filter(id=>rows.some(r=>r.aid===id))).filter(g=>g.length>1);
  if(!clusters.length)add($("groups"),"p","当前没有达到相似度阈值的报道组。");
  clusters.forEach((g,i)=>{
    add($("groups"),"b","第 "+(i+1)+" 组 · "+g.length+" 篇");
    for(const id of g){
      const r=rows.find(v=>v.aid===id&&v.code===selected)||rows.find(v=>v.aid===id);
      button($("groups"),r.title,()=>choose(r),article===id);
    }
  });
  detail(members.get(selected));update();
}
Promise.all(["/api/topics","/api/research"].map(path=>datasetFetch(path).then(r=>r.json()))).then(([data,report])=>{
  stocks=new Map(report.stocks.map(s=>[s.code,s]));
  topics=data.topics.sort((a,b)=>count(b.matches)-count(a.matches));
  $("label").textContent=data.label;
  $("coverage").textContent="词表覆盖 "+data.covered+" / "+data.articles+" 篇 · 同篇可属于多个主题";
  let p=new URLSearchParams(location.search);
  if(!p.has("topic")){
    try{p=new URLSearchParams(sessionStorage.getItem("stocksage.topics."+datasetVersion())||"");}catch{}
  }
  current=topics.find(t=>t.name===(p.get("topic")||"机器人"));
  selected=p.get("selected");article=p.get("aid");
  if(p.has("codes"))checked=new Set(p.get("codes").split(",").slice(0,6));
  $("strict").checked=p.has("strict");
  $("search").oninput=render;
  $("strict").onchange=()=>{checked=null;render();};
  render();
}).catch(error=>{$("message").hidden=false;$("message").textContent="无法加载主题，请检查服务后刷新。";console.error(error);});

window.studyContext=()=>!$("content").hidden&&current&&({
  page:"topics",topic:current.name,strict:$("strict").checked,code:selected,aid:article,date:window.topicDate,
  label:[current.name,stocks.get(selected)?.name,"等权变化",window.topicDate].filter(Boolean).join(" · ")
});
