"use strict";
const $=id=>document.getElementById(id);
function add(box,tag,text,cls=""){
  const e=document.createElement(tag);
  e.textContent=text;e.className=cls;box.append(e);return e;
}
function link(box,title,path,params){
  add(box,"a",title+" ↗").href=path+"?"+new URLSearchParams(params);
}
const pct=v=>v==null?"—":(v>0?"+":"")+v.toFixed(2)+"%";
const role=p=>({investor:"投资方",financing_recipient:"融资方"}[p.role]||p.role);
let articles=[],companies,selected,analysis,active,period=3,request=0;
function filter(){
  const q=$("query").value.trim().toLowerCase();
  const list=articles.filter(n=>(!$("only").checked||n.events.length)&&
    [n.title,...n.names,...n.events.map(e=>e.summary)].join(" ").toLowerCase().includes(q));
  $("total").textContent=list.length+" 篇";
  $("list").replaceChildren();
  for(const n of list){
    const b=add($("list"),"button","");
    add(b,"small",n.time.slice(0,16).replace("T"," ")+(n.events.length?" · 有事件记录":""));
    b.append(n.title);
    b.setAttribute("aria-pressed",String(selected===n));
    b.onclick=()=>load(n);
  }
  if(!list.length||!list.includes(selected))load(list[0]);
}
async function load(n){
  const seq=++request;
  selected=n;
  $("market").hidden=$("detail").hidden=true;
  $("summary").textContent=n?"正在计算行情窗口…":"当前条件下暂无新闻，请切换筛选或数据源。";
  if(!n)return;
  filter();
  history.replaceState(null,"","/events?"+new URLSearchParams({aid:n.id}));
  try{
    const result=await datasetFetch("/api/events?"+new URLSearchParams({aid:n.id})).then(r=>r.json());
    if(seq!==request)return;
    analysis=result;
    const box=$("summary");
    box.replaceChildren();
    add(box,"small",result.source+" · "+result.time.slice(0,16).replace("T"," ")+" 北京时间");
    add(box,"h1",result.title);
    for(const event of result.events){
      add(box,"p",event.summary);
      for(const p of event.participants)add(box,"span",p.name+" · "+role(p));
    }
    const count=result.results.filter(r=>r.roles.length).length;
    const indirect=result.results.filter(r=>r.paths.length).length;
    add(box,"p","参与方股票 "+count+" 家 · 同篇提及 "+(result.results.length-count-indirect)+" 家 · 间接关联 "+indirect+" 家");
    add(box,"small","参与方来自数据源的事件记录。间接关联仅表示与本篇涉及的公司共同出现在其他报道中，可能晚于本篇发布。");
    link(box,"图谱定位","/global",{focus:"news:"+n.id});
    const codes=result.results.map(r=>r.code);
    if(codes.length>=2)link(box,codes.length>6?"对比前 6 家":"对比行情","/compare",{codes:codes.slice(0,6).join(","),aid:n.id});
    active=result.results[0];render();
  }catch{
    if(seq===request)$("summary").textContent="分析失败，请刷新数据后重试。";
  }
}
function render(){
  $("market").hidden=$("detail").hidden=false;
  $("period").replaceChildren();
  for(const n of [1,3,5]){
    const b=add($("period"),"button","后 "+n+" 日");
    b.setAttribute("aria-pressed",String(period===n));
    b.onclick=()=>{period=n;render();};
  }
  const rows=$("rows");
  rows.replaceChildren();
  const head=add(rows,"div","");
  for(const text of ["公司","关联依据","对齐日","前 5 日","后 "+period+" 日","量比"])add(head,"span",text);
  for(const r of analysis.results){
    const b=add(rows,"button","");
    b.setAttribute("aria-pressed",String(active===r));
    b.onclick=()=>{active=r;render();$("detail").scrollIntoView({block:"nearest"});};
    const name=add(b,"span",companies.get(r.code));
    add(name,"small",r.code);
    add(b,"span",r.roles.length?"事件参与":r.paths.length?"间接关联":"同篇提及");
    add(b,"span",r.anchor||"—");
    for(const v of [r.pre,r.post[period]])add(b,"b",pct(v),v>0?"up":v<0?"down":"");
    add(b,"span",r.volume==null?"—":r.volume.toFixed(2)+"×");
  }
  const box=$("detail"),r=active;
  box.replaceChildren();
  add(box,"h2",r.name+" · 关联路径与依据");
  add(box,"p","基准日 "+(r.baseline||"缺失")+" · 窗口结束 "+(r.dates[period-1]||"观测不足"));
  for(const p of r.roles)add(box,"b",p.name+" · "+role(p)+" ");
  for(const q of new Set([...r.roles.map(p=>p.quote),...r.quotes]))if(q)add(box,"blockquote",q);
  for(const path of r.paths){
    add(box,"p","本篇 → "+companies.get(path.via)+" → "+path.title+" → "+r.name);
    add(box,"small",path.time.slice(0,10)+(path.time>analysis.time?" · 后续报道，仅供回顾":""));
    link(box,"查看关联报道","/research",{code:r.code,aid:path.aid});
    link(box,"查看关联图谱","/global",{focus:"news:"+path.aid});
  }
  if(!r.paths.length)link(box,"个股研究","/research",{code:r.code,aid:selected.id});
}
datasetFetch("/api/research").then(r=>r.json()).then(data=>{
  $("label").textContent=data.label;
  const index=new Map();
  companies=new Map(data.stocks.map(s=>[s.code,s.name]));
  for(const s of data.stocks)for(const n of s.news){
    const id=n.ids[0];
    if(!index.has(id))index.set(id,{...n,id,names:[],events:[]});
    const item=index.get(id);
    item.names.push(s.name,s.code);
    item.events.push(...n.events);
  }
  articles=[...index.values()].sort((a,b)=>b.time.localeCompare(a.time));
  const aid=new URLSearchParams(location.search).get("aid");
  $("query").oninput=$("only").onchange=filter;
  load(index.get(aid)||articles.find(n=>n.events.length)||articles[0]);
}).catch(()=>{$("summary").textContent="数据不可用，请更换数据源。";});

window.studyContext=()=>!$("market").hidden&&active&&({
  page:"events",code:active.code,aid:selected.id,period,
  label:active.name+" · 后 "+period+" 日 · "+selected.title
});
