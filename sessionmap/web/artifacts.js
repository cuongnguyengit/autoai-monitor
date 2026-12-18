"use strict";
(() => {
  const local=["127.0.0.1","localhost","[::1]"].includes(location.hostname);
  const validId=id=>typeof id==="string"&&/^art_[A-Za-z0-9_-]{8,80}$/.test(id);
  let enabled=false,chatEnabled=false,port=0,chatCap,received=false,requested=false;
  const available=()=>enabled&&(!$("agentChat").open||chatCap===true);
  // Only accept the local daemon explicitly identified by this workspace.
  const editorRoot=()=>"http://127.0.0.1:"+port+"/";
  function idFor(raw){
    if(!available()||!port||typeof raw!=="string"||!raw.startsWith(editorRoot()+"a/"))return null;
    const id=raw.slice((editorRoot()+"a/").length).replace(/\/$/,"");
    return validId(id)?id:null;
  }
  function nativeLink(url,id=null){
    const link=$("artNative");
    link.hidden=true;link.removeAttribute("href");
    if(!available()||!port||!local||!url||(id?idFor(url)!==id:url!==editorRoot()))return;
    link.href=url;
    link.textContent=id&&active?.type==="docs"?"Sửa trong Docs ↗":"Mở đầy đủ ↗";
    link.hidden=false;
  }
  const node=(tag,cls,text)=>{
    const v=document.createElement(tag);
    if(cls)v.className=cls;
    if(text!=null)v.textContent=text;
    return v;
  };
  const glyph=name=>{const v=node("span");v.innerHTML=icon(name,18);return v};
  const types={page:"Page",docs:"Docs",design:"Design",whiteboard:"Whiteboard",motion:"Motion",slides:"Slides",sheets:"Sheets",data:"Data","design-system":"Design System"};
  let api,compose,dialog,active,editor,source,revision,mode,seq=0,poll,delay,saving=false,conflict=false,loading;
  function pendingLink(){
    if(!received||!dialog||requested)return;
    requested=true;
    const id=new URL(location.href).searchParams.get("artifact");
    if(!chatEnabled||!(id==="library"||validId(id)))return;
    if(!enabled)setup();
    else open(id==="library"?null:id);
  }
  function syncChat(value){
    chatCap=value;
    $("chatArtifacts").hidden=!(enabled&&value===true);
    $("chatArtSetup").hidden=!chatEnabled||enabled||value===undefined;
  }
  function sync(data){
    const before=port;
    received=true;
    chatEnabled=data.chatEnabled===true;
    enabled=chatEnabled&&data.artifacts===true;
    port=enabled&&Number.isInteger(data.artifactPort)&&data.artifactPort>0&&data.artifactPort<=65535?data.artifactPort:0;
    $("openArtifacts").hidden=!enabled;
    $("setupArtifacts").hidden=enabled;
    const setupTitle=chatEnabled?"Cài Artifacts":"Cài Chat, OTP và Artifacts";
    $("setupArtifacts").lastElementChild.textContent=chatEnabled?"Cài Artifacts":"Cài Chat";
    $("setupArtifacts").title=setupTitle;
    $("setupArtifacts").setAttribute("aria-label",setupTitle);
    syncChat(chatCap);
    if(dialog?.open&&(!enabled||before!==port)){
      nativeLink(null);clearTimeout(poll);
      conflict=true;
      notice("Thư viện đã thay đổi. Hãy giữ lại phần đang sửa rồi tải lại.");
      state("Chờ tải lại");
    }
    pendingLink();
  }
  const commands={
    npx:"npx -y github:cuongnguyengit/autoai-monitor#v1.3.1",
    debian:"autoai-monitor",pyz:"python tools/autoai-monitor.pyz",source:"python run_monitor.py"
  };
  function command(){
    $("artSetupCommand").textContent=commands[$("artLauncher").value]+(chatEnabled?" --setup-artifacts --chat":" --setup --chat");
    $("artCopyState").textContent="";
  }
  function setup(){
    if(enabled)return;
    $("artSetupTitle").textContent=chatEnabled?"Cài Open Artifacts":"Cài Chat, OTP và Artifacts";
    command();
    if(!$("artifactSetup").open)$("artifactSetup").showModal();
  }
  const dirty=()=>editor&&editor.getValue()!==source;
  const notice=text=>{
    $("artNotice").textContent=text||"";
    $("artNotice").hidden=!text;
  };
  function state(text){
    $("artState").textContent=text||(dirty()?"Bản nháp chưa lưu":"Đã đồng bộ");
    $("artSave").disabled=!available()||saving||conflict||!dirty();
    $("artAsk").disabled=!available()||conflict||saving||!!dirty();
    $("artAsk").title=dirty()?"Hãy lưu trước khi nhờ Agent sửa":"";
    $("artRefresh").disabled=saving;
  }
  function discard(){
    return !saving&&(!dirty()||confirm("Bỏ thay đổi chưa lưu và tiếp tục?"));
  }
  function reset(){
    seq++;
    clearTimeout(poll);clearTimeout(delay);
    editor?.destroy();editor=null;active=null;revision=null;source=null;mode="preview";conflict=false;
    $("artDesk").hidden=$("artBar").hidden=$("artTabs").hidden=true;
    $("artEditor").replaceChildren();$("artView").replaceChildren();$("artList").replaceChildren();
    $("artList").hidden=false;
    $("artBack").hidden=true;nativeLink(null);
    $("artTitle").textContent="Artifacts";$("artSubtitle").textContent="Thư viện dự án";
    $("artAskLabel").textContent="Tạo với Agent";
    notice("");state("Đang kết nối…");
  }
  function close(){
    if(!discard())return false;
    reset();dialog.close();
    const u=new URL(location.href);
    if(u.searchParams.has("artifact")){u.searchParams.delete("artifact");history.replaceState(null,"",u)}
    return true;
  }
  function card(item){
    const b=node("button","artCard");
    const badge=node("span","artBadge");
    badge.dataset.kind=item.type;badge.append(glyph(item.type==="page"?"tool":item.type==="docs"?"file":"artifact"));
    const body=node("span","artCardName"),date=new Date(item.updated);
    const stamp=Number.isNaN(+date)?"":date.toLocaleString("vi-VN",{dateStyle:"short",timeStyle:"short"});
    body.append(node("b","",item.title),node("span","",(types[item.type]||item.type)+"  ·  "+stamp));
    b.append(badge,body,glyph("right"));b.onclick=()=>open(item.id);
    return b;
  }
  function library(items){
    const list=$("artList"),rows=node("div","artRows");
    const field=node("input","artSearch");
    field.type="search";field.autocomplete="off";field.placeholder="Tìm theo tên hoặc loại…";
    field.setAttribute("aria-label","Tìm artifact");
    function filter(){
      const term=field.value.toLocaleLowerCase().trim();
      const visible=items.filter(x=>(x.title+" "+x.type).toLocaleLowerCase().includes(term));
      rows.replaceChildren(...visible.map(card));
      if(!visible.length)rows.append(node("p","artBlank",term?"Không tìm thấy artifact phù hợp.":"Tạo tài liệu, bảng dữ liệu hoặc trang tương tác đầu tiên với Agent."));
      state(visible.length+" artifact");
    }
    field.oninput=filter;
    list.append(field,rows);filter();
  }
  function editorLib(){
    if(!loading)loading=new Promise((resolve,reject)=>{
      const script=node("script");script.src="/artifact-editor.min.js";
      script.onload=()=>resolve(window.AutoAIPageEditor);
      script.onerror=()=>{loading=null;reject(new Error("Chưa nạp được trình soạn thảo. Hãy thử lại."))};
      document.head.append(script);
    });
    return loading;
  }
  function preview(run=false){
    clearTimeout(delay);
    const content=editor?.getValue()??source;
    const view=$("artView");
    if(!run){view.replaceChildren(window.chatDocuments.htmlPreview(content,active.title));return}
    view.replaceChildren(window.chatDocuments.interactivePreview(content,active.title));
  }
  async function layout(next,run=false){
    const ticket=seq;
    if(next!=="preview"&&!editor){
      try{
        const lib=await editorLib();
        if(ticket!==seq||!active)return;
        if(!editor)editor=lib.mount($("artEditor"),{value:source,onChange(){
          state();
          clearTimeout(delay);
          if(mode==="split")delay=setTimeout(()=>preview(),320);
        }});
      }catch(e){notice(e.message);return}
    }
    mode=next;clearTimeout(delay);
    for(const k of ["Preview","Edit","Split"])$("art"+k).setAttribute("aria-pressed",String(mode===k.toLowerCase()));
    $("artEditor").hidden=mode==="preview";$("artView").hidden=mode==="edit";
    $("artDesk").dataset.mode=mode;
    if(mode!=="edit")preview(run);
    else $("artView").replaceChildren();
    if(mode==="edit")editor.focus();
    state();
  }
  function changed(){
    conflict=true;
    notice("Đã có bản mới. Mã bạn đang sửa vẫn ở đây. Hãy sao chép phần cần giữ rồi tải lại bản trên máy.");
    state("Bản nháp chưa lưu");
  }
  function observe(ticket){
    clearTimeout(poll);
    poll=setTimeout(async()=>{
      if(seq!==ticket||conflict||!available())return;
      if(document.hidden||saving){observe(ticket);return}
      const seen=revision;
      try{
        const result=await api({action:"artifactRead",id:active.id,revision:seen,
          ...(active.type==="docs"?{tab:$("artTabs").value}:{})});
        if(seq!==ticket||!available()||conflict)return;
        if(seen===revision&&!saving&&!result.unchanged){
          if(dirty()){changed();return}
          $("artTitle").textContent=result.item.title;
          if(active.type==="docs"){
            const position=$("artView").scrollTop;
            doc(result);$("artView").scrollTop=position;
          }else{
            source=result.content;revision=result.revision;
            editor?.setValue(source);
            if(mode!=="edit")preview();
          }
          notice("");state("Đã nhận thay đổi");
        }else if(!saving&&!dirty())state(active.type==="docs"?"Bản đọc · Docs":"");
      }catch{if(seq===ticket&&!saving)state("Chưa đồng bộ")}
      if(seq===ticket)observe(ticket);
    },active?.type==="docs"?12000:4500);
  }
  async function save(){
    if(!active||active.type!=="page"||!available()||!dirty()||saving||conflict)return;
    const sent=editor.getValue();
    if(!sent.trim()||new TextEncoder().encode(sent).length>1048576){
      notice("Trang cần có nội dung và không vượt quá 1 MiB.");return;
    }
    saving=true;notice("");state("Đang lưu…");
    try{
      const result=await api({action:"artifactSave",id:active.id,content:sent,revision});
      source=sent;revision=result.revision;
    }catch(e){
      if(e.conflict)changed();else notice(e.message);
    }finally{saving=false;state()}
  }
  function doc(data){
    revision=data.revision;
    const tabs=$("artTabs");tabs.hidden=data.tabs.length<2;
    tabs.replaceChildren(...data.tabs.map(t=>new Option(t.name,t.id)));
    tabs.value=data.tab;tabs.onchange=()=>open(active.id,tabs.value);
    const article=node("article","msgBody artMarkdown");
    window.chatMarkdown.render(article,data.markdown,notice);
    for(const b of article.querySelectorAll("[data-local-file]"))b.replaceWith(document.createTextNode(b.textContent));
    $("artView").replaceChildren(article);state("Bản đọc · Docs");
  }
  async function open(id=null,tab=null){
    if(!available()){setup();return}
    if(id!==null&&!validId(id))return;
    if(!discard())return;
    reset();
    if(!dialog.open)dialog.showModal();
    const ticket=seq;
    dialog.classList.toggle("artWide",!!id);
    $("artBack").hidden=!id;
    $("artRefresh").onclick=()=>open(id,tab);
    $("artAsk").disabled=true;
    try{
      const res=await api(id?{action:"artifactRead",id,tab}:{action:"artifacts"});
      if(ticket!==seq||!available()||conflict)return;
      if(!id){nativeLink(res.baseUrl);library(res.items.filter(item=>validId(item?.id)));return}
      if(res.item?.id!==id)throw new Error("Mã tài liệu trả về không khớp với yêu cầu.");
      active=res.item;
      $("artList").hidden=true;$("artDesk").hidden=false;$("artEditor").hidden=true;$("artView").hidden=false;
      $("artDesk").dataset.mode="preview";
      $("artTitle").textContent=active.title;
      $("artSubtitle").textContent=(types[active.type]||active.type)+" · Open Artifacts";
      nativeLink(active.url,active.id);
      $("artAskLabel").textContent="Nhờ Agent sửa";
      if(active.type==="page"){
        source=res.content;revision=res.revision;
        $("artBar").hidden=false;
        await layout("preview");observe(ticket);
      }else if(active.type==="docs"){doc(res);observe(ticket)}
      else{
        const help=$("artNative").hidden?"Mở tài liệu bằng Open Artifacts trên máy này.":"Chọn Mở đầy đủ để xem và chỉnh sửa "+(types[active.type]||active.type)+".";
        $("artView").append(node("p","artBlank",help+" Bạn cũng có thể gửi yêu cầu sửa từ đây."));
        state("Đã kết nối");
      }
    }catch(e){if(seq===ticket){
      notice(e.message);
      state("Chưa mở được");$("artAsk").disabled=true;
    }}
  }
  function init(options){
    api=options.api;compose=options.compose;dialog=$("artifactLibrary");
    $("setupArtifacts").onclick=$("chatArtSetup").onclick=setup;
    $("artSetupClose").onclick=()=>$("artifactSetup").close();
    $("artLauncher").onchange=command;
    $("artCopyCommand").onclick=async()=>{
      try{await navigator.clipboard.writeText($("artSetupCommand").textContent);$("artCopyState").textContent="Đã sao chép lệnh."}
      catch{$("artCopyState").textContent="Hãy chọn và sao chép lệnh phía trên."}
    };
    $("openArtifacts").onclick=$("chatArtifacts").onclick=$("artBack").onclick=()=>open();
    $("artClose").onclick=close;
    dialog.oncancel=e=>{e.preventDefault();close()};
    dialog.addEventListener("keydown",e=>{
      if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"){e.preventDefault();save()}
    });
    window.addEventListener("beforeunload",e=>{if(dirty()||saving){e.preventDefault();e.returnValue=""}});
    $("artPreview").onclick=()=>layout("preview");
    $("artEdit").onclick=()=>layout("edit");
    $("artSplit").onclick=()=>layout("split");
    $("artRun").onclick=()=>layout(mode==="split"?"split":"preview",true);
    $("artSave").onclick=save;
    $("artAsk").onclick=()=>{const id=active?.id;if(available()&&close())compose(id)};
    pendingLink();
  }
  window.monitorArtifacts={init,open,sync,syncChat,available,idFor,setup};
})();
