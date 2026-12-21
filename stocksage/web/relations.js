"use strict";
// Cross-company joins use shared source articles, never a similar headline.
function relatedStocks(item) {
  return stocks.filter(s=>s!==stock).flatMap(company=>{
    const article = company.news.find(n=>n.ids.some(id=>item.ids.includes(id)));
    return article ? [{company,article}] : [];
  });
}

function branches(item) {
  const list = relatedStocks(item).map(({company,article})=>({
    type:"同篇股票", name:company.name, sub:company.code, edge:"同篇提及",
    info:"同一篇报道也提及该公司，不能据此判断两家公司有业务关系。",
    action:()=>follow(company,article)
  }));
  const roles = {investor:"投资方",financing_recipient:"融资方"};
  for (const event of item.events) {
    for (const p of event.participants) {
      list.push({type:"审核事件",name:p.name,sub:event.kind==="financing"?"融资事件":event.kind,
        edge:roles[p.role]||p.role,info:event.summary,quote:p.quote});
    }
  }
  for (const t of item.relations) {
    list.push({type:"抽取关系",name:t.subject+" → "+t.object,sub:"机器抽取 · 未核验",
      edge:t.predicate,info:[t.subject,t.predicate,t.object].join("  →  "),quote:t.quote});
  }
  list.push({type:"新闻来源",name:item.source||"未知来源",sub:stamp(item),edge:"报道来源",
    info:item.title,quote:item.quotes[0]});
  return list;
}

let page = 0, scale = 1, dx = 0, dy = 0, nodes = [], drag;
const pageSize = 5;
function initNetwork() {
  function mode(chart) {
    $("market").hidden = !chart;
    $("network").hidden = chart;
    pressed($("showGraph"),!chart);
    pressed($("showChart"),chart);
  }
  $("showGraph").onclick = ()=>mode(false);
  $("showChart").onclick = ()=>mode(true);
  mode(false);
  $("expand").onclick = () => {
    const wide = document.querySelector("main").classList.toggle("wide");
    $("expand").textContent = wide?"收起画布":"展开画布";
    pressed($("expand"),wide);
  };
  $("kind").onchange = ()=>{page=0; paint();};
  $("plus").onclick = ()=>zoom(1.25);
  $("minus").onclick = ()=>zoom(.8);
  $("fit").onclick = ()=>{scale=1; dx=dy=0; paint();};
  const canvas = $("canvas");
  canvas.onwheel = e=>{
    if (!e.ctrlKey) return;
    e.preventDefault();
    zoom(e.deltaY<0?1.12:1/1.12);
  };
  canvas.onpointerdown = e=>{
    if(e.target.closest("[role=button]") || e.button!==0) return;
    canvas.setPointerCapture(e.pointerId);
    drag={x:e.clientX,y:e.clientY,dx,dy};
  };
  canvas.onlostpointercapture = ()=>drag=null;
  canvas.onpointermove = e=>{
    if(!drag) return;
    const unit = 720/canvas.scrollWidth;
    dx=drag.dx+(e.clientX-drag.x)*unit;
    dy=drag.dy+(e.clientY-drag.y)*unit;
    transform();
  };
}

function zoom(factor) {
  scale=Math.max(.7,Math.min(2.5,scale*factor));
  transform();
}

function transform() {
  $("scene")?.setAttribute("transform","translate("+dx+" "+dy+") translate(360 195) scale("+scale+") translate(-360 -195)");
}

function renderNetwork() {
  nodes=selected?branches(selected):[];
  const menu=$("kind");
  menu.replaceChildren();
  for(const name of ["全部关系",...new Set(nodes.map(n=>n.type))]) {
    const count=name==="全部关系"?nodes.length:nodes.filter(n=>n.type===name).length;
    menu.add(new Option(name+" · "+count,name));
  }
  page=0;
  scale=1;
  dx=dy=0;
  paint();
}

function svgEl(parent,tag,attrs,text="") {
  const node=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [key,value] of Object.entries(attrs)) node.setAttribute(key,value);
  node.textContent=text;
  parent.append(node);
  return node;
}

function clipLabel(value,limit) {
  let units=0,out="";
  for(const c of value) {
    units+=c.charCodeAt(0)<128 ? .57 : 1;
    if(units>limit) return out+"…";
    out+=c;
  }
  return out;
}

function paint() {
  window.studyRelation=null;
  const canvas=$("canvas");
  canvas.replaceChildren();
  canvas.scrollLeft=0;
  $("inspect").replaceChildren();
  $("pages").replaceChildren();
  $("hint").textContent="";
  if(!selected) return canvas.append("当前股票暂无可关联的新闻");
  const subset=nodes.filter(n=>$("kind").value==="全部关系"||n.type===$("kind").value);
  const shown=subset.slice(page*pageSize,(page+1)*pageSize);
  const svg=svgEl(canvas,"svg",{viewBox:"0 0 720 390","aria-label":"公司、报道与关联证据"});
  const scene=svgEl(svg,"g",{id:"scene"});
  const edges=svgEl(scene,"g",{}), cards=svgEl(scene,"g",{});
  const colors={"同篇股票":"blue","审核事件":"gold","抽取关系":"purple","新闻来源":"gray"};
  function control(parent,cls,title,action) {
    const g=svgEl(parent,"g",{class:cls,role:"button",tabindex:0,"aria-label":title});
    svgEl(g,"title",{},title);
    g.onclick=action;
    g.onkeydown=e=>{
      if(e.key==="Enter"||e.key===" ") {e.preventDefault();action();}
    };
    return g;
  }
  function card(x,y,w,cls,name,sub,action) {
    const g=control(cards,"vertex "+cls,name+" · "+sub,action);
    svgEl(g,"rect",{x,y:y-28,width:w,height:56,rx:11});
    svgEl(g,"text",{x:x+w/2,y:y-3},clipLabel(name,w/15-1.5));
    svgEl(g,"text",{x:x+w/2,y:y+17,class:"sub"},clipLabel(sub,w/13-1));
    return g;
  }
  function connect(x,y,end,ey,label,action) {
    const mid=(x+end)/2, cy=(y+ey)/2;
    const g=control(edges,"wire",label,action);
    const d="M"+x+" "+y+" C"+mid+" "+y+" "+mid+" "+ey+" "+end+" "+ey;
    svgEl(g,"path",{d,stroke:"transparent","stroke-width":15,fill:"none"});
    svgEl(g,"path",{d,stroke:"#a9bdc4","stroke-width":1.6,fill:"none"});
    svgEl(g,"rect",{x:mid-34,y:cy-10,width:68,height:20,rx:8});
    svgEl(g,"text",{x:mid,y:cy+4},clipLabel(label,4.6));
    return g;
  }
  const current=articles.indexOf(selected);
  const showPrice=()=>$("showChart").click();
  card(10,195,127,"blue",stock.name,stock.code,showPrice);
  const openEvidence=()=>{
    $("detail").scrollTop=0;
    $("detail").scrollIntoView({block:"nearest"});
  };
  connect(137,195,215,195,"涉及",openEvidence);
  card(215,195,178,"primary",selected.title,stamp(selected)+" · 当前报道",openEvidence);
  // Only neighbouring reports are drawn. The timeline remains the full selection list.
  const neighbours=articles.filter(n=>n!==selected)
    .sort((a,b)=>Math.abs(articles.indexOf(a)-current)-Math.abs(articles.indexOf(b)-current));
  for(const [index,item] of neighbours.slice(0,4).entries()) {
    const step=[-1,1,-2,2][index];
    const y=195+step*75;
    svgEl(edges,"path",{d:"M137 195 Q168 "+y+" 215 "+y,fill:"none",stroke:"#adbdc7","stroke-dasharray":"4 4"});
    card(215,y,178,"gray",item.title,stamp(item)+" · 切换报道",()=>select(item));
  }
  shown.forEach((n,i)=>{
    const y=195+(i-(shown.length-1)/2)*75;
    const inspect=()=>{
      window.studyRelation=n.name+" "+n.edge;
      scene.querySelectorAll(".chosen").forEach(v=>v.classList.remove("chosen"));
      vertex.classList.add("chosen");
      wire.classList.add("chosen");
      const box=$("inspect");
      box.replaceChildren(el("b",n.type+" · "+n.edge),el("div",n.info));
      if(n.quote) box.append(el("blockquote",n.quote));
      if(n.action) {
        const button=el("button","切换至"+n.name+" ↗");
        button.onclick=n.action;
        box.append(button);
      }
    };
    const wire=connect(393,195,510,y,n.edge,inspect);
    const vertex=card(510,y,200,colors[n.type],n.name,n.sub,n.action||inspect);
  });
  $("hint").textContent="点股票看行情 · 点连线查依据 · 拖动平移";
  const total=Math.ceil(subset.length/pageSize);
  if(total>1) {
    for(const step of [-1,1]) {
      const button=el("button",step<0?"‹":"›");
      button.setAttribute("aria-label",step<0?"上一页关系":"下一页关系");
      button.disabled=page+step<0||page+step>=total;
      button.onclick=()=>{page+=step;paint();};
      $("pages").append(button);
      if(step<0) $("pages").append(el("small",(page+1)+" / "+total));
    }
  }
  $("inspect").append(el("b",selected.title),el("small","蓝色为股票，紫色为未核验抽取，金色为模型审核事件。共同提及不代表业务关系。"));
  transform();
}
