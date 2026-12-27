"use strict";
(() => {
  const make=(tag,cls,text)=>{
    const el=document.createElement(tag);
    if(cls)el.className=cls;
    if(text!=null)el.textContent=text;
    return el;
  };

  // Parse in inert template contents, never in the dashboard. Use a second,
  // opaque document with its own CSP. No remote loads, scripts or navigation.
  function htmlPreview(source,name){
    const inert=make("template").content.ownerDocument.createElement("html");
    inert.innerHTML=source;
    const banned="script,iframe,frame,frameset,object,embed,applet,portal,meta,link,base,template,foreignObject,animate,animateTransform,set";
    for(const el of inert.querySelectorAll(banned))el.remove();
    for(const el of inert.querySelectorAll("*")){
      for(const {name,value,localName} of [...el.attributes]){
        if(/^on|^(?:action|formaction|srcdoc|srcset|ping|target|autofocus|download|poster|background|data|manifest|nonce)$/i.test(name)
          ||(localName==="href"&&(el.localName==="a"||!value.startsWith("#")))
          ||(localName==="src"&&!(el.localName==="img"&&/^data:image\/(?:png|jpe?g|gif|webp|avif|svg\+xml)[;,]/i.test(value))))
          el.removeAttribute(name);
      }
    }
    const frame=make("iframe","docHtml");
    frame.title="Bản xem tĩnh · "+name;
    frame.setAttribute("sandbox","");
    frame.referrerPolicy="no-referrer";
    frame.srcdoc='<!doctype html><meta charset="utf-8">'+
      '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'+
      '<meta name="referrer" content="no-referrer"><style>:where(html){color:#172336;font:16px/1.6 system-ui,sans-serif;overflow-wrap:anywhere}:where(body){margin:1.2rem}:where(img,svg,video){max-width:100%}:where(pre){overflow:auto}</style>'+
      inert.innerHTML;
    return frame;
  }

  // Scripts run only after an explicit click, in a fresh, opaque sandbox.
  function interactivePreview(source,name){
    const frame=make("iframe","docHtml docInteractive");
    frame.setAttribute("sandbox","allow-scripts");
    frame.referrerPolicy="no-referrer";
    frame.title="Chạy thử · "+name;
    frame.addEventListener("load",()=>{
      if(frame.isConnected)frame.contentWindow.postMessage({artifact:source},"*");
    },{once:true});
    frame.src="/artifact.html";
    return frame;
  }

  function init({api,session,mobile,prepare,rail,addFile,focusInput}){
    const dialog=$("agentChat"),pane=$("sourcePreview"),lines=$("sourceLines"),view=$("docView");
    const actions=pane.querySelector(".sourceActions"),back=$("docBack"),expand=$("docExpand");
    const history=[];
    let file,entry,preview,opener,restoreRail=false,ticket=0,zoom=100,copyTimer,scroll=0;
    function expanded(on){
      pane.classList.toggle("docWide",on);
      expand.setAttribute("aria-pressed",String(on));
      expand.title=on?"Xem cạnh Chat":"Mở rộng";
      expand.setAttribute("aria-label",expand.title);
      expand.innerHTML=icon(on?"shrinkDoc":"expandDoc");
      $("chatPane").inert=on||mobile.matches;
    }
    function reset(){
      ++ticket;file=null;preview=null;
      const digits=view.querySelector(".docFolderOtp");
      if(digits)digits.value="";
      if(grantBar.parentElement===pane)$("findBar").before(grantBar);
      clearTimeout(copyTimer);
      $("docCopy").innerHTML=icon("copy");
      $("docNotice").textContent="";
      $("docTools").hidden=$("pdfTools").hidden=actions.hidden=lines.hidden=true;
      view.hidden=false;
      view.removeAttribute("data-kind");
      view.replaceChildren();
      lines.replaceChildren();
      pane.removeAttribute("aria-busy");
    }
    function close(){
      if(pane.hidden)return;
      reset();expanded(false);pane.hidden=true;
      entry=null;opener=null;history.length=0;
      $("sourcePath").textContent=$("sourcePath").title=$("docFolder").textContent="";
      $("pdfPage").value=$("pdfPages").textContent=$("docInfo").textContent="";
      $("chatPane").inert=mobile.matches&&dialog.classList.contains("withRail");
    }
    function dismiss(){
      const trigger=opener;
      close();
      if(restoreRail&&!mobile.matches)rail(true);
      if(trigger?.isConnected&&!trigger.matches("textarea,input"))trigger.focus({preventScroll:true});
      else if(matchMedia("(pointer:coarse)").matches)$("chatLog").focus({preventScroll:true});
      else focusInput();
    }

    // Folder viewing is independent of agent permissions. Only the server holds the grant.
    const grantBar=make("div","docFolderGrant"),grantText=make("div"),grantPath=make("span");
    const grantTime=make("b"),lock=make("button","","Khóa lại"),grantError=make("span","docGrantError");
    grantError.setAttribute("role","alert");
    lock.type="button";lock.title="Khóa lại thư mục trên trình duyệt này";
    grantText.append(grantTime,grantPath,grantError);grantBar.append(grantText,lock);
    let granted="",expires=0,expiryTimer,probe=0,changing=false,changeId=0;
    function paintGrant(){
      clearTimeout(expiryTimer);
      const left=Math.ceil((expires-Date.now())/1000);
      if(left<=0)granted="";
      if(file?.folder&&file.folder!==granted){
        // Clear both reader and source immediately, including suspended tabs on return.
        const target=entry,box=make("div","docError"),retry=make("button","","Mở lại");
        reset();
        retry.type="button";retry.onclick=()=>open(target);
        box.setAttribute("role","status");
        box.append(make("strong","","Thư mục đã khóa"),make("p","","Mở lại tệp để xác nhận quyền xem."),retry);
        view.replaceChildren(box);
      }
      if(!granted||!dialog.open){
        grantBar.remove();grantPath.textContent=grantPath.title="";return;
      }
      const host=pane.hidden?$("chatPane"):pane;
      if(grantBar.parentElement!==host)host.querySelector(".chatHead").after(grantBar);
      const mins=Math.ceil(left/60),h=Math.floor(mins/60);
      const time=left<60?left+" giây":h?h+" giờ"+(mins%60?" "+mins%60+" phút":""):mins+" phút";
      grantTime.textContent="Quyền xem thư mục · còn "+time;
      grantPath.textContent=grantPath.title=granted;
      lock.disabled=changing;
      expiryTimer=setTimeout(paintGrant,Math.min(expires-Date.now(),left<60?1000:60000));
    }
    function grant(data,since){
      ++probe;
      granted=typeof data.folder==="string"&&Number.isSafeInteger(data.folderSeconds)
        &&data.folderSeconds>0&&data.folderSeconds<=28800?data.folder:"";
      expires=granted?since+data.folderSeconds*1000:0;
      grantError.textContent="";
      paintGrant();
    }
    async function checkGrant(){
      if(!dialog.open){grant({},0);return}
      paintGrant();
      if(document.hidden||changing)return;
      const id=++probe,since=Date.now();
      try{
        const data=await api({action:"folderStatus"});
        if(dialog.open&&id===probe)grant(data,since);
      }catch{} // Keep the original local expiry if the source is offline.
    }
    new MutationObserver(checkGrant).observe(dialog,{attributes:true,attributeFilter:["open"]});
    document.addEventListener("visibilitychange",checkGrant);
    window.addEventListener("pageshow",e=>{if(e.persisted)checkGrant()});
    lock.onclick=async()=>{
      if(changing||!granted)return;
      ++probe;++changeId;changing=lock.disabled=true;grantError.textContent="";
      if(file?.folder)dismiss();
      try{
        await api({action:"lockFolder"});
        grant({},0);
      }catch{
        grantError.textContent="Chưa khóa được. Kiểm tra kết nối và thử lại.";
      }finally{++changeId;changing=lock.disabled=false}
    };
    function folderPrompt(target,challenge){
      const {folder,configured}=challenge,step=ticket,s=session();
      const form=make("form","docFolderPrompt"),title=make("h3","","Mở thư mục để xem tệp");
      const help=make("p","","Bạn chỉ có thể xem tài liệu và mã nguồn hợp lệ trực tiếp trong thư mục này. Quyền này không áp dụng cho thư mục con và không cho phép chạy lệnh.");
      const buttons=make("div","docFolderButtons"),cancel=make("button","","Đóng");
      const submit=make("button","docFolderOpen",configured?"Mở thư mục":"Kiểm tra lại");
      const error=make("p","docGrantError");
      error.setAttribute("role","alert");cancel.type="button";cancel.onclick=dismiss;
      submit.type="submit";buttons.append(cancel,submit);
      const details=make("div","docFolderDetails");
      details.append(title,make("code","docFolderName",folder),help);
      form.append(details);
      form.onkeydown=e=>e.stopPropagation();
      if(!configured){
        const local=["127.0.0.1","localhost"].includes(location.hostname);
        const setup=make("p","docFolderSetup",local
          ?"Thiết lập OTP trên máy này để mở thư mục, sau đó bấm Kiểm tra lại."
          :"Mở tệp này trong Monitor trên máy nguồn và chọn Thiết lập OTP. Sau đó quay lại đây và bấm Kiểm tra lại.");
        if(local){
          const start=make("button","","Thiết lập OTP");
          start.type="button";
          start.onclick=async()=>{
            start.disabled=true;
            try{
              const data=await api({action:"setupOtp"});
              if(step!==ticket||s!==session())return;
              if(data.configured)return open(target);
              setup.textContent="Trong cửa sổ AutoAI Monitor, bấm Tạo mã QR. Quét mã rồi nhập 6 số vào cửa sổ đó. Sau đó bấm Kiểm tra lại.";
            }catch(e){error.textContent=e.message}
            finally{start.disabled=false}
          };
          setup.append(" ",start);
        }
        form.append(setup);
        form.onsubmit=e=>{e.preventDefault();open(target)};
      }else{
        const duration=make("fieldset"),label=make("label","docFolderCode","Mã OTP 6 số");
        const digits=make("input","docFolderOtp");
        digits.type="password";digits.inputMode="numeric";digits.autocomplete="one-time-code";
        digits.enterKeyHint="go";digits.pattern="[0-9]{6}";digits.maxLength=6;
        buttons.onmousedown=e=>{
          if(!matchMedia("(pointer:fine)").matches&&document.activeElement===digits)e.preventDefault();
        };
        label.append(digits);
        let hours=4;
        duration.append(make("legend","","Thời hạn mở thư mục"));
        for(const h of [4,6,8]){
          const option=make("label"),radio=make("input");
          radio.type="radio";radio.name="folderHours";radio.value=h;radio.checked=h===hours;
          radio.onchange=()=>{if(radio.checked)hours=h};
          option.append(radio,make("span","",h+" giờ"));duration.append(option);
        }
        details.append(duration);
        if(granted&&granted!==folder)details.append(make("p","","Mở thư mục này sẽ khóa lại thư mục trước."));
        form.append(label);
        submit.disabled=true;
        digits.oninput=()=>{
          digits.value=digits.value.replace(/[^0-9]/g,"");
          submit.disabled=digits.value.length!==6;error.textContent="";
        };
        form.onsubmit=async e=>{
          e.preventDefault();
          if(changing||step!==ticket||s!==session()||!/^\d{6}$/.test(digits.value))return;
          const {path,base,session:uid,page,width}=target.request,since=Date.now();
          ++probe;++changeId;changing=lock.disabled=submit.disabled=digits.disabled=duration.disabled=true;
          submit.textContent="Đang mở…";error.textContent="";
          try{
            const pending=api({action:"unlockFolder",path,base,session:uid,folder,otp:digits.value,unlockHours:hours});
            digits.value="";
            const result=await pending;
            if(dialog.open)grant(result,since);
            if(step!==ticket||s!==session()||!dialog.open)return;
            if(granted!==folder)throw new Error("Quyền xem đã hết hạn. Hãy thử lại.");
            const request=result.path?{action:"document",path:result.path,page,width}:target.request;
            open({...target,request});
          }catch(e){
            if(step!==ticket||s!==session())return;
            error.textContent=e.message;submit.textContent="Mở thư mục";
            digits.disabled=duration.disabled=false;digits.focus({preventScroll:true});
          }finally{digits.value="";changing=lock.disabled=false}
        };
      }
      form.append(error,buttons);
      view.replaceChildren(form);view.scrollTop=0;
      if(!mobile.matches&&matchMedia("(pointer:fine)").matches&&document.activeElement===$("closePreview"))
        (form.querySelector(".docFolderOtp")||submit).focus({preventScroll:true});
    }
    function heading(path){
      const parts=path.replaceAll("\\","/").split("/"),name=parts.pop();
      $("sourcePath").textContent=name;
      $("sourcePath").title=path;
      $("docFolder").textContent=parts.join("/")||$("scope").textContent;
      const type=path.split(".").pop().toLowerCase();
      $("docType").textContent=({markdown:"MD",html:"HTML",htm:"HTML"})[type]||type.slice(0,4).toUpperCase();
      $("docType").dataset.ext=type;
      back.hidden=!history.length;
    }
    function notice(message){
      $("docNotice").textContent=message;
      clearTimeout(copyTimer);
      copyTimer=setTimeout(()=>{$("docNotice").textContent="";$("docCopy").innerHTML=icon("copy")},1900);
    }
    $("docCopy").onclick=async()=>{
      const target=file?.path||entry?.request.path,current=ticket;
      try{
        await navigator.clipboard.writeText(target);
        if(current!==ticket)return;
        $("docCopy").innerHTML=icon("check");notice("Đã sao chép đường dẫn");
      }catch{if(current===ticket)notice("Không thể sao chép đường dẫn.")}
    };
    $("closePreview").onclick=dismiss;
    expand.onclick=()=>expanded(!pane.classList.contains("docWide"));
    back.onclick=()=>{if(history.length)open(history.pop())};

    function clearSelection(){
      if(!preview)return;
      preview={path:preview.path,revision:preview.revision,mention:preview.mention};
      for(const row of lines.querySelectorAll(".chosen")){
        row.classList.remove("chosen");row.firstChild.setAttribute("aria-pressed","false");
      }
      $("lineHelp").textContent="Chọn số dòng đầu rồi dòng cuối";
      $("clearLines").hidden=true;$("useLines").textContent="Thêm cả file";
    }
    function selectLines(n,extend=false){
      if(!preview)return;
      if(!preview.anchor||(!extend&&preview.done)){preview.anchor=n;preview.done=false}
      else preview.done=true;
      preview.start=Math.min(n,preview.anchor);preview.end=Math.max(n,preview.anchor);
      for(const row of lines.children){
        const chosen=Number(row.dataset.line)>=preview.start&&Number(row.dataset.line)<=preview.end;
        row.classList.toggle("chosen",chosen);
        row.firstChild.setAttribute("aria-pressed",String(chosen));
      }
      $("lineHelp").textContent="Dòng "+preview.start+"–"+preview.end;
      $("clearLines").hidden=false;$("useLines").textContent="Thêm "+(preview.end-preview.start+1)+" dòng";
    }
    $("clearLines").onclick=clearSelection;
    $("useLines").onclick=()=>{
      if(!preview||!file?.attachable)return;
      const {path,start,end,revision}=preview;
      addFile(start?{path,start,end,revision}:path);
    };
    const run=$("docRun");
    function runnable(){
      return file?.kind==="html"&&!file.folder&&
        /^outputs\/agent-artifacts\/[a-z0-9][a-z0-9-]{0,79}\/[a-zA-Z0-9_.-]+\.html$/.test(file.path);
    }
    function artifactMode(active){
      run.hidden=!runnable();
      run.setAttribute("aria-pressed",String(active));
      if(!run.hidden)$("docInfo").textContent=active?"Đang chạy":"Artifact";
      if(!active&&view.querySelector(".docInteractive"))view.replaceChildren();
    }
    run.onclick=()=>{
      if(!runnable()||run.hidden||run.getAttribute("aria-pressed")==="true")return;
      artifactMode(true);
      $("docSource").setAttribute("aria-pressed","false");$("docRead").setAttribute("aria-pressed","false");
      view.hidden=false;actions.hidden=lines.hidden=true;
      view.replaceChildren(interactivePreview(file.text,file.path));
    };
    function code(){
      artifactMode(false);
      if(!lines.hidden)return;
      const {path,revision,text}=file;
      const {selection,mention}=entry;
      scroll=view.scrollTop;
      view.hidden=true;
      lines.hidden=false;
      $("docSource").setAttribute("aria-pressed","true");$("docRead").setAttribute("aria-pressed","false");
      if(lines.childElementCount){actions.hidden=!preview||!file.attachable;return}
      const source=text.replace(/\r\n?/g,"\n").split("\n");
      if(source.length>1&&!source.at(-1))source.pop();
      if(source.length>5000||text.length>160000){
        lines.append(make("pre","docRaw",text));
        return;
      }
      preview={path,revision,mention};
      clearSelection();
      actions.hidden=!file.attachable;
      const frag=document.createDocumentFragment();
      for(const [i,content] of source.entries()){
        const row=make("div","codeLine"),n=make(file.attachable?"button":"span","",i+1);
        row.dataset.line=i+1;
        if(file.attachable){
          n.title="Chọn dòng "+(i+1);n.setAttribute("aria-label",n.title);
          n.setAttribute("aria-pressed","false");n.onclick=e=>selectLines(i+1,e.shiftKey);
        }
        const snippet=make("code");
        window.chatMarkdown.highlight(snippet,content,path.split(".").at(-1));
        row.append(n,snippet);frag.append(row);
      }
      lines.replaceChildren(frag);lines.scrollTop=0;lines.scrollLeft=0;
      if(selection?.start&&(!selection.revision||selection.revision===revision)){
        if(selection.start>source.length){notice("Dòng này không còn trong file.");return}
        selectLines(selection.start);selectLines(Math.min(selection.end||selection.start,source.length),true);
        lines.children[selection.start-1].scrollIntoView({block:"center"});
      }
    }
    function read(){
      artifactMode(false);
      actions.hidden=lines.hidden=true;
      view.hidden=false;
      $("docSource").setAttribute("aria-pressed","false");$("docRead").setAttribute("aria-pressed","true");
      if(!view.firstChild){
        if(file.kind==="html")view.append(htmlPreview(file.text,file.path));
        else{
          const article=make("article","msgBody docMarkdown");
          if(file.text.split("\n",20001).length>20000){
            article.append(make("pre","docRaw",file.text));
            notice("Tài liệu quá nhiều dòng, đang hiển thị văn bản.");
          }else window.chatMarkdown.render(article,file.text,notice);
          if(!article.childNodes.length)article.textContent="Tệp này trống.";
          view.append(article);
        }
      }
      view.scrollTop=scroll;
    }
    $("docSource").onclick=code;
    $("docRead").onclick=()=>{if(lines.hidden&&!view.querySelector(".docInteractive"))return;read()};

    function scale(percent){
      zoom=Math.min(300,Math.max(50,percent));
      view.style.setProperty("--page-width",zoom+"%");
      $("pdfFit").textContent=zoom+"%";
      $("pdfLess").disabled=zoom===50;$("pdfMore").disabled=zoom===300;
      if(zoom<=100)view.scrollLeft=0;
    }
    function pdf(){
      const page=make("img","docPage");
      page.alt=file.path+" · Trang "+file.page+" / "+file.pages;
      page.src=file.image;
      view.append(page);
      $("pdfTools").hidden=false;
      $("pdfPage").value=file.page;$("pdfPages").textContent="/ "+file.pages;
      $("pdfPrev").disabled=file.page===1;$("pdfNext").disabled=file.page===file.pages;
      scale(entry.zoom||100);
    }
    function go(number){
      if(file?.kind!=="pdf")return;
      $("pdfPage").value=file.page;
      if(!Number.isInteger(number)||number<1||number>file.pages){notice("Nhập số từ 1 đến "+file.pages+".");return}
      if(number===file.page)return;
      // Resolve the exact same file from the workspace root on subsequent pages.
      open({request:{action:"document",path:file.path,page:number,width:1600,revision:file.revision},zoom},
        number>file.page?"pdfNext":"pdfPrev");
    }
    $("pdfPrev").onclick=()=>go(file.page-1);
    $("pdfNext").onclick=()=>go(file.page+1);
    $("pdfPage").onfocus=e=>e.target.select();
    $("pdfPage").onchange=e=>go(Number(e.target.value));
    $("pdfPage").onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();e.target.blur()}};
    $("pdfLess").onclick=()=>scale(zoom-25);
    $("pdfMore").onclick=()=>scale(zoom+25);
    $("pdfFit").onclick=()=>scale(100);
    pane.addEventListener("keydown",e=>{
      if(file?.kind!=="pdf"||e.target===$("pdfPage")||e.altKey||e.ctrlKey||e.metaKey)return;
      if(["ArrowRight","ArrowLeft"].includes(e.key)&&zoom<=100){
        e.preventDefault();
        const next=e.key==="ArrowRight"?1:-1;
        if(next>0?file.page<file.pages:file.page>1)go(file.page+next);
      }
    });

    async function open(target,focus){
      const s=session();
      if(!s)return;
      if(pane.hidden)restoreRail=dialog.classList.contains("withRail");
      reset();
      entry=target;
      const {request,selection}=entry,step=ticket,since=Date.now(),access=changeId;
      pane.hidden=false;prepare();paintGrant();
      $("chatPane").inert=mobile.matches||pane.classList.contains("docWide");
      heading(request.path);
      pane.setAttribute("aria-busy","true");
      view.append(make("p","docWait","Đang mở tệp…"));
      $("closePreview").focus({preventScroll:true});
      try{
        const data=await api(request);
        if(step!==ticket||s!==session())return;
        if(data.folder&&(changing||access!==changeId))throw new Error("Quyền xem thư mục đã thay đổi. Hãy mở lại tệp.");
        // Keep the existing @file policy, with a reader tab for supported source files.
        file=data;
        if(file.folder){
          grant(file,since);
          if(step!==ticket)return;
        }
        if(request.action==="preview"){
          const kind=/\.md$/i.test(data.path)?"markdown":/\.html?$/i.test(data.path)?"html":"code";
          file={...data,kind,attachable:true};
        }
        heading(file.path);
        view.replaceChildren();view.scrollTop=0;view.scrollLeft=0;
        view.dataset.kind=file.kind;
        scroll=target.scroll||0;
        if(file.kind==="pdf")pdf();
        else if(file.kind==="code")code();
        else{
          $("docInfo").textContent=file.kind==="html"?"HTML tĩnh":"Markdown";
          $("docTools").hidden=false;
          if(selection?.start||request.action==="preview"&&!target.reader)code();
          else read();
        }
        if(focus)($(focus).disabled?view:$(focus)).focus({preventScroll:true});
      }catch(e){
        if(step!==ticket||s!==session())return;
        file=null;view.hidden=false;lines.hidden=actions.hidden=$("docTools").hidden=$("pdfTools").hidden=true;
        if(request.action==="document"&&typeof e.folderChallenge?.folder==="string"&&e.folderChallenge.folder){
          if(e.folderChallenge.folder===granted)grant({},0);
          folderPrompt(target,e.folderChallenge);return;
        }
        const error=make("div","docError"),retry=make("button","","Mở lại");
        error.setAttribute("role","alert");
        retry.onclick=()=>{
          const {revision,...fresh}=request;
          if(revision)fresh.page=1;
          open({...target,request:fresh});
        };
        error.append(make("strong","","Chưa mở được tệp"),make("p","",e.message),retry);
        view.replaceChildren(error);
      }finally{if(step===ticket)pane.removeAttribute("aria-busy")}
    }

    dialog.addEventListener("click",event=>{
      const button=event.target.closest("button.md-local-file[data-local-file]");
      if(!button||!session())return;
      const {localFile:path,line,endLine,page}=button.dataset;
      const request={action:"document",path};
      if(view.contains(button)&&file?.kind==="markdown"){
        request.base=file.path;
        // Retain navigation state only. Drop file contents when leaving a preview.
        history.push({request:entry.request,mention:entry.mention,reader:true,scroll:view.scrollTop});
        if(history.length>24)history.shift();
      }else{
        history.length=0;opener=button;
        if(session().id)request.session=session().id;
      }
      if(/\.pdf$/i.test(path)){request.page=Number(page)||1;request.width=1600}
      open({request,selection:line?{start:Number(line),end:Number(endLine||line)}:null});
    });
    function source(path,selection,mention){
      history.length=0;opener=null;
      open({request:{action:"preview",path},selection,mention});
    }
    return {close,dismiss,source,get mention(){return preview?.mention}};
  }
  window.chatDocuments={init,htmlPreview,interactivePreview};
})();
