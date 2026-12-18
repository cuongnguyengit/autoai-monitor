"use strict";
(() => {
  const MiB=1024*1024, CHUNK=768*1024, TTL=2*60*60*1000;
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const size=n=>n<1024?n+" B":(n/(n<MiB?1024:MiB)).toLocaleString("vi-VN",{maximumFractionDigits:1})+(n<MiB?" KiB":" MiB");
  const total=items=>items.reduce((sum,f)=>sum+f.size,0);
  const extension=name=>name.split(".").pop().toLowerCase();
  const imageType=file=>{
    // Never use a document, SVG or an arbitrary user-supplied data URI as a preview.
    const ext=extension(file.name);
    const type=/^(?:jpe?g|png|webp|gif|heic|heif|avif|bmp)$/.test(ext)?ext:file.type?.toLowerCase().replace(/^image\//,"");
    return /^(?:jpe?g|png|webp|gif|heic|heif|avif|bmp)$/.test(type)?"image/"+(type==="jpg"?"jpeg":type):null;
  };
  async function base64(blob){
    const bytes=new Uint8Array(await blob.arrayBuffer()), parts=[];
    for(let i=0;i<bytes.length;i+=32768)parts.push(String.fromCharCode(...bytes.subarray(i,i+32768)));
    return btoa(parts.join(""));
  }

  // Files belong to a draft, not to the currently visible conversation. No token,
  // name, binary data or local preview is persisted by the browser.
  function uploader(api,changed,sleep=wait){
    const queue=[];
    let running=0;
    const drop=id=>{if(id)api({action:"uploadDrop",id}).catch(()=>{})};
    function release(items){
      for(const item of items||[]){
        if(item.cancelled)continue;
        item.cancelled=true;
        if(!item.submitted)drop(item.id);
      }
    }
    function returned(items){
      // A stopped/failed job releases its claim and restarts the server's idle timer.
      for(const item of items||[]){
        item.submitted=false;
        item.readyAt=Date.now();
      }
    }
    function update(item,state){
      if(item.cancelled)return;
      item.state=state;
      changed(item);
    }
    async function request(item,payload){
      for(let retry=0;!item.cancelled;retry++){
        try{return await api(payload)}
        catch(e){
          // A lost response can be replayed at the identical byte offset.
          if(e.known||retry>=2)throw e;
          await sleep(650*(retry+1));
        }
      }
    }
    async function run(item){
      try{
        update(item,"uploading");
        const {id}=await api({action:"uploadStart",name:item.name,size:item.size});
        if(typeof id!=="string"||!id)throw Error("Máy nguồn chưa tạo được tệp tạm.");
        if(item.cancelled){drop(id);return}
        item.id=id;
        while(item.offset<item.size&&!item.cancelled){
          const offset=item.offset,end=Math.min(offset+CHUNK,item.size);
          const data=await base64(item.file.slice(offset,end));
          const result=await request(item,{action:"uploadChunk",id,offset,data});
          if(item.cancelled)return;
          if(result?.offset!==end)throw Error("Máy nguồn chưa xác nhận đủ dữ liệu.");
          item.offset=end;
          update(item,end===item.size?"preparing":"uploading");
        }
        for(let n=0;!item.cancelled&&n<100;n++){
          if(n)await sleep(Math.min(800+n*100,3000));
          const result=await request(item,{action:"uploadStatus",id});
          if(item.cancelled)return;
          if(result?.state==="ready"){
            item.note=String(result.note||"").slice(0,500);
            item.readyAt=Date.now();
            update(item,"ready");
            return;
          }
          if(result?.state!=="preparing")throw Error("Máy nguồn không đọc được tệp.");
        }
        if(!item.cancelled)throw Error("Xử lý tệp quá lâu. Hãy thử lại.");
      }catch(error){
        if(item.cancelled)return;
        drop(item.id);item.id=null;
        item.note=String(error.message||"Không tải được tệp.").slice(0,500);
        update(item,"error");
      }
    }
    function drain(){
      while(running<2&&queue.length){
        const item=queue.shift();
        if(item.cancelled)continue;
        ++running;
        run(item).finally(()=>{--running;drain()});
      }
    }
    function retry(item){
      if(item.cancelled||item.state!=="error")return;
      Object.assign(item,{offset:0,id:null,note:"",submitted:false});
      update(item,"waiting");
      queue.push(item);drain();
    }
    function add(items,files){
      const errors=new Set();
      for(const file of files){
        if(items.length>=8){errors.add("Tối đa 8 tệp từ thiết bị.");break}
        if(!file.size){errors.add("Hãy chọn tệp có dữ liệu, không chọn thư mục.");continue}
        if(file.size>25*MiB){errors.add("Mỗi tệp tối đa 25 MiB.");continue}
        if(total(items)+file.size>40*MiB){errors.add("Tổng dung lượng mỗi tin tối đa 40 MiB.");continue}
        // Some mobile clipboards provide a MIME type but no filename extension.
        const type=imageType(file);
        const name=type&&!file.name.includes(".")?(file.name||"Ảnh")+"."+type.slice(6):file.name||"Tệp";
        const item={file,name,size:file.size,state:"waiting",offset:0,note:""};
        items.push(item);queue.push(item);
      }
      drain();
      return [...errors].join(" ");
    }
    function valid(items){
      for(const item of items){
        if(item.state==="ready"&&Date.now()-item.readyAt>=TTL){
          item.note="Đã hết hạn. Tải lại để gửi.";
          item.id=null;
          update(item,"error");
        }
      }
      return items.every(item=>item.state==="ready"&&item.id&&!item.cancelled);
    }
    // A machine restart can invalidate a handle before its normal expiry.
    // After a rejected send, recheck each one without replaying the message.
    async function recheck(items){
      for(const item of items){
        if(item.cancelled||item.state!=="ready")continue;
        update(item,"checking");
        try{
          const result=await api({action:"uploadStatus",id:item.id});
          if(result.state==="ready")item.readyAt=Date.now();
          update(item,"ready");
        }catch(e){
          if(!e.known){update(item,"ready");continue}
          item.id=null;item.note=e.message||"Hãy tải lại tệp.";
          update(item,"error");
        }
      }
    }
    return {add,release,retry,valid,recheck,returned};
  }

  function init({api,session,paint,project,closePicker,make,button}){
    const dialog=$("agentChat"),picker=$("attachmentPicker"),preview=$("attachmentPreview"),
      trigger=$("attachCode"),tray=$("uploadList"),notice=$("uploadNotice"),dropzone=$("dropFiles"),
      view=$("uploadView"),box=$("chatText"),pane=$("chatPane");
    const cards=new WeakMap();
    let selected,depth=0;
    const manager=uploader(api,item=>{
      const s=session();
      if(s?.uploads.includes(item)){
        const card=cards.get(item);
        if(card)updateCard(item,card);
        if(["ready","error","preparing"].includes(item.state))$("uploadLive").textContent=item.name+" · "+status(item);
        if(selected===item)details(item);
        if(item.state!=="uploading"||!item.offset)paint(s);
      }
    });
    function usable(){
      const s=session();
      return dialog.open&&s?.canUpload&&!box.disabled&&!s.confirming&&!pane.inert;
    }
    function note(value=""){
      notice.hidden=!value;
      notice.firstElementChild.textContent=value;
    }
    notice.lastElementChild.onclick=()=>note();
    function dismiss(){
      depth=0;dropzone.hidden=true;note();
      if(preview.open)preview.close();
      if(picker.open)picker.close();
      selected=null;view.replaceChildren();$("uploadLive").textContent="";
      tray.replaceChildren();
      for(const input of [$("deviceFiles"),$("devicePhotos"),$("deviceCamera")]){
        input.value="";input.onchange=input.oncancel=null;
      }
    }
    function add(files){
      if(!usable()||!files.length)return;
      const s=session();
      closePicker();
      const count=s.uploads.length;
      const error=manager.add(s.uploads,files);
      note(error?"Một số tệp chưa được thêm. "+error:"");
      render(s);paint(s);
      if(s.uploads.length>count){
        const chip=tray.children[count];
        if(chip&&tray.scrollWidth>tray.clientWidth)
          tray.scrollLeft+=chip.getBoundingClientRect().left-tray.getBoundingClientRect().left;
      }
      if(matchMedia("(pointer:fine)").matches)box.focus({preventScroll:true});
    }
    function open(){
      if(!session()?.canUpload){project();return}
      if(!usable())return;
      closePicker();
      const anchor=trigger.getBoundingClientRect();
      picker.style.setProperty("--up-x",Math.round(anchor.left)+"px");
      picker.style.setProperty("--up-y",Math.round(window.innerHeight-anchor.top+6)+"px");
      trigger.setAttribute("aria-expanded","true");
      if(matchMedia("(pointer:coarse)").matches)trigger.focus({preventScroll:true});
      picker.showModal();
    }
    for(const sheet of [picker,preview]){
      sheet.onkeydown=e=>e.stopPropagation();
      sheet.onclick=e=>{
        if(e.target!==sheet)return;
        const r=sheet.getBoundingClientRect();
        if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)sheet.close();
      };
      sheet.querySelector(".upHead button").onclick=()=>sheet.close();
    }
    picker.onclose=()=>{if($("filePicker").hidden)trigger.setAttribute("aria-expanded","false")};
    preview.onclose=()=>{if(!preview.open){selected=null;view.replaceChildren()}};
    $("chooseProject").onclick=()=>{picker.close();project()};
    for(const suffix of ["Files","Photos","Camera"]){
      const input=$("device"+suffix);
      $("choose"+(suffix==="Files"?"Device":suffix)).onclick=()=>{
        picker.close();
        const owner=session();
        input.value="";
        input.onchange=()=>{
          const files=Array.from(input.files||[]);input.value="";input.onchange=null;
          if(owner===session())add(files);
        };
        input.oncancel=()=>{input.onchange=null};
        input.click();
      };
    }
    const isFiles=e=>Array.from(e.dataTransfer?.types||[]).includes("Files");
    dialog.addEventListener("dragenter",e=>{
      if(!isFiles(e))return;
      e.preventDefault();++depth;
      dropzone.hidden=!usable();
    });
    dialog.addEventListener("dragover",e=>{
      if(!isFiles(e))return;
      e.preventDefault();e.dataTransfer.dropEffect=usable()?"copy":"none";
    });
    dialog.addEventListener("dragleave",()=>{
      depth=Math.max(0,depth-1);
      if(!depth)dropzone.hidden=true;
    });
    dialog.addEventListener("drop",e=>{
      depth=0;dropzone.hidden=true;
      if(!isFiles(e)&&!e.dataTransfer?.files?.length)return;
      e.preventDefault();
      if(usable())add([...e.dataTransfer.files]);
    });
    dialog.addEventListener("paste",e=>{
      if(e.target!==box&&e.target.closest("input,textarea,[contenteditable],dialog[open]:not(#agentChat)"))return;
      let files=Array.from(e.clipboardData?.files||[]).filter(file=>!!imageType(file));
      if(!files.length)files=Array.from(e.clipboardData?.items||[])
        .filter(item=>item.kind==="file"&&item.type.startsWith("image/"))
        .map(item=>item.getAsFile()).filter(file=>file&&!!imageType(file));
      if(!files.length||!usable())return;
      e.preventDefault();add(files);
    });
    const status=item=>{
      switch(item.state){
        case "waiting":return "Chờ tải";
        case "uploading":return "Đang tải "+Math.floor(100*item.offset/item.size)+"%";
        case "preparing":return "Đang xử lý…";
        case "checking":return "Đang kiểm tra…";
        case "ready":return item.note||"Sẵn sàng";
        case "error":return item.note;
        default:return item.note||"Đã gửi";
      }
    };
    function details(item){
      $("uploadDetails").textContent=size(item.size)+" · "+status(item);
    }
    async function show(item){
      selected=item;
      $("attachmentName").textContent=item.name;
      view.replaceChildren();
      details(item);
      preview.showModal();
      if(!item.file)return;
      const file=item.file,type=imageType(file);
      view.textContent="Đang mở bản xem…";
      try{
        if(type){
          const img=make("img");img.alt=item.name;
          const data=await new Promise((resolve,reject)=>{
            const reader=new FileReader();
            reader.onload=()=>resolve(reader.result);reader.onerror=reject;
            reader.readAsDataURL(file.slice(0,file.size,type));
          });
          if(selected!==item)return;
          img.src=data;
          await img.decode();
          if(selected===item)view.replaceChildren(img);
        }else if(/^(txt|md|mdx|csv|tsv|log|xml|jsonl?|ya?ml|toml|ini|html?|css|sql|py|[cm]?[jt]sx?|go|java|rs|cs|cpp|c|h|sh|ps1)$/.test(extension(item.name))||file.type.startsWith("text/")){
          const text=await file.slice(0,16*1024).text();
          if(selected===item)view.replaceChildren(make("pre","",text+(file.size>16384?"\n… (bản xem rút gọn)":"")));
        }else view.textContent="Chưa có bản xem trên thiết bị cho định dạng này.";
      }catch{if(selected===item)view.textContent="Thiết bị không mở được bản xem này."}
    }
    function updateCard(item,card){
      card.root.dataset.state=item.state;
      const text=status(item);
      card.info.textContent=size(item.size)+" · "+text;
      card.open.title=item.name+"\n"+text;
      card.retry.hidden=item.state!=="error";
      card.remove.disabled=card.retry.disabled=!!session()?.pending;
      card.root.style.setProperty("--up-progress",Math.round(100*item.offset/item.size)+"%");
    }
    function fileButton(item){
      const b=make("button","upInfo");
      const badge=make("span","upPicture");
      badge.innerHTML=icon(imageType(item.file||item)?"photos":"file",18);
      const label=make("span","upLabel"),name=make("b","",item.name),detail=make("small");
      name.dir="auto";label.append(name,detail);b.append(badge,label);
      b.onclick=()=>show(item);
      return {open:b,info:detail,badge};
    }
    function createCard(item){
      const card=fileButton(item),root=make("div","uploadChip");
      root.setAttribute("role","listitem");
      const retry=button("refresh","Tải lại "+item.name,()=>{if(usable())manager.retry(item)});
      const remove=button("close","Bỏ "+item.name,()=>{
        const s=session();
        if(!s||s.pending||s.unconfirmed||s.confirming||!s.uploads.includes(item))return;
        s.uploads=s.uploads.filter(f=>f!==item);
        manager.release([item]);note();render(s);paint(s);
        trigger.focus({preventScroll:true});
      });
      retry.classList.add("upRetry");
      root.append(card.open,retry,remove);
      Object.assign(card,{root,retry,remove});cards.set(item,card);
      if(imageType(item.file)&&window.createImageBitmap){
        createImageBitmap(item.file,{resizeWidth:92,resizeQuality:"medium"}).then(bitmap=>{
          try{
            if(item.cancelled||!bitmap.width||!bitmap.height)return;
            const canvas=make("canvas");canvas.width=canvas.height=92;
            const edge=Math.min(bitmap.width,bitmap.height);
            canvas.getContext("2d").drawImage(bitmap,(bitmap.width-edge)/2,(bitmap.height-edge)/2,edge,edge,0,0,92,92);
            card.badge.replaceChildren(canvas);
          }finally{bitmap.close()}
        }).catch(()=>{}); // The generic image icon remains for formats this browser cannot decode.
      }
      return card;
    }
    function render(s){
      const nodes=s.uploads.map(item=>{
        const card=cards.get(item)||createCard(item);
        updateCard(item,card);
        return card.root;
      });
      if(nodes.length!==tray.children.length||nodes.some((node,i)=>tray.children[i]!==node))tray.replaceChildren(...nodes);
    }
    function badges(items){
      const row=make("div","sentUploads");
      for(const item of items.slice(0,8)){
        const {open,info}=fileButton(item);
        open.title=item.name;
        info.textContent=size(item.size)+(item.note?" · "+item.note:"");
        row.append(open);
      }
      return row;
    }
    function sync(s,locked){
      if(locked)dropzone.hidden=true;
      trigger.setAttribute("aria-haspopup",s.canUpload?"dialog":"listbox");
      trigger.title=s.canUpload?"Thêm tệp, ảnh hoặc mã nguồn":"Thêm tệp trong dự án (@)";
      trigger.setAttribute("aria-label",trigger.title);
      for(const item of s.uploads){
        const card=cards.get(item);
        if(card){
          card.remove.disabled=!!(s.pending||s.unconfirmed||s.confirming);
          card.retry.disabled=!!locked;
        }
      }
    }
    return {open,render,sync,dismiss,badges,release:manager.release,valid:manager.valid,recheck:manager.recheck,
      returned:manager.returned};
  }

  window.chatAttachments={init,uploader};
})();
