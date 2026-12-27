"use strict";

// Use only Marked's lexer. Never interpret HTML or attributes from a message.
function renderChatMarkdown(parent, text, parser=globalThis.marked){
  function element(box,tag){
    const node=parent.ownerDocument.createElement(tag);
    box.append(node);
    return node;
  }
  function row(group,cells,tag){
    const tr=element(group,"tr");
    for(const cell of cells){
      const td=element(tr,tag);
      if(cell.align)td.className="align-"+cell.align;
      render(td,cell.tokens);
    }
  }
  function render(box,tokens){
    for(const t of tokens){
      switch(t.type){
        case "space":case "def":break;
        case "paragraph":render(element(box,"p"),t.tokens);break;
        case "heading":render(element(box,"h"+t.depth),t.tokens);break;
        case "blockquote":case "strong":case "em":case "del":
          render(element(box,t.type),t.tokens);break;
        case "hr":case "br":element(box,t.type);break;
        case "codespan":element(box,"code").textContent=t.text;break;
        case "code":element(element(box,"pre"),"code").textContent=t.text;break;
        case "checkbox":box.append(t.checked?"☑ ":"☐ ");break;
        case "list":{
          const list=element(box,t.ordered?"ol":"ul");
          if(t.ordered)list.start=t.start;
          for(const item of t.items)render(element(list,"li"),item.tokens);
          break;
        }
        case "table":{
          const wrapper=element(box,"div");
          wrapper.className="table-scroll";
          const table=element(wrapper,"table");
          row(element(table,"thead"),t.header,"th");
          const body=element(table,"tbody");
          for(const cells of t.rows)row(body,cells,"td");
          break;
        }
        case "link":{
          if(!/^https?:\/\//i.test(t.href)){
            render(box,t.tokens);
            break;
          }
          const a=element(box,"a");
          a.href=t.href;
          a.target="_blank";
          a.rel="noopener noreferrer";
          render(a,t.tokens);
          break;
        }
        case "text":
          if(t.tokens)render(box,t.tokens);
          else box.append(t.text);
          break;
        // Raw HTML stays visible as text. Images show alt text without network requests.
        default:box.append(t.text??t.raw);
      }
    }
  }
  try{
    render(parent,parser.lexer(text,{gfm:true,breaks:true}));
  }catch{
    parent.textContent=text;
  }
}

if(typeof module!=="undefined")module.exports={renderChatMarkdown};
else (()=>{
  const host=document.createElement("div");
  document.body.append(host);
  const root=host.attachShadow({mode:"open"});
  // Only the static shell is markup. Graph evidence remains plain text.
  root.innerHTML=`
    <link rel="stylesheet" href="/chat.css">
    <button id="launch" aria-expanded="false" aria-controls="dialog">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7">
        <path d="M20 14a5 5 0 0 1-5 5H9l-5 3v-5a5 5 0 0 1-2-4V8a5 5 0 0 1 5-5h7"/>
        <path d="m18 2 1.5 3.5L23 7l-3.5 1.5L18 12l-1.5-3.5L13 7l3.5-1.5zM7 12h6"/>
      </svg>问图谱</button>
    <section id="dialog" role="dialog" aria-label="图谱研究助手" hidden>
      <div class="head"><b>图谱研究助手</b><button id="clear">清空</button><button id="hide" aria-label="收起助手">×</button></div>
      <div id="context"></div>
      <div id="log" role="log" aria-live="polite"></div>
      <div id="prompts"></div>
      <form>
        <textarea aria-label="输入研究问题" rows="2" maxlength="800" placeholder="问问当前图表、指标或公司关系…"></textarea>
        <div class="actions">
          <small id="privacy">正在连接当前数据源…</small>
          <button id="send" disabled>发送 ↑</button>
        </div>
      </form>
    </section>`;
  const get=id=>root.getElementById(id);
  const log=get("log"),input=root.querySelector("textarea"),dialog=get("dialog");
  const questions={
    reports:["分析关联股票与行情","提取参与方和关系证据","有哪些间接影响路径？","全图检索 机器人"],
    events:["量比怎么算？","这家公司是什么角色？","对齐日为什么是这天？"],
    global:["这张图怎么看？","这条关系的依据是什么？"],
    compare:["这几条线怎么比较？","有哪些共同关联？"],
    research:["这条新闻和公司有什么关系？","有哪些参与方和证据？"],
    price:["图上圆点是什么意思？","后 5 日变化是多少？"],
    volume:["量比怎么算？","图上圆点是什么意思？"],
    topics:["等权变化怎么算？","为什么属于这个主题？"]
  };
  let meta,controller,lastContext="",history=[],interval,promptPage;
  function add(parent,tag,text,cls=""){
    const e=document.createElement(tag);
    e.textContent=text;e.className=cls;parent.append(e);return e;
  }
  function current(){
    const ctx=window.studyContext?.();
    const label=ctx?.label||"请先在页面中选择研究对象";
    if(get("context").textContent!==label){
      get("context").textContent=label;
      get("context").title=label;
    }
    const page=ctx?.page==="research"&&ctx.mode!=="graph"?ctx.mode:ctx?.page;
    if(promptPage!==page){
      promptPage=page;
      get("prompts").replaceChildren();
      const choices=[...(questions[promptPage]||[])];
      if(meta?.reports&&["research","reports"].includes(promptPage)&&ctx?.code)
        choices.unshift("逐篇分析这只股票在新闻中的角色");
      const brief=meta?.reports&&["research","events","price","volume"].includes(promptPage);
      for(const q of brief?["分析关联股票与行情",...choices]:choices){
        const b=add(get("prompts"),"button",q);
        b.onclick=()=>{input.value=q;input.focus();};
      }
    }
    get("send").disabled=!ctx||!meta||!!controller;
    return ctx;
  }
  function welcome(){
    add(log,"p","选中你想了解的报道、图表或连线，再问我。回答会标出当前对象和可核对的依据。","welcome");
  }
  let useModel;
  sourceReady.then(info=>{
    meta=info;
    if(info.reports){
      get("privacy").textContent="本地图谱查询";
      if(info.chat_model){
        const label=add(get("privacy"),"label"," 启用模型（发送问题、近两轮对话、查询范围内新闻全文、图谱和行情，可能分批计费）");
        useModel=document.createElement("input");
        useModel.type="checkbox";
        label.prepend(useModel);
        useModel.onchange=()=>{history=[];};
      }
      return;
    }
    get("privacy").textContent=info.chat_model?
      "问题、近期对话、计算和摘录将发送给模型服务，可能产生费用。":
      "未配置模型，当前仅提供本地查询。";
  }).catch(()=>get("privacy").textContent="数据源不可用，请刷新页面。");
  function toggle(open){
    dialog.hidden=!open;
    get("launch").hidden=open;
    get("launch").setAttribute("aria-expanded",String(open));
    clearInterval(interval);
    if(open){
      current();
      interval=setInterval(current,450);
      input.focus();
    }else get("launch").focus();
  }
  welcome();
  get("launch").onclick=()=>toggle(true);
  get("hide").onclick=()=>toggle(false);
  root.addEventListener("keydown",e=>{
    if(e.key==="Escape")toggle(false);
    if(e.target===input&&e.key==="Enter"&&!e.shiftKey&&!e.isComposing){
      e.preventDefault();root.querySelector("form").requestSubmit();
    }
  });
  get("clear").onclick=()=>{
    controller?.abort();history=[];log.replaceChildren();welcome();input.focus();
  };
  root.querySelector("form").onsubmit=async e=>{
    e.preventDefault();
    const question=input.value.trim(),ctx=current();
    if(!question||!ctx||!meta||controller)return;
    const {label,...context}=ctx;
    const key=JSON.stringify(context);
    if(key!==lastContext)history=[];
    lastContext=key;
    const query=new URLSearchParams({dataset:meta.key,revision:meta.revision});
    add(log,"small",label,"scope");
    renderChatMarkdown(add(log,"div","","question markdown"),question);
    input.value="";
    const response=add(log,"div",meta.chat_model&&(!meta.reports||useModel?.checked)?"正在检索图谱并生成回答…":"正在核对图谱…","answer");
    log.scrollTop=log.scrollHeight;
    controller=new AbortController();
    const timeout=meta.reports&&useModel?.checked?null:setTimeout(()=>controller?.abort(),35000);
    current();
    try{
      const r=await fetch("/api/chat?"+query,{method:"POST",signal:controller.signal,
        headers:{"Content-Type":"application/json"},body:JSON.stringify({context,question,history,
          use_model:!!useModel?.checked,full_graph:!!useModel?.checked})});
      const result=await r.json();
      if(!r.ok)throw Error(result.error);
      response.replaceChildren();
      add(response,"small",result.mode);
      renderChatMarkdown(add(response,"div","","markdown"),result.answer);
      if(result.sources.length){
        const details=add(response,"details","");
        add(details,"summary","查看图谱依据 · "+result.sources.length);
        result.sources.forEach((s,i)=>{
          add(details,"p","["+(i+1)+"] "+s.kind+" · "+s.relation);
          if(s.quote)add(details,"blockquote",s.quote);
          add(details,"a",s.title+" ↗").href=s.href;
        });
      }
      history=[...history,{question,answer:result.answer.slice(0,700)}].slice(-2);
      response.scrollIntoView({block:"start"});
    }catch(err){
      response.textContent=err.name==="AbortError"?"请求已停止，请重试。":err.message;
    }finally{
      clearTimeout(timeout);controller=null;current();
      const top=response.getBoundingClientRect().top-log.getBoundingClientRect().top;
      log.scrollTop=Math.min(log.scrollHeight-log.clientHeight,log.scrollTop+top);
    }
  };
})();
