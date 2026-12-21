"use strict";

// Chart dates are the intersection of actual observations. No forward filling.
function aligned(stocks) {
  if (!stocks.length) return [];
  const maps=stocks.map(s=>new Map(s.bars.filter(b=>Number.isFinite(b[1])&&b[1]>0).map(b=>[b[0],b[1]])));
  return [...maps[0].keys()].sort().filter(d=>maps.every(m=>m.has(d)))
    .map(date=>({date,prices:maps.map(m=>m.get(date))}));
}

function common(graph, codes, requireAll) {
  const selected=new Set(codes.map(c=>"stock:"+c));
  const links=new Map();
  for(const edge of graph.edges){
    for(const [stock,id] of [[edge.a,edge.b],[edge.b,edge.a]]){
      if(!selected.has(stock)||edge.kind==="source") continue;
      if(!links.has(id)) links.set(id,new Map());
      const byStock=links.get(id);
      if(!byStock.has(stock)) byStock.set(stock,[]);
      byStock.get(stock).push(edge);
    }
  }
  return graph.nodes.filter(n=>(links.get(n.id)?.size||0)>=Math.max(2,requireAll?selected.size:2))
    .map(n=>({...n,members:links.get(n.id)}))
    .sort((a,b)=>b.members.size-a.members.size);
}

function series(rows,relative){
  return rows.map(row=>({...row,values:row.prices.map((p,i)=>relative?(p/rows[0].prices[i]-1)*100:p)}));
}

if(typeof module!=="undefined") module.exports={aligned,common,series};
else startComparison();

async function startComparison(){
  const $=id=>document.getElementById(id);
  const add=(parent,tag,text="",cls="")=>{
    const n=document.createElement(tag);
    n.textContent=text;n.className=cls;parent.append(n);return n;
  };
  const button=(parent,text,fn,pressed)=>{
    const b=add(parent,"button",text);b.onclick=fn;
    if(pressed!==undefined) b.setAttribute("aria-pressed",String(pressed));
    return b;
  };
  const color=["#007e71","#3b66d4","#c4671c","#9250bb","#be406a","#537522"];
  const type={entity:"共同实体",event:"共同事件",stock:"共同关联公司",news:"共同报道"};
  const fetchJSON=async path=>{
    const response=await datasetFetch(path);
    if(!response.ok) throw Error(path);
    return response.json();
  };
  let data,graph;
  try{
    [data,graph]=await Promise.all(["/api/research","/api/graph/global"].map(fetchJSON));
  }catch{
    $("label").textContent="读取失败，请检查工作台服务";
    $("plot").textContent="无法读取行情或图谱，请刷新重试。";
    return;
  }
  const catalog=new Map(data.stocks.map(s=>[s.code,s]));
  const byId=new Map(graph.nodes.map(n=>[n.id,n]));
  const params=new URLSearchParams(location.search);
  const key="compare."+graph.version;
  if(!params.has("codes")){
    try{
      const previous=new URLSearchParams(sessionStorage.getItem(key)||"");
      previous.forEach((v,k)=>params.set(k,v));
    }catch{}
  }
  let codes=[...new Set((params.get("codes")||"").split(","))]
    .filter(c=>catalog.has(c)).slice(0,6);
  if(!codes.length&&!params.has("codes")) codes=data.stocks.slice(0,3).map(s=>s.code);
  let focus=params.get("focus")||"news:"+params.get("aid");
  let relative=params.get("mode")!=="price", from=params.get("start"), to=params.get("end");
  let dates=[],hits=[],cursor=params.get("date");
  window.studyContext=()=>codes.length>0&&({
    page:"compare",codes,focus,start:from,end:to,date:cursor,mode:relative?"pct":"price",
    label:[codes.map(c=>catalog.get(c).name).join("、"),relative?"累计涨跌":"收盘价",cursor].join(" · ")
  });
  $("scope").value=params.get("scope")==="all"?"all":"any";
  $("label").textContent=data.label;
  function save(){
    const state=new URLSearchParams({codes:codes.join(","),focus:focus||"",scope:$("scope").value,
      mode:relative?"pct":"price",start:from||"",end:to||"",date:cursor||""});
    history.replaceState(null,"","/compare?"+state);
    try{ sessionStorage.setItem(key,state.toString()); }catch{}
  }
  function link(parent,name,path,values){
    const a=add(parent,"a",name+" ↗");
    a.href=path+"?"+new URLSearchParams({...values,compare:"1"});
    return a;
  }
  function change(code){
    if(codes.includes(code)) codes=codes.filter(c=>c!==code);
    else if(codes.length<6) codes.push(code);
    from=to=cursor=null;
    render();
  }
  function choices(){
    $("choices").replaceChildren();
    const q=$("query").value.trim().toLowerCase();
    const list=data.stocks.filter(s=>(s.name+s.code).toLowerCase().includes(q));
    if(!list.length) add($("choices"),"small","无匹配公司");
    for(const s of list){
      const checked=codes.includes(s.code);
      const b=button($("choices"),"",()=>change(s.code),checked);
      b.disabled=!checked&&codes.length>=6;
      const name=add(b,"span",s.name);
      add(name,"small",s.code);
      add(b,"b",checked?"✓":"＋");
    }
  }
  function render(){
    choices();
    $("chips").replaceChildren();
    $("count").textContent="已选 "+codes.length+" / 6 家";
    $("stockLink").href=codes.length?"/research?"+new URLSearchParams({code:codes[0],compare:"1"}):"/research";
    codes.forEach((code,i)=>{
      const b=button($("chips"),catalog.get(code).name+"  ×",()=>change(code));
      b.setAttribute("aria-label","移除"+catalog.get(code).name);
      b.prepend(add(b,"i","","c"+i));
    });
    hits=common(graph,codes,$("scope").value==="all");
    const pick=hits.find(h=>h.id===focus)||hits.find(h=>h.kind!=="news")||hits[0];
    focus=pick?.id;
    $("hits").replaceChildren();
    if(!hits.length) add($("hits"),"p",codes.length<2?"请再选择公司，至少选两家。":"没有满足覆盖条件的共同节点。可切换为至少两家公司，或调整选择。");
    for(const [kind,name] of Object.entries(type)){
      const group=hits.filter(h=>h.kind===kind);
      if(!group.length) continue;
      add($("hits"),"h3",name+" · "+group.length);
      for(const hit of group){
        const b=button($("hits"),hit.name,()=>{
          focus=hit.id;cursor=null;render();
          $("evidence").scrollIntoView({block:"nearest"});
        },hit===pick);
        add(b,"small",hit.members.size+" / "+codes.length+" 家");
      }
    }
    evidence(pick);
    dates=aligned(codes.map(c=>catalog.get(c)));
    if(!dates.some(r=>r.date===from)) from=dates[0]?.date;
    if(!dates.some(r=>r.date===to)) to=dates.at(-1)?.date;
    if(from>to) [from,to]=[to,from];
    for(const id of ["start","end"]){
      $(id).replaceChildren(...dates.map(r=>new Option(r.date,r.date)));
      $(id).value=id==="start"?from:to;
    }
    chart();save();
  }
  function evidence(hit){
    const panel=$("evidence");
    panel.replaceChildren();
    add(panel,"h2","关联依据");
    if(!hit){
      add(panel,"p","选择共同节点后，可逐家公司查看关系和报道。");
      return;
    }
    add(panel,"h3",hit.name);
    link(panel,"在全局图谱定位","/global",{focus:hit.id});
    for(const [i,code] of codes.entries()){
      const edges=hit.members.get("stock:"+code);
      if(!edges) continue;
      const box=add(panel,"section");
      add(box,"i","","c"+i);add(box,"b",catalog.get(code).name);
      const seen=new Set();
      for(const edge of edges){
        add(box,"div",byId.get(edge.a).name+" → "+edge.label+" → "+byId.get(edge.b).name);
        add(box,"small",edge.kind==="event"?"模型审核 · 未独立核实":edge.kind==="claim"?"机器抽取 · 未核验":"原文提及");
        for(const ref of edge.evidence){
          if(seen.has(ref.aid)) continue;
          seen.add(ref.aid);
          const news=catalog.get(code).news.find(n=>n.ids.includes(ref.aid));
          add(box,"p",ref.time.slice(0,16).replace("T"," ")+" · "+ref.source);
          if(ref.quote) add(box,"blockquote",ref.quote);
          link(box,ref.title,"/research",{code,aid:ref.aid});
          if(news?.anchor) button(box,"定位行情 "+news.anchor,()=>{
            if(dates.some(d=>d.date===news.anchor)){
              cursor=news.anchor;
              if(cursor<from||cursor>to){from=to=null;}
              render();
            }else $("note").textContent=news.anchor+" 并非所有公司都有日线，未移动到其他日期。";
            $("plot").scrollIntoView({block:"center"});
          });
        }
      }
    }
    panel.scrollTop=0;
  }
  function chart(){
    const plot=$("plot");
    plot.replaceChildren();$("readout").replaceChildren();
    $("range").hidden=dates.length<2;
    $("pct").setAttribute("aria-pressed",String(relative));
    $("close").setAttribute("aria-pressed",String(!relative));
    const rows=series(dates.filter(r=>r.date>=from&&r.date<=to),relative);
    $("note").textContent="仅使用各公司均有记录的日期，不填补缺口。累计涨跌以区间首日收盘价为基准。";
    if(!rows.length){
      add(plot,"p",codes.length?"没有共同观测日，请调整公司组合。":"请从公司列表选择股票。");return;
    }
    const fmt=v=>(relative&&v>0?"+":"")+v.toFixed(2)+(relative?"%":"");
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 700 297");plot.append(svg);
    function mark(tag,attrs,text=""){
      const n=document.createElementNS(svg.namespaceURI,tag);
      for(const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
      n.textContent=text;svg.append(n);return n;
    }
    const values=rows.flatMap(r=>r.values);
    const min=Math.min(...values),max=Math.max(...values),pad=(max-min)*.08||1;
    const step=590/Math.max(1,rows.length-1);
    const x=i=>rows.length===1?375:82+step*i;
    const y=v=>247-(v-min+pad)*220/(max-min+pad*2);
    for(let j=0;j<5;j++){
      const val=min-pad+j*(max-min+2*pad)/4;
      mark("line",{x1:78,x2:680,y1:y(val),y2:y(val),stroke:"#e1ebef"});
      mark("text",{x:71,y:y(val)+4,"text-anchor":"end"},fmt(val));
    }
    if(relative) mark("line",{x1:78,x2:680,y1:y(0),y2:y(0),stroke:"#a0aeb8","stroke-dasharray":"4 4"});
    codes.forEach((code,i)=>mark("polyline",{points:rows.map((r,j)=>x(j)+","+y(r.values[i])).join(" "),
      stroke:color[i],fill:"none","stroke-width":2.8,"stroke-linejoin":"round"}));
    const rule=mark("line",{y1:16,y2:252,stroke:"#8498a7","stroke-dasharray":"3 3"});
    const points=color.map(fill=>mark("circle",{fill,r:5,stroke:"white","stroke-width":2,visibility:"hidden"}));
    function show(j){
      const row=rows[j];
      cursor=row.date;
      rule.setAttribute("x1",x(j));rule.setAttribute("x2",x(j));
      const box=$("readout");box.replaceChildren();
      add(box,"span",row.date+" · "+rows.length+" 个共同观测日");
      codes.forEach((code,i)=>{
        const p=points[i];
        p.setAttribute("cx",x(j));p.setAttribute("cy",y(row.values[i]));p.setAttribute("visibility","visible");
        const card=add(box,"div");
        add(card,"i","","c"+i);
        link(card,catalog.get(code).name,"/research",{code});
        add(card,"b",fmt(row.values[i]));
        add(card,"small","收盘 "+row.prices[i].toFixed(2));
      });
    }
    rows.forEach((r,i)=>{
      if(i%Math.ceil(rows.length/6)===0) mark("text",{x:x(i),y:276,"text-anchor":"middle"},r.date.slice(5));
      const area=mark("rect",{x:x(i)-step/2,y:0,width:step,height:255,fill:"transparent",
        tabindex:0,role:"button","aria-label":"对比 "+r.date});
      area.onpointermove=e=>{
        if(e.pointerType==="mouse"&&(e.movementX||e.movementY)&&cursor!==r.date) show(i);
      };
      area.onfocus=()=>show(i);
      area.onclick=()=>{show(i);save();};
      area.onkeydown=e=>{
        if(e.key==="Enter"||e.key===" "){e.preventDefault();show(i);save();}
      };
    });
    const at=rows.findIndex(r=>r.date===cursor);
    show(at<0?rows.length-1:at);
  }
  $("query").oninput=choices;
  $("clear").onclick=()=>{codes=[];from=to=cursor=null;$("query").value="";render();};
  $("scope").onchange=render;
  $("start").onchange=()=>{from=$("start").value;if(from>to) to=from;cursor=null;render();};
  $("end").onchange=()=>{to=$("end").value;if(to<from) from=to;cursor=null;render();};
  $("pct").onclick=()=>{relative=true;chart();save();};
  $("close").onclick=()=>{relative=false;chart();save();};
  render();
}
