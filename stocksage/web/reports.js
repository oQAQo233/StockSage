"use strict";
const byId=id=>document.getElementById(id);
const params=new URLSearchParams(location.search);
let mode=params.has("aid")?"aid":"code", currentReport, directory, serial=0;
const add=(parent,tag,text)=>{
  const el=document.createElement(tag);
  el.textContent=text;
  parent.append(el);
  return el;
};
function link(parent,text,path,args){
  const a=add(parent,"a",text);
  a.href=path+"?"+new URLSearchParams(args);
  return a;
}
function search(){
  const stock=mode==="code", query=byId("query").value.trim().toLowerCase();
  byId("query").placeholder=stock?"输入公司名或股票代码":"输入标题、实体、主题或文章 ID";
  byId("stock").setAttribute("aria-pressed",stock);
  byId("newsTab").setAttribute("aria-pressed",!stock);
  const rows=(stock?directory.stocks:directory.articles).filter(s=>
    (stock?s.name+s.code:[s.title,s.aid,...s.topics,...s.codes,...s.entities].join(" ")).toLowerCase().includes(query));
  byId("total").textContent=rows.length+" 条结果";
  const list=byId("results");
  list.replaceChildren();
  let offset=0;
  function more(){
    for(const s of rows.slice(offset,offset+80)){
      const b=add(list,"button",stock?s.name:s.title);
      b.dataset.id=s[mode];
      b.setAttribute("aria-pressed",currentReport?.[mode]===s[mode]);
      add(b,"small",stock?s.code+" · "+s.count+" 篇":s.date+" · "+(s.duplicate?"重复稿":s.topics.join(" / ")||"其他"));
      b.onclick=()=>show(mode,s[mode]);
    }
    offset+=80;
    if(offset<rows.length){
      const next=add(list,"button","显示更多");
      next.onclick=()=>{next.remove();more();};
    }
  }
  more();
  list.scrollTop=0;
}
async function show(kind,id){
  const token=++serial, args={[kind]:id}, box=byId("report");
  currentReport=null;
  box.textContent="正在生成报告…";
  try{
    const r=await (await datasetFetch("/api/report?"+new URLSearchParams(args))).json();
    const meta=await sourceReady;
    if(token!==serial)return;
    currentReport=r;
    history.replaceState(null,"","/reports?"+new URLSearchParams(args));
    for(const b of document.querySelectorAll("#results [data-id]"))
      b.setAttribute("aria-pressed",kind===mode&&b.dataset.id===id);
    box.replaceChildren();
    add(box,"small",r.code?"个股研究":"新闻研究").className="badge";
    link(box,"导出 Markdown ↓","/api/report",{...args,dataset:meta.key,revision:meta.revision,format:"md"}).download=id+".md";
    if(r.code&&r.references.length)link(box,"查看个股图谱","/research",args);
    if(r.aid&&r.codes.length)link(box,"事件行情","/events",args);
    add(box,"h1",r.title);
    for(const t of r.overview)add(box,"p",t);
    if(r.aid)for(const code of r.codes)link(box,code+" 个股报告","/reports",{code});
    if(r.market.length){
      add(box,"h2","行情观察 · 未复权");
      for(const t of r.market)add(box,"p",t);
    }
    if(r.paths.length){
      add(box,"h2","间接关联 · 待核查");
      for(const p of r.paths){
        add(box,"p",p.text);
        if(p.quote)add(box,"blockquote",p.quote);
        link(box,"当前报道","/reports",{aid:p.aid});
        link(box,"较早的图谱依据","/reports",{aid:p.source_aid});
        link(box,p.code,"/reports",{code:p.code});
      }
    }
    if(r.claims.length)add(box,"h2","图谱关系 · 展开查看原文与映射");
    for(const c of r.claims){
      const detail=add(box,"details","");
      add(detail,"summary",c.text);
      add(detail,"small",[c.subject_type,c.object_type,c.triple_id].filter(Boolean).join(" · "));
      add(detail,"blockquote",c.quote?"第 "+c.paragraphs[0]+" 段 · "+c.quote:"未定位到两端共现的原文段落");
      if(r.code)link(detail,"新闻报告","/reports",{aid:c.aid});
    }
    add(box,"h2","数据边界");
    for(const t of r.gaps)add(box,"p",t);
    add(box,"h2","新闻来源");
    for(const ref of r.references){
      const line=add(box,"p",ref.date+" · ");
      link(line,ref.title,"/reports",{aid:ref.aid});
      if(/^https?:\/\//i.test(ref.url))add(line,"a","原文 ↗").href=ref.url;
      add(line,"small",ref.aid);
    }
    add(box,"small","截止 "+r.as_of+" · 图谱批次 "+r.run_id);
  }catch(e){if(token===serial)box.textContent=e.message;}
}
window.studyContext=()=>currentReport&&({page:"reports",label:currentReport.title,
  code:currentReport.code,aid:currentReport.aid});
sourceReady.then(async meta=>{
  if(!meta.reports){location.replace("/research");return;}
  directory=await (await datasetFetch("/api/reports")).json();
  byId("version").textContent=directory.articles.length+" 篇 · "+directory.stocks.length+" 只证券";
  byId("query").oninput=search;
  for(const [key,id] of [["code","stock"],["aid","newsTab"]])
    byId(id).onclick=()=>{mode=key;byId("query").value="";search();};
  search();
  await show(mode,params.get(mode)||directory.stocks[0].code);
}).catch(e=>byId("report").textContent=e.message);
