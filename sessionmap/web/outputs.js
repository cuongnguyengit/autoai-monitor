"use strict";
(() => {
  let api, warn, openChat, session, pane, refreshTimer, ticket=0;
  const node=(tag,cls,text)=>{
    const e=document.createElement(tag);
    if(cls)e.className=cls;
    if(text!=null)e.textContent=text;
    return e;
  };
  const button=(text,fn,cls="outButton")=>{
    const b=node("button",cls,text);
    b.type="button";b.onclick=fn;return b;
  };
  function init(handlers){
    ({api,warn,open:openChat,session}=handlers);
    pane=node("dialog","agentPanel");
    pane.setAttribute("aria-labelledby","agentsHeading");
    $("agentChat").append(pane);
    pane.onclose=()=>{if(!pane.open){++ticket;clearTimeout(refreshTimer);pane.replaceChildren()}};
    pane.onclick=e=>{if(e.target===pane)close()};
  }
  function close(){
    if(!pane?.open)return false;
    ++ticket;clearTimeout(refreshTimer);pane.close();return true;
  }

  function image(label,name,ref){
    if(!name||/^(?:[a-z]+:|\/\/|\\\\)/i.test(name)&&!/^[a-z]:[\\/]/i.test(name))return null;
    const host=node("span","outImage");
    const load=button("Xem ảnh · "+(label||name), async()=>{
      load.disabled=true;load.textContent="Đang tải ảnh…";
      try{
        const r=await api(ref?{action:"image",...ref}:{action:"image",path:decodeURIComponent(name)});
        if(!/^image\/(png|jpeg|gif|webp)$/.test(r.mime))throw new Error("Không hỗ trợ định dạng ảnh này.");
        const img=node("img");img.alt=label||"Ảnh từ project";img.src="data:"+r.mime+";base64,"+r.data;
        await img.decode();
        const toggle=button("Thu gọn ảnh",()=>{host.replaceChildren(load)});
        host.replaceChildren(img,toggle);
      }catch(e){warn(e.message,false)}
      finally{load.disabled=false;load.textContent="Xem ảnh · "+(label||name)}
    });
    host.append(load);return host;
  }
  function diff(text){
    const pre=node("pre","outDiff");
    let plus=0, minus=0;
    const lines=text.split("\n");
    for(const line of lines.slice(0,1800)){
      let cls="";
      if(/^(@@|\+\+\+ |--- |diff |[*]{3} )/.test(line))cls="hunk";
      else if(line[0]==="+"){cls="ins";plus++}
      else if(line[0]==="-"){cls="del";minus++}
      const row=node("span",cls,line+"\n");
      pre.append(row);
    }
    if(lines.length>1800)pre.append("… đã rút gọn");
    pre.setAttribute("aria-label","Thêm "+plus+" dòng, xóa "+minus+" dòng");
    return pre;
  }
  function snippet(frame,pre,source,language){
    if(/^(diff|patch)$/i.test(language)){
      pre.replaceWith(diff(source));return;
    }
    if(!/^mermaid$/i.test(language)||!source.trim())return;
    const action=button("Xem sơ đồ",()=>{
      if(pre.hidden){
        pre.hidden=false;frame.querySelector("iframe")?.remove();action.textContent="Xem sơ đồ";return;
      }
      const view=node("iframe","outDiagram");
      view.title="Sơ đồ Mermaid";view.setAttribute("sandbox","allow-scripts");
      view.referrerPolicy="no-referrer";view.src="/diagram.html";
      const resize=e=>{
        if(e.source!==view.contentWindow||!Number.isFinite(e.data?.diagramHeight))return;
        view.height=Math.min(Math.max(e.data.diagramHeight,75),640);
      };
      view.onload=()=>view.contentWindow?.postMessage({diagram:source},"*");
      window.addEventListener("message",resize);
      const observer=new MutationObserver(()=>{
        if(!view.isConnected){observer.disconnect();window.removeEventListener("message",resize)}
      });
      observer.observe($("chatLog"),{subtree:true,childList:true});
      pre.hidden=true;action.textContent="Mã nguồn";frame.append(view);
    },"md-copy");
    frame.firstElementChild.append(action);
  }

  const kinds={tool:"Công cụ",diff:"Thay đổi",agent:"Agent",command:"Lệnh",image:"Ảnh",
    question:"Câu hỏi",approval:"Duyệt",plan:"Kế hoạch",notice:"Thông báo"};
  function list(container,events,requestId,live=false){
    const prior=new Map([...container.children].map(n=>[n.dataset.key,n]));
    let last=null;
    for(const e of events){
      const old=prior.get(e.id);prior.delete(e.id);
      // Tool side effects can outlive a failed or stopped CLI. Without a
      // result, neither success nor termination of that tool is confirmed.
      const status=e.status==="running"&&!live?"unknown":e.status;
      const key=[e.detail,status,e.title,e.kind].join("\n");
      if(old?.eventText===key){last=old;continue}
      const row=node(e.detail?"details":"div","outEvent "+status);
      row.dataset.key=e.id;row.eventText=key;
      const title=node(e.detail?"summary":"div","outTitle");
      title.append(node("span","outTag",kinds[e.kind]||"Công cụ"),node("b","",e.title));
      const st=status==="running"?"Đang chạy":status==="error"?"Lỗi":status==="done"?"Xong":"Chưa rõ kết quả";
      title.append(node("span","outStatus",st));row.append(title);
      if(e.detail){
        if(e.kind==="image")row.append(image(e.title,e.detail,requestId?{requestId,eventId:e.id}:null)||node("small","","Ảnh nằm ngoài project."));
        else if(e.kind==="diff")row.append(diff(e.detail));
        else row.append(node("pre","outDetail",e.detail));
        row.open=old?.open??(e.kind==="plan"||e.kind==="diff");
      }
      if(old)old.replaceWith(row);else if(last)last.after(row);else container.prepend(row);
      last=row;
    }
    for(const n of prior.values())n.remove();
  }
  let visibleEvents;
  function render(job){
    const host=$("chatResults");
    // An unchanged updates cursor omits events on the final poll. Reuse only
    // this turn's visible snapshot, and release it on close or turn change.
    if(!job||job.requestId!==host.dataset.rid||job.events)visibleEvents=job?.events;
    if(!visibleEvents?.length){host.replaceChildren();host.hidden=true;delete host.dataset.rid;return}
    if(host.dataset.rid!==job.requestId){
      const root=node("details","outTurn");root.open=true;
      root.append(node("summary"),node("div","outList"));
      host.replaceChildren(root);host.dataset.rid=job.requestId;
    }
    const header=host.querySelector("summary");
    header.textContent="Hoạt động · "+visibleEvents.length+" mục"+
      (visibleEvents[0].time?" · "+new Date(visibleEvents[0].time).toLocaleTimeString("vi-VN"):"");
    const live=job.state==="running"||job.state==="stopping";
    list(host.querySelector(".outList"),visibleEvents,job.requestId,live);host.hidden=false;
  }
  function older(panel,uid,start,end){
    if(!session()?.capable||uid!==session()?.id)return;
    const box=node("div","outList oldCalls");
    const b=button("Xem đầu vào và kết quả",async()=>{
      b.disabled=true;
      try{
        const r=await api({action:"activities",id:uid,start,end});
        if(!panel.isConnected)return;
        if(r.events?.length){list(box,r.events);b.remove()}
        else b.textContent="Không có chi tiết có thể hiển thị";
      }catch(e){b.disabled=false;warn(e.message,false)}
    });
    box.append(b);panel.append(box);
  }

  function agents(){
    const s=session();
    if(!s?.id||!s.capable)return;
    const step=++ticket, uid=s.id;
    const body=node("section","agentBody"), rail=node("div","agentBar");
    const heading=node("h2","","Agent phụ");heading.id="agentsHeading";
    rail.append(heading,button("Đóng",close));body.append(rail);
    const title=node("p","agentNote","Giao một nhiệm vụ chỉ đọc trong cùng project. Mỗi lần giao tạo phiên riêng và dùng quota của CLI. Agent chỉ nhận nội dung bạn nhập.");
    const task=node("textarea");task.placeholder="Ví dụ: Rà lại cách tính token ở file metrics.py";
    task.maxLength=12000;task.setAttribute("aria-label","Nhiệm vụ");
    const provider=node("select");provider.setAttribute("aria-label","Chọn Agent phụ");
    const bar=node("div","agentBar"),status=node("p","agentNote"),jobs=node("div","agentJobs");
    status.setAttribute("role","status");
    const launch=button("Giao nhiệm vụ",async()=>{
      const text=task.value.trim();if(!text)return;
      const rid=crypto.randomUUID();
      launch.disabled=task.disabled=true;
      try{
        await api({action:"send",provider:provider.value,parent:uid,requestId:rid,text,options:{permission:"read"}});
        task.value="";status.textContent="Đã giao nhiệm vụ.";
      }catch(e){status.textContent=e.message}
      finally{task.disabled=false;valid();refresh()}
    },"outButton agentRun");
    function valid(){launch.disabled=!task.value.trim()||!provider.value||task.disabled}
    task.oninput=valid;valid();
    bar.append(provider,launch);
    body.append(title,task,bar,status,jobs);
    const branches=s.trace?.nodes?.filter(n=>n.id!==uid)||[];
    if(branches.length){
      const section=node("details","nativeAgents");
      section.append(node("summary","",branches.length+" nhánh trong bản đồ phiên"));
      for(const n of branches.slice(0,100)){
        const item=node("p","agentNote",[n.title||brand(n.provider),n.model,n.status].filter(Boolean).join(" · "));
        section.append(item);
      }
      section.append(button("Mở bản đồ phiên",()=>{close();$("chatMap").click()}));
      body.append(section);
    }
    pane.replaceChildren(body);pane.showModal();
    api({action:"info"}).then(r=>{
      for(const key of r.providers)provider.append(new Option(brand(key),key,false,key!==s.engine));
      valid();
    }).catch(e=>{status.textContent=e.message});
    let query=0;
    async function refresh(){
      if(ticket!==step||!pane.open)return;
      clearTimeout(refreshTimer);const q=++query;
      try{
        const {agents}=await api({action:"agents",parent:uid});
        if(ticket!==step||!pane.open||q!==query)return;
        const active=agents.some(a=>["running","stopping"].includes(a.state));
        for(const a of agents){
          let card=jobs.querySelector('[data-id="'+a.requestId+'"]');
          if(!card){
            card=node("article","agentTask");card.dataset.id=a.requestId;
            card.append(node("b"),node("p","agentNote"),node("div","agentText"),node("div","agentBar"));
            jobs.prepend(card);
          }
          const [name,desc,answer,foot]=card.children;
          name.textContent=brand(a.provider)+" · "+a.title;
          const running=["running","stopping"].includes(a.state);
          desc.textContent=a.waiting?"Đang chờ bạn":running?a.tool:a.error||({done:"Đã xong",stopped:"Đã dừng"}[a.state]||a.state);
          if(answer.dataset.size!==String(a.text.length)||!running){
            window.chatMarkdown.render(answer,a.text,warn);answer.dataset.size=a.text.length;
          }
          if(foot.dataset.state!==a.state+String(a.session)){
            foot.dataset.state=a.state+String(a.session);foot.replaceChildren();
            if(a.session)foot.append(button("Mở phiên",()=>{
              const t=nativeCatalog.find(t=>t.id===a.session)||{id:a.session,title:a.title,provider:a.provider};
              close();openChat(t);
            }));
            if(running)foot.append(button("Dừng",async()=>{
              try{await api({action:"stop",requestId:a.requestId});refresh()}catch(e){status.textContent=e.message}
            }));
          }
        }
        if(active)refreshTimer=setTimeout(refresh,1350);
      }catch(e){
        if(ticket===step){status.textContent=e.message;refreshTimer=setTimeout(refresh,4000)}
      }
    }
    refresh();
  }
  window.chatOutputs={init,render,older,image,snippet,agents,close};
})();
