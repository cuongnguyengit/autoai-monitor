"use strict";
// The catalog contains accounting roots. Children and references are navigation only.
(() => {
  const modes={tree:"Theo cây",roots:"Phiên gốc",parents:"Có agent con",children:"Agent con",manual:"Thủ công",links:"Liên kết"};
  const states=new Map();
  const pinning=new Set();
  function control(id,redraw){
    if(states.has(id))return states.get(id);
    const host=$(id), state={mode:"tree",expanded:new Set(),collapsed:new Set()};
    states.set(id,state);
    host.innerHTML=icon("map",14)+'<span></span>'+icon("down",13)+
      '<select aria-label="Lọc theo vai trò phiên">'+Object.entries(modes)
        .map(([key,name])=>`<option value="${key}">${name}</option>`).join("")+'</select>';
    const sel=host.querySelector("select"), label=host.querySelector("span");
    const show=()=>{label.textContent=modes[state.mode];host.classList.toggle("filtered",state.mode!=="tree")};
    sel.onchange=()=>{
      state.mode=sel.value;state.collapsed.clear();show();redraw();
      $(id==="listMode"?"sessions":"chatThreads").scrollTop=0;
    };
    state.reset=()=>{state.mode=sel.value="tree";state.collapsed.clear();show()};
    show();return state;
  }

  function names(nodes){
    const peers=new Map(),result=new Map();
    for(const n of nodes){
      const title=(n.manual&&alias(n.id))||n.title||role(n);
      if(!peers.has(title))peers.set(title,[]);
      peers.get(title).push(n);
    }
    for(const [name,group] of peers)
      group.forEach((n,i)=>result.set(n.id,group.length>1?name+" "+(i+1):name));
    return result;
  }

  function order(s){
    const children=new Map(),ordered=[],seen=new Set([s.id]);
    for(const b of s.branches||[]){
      if(!children.has(b.parent))children.set(b.parent,[]);
      children.get(b.parent).push(b);
    }
    const stack=[{node:s,depth:0}];
    while(stack.length){
      const {node,depth}=stack.pop();
      const next=children.get(node.id)||[];
      for(let i=next.length-1;i>=0;i--){
        const child=next[i];
        if(!seen.has(child.id)){
          seen.add(child.id);
          stack.push({node:child,depth:depth+1});
        }
      }
      if(depth)ordered.push({node,depth});
    }
    return ordered;
  }
  const count=s=>Math.max(0,s.count-1);
  const badge=s=>s.orphan?"Agent con · Thiếu cha":"Phiên gốc";
  const branchKind=s=>s.branches?.some(b=>b.manual)?"phiên con":"agent con";
  const summary=s=>[badge(s),count(s)?fmt(count(s))+" "+branchKind(s):""].filter(Boolean).join(" · ");
  function action(s){
    if(!projectUI.canParent?.(s.id))return "";
    const text=s.manual?"Đổi hoặc gỡ phiên cha":"Gắn vào phiên cha";
    return `<button type="button" class="parentAction" data-edit-parent="${esc(s.id)}" title="${text}" aria-label="${text} · ${esc(alias(s.id)||s.title||role(s))}" aria-haspopup="dialog">${icon(s.manual?"edit":"attach",16)}</button>`;
  }
  // Only the projected root gets a pin. Child rows keep their own map/parent controls.
  function actions({s,pinned}){
    const parent=action(s);
    let pin="";
    if(projectUI.canPinSession?.(s.id)){
      const title=pinned?"Bỏ ghim phiên":"Ghim phiên";
      pin=`<button type="button" class="sessionPin" data-pin-session="${esc(s.id)}" title="${title}"
        aria-pressed="${!!pinned}" aria-label="Ghim phiên · ${esc(displayTitle(s))}">${icon("pin",16)}</button>`;
    }else if(pinned){
      pin=`<span class="sessionPin" role="img" aria-label="Phiên đã ghim" title="Phiên đã ghim">${icon("pin",16)}</span>`;
    }
    return pin||parent?`<span class="sessionActions">${pin}${parent}</span>`:"";
  }
  function dateLabel(ms){
    const d=day(ms);
    return d===day(Date.now())?"Hôm nay":d===day(Date.now()-86400000)?"Hôm qua":d;
  }
  const pinButton=(container,id)=>[...container.querySelectorAll("[data-pin-session]")].find(b=>b.dataset.pinSession===id);
  function repaint(container,render){
    const active=document.activeElement;
    const id=container.contains(active)&&active.dataset?.pinSession;
    const top=container.scrollTop;
    render();
    container.scrollTop=top;
    if(id)pinButton(container,id)?.focus({preventScroll:true});
  }
  async function togglePin(container,button,keyboard){
    const id=button.dataset.pinSession;
    if(pinning.has(id)||!projectUI.canPinSession?.(id))return;
    pinning.add(id);
    container.querySelector(".sessionPinError")?.remove();
    try{
      await projectUI.toggleSessionPin(id,button);
    }catch(error){
      const family=pinButton(container,id)?.closest(".sessionFamily");
      if(family){
        const status=document.createElement("div");
        status.className="branchStatus sessionPinError";status.setAttribute("role","alert");
        status.textContent=error?.message||"Không cập nhật được ghim. Hãy thử lại.";
        family.querySelector(".sessionActions").after(status);
      }
    }finally{
      pinning.delete(id);
      // The successful edit redraws both lists and replaces the initial button.
      if(keyboard&&(document.activeElement===document.body||document.activeElement===button))
        pinButton(container,id)?.focus();
    }
  }
  function openChat(id){
    const s=nativeCatalog.find(item=>item.id===id);
    if(!s||s.orphan||$("newChat").hidden)return;
    window.agentUI?.open(s);
  }

  function families(sessions,term,provider,mode){
    const pinned=[],results=[],byRoot=new Map(sessions.map(s=>[s.id,s])),refs=new Map();
    function add(s,row){
      if(!refs.has(s.id))refs.set(s.id,[]);
      refs.get(s.id).push(row);
    }
    for(const s of sessions)for(const r of s.links||[]){
      const target=byRoot.get(r.root);
      if(!target||target===s)continue;
      add(s,{root:target,uid:r.target,caption:"Liên kết tới"});
      add(target,{root:s,uid:r.from,caption:"Được gọi từ"});
    }
    for(const s of sessions){
      if(!projectUI.matches(s.id))continue;
      const links=refs.get(s.id)||[];
      const onlyChildren=mode==="children"||mode==="manual",onlyRoot=mode==="roots";
      if(onlyRoot&&s.orphan||mode==="parents"&&!count(s)||mode==="links"&&!links.length)continue;
      if(onlyChildren&&!s.orphan&&!count(s))continue;
      if(provider==="mixed"&&!crossCLI(s))continue;
      const engine=p=>provider==="all"||provider==="mixed"||provider===p;
      if(onlyRoot?!engine(s.provider):!s.providers.some(engine))continue;
      const labels=names(s.branches||[]);
      const models=new Map((s.members||[]).map(([uid,,model])=>[uid,model]));
      const parentHit=!term||fold([s.id,alias(s.id),sourceTitle(s),brand(s.provider),s.label,s.model,
        projectUI.name(s.id),callDirection(s),badge(s)].join(" ")).includes(term);
      const rows=mode==="links"||onlyRoot?[]:order(s).filter(({node:n})=>(mode!=="manual"||n.manual)&&engine(n.provider)&&(parentHit||
        fold([n.id,labels.get(n.id),n.label,brand(n.provider),models.get(n.id)].join(" ")).includes(term)));
      const orphanHit=mode!=="manual"&&s.orphan&&parentHit&&engine(s.provider);
      const references=onlyChildren||onlyRoot?[]:links.filter(r=>parentHit||fold(displayTitle(r.root)).includes(term));
      const legacy=mode!=="links"&&mode!=="manual"&&count(s)&&!s.branches;
      if(onlyChildren&&!rows.length&&!orphanHit&&!legacy)continue;
      if(!parentHit&&(onlyRoot||(!rows.length&&!references.length&&
          !(legacy&&fold(s.members.flat().join(" ")).includes(term)))))continue;
      if(!engine(s.provider)&&!rows.length&&!legacy&&!references.length)continue;
      const isPinned=!!projectUI.isSessionPinned?.(s.id);
      (isPinned?pinned:results).push({s,labels,rows,links:references,legacy,orphanHit,pinned:isPinned,
        auto:onlyChildren||mode==="links"||!parentHit||!engine(s.provider),mode});
    }
    return pinned.concat(results);
  }
  function find(id,term,provider,redraw,activeChat){
    const state=control(id,redraw);
    if(activeChat&&state.activeChat!==activeChat){
      const root=familyTree.rootOf(activeChat);
      if(root!==activeChat){
        if(state.mode==="roots"||state.mode==="links")state.reset();
        state.collapsed.delete(root);state.expanded.add(root);
      }
    }
    state.activeChat=activeChat;
    if(state.term!==term||state.provider!==provider){
      state.collapsed.clear();state.term=term;state.provider=provider;
    }
    const items=families(catalog,term,provider,state.mode);
    for(const f of items){
      f.open=f.auto?!state.collapsed.has(f.s.id):state.expanded.has(f.s.id);
    }
    return items;
  }
  function children(f,chatId){
    const {s,labels,mode,rows,open,links,legacy}=f;
    if(mode==="roots")return "";
    const n=legacy?count(s):rows.length;
    const manual=rows.filter(r=>r.node.manual).length;
    const counts=[n>manual?fmt(n-manual)+" agent con":"",manual?fmt(manual)+" thủ công":"",
      links.length?fmt(links.length)+" liên kết":""].filter(Boolean);
    if(!counts.length)return "";
    const desc=counts.join(" · ");
    const toggle=`<button class="branchToggle" type="button" data-branch="${esc(s.id)}" data-auto="${f.auto}"
      aria-expanded="${open}" aria-label="${open?"Thu gọn":"Hiện"} ${desc} · ${esc(displayTitle(s))}">
      ${icon(open?"down":"right",15)}${desc}</button>`;
    if(!open)return toggle;
    const byId=new Map([s,...(s.branches||[])].map(n=>[n.id,n]));
    let html="";
    if(legacy)html=`<button class="branchLink" data-root-map="${esc(s.id)}">${icon("map",15)}Xem agent trên bản đồ</button>`;
    for(const {node:b,depth} of rows){
      const owner=byId.get(b.parent);
      const caller=owner===s?displayTitle(s):labels.get(owner.id);
      const route=brand(owner.provider)+" → "+brand(b.provider);
      const direction=owner.provider===b.provider?brand(b.provider):route;
      const name=labels.get(b.id);
      const desc=b.manual?`Gắn thủ công · ${name} · Phiên cha ${caller}`:`Agent con · ${name} · ${route} · Được gọi từ ${caller}`;
      const chat=chatId!==undefined&&b.manual&&!b.manualOrphan;
      const map=`data-root-map="${esc(s.id)}" data-focus-agent="${esc(b.id)}"`;
      if(b.manual)html+='<div class="manualRow">';
      html+=`<button class="branchChild${b.manual?" attached":""}" style="--level:${Math.min(depth,4)}"
        ${chat?`data-chat-child="${esc(b.id)}"${chatId===b.id?' aria-current="true"':''}`:map}
        title="${esc(desc)}" aria-label="${esc(desc)} · ${chat?"Mở Chat":"Xem bản đồ"}">
        ${logo(b.provider)}<span class="branchText"><b>${esc(name)}</b>
          <small><strong>${b.manual?"Thủ công":"Agent con"}</strong> · ${b.manual?brand(b.provider):direction}${b.total==null?"":'<span class="branchUsage"> · '+compact(b.total)+' tok</span>'}</small>
          <span class="branchCaller">${icon("agent",12)}${esc(caller)}</span></span>${icon("right",14)}</button>`;
      if(b.manual){
        if(chat)html+=`<button class="parentAction" ${map} aria-label="Xem bản đồ · ${esc(name)}" title="Xem bản đồ">${icon("map",16)}</button>`;
        html+=action(b)+"</div>";
      }
    }
    for(const ref of links){
      const target=ref.root, title=displayTitle(target);
      html+=`<button class="branchLink" data-root-map="${esc(target.id)}" data-focus-agent="${esc(ref.uid)}"
        title="${ref.caption} ${esc(title)}">${icon("link",14)}<span>${ref.caption}<b>${esc(title)}</b></span>${icon("right",14)}</button>`;
    }
    return toggle+'<div class="branchBody">'+html+'</div>';
  }

  async function inspect(root,uid,container,button){
    if(container.id==="sessions")drawer(false);
    try{
      if(trace?.summary.id!==root||!byId(uid||root))await select(root);
      if(trace?.summary.id!==root)return;
      if(uid&&!byId(uid))throw Error("Missing agent");
      window.sessionTree.expand();
      window.sessionTree.focus(uid||root);
      if(container.id==="chatThreads")$("treeDialog").addEventListener("close",()=>{
        if($("agentChat").open&&button.isConnected)button.focus({preventScroll:true});
      },{once:true});
    }catch{
      const status=container.querySelector(".branchStatus")||document.createElement("div");
      status.className="branchStatus";status.setAttribute("role","status");
      status.textContent="Chưa tải được agent. Hãy làm mới danh sách.";
      container.prepend(status);container.scrollTop=0;
      if(container.id==="sessions")notice(status.textContent);
    }
  }
  function bind(id,container,redraw){
    container.addEventListener("click",e=>{
      const b=e.target.closest("[data-branch],[data-root-map],[data-edit-parent],[data-chat-child],[data-pin-session]");if(!b)return;
      e.stopPropagation();
      if(b.dataset.pinSession)return togglePin(container,b,!e.detail);
      if(b.dataset.editParent)return projectUI.parent(b.dataset.editParent);
      if(b.dataset.chatChild)return openChat(b.dataset.chatChild);
      if(b.dataset.rootMap)return inspect(b.dataset.rootMap,b.dataset.focusAgent,container,b);
      const state=states.get(id), key=b.dataset.branch, auto=b.dataset.auto==="true";
      const set=auto?state.collapsed:state.expanded;
      if(set.has(key))set.delete(key);else set.add(key);
      const before=b.getBoundingClientRect().top;
      redraw();
      const next=[...container.querySelectorAll("[data-branch]")].find(x=>x.dataset.branch===key);
      if(next){
        container.scrollTop+=next.getBoundingClientRect().top-before;
        next.focus({preventScroll:true});
      }
    });
  }
  function revealFamily(root){
    for(const state of states.values()){
      state.reset();state.expanded.add(root);
    }
    $("query").value=$("railQuery").value="";
    provider="all";
    document.querySelectorAll("#filters button").forEach(b=>b.classList.toggle("active",b.dataset.provider==="all"));
  }
  function scrollToSession(id){
    const container=$($("agentChat").open?"chatThreads":"sessions");
    const action=[...container.querySelectorAll("[data-edit-parent]")].find(b=>b.dataset.editParent===id);
    if(action&&!$("treeDialog").open)action.scrollIntoView({block:"nearest"});
  }
  window.sessionList={find,children,bind,summary,badge,names,families,actions,dateLabel,repaint,openChat,revealFamily,scrollToSession};
})();
