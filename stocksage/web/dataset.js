"use strict";
let sourceVersion="";
function datasetVersion(){return sourceVersion;}
const sourceReady=(async()=>{
  const header=document.querySelector("header");
  const tools=document.createElement("div");
  tools.className="sources";
  const select=document.createElement("select");
  select.setAttribute("aria-label","研究数据源");
  const refresh=document.createElement("button");
  refresh.textContent="刷新数据";
  refresh.onclick=()=>location.reload();
  tools.append(select,refresh);header.append(tools);
  const key=sessionStorage.getItem("sourceKey");
  const response=await fetch("/api/datasets"+(key?"?"+new URLSearchParams({dataset:key}):""));
  const meta=await response.json();
  if(meta.error)select.add(new Option("加载失败，请切换",""));
  for(const [id,name] of Object.entries(meta.names))select.add(new Option(name,id));
  select.value=meta.key||"";
  select.onchange=()=>{
    sessionStorage.setItem("sourceKey",select.value);
    location.assign(location.pathname);
  };
  if(!response.ok)throw Error(meta.error);
  sourceVersion=meta.key+"."+meta.revision;
  if(meta.reports&&location.pathname!=="/reports"){
    const reports=document.createElement("a");
    reports.textContent="融合报告";
    reports.href="/reports";
    reports.onclick=()=>{
      const ctx=window.studyContext?.()||{};
      const focus=ctx.focus||"";
      const code=focus.startsWith("stock:")?focus.slice(6):ctx.code;
      const aid=focus.startsWith("news:")?focus.slice(5):ctx.aid;
      reports.href="/reports?"+new URLSearchParams(ctx.page==="research"&&code?{code}:aid?{aid}:code?{code}:{});
    };
    tools.before(reports);
  }
  select.title="当前版本 "+meta.revision;
  return meta;
})();
async function datasetFetch(path){
  try{
    const meta=await sourceReady;
    const url=new URL(path,location.origin);
    url.searchParams.set("dataset",meta.key);
    url.searchParams.set("revision",meta.revision);
    const response=await fetch(url);
    if(!response.ok)throw Error((await response.json()).error);
    return response;
  }catch(error){
    let alert=document.getElementById("sourceError");
    if(!alert){
      alert=document.createElement("div");alert.id="sourceError";
      document.querySelector("header").after(alert);
    }
    alert.textContent=error.message;
    throw error;
  }
}
window.addEventListener("pageshow",event=>{if(event.persisted)location.reload();});
