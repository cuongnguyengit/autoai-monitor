"use strict";
// Collections describe root conversations. They never choose a working directory or grant file access.
(() => {
  const el=id=>document.getElementById(id);
  const dialog=el("projectDialog"), body=el("projectBody"), foot=el("projectFooter");
  let book={version:-1,items:[],assigned:{}}, active="all", storageKey, canEdit=false;
  let periods, bySession, busy=false, back, openedVersion, initialized=false, nativeIds=new Set();
  const get=id=>book.items.find(p=>p.id===id);
  const rawGroup=id=>Object.hasOwn(book.assigned,id)?book.assigned[id]:"";
  const group=id=>rawGroup(familyTree.rootOf(id));
  function projectTree(){
    nativeIds=new Set(nativeCatalog.map(s=>s.id));
    familyTree=manualTree.create(nativeCatalog,book.parents||{});
    catalog=familyTree.roots;
  }
  const canParent=id=>canEdit&&Object.hasOwn(book.assigned,id)&&nativeIds.has(id);
  const parentOf=id=>book.parents&&Object.hasOwn(book.parents,id)?book.parents[id]:"";
  const canPinSession=id=>canParent(id)&&!parentOf(id);
  const isSessionPinned=id=>Object.hasOwn(book.pinnedSessions||{},id)&&book.pinnedSessions[id]===group(id)&&!parentOf(id);
  const isProjectPinned=id=>book.pinnedProjects?.includes(id)??false;
  const name=id=>get(group(id))?.name||"";
  const title=id=>id==="all"?"Tất cả dự án":get(id)?.name||"Chưa phân nhóm";
  const matches=id=>active==="all"||group(id)===active;
  const isValid=id=>id==="all"||id===""||!!get(id);
  const check=()=>icon("check",16);
  const dot=(id,glyph="folder")=>{
    const color=id==="all"||id==="auto"?0:!id?1:2+parseInt(id.slice(2,6),16)%6;
    return `<span class="pjMark pjC${color}">${icon(glyph,16)}</span>`;
  };
  function writeActive(id){
    active=isValid(id)?id:"all";
    try{localStorage.setItem(storageKey,active)}catch{}
  }
  function toolbar(){
    for(const key of ["projectFilter","chatProjectFilter"]){
      const b=el(key);
      b.innerHTML=dot(active,active==="all"?"layers":"folder")+`<span class="pjPick"><small>Projects</small><b>${esc(title(active))}</b></span>`+icon("down",16);
      b.title="Projects · "+title(active);
    }
    el("projectBatch").hidden=el("projectCreate").hidden=!canEdit;
    el("projectBatch").disabled=!catalog.length;
    const label=el("periodScope");
    label.textContent=active==="all"?"Token mọi phiên":"Token · "+title(active);
    label.title=label.textContent;
    if(periods){
      const roots=active==="all"?[]:nativeCatalog.filter(s=>matches(s.id));
      for(const key of ["today","week","month"]){
        const amounts=roots.map(s=>bySession?.[s.id]?.[key]).filter(Number.isFinite);
        const n=active==="all"?periods[key]:amounts.length?amounts.reduce((x,y)=>x+y,0):null;
        el(key).textContent=fmt(n);el(key).title=fmt(n)+" token";
      }
    }
    const b=el("projectMove");
    if(b&&trace){
      const id=trace.summary.id;
      b.hidden=!canEdit&&!name(id);b.disabled=!canEdit;
      b.innerHTML=icon("folder",14)+`<span>${esc(name(id)||"Chưa phân nhóm")}</span>`+(canEdit?icon("down",13):"");
      b.title=canEdit?"Chuyển phiên sang dự án khác":name(id);
      b.onclick=()=>move([id]);
      const attach=el("parentMove");
      attach.hidden=!canParent(id);
      attach.onclick=()=>chooseParent(id);
    }
  }
  function signal(){
    toolbar();
    document.dispatchEvent(new Event("projectchange"));
  }
  // Serialize rapid clicks so each pin uses the version returned by the preceding edit.
  let pinQueue=Promise.resolve();
  async function toggleSessionPin(session,button){
    const id=group(session),pinned=!isSessionPinned(session);
    button.disabled=true;
    const task=pinQueue.then(async()=>{
      if(!canPinSession(session)||group(session)!==id)throw Error("Phiên đã đổi nhóm. Hãy tải lại danh sách.");
      if(isSessionPinned(session)===pinned)return;
      await edit({op:"pinSession",session,id,pinned},book.version);
      signal();
    });
    pinQueue=task.catch(()=>{});
    try{await task}
    catch(e){
      if(e.name==="Error")throw e;
      throw Error("Không lưu được ghim. Kiểm tra kết nối với máy chạy Monitor.");
    }finally{button.disabled=false}
  }
  function activate(id,close=true){
    if(close)dialog.close();
    writeActive(id);signal();
  }
  function sync(data){
    if(!initialized)init();
    const key="monitor/project/"+data.scope;
    const incoming=data.projects;
    periods=data.periods;bySession=data.sessionPeriods;
    canEdit=!!data.canEditProjects;
    el("projectControls").hidden=el("chatProjects").hidden=!incoming;
    if(!incoming){
      active="all";storageKey=null;book={version:-1,items:[],assigned:{}};
      projectTree();toolbar();return;
    }
    const changedScope=storageKey!==key;
    // A successful edit reaches the browser before the next collector batch.
    if(changedScope||incoming.version>=book.version)book=incoming;
    projectTree();
    if(changedScope){
      storageKey=key;
      try{active=localStorage.getItem(key)??"all"}catch{active="all"}
    }
    if(!isValid(active))writeActive("all");
    toolbar();
  }
  function reveal(id){
    if(!matches(id)){writeActive(group(id)||"all");toolbar()}
  }
  function error(message=""){
    const b=el("projectError");b.hidden=!message;b.textContent=message;
  }
  async function edit(changes,version){
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),19000);
    try{
      const r=await fetch("/api/projects",{method:"POST",cache:"no-store",redirect:"error",
        headers:{"Content-Type":"application/json","X-AutoAI-Chat":"1"},
        body:JSON.stringify({action:"projects",version,...changes}),signal:controller.signal});
      const value=await r.json();
      if(!r.ok||value.error||!Array.isArray(value.items)){
        throw new Error(value.error||"Không lưu được. Kiểm tra kết nối với máy nguồn.");
      }
      if(value.version>=book.version){book=value;projectTree()}
      if(!isValid(active))writeActive("all");
      return value;
    }finally{clearTimeout(timer)}
  }
  async function save(changes,done){
    if(busy)return;
    busy=true;error();
    dialog.setAttribute("aria-busy","true");
    body.inert=foot.inert=true;
    try{
      const result=await edit(changes,openedVersion);
      done(result);
    }catch(e){
      error(e.name==="Error"?e.message:"Không lưu được. Kiểm tra kết nối với máy chạy Monitor.");
      el("projectReload").hidden=false;
    }finally{
      busy=false;dialog.removeAttribute("aria-busy");body.inert=foot.inert=false;
    }
  }
  async function newSession(uid,project){
    if(!uid||!project||project==="all"||!canEdit)return;
    // The CLI can announce an ID before it has finished creating its transcript.
    for(const delay of [0,900,2000,4000,8000]){
      if(delay)await new Promise(resolve=>setTimeout(resolve,delay));
      if(book.overrides?.includes(uid)||group(uid)===project)return;
      if(!get(project))throw Error("Project không còn tồn tại.");
      try{
        await edit({op:"move",id:project,sessions:[uid]},book.version);
        signal();return;
      }catch(e){
        if(delay===8000)throw e;
        await update(true);
      }
    }
  }
  function begin(heading,subtitle,previous){
    if(!dialog.open){openedVersion=book.version;dialog.showModal()}
    back=previous;el("projectBack").hidden=!back;
    el("projectTitle").textContent=heading;el("projectSubtitle").textContent=subtitle;
    el("projectSubtitle").title=subtitle;
    error();body.replaceChildren();foot.replaceChildren();
    body.scrollTop=0;
    const retry=document.createElement("button");
    retry.id="projectReload";retry.className="pjSecondary";retry.textContent="Tải lại";retry.hidden=true;
    retry.onclick=async()=>{dialog.close();await update(true);picker()};
    foot.append(retry);
    el("projectClose").focus({preventScroll:true});
  }
  function action(label,cls,fn,glyph){
    const b=document.createElement("button");b.className=cls;b.type="button";
    b.innerHTML=(glyph?icon(glyph,16):"")+esc(label);
    b.onclick=fn;foot.append(b);return b;
  }
  function search(placeholder){
    const box=document.createElement("label");box.className="pjSearch";
    box.innerHTML=icon("search",17)+`<input type="search" aria-label="${placeholder}" placeholder="${placeholder}" autocomplete="off">`;
    body.append(box);
    return box.lastElementChild;
  }
  function listBox(){
    const box=document.createElement("div");box.className="pjList";body.append(box);return box;
  }
  function picker(ids=null,previous=null){
    const moving=!!ids;
    begin(moving?"Chuyển "+fmt(ids.length)+" phiên":"Projects",
      moving?"Chọn dự án đích. Cả cây agent sẽ đi cùng phiên.":fmt(book.items.length)+" dự án · "+fmt(catalog.length)+" phiên",previous);
    const input=search("Tìm dự án…"),box=listBox();
    const stats=new Map();
    for(const s of catalog){
      const id=group(s.id),entry=stats.get(id)||{count:0,tokens:null,last:0};
      entry.count++;entry.last=Math.max(entry.last,s.end);
      if(s.total!=null)entry.tokens=(entry.tokens??0)+s.total;
      stats.set(id,entry);
    }
    const selected=moving?(ids.every(id=>group(id)===group(ids[0]))?group(ids[0]):null):active;
    const all=book.items.slice().sort((a,b)=>(stats.get(b.id)?.last||0)-(stats.get(a.id)?.last||0)||a.name.localeCompare(b.name,"vi"));
    function draw(){
      const term=fold(input.value.trim());
      const named=all.map(p=>p.id);
      const options=[...(!moving?["all"]:[]),"",...named.filter(isProjectPinned),...named.filter(id=>!isProjectPinned(id))];
      if(moving)options.push("auto");
      let html="",section="";
      for(const id of options){
        const item=get(id),counts=stats.get(id);
        const text=id==="auto"?"Tự động theo thư mục":title(id);
        if(term&&!fold(text).includes(term))continue;
        const n=id==="all"?catalog.length:counts?.count||0;
        const meta=id==="auto"?"Bỏ lựa chọn thủ công":fmt(n)+" phiên"+(counts?.tokens!=null?" · "+compact(counts.tokens)+" token":"");
        const manage=canEdit&&!moving&&item;
        const pinned=isProjectPinned(id),pinLabel=(pinned?"Bỏ ghim":"Ghim")+" dự án";
        if(item&&book.pinnedProjects?.length){
          const heading=pinned?"Đã ghim":"Dự án khác";
          if(section!==heading)html+=`<h3 class="pjSection">${heading}</h3>`;
          section=heading;
        }
        html+=`<div class="pjRow${selected===id?" pjSelected":""}">
          <button class="pjChoice" data-pick="${id}" aria-pressed="${selected===id}">
          ${dot(id,id==="all"?"layers":id==="auto"?"refresh":"folder")}
          <span><b>${esc(text)}</b><small>${meta}</small></span>
          ${item?.auto?'<span class="pjAuto">Thư mục</span>':""}${selected===id?check():""}</button>
          ${manage?`<button type="button" class="projectIcon pjPin" title="${pinLabel}" aria-label="${pinLabel} ${esc(text)}" aria-pressed="${pinned}" data-pin-project="${id}">${icon("pin",17)}</button>`:""}
          ${manage?`<button class="projectIcon" title="Thêm phiên" aria-label="Thêm phiên vào ${esc(text)}" data-add="${id}">${icon("plus",16)}</button>`:""}
          ${manage&&!item.auto?`<button class="projectIcon" title="Quản lý" aria-label="Quản lý ${esc(text)}" data-manage="${id}">${icon("edit",15)}</button>`:""}
        </div>`;
      }
      box.innerHTML=html||'<p class="pjNone">Không tìm thấy dự án.</p>';
    }
    const again=()=>picker(ids,previous);
    input.oninput=draw;draw();
    box.onclick=async e=>{
      const b=e.target.closest("button");if(!b)return;
      if(b.dataset.pinProject){
        const id=b.dataset.pinProject,pinned=b.getAttribute("aria-pressed")!=="true";
        await save({op:"pinProject",id,pinned},result=>{
          openedVersion=result.version;
          draw();signal();
        });
        const next=box.querySelector(`[data-pin-project="${id}"]`);
        next?.focus({preventScroll:true});
        next?.scrollIntoView({block:"nearest"});
        return;
      }
      if(b.dataset.manage)return editor(get(b.dataset.manage),null,again);
      if(b.dataset.add)return batch(b.dataset.add,again);
      const id=b.dataset.pick;if(id===undefined)return;
      if(!moving)return activate(id);
      save({op:"move",id,sessions:ids},()=>{
        dialog.close();
        if(ids.length>1&&id&&id!=="auto")writeActive(id);
        signal();
      });
    };
    if(canEdit){
      if(!moving)action("Chọn nhiều phiên","pjSecondary",()=>batch(null,again),"list").disabled=!catalog.length;
      action("Tạo project","projectPrimary",()=>editor(null,ids,again,input.value),"plus");
    }else action("Đóng","pjSecondary",()=>dialog.close());
  }
  function editor(item,ids,previous,initial=""){
    const creating=!item;
    begin(creating?"Tạo project":"Quản lý project",creating?"Dùng một tên ngắn để gom các phiên liên quan.":"Đổi tên hoặc xóa nhóm, giữ nguyên lịch sử phiên.",previous);
    body.innerHTML=`<form id="pjForm"><label>Tên dự án<input id="pjName" required maxlength="60" placeholder="Ví dụ: AutoAI Monitor" autocomplete="off"></label>
      <p>${ids?"Sẽ chuyển "+fmt(ids.length)+" phiên vào nhóm mới.":"Nhóm chỉ dùng để sắp xếp. Thư mục chạy CLI và quyền truy cập được giữ nguyên."}</p></form>`;
    const input=el("pjName");input.value=item?.name||initial;
    if(!creating)action("Xóa nhóm","pjDanger",()=>{
      begin("Xóa nhóm?","Các phiên, tin nhắn và tệp vẫn được giữ nguyên.",()=>editor(item,null,previous));
      const n=catalog.filter(s=>group(s.id)===item.id).length;
      body.innerHTML=`<p class="pjConfirm">Xóa <b>${esc(item.name)}</b> và trả ${fmt(n)} phiên về cách phân nhóm tự động?</p>`;
      action("Hủy","pjSecondary",back);
      action("Xóa nhóm","pjDanger",()=>save({op:"delete",id:item.id},()=>{dialog.close();signal()}));
    });
    const submit=action(creating?"Tạo project":"Lưu tên","projectPrimary",()=>el("pjForm").requestSubmit());
    input.oninput=()=>{submit.disabled=!input.value.trim()};input.oninput();
    el("pjForm").onsubmit=e=>{
      e.preventDefault();
      const change=creating?{op:"create",sessions:ids||[]}:{op:"rename",id:item.id};
      save({...change,name:input.value.trim()},result=>{
        if(result.changedId)writeActive(result.changedId);
        dialog.close();signal();
        if(result.changedId&&!ids&&catalog.length)batch(result.changedId);
      });
    };
    input.focus();input.select();
  }
  function batch(dest=null,previous=null,selected=new Set(),term="",tab="roots",parentFilter=""){
    const adding=dest!==null;
    const subtitle=adding?"Chọn phiên chưa phân nhóm hoặc đổi nguồn để chuyển từ dự án khác.":title(active);
    begin(adding?"Thêm vào "+title(dest):"Chọn nhiều phiên",subtitle,previous);
    const byId=new Map(nativeCatalog.map(s=>[s.id,s]));
    // The + button starts from a destination. Regular batch selection starts from the active project.
    const roots=catalog.filter(s=>adding?group(s.id)!==dest:matches(s.id));
    const attached=adding?[]:nativeCatalog.filter(s=>parentOf(s.id)&&matches(s.id));
    // Back and Reload can restore a selection after a project or parent changed.
    if(selected.size){
      const available=new Set([...roots,...attached].map(s=>s.id));
      for(const id of selected)if(!available.has(id))selected.delete(id);
    }
    let tabs,filter,source;
    if(adding){
      const counts=new Map();
      for(const s of roots){
        const id=group(s.id);
        counts.set(id,(counts.get(id)||0)+1);
      }
      source=document.createElement("select");source.className="pjSourceFilter";
      source.setAttribute("aria-label","Dự án nguồn");
      source.add(new Option(`Chưa phân nhóm (${fmt(counts.get("")||0)})`,""));
      if(roots.length>(counts.get("")||0)){
        source.add(new Option(`Tất cả ngoài dự án này (${fmt(roots.length)})`,"all"));
        for(const id of counts.keys())if(id)source.add(new Option(`${title(id)} (${fmt(counts.get(id))})`,id));
      }
      source.value="";
      source.onchange=()=>{
        if(source.value!=="all")for(const id of selected)if(group(id)!==source.value)selected.delete(id);
        draw();box.scrollTop=0;
      };
      body.append(source);
    }else{
      tabs=document.createElement("div");tabs.className="pjBatchTabs";
      tabs.innerHTML=`<button data-tab="roots">Phiên gốc · ${fmt(roots.length)}</button><button data-tab="attached">Đã gắn · ${fmt(attached.length)}</button>`;
      body.append(tabs);
      tabs.onclick=e=>{
        const next=e.target.closest("[data-tab]")?.dataset.tab;
        if(!next||next===tab)return;
        tab=next;draw();box.scrollTop=0;
      };
      const parents=new Map();
      for(const s of attached){
        const id=parentOf(s.id);
        parents.set(id,(parents.get(id)||0)+1);
      }
      if(parents.size>1){
        filter=document.createElement("select");filter.className="pjParentFilter";
        filter.setAttribute("aria-label","Lọc theo phiên cha");
        filter.add(new Option("Tất cả phiên cha",""));
        for(const [id,n] of parents){
          const s=byId.get(id);
          filter.add(new Option((s?displayTitle(s):id)+" ("+fmt(n)+")",id));
        }
        if(parents.has(parentFilter))filter.value=parentFilter;
        filter.onchange=()=>{draw();box.scrollTop=0};
        body.append(filter);
      }
    }
    const input=search("Tìm phiên hoặc dự án…");input.value=term;
    const bar=document.createElement("div");bar.className="pjBar";
    bar.innerHTML='<button type="button"></button><span role="status"></span>';body.append(bar);
    const box=listBox();
    const emptyAttached=()=>tab==="attached"&&!attached.length;
    let shown=[],eligible=[];
    // Keep selections across searches and restore the exact list on Back.
    function returnToBatch(){
      const top=box.scrollTop;
      return ()=>{
        batch(dest,previous,selected,input.value,tab,filter?.value);
        body.querySelector(".pjList").scrollTop=top;
      };
    }
    const submit=action(adding?"Thêm phiên":"Chuyển đến…",adding?"projectPrimary":"pjSecondary",()=>{
      const ids=[...selected];
      if(!adding)return picker(ids,returnToBatch());
      save({op:"move",sessions:ids,id:dest},()=>activate(dest));
    },adding?null:"folder");
    const detach=adding?null:action("Gỡ khỏi cha","pjDanger",()=>{
      const ids=[...selected];
      if(!ids.length)return;
      if(!ids.every(id=>canParent(id)&&parentOf(id)&&byId.has(parentOf(id)))){
        error("Liên kết đã thay đổi. Hãy tải lại danh sách trước khi gỡ.");
        el("projectReload").hidden=false;
        return;
      }
      confirmDetach(ids,byId,returnToBatch());
    });
    if(detach)detach.id="batchDetach";
    const attach=adding?null:action("Gắn vào phiên cha","projectPrimary",()=>{
      const ids=[...selected];
      if(!ids.length)return;
      if(ids.some(id=>!canParent(id))){
        error("Danh sách phiên đã thay đổi. Hãy mở lại để chọn các phiên còn có trên máy nguồn.");
        return;
      }
      chooseParent(ids,returnToBatch());
    },"attach");
    if(attach)attach.id="batchAttach";
    if(adding)action("Hủy","pjSecondary",()=>dialog.close());
    function count(){
      const {blocked,linked,nested}=familyTree.selection(selected);
      eligible=shown.filter(s=>!blocked.has(s.id));
      bar.lastElementChild.textContent=fmt(selected.size)+" đã chọn";
      bar.firstElementChild.textContent=!eligible.length?"Chọn tất cả":eligible.every(s=>selected.has(s.id))?"Bỏ chọn kết quả":
        eligible.length===1?"Chọn phiên này":"Chọn cả "+fmt(eligible.length)+" phiên";
      bar.firstElementChild.disabled=!eligible.length;
      const children=tab==="attached"||linked>0;
      submit.hidden=!!attach&&children;
      submit.disabled=!selected.size;
      if(attach){
        const hasRoot=linked<selected.size;
        detach.hidden=!children||emptyAttached();
        detach.disabled=!linked||hasRoot;
        attach.hidden=emptyAttached();
        attach.disabled=!selected.size||nested;
        attach.innerHTML=icon("attach",16)+(linked||tab==="attached"&&!selected.size?"Đổi phiên cha":"Gắn vào phiên cha");
        const hint=emptyAttached()?"Chưa có phiên nào được gắn thủ công.":
          children&&hasRoot?"Bỏ chọn các phiên gốc để gỡ liên kết.":
          nested?"Đã chọn cả cha và con. Khi gỡ, mỗi phiên đã chọn sẽ thành một phiên gốc.":
          tab==="attached"?"Chọn các phiên con để đổi cha hoặc gỡ liên kết thủ công.":"";
        el("projectSubtitle").textContent=el("projectSubtitle").title=hint?subtitle+" · "+hint:subtitle;
      }
      for(const check of box.querySelectorAll("input")){
        check.disabled=blocked.has(check.value);
        const row=check.closest("label");
        row.title=check.disabled?"Phiên này cùng nhánh với một phiên đã chọn.":"";
        row.querySelector(".pjBlocked").hidden=!check.disabled;
      }
    }
    function draw(){
      const term=fold(input.value.trim());
      input.parentElement.hidden=bar.hidden=emptyAttached();
      input.placeholder=tab==="attached"?"Tìm phiên con hoặc tên cha…":(source?.value??active)==="all"?"Tìm phiên hoặc dự án…":"Tìm trong nhóm này…";
      input.setAttribute("aria-label",input.placeholder);
      if(filter)filter.hidden=tab!=="attached";
      if(tabs)for(const b of tabs.children)b.setAttribute("aria-pressed",b.dataset.tab===tab);
      const currentParent=s=>byId.get(parentOf(s.id));
      const parentName=s=>currentParent(s)?displayTitle(currentParent(s)):"";
      let scope=roots;
      if(source&&source.value!=="all")scope=roots.filter(s=>group(s.id)===source.value);
      if(tab==="attached")scope=filter?.value?attached.filter(s=>parentOf(s.id)===filter.value):attached;
      shown=scope.filter(s=>!term||fold([displayTitle(s),title(group(s.id)),brand(s.provider),s.id,parentName(s),parentOf(s.id),
        ...(s.branches||[]).flatMap(b=>[b.title,b.label,b.id])].join(" ")).includes(term));
      box.innerHTML=shown.map(s=>`<label class="pjSession"><input type="checkbox" value="${esc(s.id)}" ${selected.has(s.id)?"checked":""}>
        ${logo(s.provider)}<span><b>${esc(displayTitle(s))}</b>
        <small>${currentParent(s)?"Con của "+esc(parentName(s)):sessionList.summary(s)} · ${brand(s.provider)}</small>
        <small>${esc(title(group(s.id)))} · ${day(s.end)}</small>
        <small class="pjBlocked" hidden>Đã chọn một phiên cùng nhánh</small></span></label>`).join("")
        ||(emptyAttached()?
          '<p class="pjNone">Để tạo liên kết, chọn các <b>Phiên gốc</b> rồi bấm <b>Gắn vào phiên cha</b>. Các agent con do CLI tạo tự động không thể gỡ ở đây.</p>':
          source?.value===""&&!scope.length?
          '<p class="pjNone">Không còn phiên chưa phân nhóm.'+(roots.length?' Chọn dự án nguồn ở trên để chuyển phiên.':'')+'</p>':
          '<p class="pjNone">Không có phiên phù hợp.</p>');
      count();
    }
    box.onchange=e=>{
      const b=e.target;if(b.checked)selected.add(b.value);else selected.delete(b.value);count();
    };
    bar.firstElementChild.onclick=()=>{
      const remove=eligible.every(s=>selected.has(s.id));
      for(const s of eligible){
        if(remove)selected.delete(s.id);else selected.add(s.id);
      }
      draw();
    };
    input.oninput=draw;draw();
  }
  function confirmDetach(ids,byId,previous){
    const amount=fmt(ids.length)+" phiên";
    begin("Gỡ "+amount+" khỏi cha?","Mỗi phiên đã chọn sẽ về dự án cũ, giữ nguyên lịch sử và các nhánh con chưa chọn.",previous);
    const box=listBox();
    box.classList.add("pjDetachList");
    box.innerHTML=ids.map(id=>{
      const s=byId.get(id),parent=byId.get(parentOf(id));
      return `<div class="pjSession">${logo(s.provider)}<span><b>${esc(displayTitle(s))}</b>
        <small>Gỡ khỏi <strong>${esc(displayTitle(parent))}</strong></small>
        <small>Trở về · ${esc(title(rawGroup(id)))}</small></span></div>`;
    }).join("");
    action("Chọn lại","pjSecondary",previous);
    action("Gỡ "+amount,"pjDanger",()=>save({op:"detach",sessions:ids},()=>{
      dialog.close();
      if(ids.some(id=>!matches(id)))writeActive("all");
      sessionList.revealFamily(ids[0]);
      toolbar();
      document.dispatchEvent(new CustomEvent("projectchange",{detail:{child:ids[0]}}));
    })).id="confirmDetach";
    el("projectReload").onclick=async()=>{
      dialog.close();await update(true);
      const kept=ids.filter(id=>canParent(id)&&parentOf(id));
      batch(null,null,new Set(kept),"","attached");
      error("Đã tải lại dữ liệu. Kiểm tra các liên kết còn lại trước khi gỡ.");
    };
  }
  function chooseParent(selection,previous=null){
    const bulk=Array.isArray(selection), ids=bulk?selection:[selection], child=ids[0];
    if(!ids.length||!ids.every(canParent))return;
    const source=nativeCatalog.find(s=>s.id===child);
    const firstParent=parentOf(child);
    const current=ids.every(id=>parentOf(id)===firstParent)?firstParent:"";
    const present=nativeCatalog.find(s=>s.id===current);
    const amount=fmt(ids.length)+" phiên";
    begin(current?"Đổi phiên cha":bulk?"Chọn phiên cha":"Gắn vào phiên cha",
      bulk?"Các nhánh con sẽ đi cùng phiên bạn chọn.":"Chọn phiên cha cho “"+displayTitle(source)+"”.",previous);
    if(bulk){
      const review=document.createElement("details"),byId=new Map(nativeCatalog.map(s=>[s.id,s]));
      review.className="pjReview";
      review.innerHTML=`<summary>${amount} đã chọn · ${esc(displayTitle(source))}${ids.length>1?"…":""}</summary><ul>${ids.map(id=>{
        const s=byId.get(id);
        return `<li>${logo(s.provider)}<span>${esc(displayTitle(s))}</span></li>`;
      }).join("")}</ul>`;
      body.append(review);
    }
    const input=search("Tìm phiên cha, project, CLI hoặc ID…");
    const box=listBox(), preview=document.createElement("div");
    box.classList.add("parentList");
    preview.className="parentSummary";preview.setAttribute("role","status");
    body.append(preview);
    const blocked=new Set(ids);
    const descendants=new Map();
    for(const [id,p] of Object.entries(book.parents||{})){
      if(!descendants.has(p))descendants.set(p,[]);
      descendants.get(p).push(id);
    }
    for(const id of blocked)for(const kid of descendants.get(id)||[])blocked.add(kid);
    const available=nativeCatalog.filter(s=>canParent(s.id)&&!blocked.has(s.id));
    const groups=new Set(ids.map(group));
    const rank=s=>s.id===current?0:groups.has(group(s.id))?1:2;
    available.sort((a,b)=>rank(a)-rank(b)||b.end-a.end);
    let chosen=null;
    function commit(parent){
      const changes=bulk?{op:"attach",sessions:ids,parent}:{op:"parent",child,parent};
      save(changes,()=>{
        dialog.close();
        const root=familyTree.rootOf(child);
        if(!matches(root))writeActive(group(root));
        sessionList.revealFamily(root);
        toolbar();
        document.dispatchEvent(new CustomEvent("projectchange",{detail:{child:bulk?parent:child}}));
      });
    }
    if(current&&!bulk)action("Gỡ cha","pjDanger",()=>{
      begin("Gỡ khỏi phiên cha?","Giữ nguyên toàn bộ lịch sử và các nhánh con.",()=>chooseParent(child));
      body.innerHTML=`<p class="pjConfirm"><b>${esc(displayTitle(source))}</b> sẽ tách khỏi <b>${esc(present?displayTitle(present):"phiên cha")}</b> và trở về nhóm <b>${esc(title(rawGroup(child)))}</b>.</p>`;
      action("Hủy","pjSecondary",back);
      action("Gỡ liên kết","pjDanger",()=>commit(""));
    });
    if(bulk)action("Chọn lại","pjSecondary",previous);
    else action("Hủy","pjSecondary",()=>dialog.close());
    const submit=action(bulk?"Gắn "+amount:current?"Đổi cha":"Gắn phiên","projectPrimary",()=>{if(chosen)commit(chosen.id)},"attach");
    const noTarget=bulk&&!available.some(s=>s.id!==current);
    if(noTarget){
      input.closest(".pjSearch").hidden=true;
      preview.hidden=true;
      submit.hidden=true;
    }
    function draw(){
      const term=fold(input.value.trim());
      const visible=available.filter(s=>!term||fold([displayTitle(s),brand(s.provider),s.id,title(group(s.id)),s.model].join(" ")).includes(term));
      box.innerHTML=visible.map(s=>{
        const selected=s.id===chosen?.id, prior=s.id===current;
        return `<div class="pjRow${selected?" pjSelected":""}">
          <button type="button" class="pjChoice parentCandidate" data-parent-id="${esc(s.id)}" aria-pressed="${selected}" ${prior?"disabled":""}>
          ${logo(s.provider)}<span><b>${esc(displayTitle(s))}</b>
          <small>${brand(s.provider)} · ${esc(title(group(s.id)))} · ${day(s.end)} ${clock(s.end).slice(0,5)}</small></span>
          ${prior?'<span class="parentCurrent">Cha hiện tại</span>':selected?check():'<i class="parentRadio"></i>'}</button></div>`;
      }).join("")||(noTarget?"":'<p class="pjNone">'+(term?"Không tìm thấy phiên phù hợp.":"Chưa có phiên khác để chọn. Không thể gắn vào chính phiên này hoặc các nhánh con của nó.")+'</p>');
      if(noTarget)box.insertAdjacentHTML("beforeend",'<p class="pjNone">Không còn phiên cha phù hợp. Bấm <b>Chọn lại</b> và bỏ chọn phiên bạn muốn dùng làm cha.</p>');
      submit.disabled=!chosen;
      preview.innerHTML=chosen?`<div>${icon("map",15)}<b>${esc(displayTitle(chosen))}</b></div>
        <p>${bulk?amount:"Cả nhánh"} sẽ theo nhóm <b>${esc(title(group(chosen.id)))}</b>. Vẫn có thể chat riêng và gỡ liên kết.</p>`:
        `<p>Liên kết thủ công chỉ thay đổi cách sắp xếp trên Monitor. Lịch sử và quyền của từng phiên được giữ nguyên.</p>`;
    }
    box.onclick=e=>{
      const b=e.target.closest("[data-parent-id]");if(!b||b.disabled)return;
      chosen=available.find(s=>s.id===b.dataset.parentId);
      const top=box.scrollTop;draw();box.scrollTop=top;
      [...box.querySelectorAll("[data-parent-id]")].find(button=>button.dataset.parentId===chosen?.id)?.focus({preventScroll:true});
    };
    input.oninput=()=>{chosen=null;draw();box.scrollTop=0};
    el("projectReload").onclick=async()=>{
      dialog.close();await update(true);
      if(!bulk){if(canParent(child))chooseParent(child);return}
      const kept=ids.filter(canParent);
      const valid=new Set(kept);
      for(const id of kept){
        for(let p=parentOf(id);p;p=parentOf(p))if(valid.has(p)){valid.delete(id);break}
      }
      batch(null,null,valid,"",valid.size&&[...valid].every(parentOf)?"attached":"roots");
      error("Đã tải lại dữ liệu. Kiểm tra các phiên đã chọn trước khi gắn.");
    };
    draw();
  }
  function move(ids){
    if(canEdit&&ids.length)picker([...new Set(ids.map(id=>familyTree.rootOf(id)))]);
  }
  function init(){
    initialized=true;
    paths.pin="M14 3l7 7-3 1-4 4-1 5-9-9 5-1 4-4zM8.5 15.5L3 21";
    paths.layers="M3 8l9-5 9 5-9 5zM3 12l9 5 9-5M3 16l9 5 9-5";
    el("projectFilter").onclick=el("chatProjectFilter").onclick=()=>picker();
    el("projectBatch").onclick=()=>batch();
    el("projectCreate").onclick=()=>editor(null,null,null);
    el("projectFill").onclick=()=>batch(active);
    el("projectClose").onclick=()=>{if(!busy)dialog.close()};
    dialog.oncancel=e=>{if(busy)e.preventDefault()};
    el("projectBack").onclick=()=>{if(!busy)back?.()};
  }
  window.projectUI={sync,toolbar,move,reveal,newSession,canParent,canPinSession,isSessionPinned,toggleSessionPin,parent:chooseParent,parentOf,current:()=>active,name,matches,fill:()=>batch(active),
    title:()=>title(active),canFill:()=>canEdit&&!!get(active)};
})();
