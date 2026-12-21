"use strict";
(()=>{
  const host=document.createElement("div");
  document.body.append(host);
  const root=host.attachShadow({mode:"open"});
  // Only the static shell is markup. All questions, answers and citations use textContent.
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
        <div class="actions"><label><input type="checkbox" id="ai" disabled> 模型解读</label><button id="send" disabled>发送 ↑</button></div>
        <small id="privacy">正在连接当前数据源…</small>
      </form>
    </section>`;
  const get=id=>root.getElementById(id);
  const log=get("log"),input=root.querySelector("textarea"),dialog=get("dialog");
  const questions={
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
      for(const q of questions[promptPage]||[]){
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
  function privacy(){
    get("privacy").textContent=get("ai").checked?
      "将问题、近期对话、计算和摘录发给已配置的模型服务，可能产生费用。":
      "本地查询 · 可解释指标和图谱关系。"+(meta?.chat_model?"":"未配置模型。");
  }
  get("ai").onchange=privacy;
  sourceReady.then(info=>{
    meta=info;
    get("ai").disabled=!info.chat_model;
    privacy();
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
    const {label,...context}=ctx,ai=get("ai").checked;
    const key=JSON.stringify([context,ai]);
    if(key!==lastContext)history=[];
    lastContext=key;
    const query=new URLSearchParams({dataset:meta.key,revision:meta.revision});
    add(log,"small",label,"scope");
    add(log,"p",question,"question");
    input.value="";
    const response=add(log,"div",ai?"检索图谱并生成解释…":"正在核对图谱…","answer");
    log.scrollTop=log.scrollHeight;
    controller=new AbortController();
    const timeout=setTimeout(()=>controller?.abort(),35000);
    current();
    try{
      const r=await fetch("/api/chat?"+query,{method:"POST",signal:controller.signal,
        headers:{"Content-Type":"application/json"},body:JSON.stringify({context,question,ai,history:ai?history:[]})});
      const result=await r.json();
      if(!r.ok)throw Error(result.error);
      response.replaceChildren();
      add(response,"small",result.mode);
      add(response,"p",result.answer);
      if(result.sources.length){
        const details=add(response,"details","");
        add(details,"summary","查看图谱依据 · "+result.sources.length);
        result.sources.forEach((s,i)=>{
          add(details,"p","["+(i+1)+"] "+s.kind+" · "+s.relation);
          if(s.quote)add(details,"blockquote",s.quote);
          add(details,"a",s.title+" ↗").href=s.href;
        });
      }
      if(ai)history=[...history,{question,answer:result.answer.slice(0,700)}].slice(-2);
    }catch(err){
      response.textContent=err.name==="AbortError"?"请求已停止，请重试。":err.message;
    }finally{
      clearTimeout(timeout);controller=null;current();
      const top=response.getBoundingClientRect().top-log.getBoundingClientRect().top;
      log.scrollTop=Math.min(log.scrollHeight-log.clientHeight,log.scrollTop+top);
    }
  };
})();
