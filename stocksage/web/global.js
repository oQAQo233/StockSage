"use strict";
const $ = id=>document.getElementById(id);
const kinds = {stock:"股票",news:"新闻",entity:"实体",event:"事件",source:"来源"};
const colors = {stock:"#71b6ff",news:"#5bdfbd",entity:"#bca6ff",event:"#ffc16c",source:"#acbeca"};
const groups = {mention:"报道提及",claim:"新闻抽取关系",event:"模型审核事件",source:"发布来源"};
const nodes = new Map();
let edges, visible, links, state, key, active, drag, skipClick=false;
let routes=[], route;
const map=$("map"), world=$("world");
const make=(parent,tag,text,cls)=>{
  const node=document.createElement(tag);
  if(text) node.textContent=text;
  if(cls) node.className=cls;
  parent.append(node);
  return node;
};
function button(parent,title,fn,cls){
  const b=make(parent,"button",title,cls);
  b.onclick=fn;
  return b;
}
function dot(parent,kind){
  make(parent,"i","","dot "+kind);
}
function svg(parent,tag,attrs,text){
  const e=document.createElementNS(map.namespaceURI,tag);
  for(const [k,v] of Object.entries(attrs)) e.setAttribute(k,v);
  if(text) e.textContent=text;
  parent.append(e);
  return e;
}
function defaults(){
  return {types:Object.keys(kinds),relations:Object.keys(groups),start:"",end:"",
    extra:[],full:false,pos:{},x:0,y:0,z:1,selected:null,edge:null};
}
function save(){
  try {sessionStorage.setItem(key,JSON.stringify(state));} catch {}
}
function research(code,aid=""){
  return "/research?"+new URLSearchParams({code,aid});
}
function filters(){
  for(const [id,items] of [["types",kinds],["relations",groups]]){
    $(id).replaceChildren();
    for(const [value,text] of Object.entries(items)){
      const row=make($(id),"label");
      const cb=make(row,"input");
      cb.type="checkbox";
      cb.checked=state[id].includes(value);
      cb.onchange=()=>{
        state[id]=cb.checked?[...state[id],value]:state[id].filter(v=>v!==value);
        state.full=true;
        refresh(true);
      };
      if(id==="types") dot(row,value);
      row.append(text);
    }
  }
  for(const name of ["start","end"]){
    $(name).value=state[name];
    $(name).onchange=()=>{state[name]=$(name).value;refresh(true);};
  }
}
function filtered(){
  const matches = n=>state.types.includes(nodes.get(n).kind);
  return edges.filter(e=>state.relations.includes(e.kind)&&matches(e.a)&&matches(e.b))
    .map(e=>({...e,evidence:e.evidence.filter(r=>
      (!state.start||r.time.slice(0,10)>=state.start)&&(!state.end||r.time.slice(0,10)<=state.end))}))
    .filter(e=>e.evidence.length);
}
function endpoints(rows){return new Set(rows.flatMap(e=>[e.a,e.b]));}
function neighbours(id){return active.filter(e=>e.a===id||e.b===id);}
function other(e,id){return e.a===id?e.b:e.a;}
function refresh(center=false){
  active=filtered();
  const query=state.path;
  routes=query ? companyPaths(active,query.from,query.to,query.depth,query.exclude) : [];
  route=routes[query?.index]||routes[0];
  const ids=endpoints(active);
  const extra=new Set(state.extra);
  const overview=!state.full&&state.relations.includes("mention")&&state.types.includes("stock")&&state.types.includes("news");
  visible=[...nodes.values()].filter(n=>ids.has(n.id)&&
    (!overview||["stock","news"].includes(n.kind)||extra.has(n.id)||route?.ids.includes(n.id)));
  const shown=new Set(visible.map(n=>n.id));
  links=active.filter(e=>shown.has(e.a)&&shown.has(e.b));
  if(!shown.has(state.selected)) state.selected=null;
  if(!links.some(e=>e.idx===state.edge)) state.edge=null;
  $("empty").hidden=!!visible.length;
  $("empty").textContent=state.start&&state.end&&state.start>state.end?"开始日期不能晚于结束日期":"当前条件下没有可见关系";
  $("all").textContent=state.full?"收起邻居":"全部节点";
  $("status").textContent=visible.length+" / "+nodes.size+" 节点 · "+links.length+" 关系";
  $("legend").replaceChildren();
  for(const [k,v] of Object.entries(kinds)){
    const count=visible.filter(n=>n.kind===k).length;
    if(count){
      const label=make($("legend"),"span");
      dot(label,k);label.append(v+" "+count);
    }
  }
  layout();
  details();
  if(center&&route) focusOn(route.ids);
  else if(center) fit();
  else draw();
}

// A deterministic force layout. Newly disclosed neighbours move around fixed,
// previously explored nodes, preserving dragged positions.
function layout(){
  const pos=state.pos;
  const fresh=visible.filter(n=>!pos[n.id]);
  if(!fresh.length) return;
  const anchor=pos[state.selected];
  fresh.forEach((n,i)=>{
    const a=i*2.39996, r=Math.sqrt(i+1)*52;
    pos[n.id]={x:(anchor?.x||0)+r*Math.cos(a),y:(anchor?.y||0)+r*Math.sin(a)};
  });
  const list=visible.map(n=>pos[n.id]);
  const springs=links.map(e=>[pos[e.a],pos[e.b]]);
  for(let round=0;round<110;round++){
    for(const p of list){p.fx=-p.x*.006;p.fy=-p.y*.006;}
    for(let i=0;i<list.length;i++){
      const p=list[i];
      for(let j=0;j<i;j++){
        const q=list[j], x=p.x-q.x, y=p.y-q.y;
        const d=Math.sqrt(x*x+y*y)||1;
        const f=(1600/(d*d+16)+Math.max(0,84-d)*.21)/d;
        p.fx+=x*f;p.fy+=y*f;q.fx-=x*f;q.fy-=y*f;
      }
    }
    for(const [p,q] of springs){
      const x=q.x-p.x,y=q.y-p.y,d=Math.hypot(x,y)||1;
      const f=.11*(d-90)/d;
      p.fx+=x*f;p.fy+=y*f;q.fx-=x*f;q.fy-=y*f;
    }
    for(const n of fresh){
      const p=pos[n.id],step=Math.min(1,(19-round*.15)/(Math.hypot(p.fx,p.fy)||1));
      p.x+=p.fx*step;p.y+=p.fy*step;
    }
  }
  for(const p of list){delete p.fx;delete p.fy;}
}
function frame(){
  const panel=!$("panel").hidden;
  const small=window.innerWidth<=960;
  const w=map.clientWidth-(panel&&!small?350:0);
  const h=map.clientHeight-(panel&&small?$("panel").offsetHeight:0);
  return {x:w/2,y:(h+12)/2,w:w-76,h:h-182};
}
function fit(){
  if(visible.length){
    const xs=visible.map(n=>state.pos[n.id].x),ys=visible.map(n=>state.pos[n.id].y);
    const left=Math.min(...xs),right=Math.max(...xs),top=Math.min(...ys),bottom=Math.max(...ys);
    const f=frame();
    state.x=(left+right)/2;state.y=(top+bottom)/2;
    state.z=Math.max(.08,Math.min(1.6,f.w/(right-left+100),f.h/(bottom-top+90)));
  }
  draw();
}
function transform(){
  const f=frame();
  world.setAttribute("transform","translate("+f.x+" "+f.y+") scale("+state.z+") translate("+(-state.x)+" "+(-state.y)+")");
}
function zoom(factor,x,y){
  const f=frame(),old=state.z;
  state.z=Math.max(.08,Math.min(4,old*factor));
  state.x+=((x??f.x)-f.x)*(1/old-1/state.z);
  state.y+=((y??f.y)-f.y)*(1/old-1/state.z);
  draw();
}
function control(title,fn){
  const g=svg(world,"g",{role:"button",tabindex:0,"aria-label":title});
  svg(g,"title",{},title);
  g.onclick=()=>{if(!skipClick) fn();};
  g.onkeydown=e=>{
    if(e.key==="Enter"||e.key===" "){e.preventDefault();fn();}
  };
  return g;
}
let clickTimer;
function draw(){
  world.replaceChildren();
  transform();
  const pos=state.pos, sel=state.selected;
  const selectedEdge=links.find(e=>e.idx===state.edge);
  const near=route?new Set(route.ids):selectedEdge?endpoints([selectedEdge]):endpoints(neighbours(sel));
  const pairs=new Map();
  for(const e of links){
    const pair=JSON.stringify([e.a,e.b].sort());
    if(!pairs.has(pair)) pairs.set(pair,[]);
    pairs.get(pair).push(e);
  }
  for(const list of pairs.values()) list.forEach((e,i)=>{
    const a=pos[e.a], b=pos[e.b];
    const highlight=route?route.steps.includes(e):selectedEdge?e===selectedEdge:sel===e.a||sel===e.b;
    const g=control(nodes.get(e.a).name+" · "+e.label+" · "+nodes.get(e.b).name,()=>pickEdge(e));
    if((route||sel||selectedEdge)&&!highlight) g.classList.add("muted");
    const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1;
    const offset=(i-(list.length-1)/2)*40*(e.a<e.b?1:-1);
    const x=(a.x+b.x)/2-dy/d*offset,y=(a.y+b.y)/2+dx/d*offset;
    const path="M"+a.x+" "+a.y+" Q"+x+" "+y+" "+b.x+" "+b.y;
    svg(g,"path",{d:path,stroke:"transparent","stroke-width":14,fill:"none"});
    svg(g,"path",{d:path,stroke:highlight?"#6ee8cf":"#527585","stroke-width":highlight?2.6:1.5,fill:"none",class:"link"});
    if(highlight&&state.z>.65&&(selectedEdge||near.size<=6)){
      svg(g,"text",{x:(x+(a.x+b.x)/2)/2,y:(y+(a.y+b.y)/2)/2-4},e.label.slice(0,10));
    }
  });
  const labels=[];
  const sorted=visible.slice().sort((a,b)=>Number(near.has(a.id))-Number(near.has(b.id)));
  for(const n of sorted){
    const p=pos[n.id],chosen=sel===n.id;
    const g=control(kinds[n.kind]+" · "+n.name,()=>pick(n.id));
    g.onclick=e=>{
      if(skipClick) return;
      clearTimeout(clickTimer);
      if(e.detail===1) clickTimer=setTimeout(()=>pick(n.id),280);
      else expand(n.id);
    };
    g.dataset.id=n.id;
    g.setAttribute("transform","translate("+p.x+" "+p.y+")");
    if((route||sel||selectedEdge)&&!chosen&&!near.has(n.id)) g.classList.add("muted");
    const r=n.kind==="stock"?14:n.kind==="event"?12:9;
    svg(g,"circle",{r:r+5,fill:colors[n.kind],opacity:chosen ? .38 : .12});
    svg(g,"circle",{r,fill:colors[n.kind],stroke:chosen?"white":"#0c2735","stroke-width":chosen?3:1.5});
    if(chosen||near.has(n.id)||(!route&&!sel&&!selectedEdge&&(state.z>1.1||n.kind==="stock"||n.kind==="event"))){
      const name=n.name.length>9?n.name.slice(0,8)+"…":n.name;
      const size=Math.max(.72,Math.min(3,1/state.z));
      const x=p.x*state.z, y=p.y*state.z+r*state.z+14, w=name.length*6*size*state.z;
      const overlaps=labels.some(l=>Math.abs(x-l.x)<w+l.w+5&&Math.abs(y-l.y)<15);
      if(!chosen&&overlaps) continue;
      labels.push({x,y,w});
      svg(g,"text",{x:0,y:r/size+14,transform:"scale("+size+")"},name);
    }
  }
  if(!drag) save();
}

function details(){
  const box=$("info"), panel=$("panel");
  $("compare").textContent="公司对比";
  $("compare").href="/compare";
  box.replaceChildren();
  panel.hidden=true;
  if(state.path){
    panel.hidden=false;
    panel.scrollTop=0;
    pathPanel(box);
    return;
  }
  const e=links.find(r=>r.idx===state.edge);
  const n=nodes.get(state.selected);
  if(!e&&!n) return;
  panel.hidden=false;panel.scrollTop=0;
  const refs=new Map();
  if(e){
    make(box,"small",groups[e.kind]+" / 关系证据");
    make(box,"h3",nodes.get(e.a).name+" → "+e.label+" → "+nodes.get(e.b).name);
    const notes={claim:"关系从新闻中自动提取，摘录可能只包含部分上下文。",mention:"提及不代表业务关系。",
      event:"模型根据报道内容复核了事件描述。",source:"报道所列来源。"};
    make(box,"small",notes[e.kind]);
    for(const id of [e.a,e.b]) button(box,"定位 · "+nodes.get(id).name,()=>locate(id));
    e.evidence.forEach((r,i)=>refs.set(i,r));
  }else{
    const rows=neighbours(n.id);
    const companies=new Set([n.id,...rows.map(r=>other(r,n.id))].filter(id=>id.startsWith("stock:")));
    if(companies.size){
      $("compare").href="/compare?"+new URLSearchParams({
        codes:[...companies].slice(0,6).map(id=>id.slice(6)).join(","),focus:n.id});
      make(box,"a",companies.size>1?"对比关联公司 ↗":"加入公司对比 ↗").href=$("compare").href;
    }
    make(box,"small",kinds[n.kind]+" · "+rows.length+" 条关联");
    make(box,"h3",n.name);
    if(n.kind==="entity") make(box,"small","仅在此报道内归并同名实体。");
    const more=new Set(rows.map(r=>other(r,n.id)).filter(id=>!visible.some(v=>v.id===id)));
    button(box,more.size?"展开邻居  +"+more.size:"聚焦一层邻居",()=>expand(n.id),"go");
    if(n.kind==="stock"){
      const code=n.id.slice(6);
      const ref=rows.flatMap(r=>r.evidence).find(r=>r.code===code&&r.aid===state.aid);
      make(box,"a","进入个股研究 · "+code+" ↗").href=research(code,ref?.aid);
      button(box,"以此公司为起点",()=>openPaths(n.id));
    }
    for(const r of rows) for(const ref of r.evidence) refs.set(ref.code+"/"+ref.aid,ref);
    if(n.kind==="news"){
      make(box,"a","分析事件范围 ↗").href="/events?"+new URLSearchParams({aid:n.id.slice(5)});
      for(const ref of refs.values()){
        make(box,"a","查看 "+nodes.get("stock:"+ref.code).name+" 行情 ↗").href=research(ref.code,ref.aid);
      }
    }
    make(box,"hr");
    make(box,"small","选择关系查看证据");
    for(const r of rows){
      const arrow=r.a===n.id?" → ":" ← ";
      const title=nodes.get(other(r,n.id)).name;
      button(box,r.label+arrow+(title.length>48?title.slice(0,48)+"…":title),()=>pickEdge(r));
    }
  }
  make(box,"hr");
  for(const r of refs.values()){
    make(box,"small",r.time.slice(0,16).replace("T"," ")+" · "+r.source);
    make(box,"h3",r.title);
    if(r.quote) make(box,"blockquote",r.quote);
    make(box,"a",nodes.get("stock:"+r.code).name+" · 查看该报道 ↗").href=research(r.code,r.aid);
    if(/^https?:\/\//i.test(r.url)){
      const a=make(box,"a","查看来源 ↗");
      Object.assign(a,{href:r.url,target:"_blank",rel:"noopener noreferrer"});
    }
  }
}
function reveal(ids){state.extra=[...new Set([...state.extra,...ids])];}
function focusOn(ids){
  const list=ids.map(id=>state.pos[id]).filter(Boolean);
  if(!list.length) return;
  const xs=list.map(p=>p.x),ys=list.map(p=>p.y),f=frame();
  const w=Math.max(...xs)-Math.min(...xs),h=Math.max(...ys)-Math.min(...ys);
  state.x=Math.min(...xs)+w/2;state.y=Math.min(...ys)+h/2;
  state.z=Math.max(.15,Math.min(1.45,f.w/(w+120),f.h/(h+100)));
  draw();
}
function pick(id){
  leavePaths();
  state.selected=id;state.edge=null;
  $("options").hidden=true;
  details();
  focusOn([id]);
}
function pickEdge(e){
  leavePaths();
  $("options").hidden=true;
  state.edge=e.idx;state.selected=null;
  state.aid=e.evidence[0].aid;
  reveal([e.a,e.b]);
  refresh();
  focusOn([e.a,e.b]);
}
function expand(id){
  leavePaths();
  const ids=[id,...neighbours(id).map(r=>other(r,id))];
  state.edge=null;state.selected=id;
  reveal(ids);
  refresh();
  focusOn(ids);
}
function locate(id){
  $("results").hidden=true;
  $("options").hidden=true;
  if(!neighbours(id).length){
    Object.assign(state,{types:Object.keys(kinds),relations:Object.keys(groups),start:"",end:""});
    filters();
    active=filtered();
  }
  expand(id);
}
function search(){
  const q=$("find").value.trim().toLowerCase(),box=$("results");
  box.hidden=!q;
  box.replaceChildren();
  if(!q) return;
  const matches=[...nodes.values()].filter(n=>(n.name+" "+(n.kind==="stock"?n.id:"")).toLowerCase().includes(q));
  make(box,"small",matches.length+" 个匹配 · 定位隐藏节点会重置冲突筛选");
  for(const n of matches){
    const b=button(box,n.name+(n.kind==="stock"?" · "+n.id.slice(6):""),()=>locate(n.id));
    const mark=document.createElement("i");
    mark.className="dot "+n.kind;
    b.prepend(mark);
    if(n.kind==="entity") make(b,"small"," · "+edges.find(e=>e.a===n.id||e.b===n.id)?.evidence[0].title);
  }
}
function bind(){
  $("paths").onclick=()=>openPaths();
  $("find").oninput=search;
  $("find").onfocus=search;
  $("find").onkeydown=e=>{
    if(e.key==="Enter") $("results").querySelector("button")?.click();
    if(e.key==="Escape") $("results").hidden=true;
  };
  $("filters").onclick=()=>{
    $("results").hidden=true;
    $("options").hidden=!$("options").hidden;
  };
  $("clear").onclick=()=>{
    Object.assign(state,{types:Object.keys(kinds),relations:Object.keys(groups),start:"",end:""});
    filters();refresh(true);
  };
  $("reset").onclick=()=>{
    state=defaults();
    $("find").value="";
    $("results").hidden=$("options").hidden=true;
    filters();refresh(true);
  };
  $("all").onclick=()=>{
    state.full=!state.full;
    if(!state.full) state.extra=[];
    refresh(true);
  };
  $("more").onclick=()=>zoom(1.3);
  $("less").onclick=()=>zoom(1/1.3);
  $("fit").onclick=fit;
  $("close").onclick=()=>{leavePaths();state.selected=state.edge=null;refresh();};
  map.onwheel=e=>{
    e.preventDefault();
    const rect=map.getBoundingClientRect();
    zoom(e.deltaY>0 ? .86 : 1/.86,e.clientX-rect.left,e.clientY-rect.top);
  };
  map.onpointerdown=e=>{
    if(e.button!==0) return;
    clearTimeout(clickTimer);
    $("results").hidden=true;
    const id=e.target.closest("[data-id]")?.dataset.id;
    skipClick=false;
    drag={id,x:e.clientX,y:e.clientY,startX:e.clientX,startY:e.clientY};
  };
  map.onpointermove=e=>{
    if(!drag) return;
    if(!skipClick&&Math.hypot(e.clientX-drag.startX,e.clientY-drag.startY)<4) return;
    if(!skipClick) map.setPointerCapture(e.pointerId);
    skipClick=true;
    const dx=(e.clientX-drag.x)/state.z,dy=(e.clientY-drag.y)/state.z;
    drag.x=e.clientX;drag.y=e.clientY;
    if(drag.id){
      const p=state.pos[drag.id];p.x+=dx;p.y+=dy;
      if(!drag.frame) drag.frame=requestAnimationFrame(()=>{
        if(drag) drag.frame=null;
        draw();
      });
    }else{state.x-=dx;state.y-=dy;transform();}
  };
  map.onpointercancel=map.onpointerup=map.onlostpointercapture=()=>{drag=null;save();};
  map.onpointerleave=()=>{if(!skipClick) drag=null;};
  window.addEventListener("resize",transform);
  window.addEventListener("pagehide",save);
}

datasetFetch("/api/graph/global").then(r=>r.json()).then(async data=>{
  const params=new URLSearchParams(location.search);
  const topic=params.get("topic");
  if(topic){
    const topics=await datasetFetch("/api/topics").then(r=>r.json());
    const rows=topics.topics.find(t=>t.name===topic)?.matches||[];
    const pairs=new Set(rows.filter(r=>!params.has("strict")||
      r.evidence.some(e=>["抽取关系","审核事件"].includes(e.source))).map(r=>r.code+"/"+r.aid));
    data.edges=data.edges.map(e=>({...e,evidence:e.evidence.filter(r=>pairs.has(r.code+"/"+r.aid))}))
      .filter(e=>e.evidence.length);
    const ids=endpoints(data.edges);
    data.nodes=data.nodes.filter(n=>ids.has(n.id));
    data.version+="."+topic+"."+params.has("strict");
    data.label=topic+" · 相关报道子图";
    $("topics").textContent=topic+" ↗";
    $("topics").href="/topics?"+params;
    $("reset").textContent="退出主题";
    $("reset").addEventListener("click",()=>location.assign("/global"));
  }
  data.nodes.forEach(n=>nodes.set(n.id,n));
  edges=data.edges.map((e,idx)=>({...e,idx}));
  key="stocksage.network."+data.version;
  try{state=JSON.parse(sessionStorage.getItem(key));}catch{}
  const restored=!!state;
  state ||= defaults();
  if(topic&&!restored) state.full=true;
  $("label").textContent=data.label+" · 双击展开，拖动调整";
  filters();bind();
  refresh(!restored);
  const code=params.get("code"),aid=params.get("aid");
  const focus=params.get("focus");
  if(nodes.has(focus)){
    locate(focus);
    if(params.has("compare")){
      $("compare").href="/compare";
      $("compare").textContent="返回对比";
    }
    history.replaceState(null,"","/global");
  }
  if(nodes.has("stock:"+code)){
    state.aid=aid;
    $("back").href=research(code,aid);
    const target=edges.find(e=>e.b==="stock:"+code&&e.kind==="mention"&&e.evidence.some(r=>r.aid===aid));
    locate(target?.a||"stock:"+code);
    history.replaceState(null,"","/global");
  }
  $("panel").addEventListener("click",e=>{
    const a=e.target.closest("a");
    if(a?.pathname==="/research"&&a.origin===location.origin){
      state.back=a.pathname+a.search;
      save();
    }
  });
  if(code&&nodes.has("stock:"+code)) state.back=research(code,aid||"");
  if(state.back?.startsWith("/research?")) $("back").href=state.back;
  save();
}).catch(error=>{
  $("status").textContent="图谱加载失败，请确认服务版本并刷新";
  console.error(error);
});

function leavePaths(){
  if(!state.path) return;
  state.lastPath=state.path;
  state.path=null;
  route=null;
  routes=[];
  reveal(visible.map(n=>n.id));
}

function openPaths(start){
  const stocks=[...nodes.values()].filter(n=>n.kind==="stock");
  const last=state.path||state.lastPath;
  const from=start||(nodes.get(state.selected)?.kind==="stock"?state.selected:last?.from)||stocks[0]?.id;
  // Prefer an example that is reachable within two steps in this snapshot.
  const via=new Set(neighbours(from).map(e=>other(e,from)));
  const suggested=stocks.find(n=>n.id!==from&&neighbours(n.id).some(e=>via.has(other(e,n.id))));
  const to=last?.to&&last.to!==from?last.to:suggested?.id||stocks.find(n=>n.id!==from)?.id;
  state.path={from,to,depth:last?.depth||4,exclude:last?.exclude||false,index:0};
  state.selected=state.edge=null;
  $("options").hidden=$("results").hidden=true;
  refresh(true);
}

function pathPanel(box){
  const q=state.path;
  make(box,"h2","公司关联路径");
  if(q.from&&q.to&&q.from!==q.to){
    $("compare").href="/compare?"+new URLSearchParams({codes:[q.from.slice(6),q.to.slice(6)].join(",")});
    make(box,"a","对比这两家公司的行情 ↗").href=$("compare").href;
  }
  const companies=[...nodes.values()].filter(n=>n.kind==="stock")
    .sort((a,b)=>a.name.localeCompare(b.name,"zh"));
  const form=make(box,"div","","path-form");
  const choices=companies.map(n=>[n.id,n.name+" · "+n.id.slice(6)]);
  function field(name,title,items){
    const label=make(form,"label",title);
    const select=make(label,"select");
    select.setAttribute("aria-label",title);
    for(const [id,text] of items) select.add(new Option(text,id));
    select.value=q[name];
    select.onchange=()=>{
      q[name]=name==="depth"?Number(select.value):select.value;
      q.index=0;
      refresh(true);
    };
  }
  field("from","起点",choices);
  field("to","终点",choices);
  field("depth","上限",[1,2,3,4,5].map(n=>[n,n+" 跳"]));
  const label=make(form,"label");
  const check=make(label,"input");
  check.type="checkbox";check.checked=q.exclude;
  label.append("排除新闻提及关系");
  check.onchange=()=>{q.exclude=check.checked;q.index=0;refresh(true);};
  make(box,"small","沿当前筛选内的关系双向查找，排除发布来源。箭头保留原始关系方向。");
  if(!route){
    make(box,"h3",q.from===q.to?"请选两家不同公司":"当前筛选和跳数内未找到路径");
    make(box,"small","未找到路径仅表示当前报告没有符合条件的记录。");
    return;
  }
  make(box,"hr");
  make(box,"small",routes.length>5?"按跳数展示前 5 条路径":"找到 "+routes.length+" 条路径");
  routes.slice(0,5).forEach((result,i)=>{
    const shared=result.steps.length===2&&result.steps.every(e=>e.kind==="mention");
    const text=shared?"同篇提及":result.steps.some(e=>e.kind==="mention")?"含新闻提及":"事件或抽取关系";
    const b=button(box,(i+1)+". "+result.steps.length+" 跳 · "+text,()=>{
      q.index=i;refresh(true);
    });
    b.setAttribute("aria-pressed",String(result===route));
  });
  make(box,"small","共同提及不能证明业务关系。展开路径中的每一步可查看报道依据。");
  route.steps.forEach((e,i)=>{
    const step=make(box,"details","","path-step");
    const arrow=e.a===route.ids[i]?" → ":" ← ";
    const summary=make(step,"summary");
    make(summary,"small","第 "+(i+1)+" 跳 · "+groups[e.kind]+" · 查看依据");
    make(summary,"div",nodes.get(route.ids[i]).name+arrow+e.label+arrow+nodes.get(route.ids[i+1]).name);
    for(const ref of e.evidence){
      make(step,"small",ref.time.slice(0,10)+" · "+ref.source);
      make(step,"div",ref.title);
      if(ref.quote) make(step,"blockquote",ref.quote);
      make(step,"a",nodes.get("stock:"+ref.code).name+" · 查看报道 ↗").href=research(ref.code,ref.aid);
    }
  });
}

window.studyContext=()=>{
  if(!links)return;
  const edge=links?.find(e=>e.idx===state?.edge);
  const path=route?.steps;
  const rows=path||(edge?[edge]:[]);
  const label=path?route.ids.map(id=>nodes.get(id).name).join(" → "):
    edge?[nodes.get(edge.a).name,edge.label,nodes.get(edge.b).name].join(" → "):
    nodes.get(state?.selected)?.name||"全局图谱";
  return {page:"global",focus:state?.selected,label,path:!!path,
    start:state.start,end:state.end,types:state.types,relations:state.relations,
    edges:rows.map(e=>[e.a,e.b,e.label]),
    counts:[visible?.length,links?.length]};
};
