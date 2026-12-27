"use strict";
(() => {
  // Choices live only in this chat dialog. A queued message gets its own copy.
  const choices = new Map(), catalogs = new Map(), cards = new Map();
  const byId = id => document.getElementById(id);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };
  function button(cls, text, onClick) {
    const b = el("button", cls, text);
    b.type = "button";
    b.onclick = onClick;
    return b;
  }
  const paths = {
    down: "m5 9 7 7 7-7",
    close: "M6 6l12 12M6 18 18 6",
    read: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
    plan: "M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1",
    ask: "M12 22C3 18 4 10 4 5l8-3 8 3c0 5 1 13-8 17Zm-4-10 3 3 5-6",
    edit: "m4 16 12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1 1-5Zm10-10 4 4",
    full: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3",
    unlocked: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0M12 14v3",
    question: "M21 11a9 9 0 0 1-9 9H3l1.6-4A9 9 0 1 1 21 11Zm-12-2a3 3 0 1 1 4 3l-1 1m0 3h.01",
    check: "m5 12 4 4 10-10"
  };
  function icon(name) {
    const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
    const path = document.createElementNS(ns, "path");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    path.setAttribute("d", paths[name]);
    svg.append(path);
    return svg;
  }

  const modes = {read: "Chỉ đọc", plan: "Lập kế hoạch", ask: "Hỏi trước", edit: "Cho sửa", full: "Toàn quyền"};
  const efforts = {none: "Tắt", minimal: "Tối thiểu", low: "Thấp", medium: "Vừa",
    high: "Cao", xhigh: "Rất cao", max: "Tối đa"};
  const effortLabel = value => Object.hasOwn(efforts, value) ? efforts[value] : value;
  const engineName = engine => engine === "claude" ? "Claude Code" : "Codex";
  const key = s => s.engine + "/" + (s.id || "draft");
  const defaults = s => ({model: "", effort: "", permission: s?.fullAccessDefault ? "full" : "read"});
  let api, warn, schedule, changed, host, sheet, modelButton, permissionButton, active, activeKey, activePolicy, menu, serial = 0;
  let until=0, statusTicket=0, countdown, once=false, onceKey=null, configured, locking=false;
  const remaining=()=>Math.max(0,Math.ceil((until-Date.now())/1000));
  const usable=s=>!!s&&remaining()>0&&!locking&&(!once||onceKey===key(s));
  const target=s=>({provider:s.engine,id:s.id||null});

  const otpPlatform="Để cài OTP, hãy chạy Monitor trên Windows hoặc Linux.";
  const otpLocal=()=>["127.0.0.1","localhost"].includes(location.hostname);

  function otpEntries() {
    const create=byId("newChat"),find=byId("chatFind");
    for(const [id,anchor] of [["monitorOtp",create],["chatOtp",find]]){
      if(!anchor)continue;
      const entry=button("otpEntry","",()=>enrollment());
      entry.id=id;
      entry.title="Thiết lập OTP cho dự án này";
      entry.setAttribute("aria-label",entry.title);
      entry.setAttribute("aria-haspopup","dialog");
      const label=el("span");
      label.append(el("span","otpEntryLong","Thiết lập "),"OTP");
      entry.append(icon("full"),label);
      if(anchor===create){
        const sync=()=>{entry.hidden=create.hidden};
        new MutationObserver(sync).observe(create,{attributes:true,attributeFilter:["hidden"]});
        sync();
        create.after(entry);
      }else find.before(entry);
    }
  }

  // The browser gets only status. The QR, secret and first code stay in the local wizard.
  function enrollment(onDone) {
    const dialog=el("dialog","otpGuide"),title=el("h2","","Thiết lập OTP");
    title.id="otpGuideTitle";
    dialog.setAttribute("aria-labelledby",title.id);
    const note=el("p","otpGuideStatus");
    note.setAttribute("role","status");
    const actions=el("div","otpGuideActions");
    const dismiss=button("","Đóng",()=>dialog.close());
    const launch=button("otpGuidePrimary","Mở cửa sổ thiết lập",()=>update(true));
    const retry=button("","Kiểm tra lại",()=>update(false));
    actions.append(dismiss,retry,launch);
    const help=el("p","","OTP xác nhận quyền truy cập cho riêng dự án này.");
    dialog.append(title,help,note,actions);
    let timer,waitingUntil=0,confirmed=false,defaultFull=false;
    dialog.onkeydown=e=>e.stopPropagation();
    dialog.onclose=()=>{
      clearTimeout(timer);
      dialog.remove();
      if(confirmed)onDone?.();
    };
    document.body.append(dialog);
    launch.hidden=retry.hidden=true;
    dialog.showModal();
    update(false);

    async function update(start) {
      clearTimeout(timer);
      launch.disabled=retry.disabled=true;
      if(start||!waitingUntil)note.textContent=start?"Đang mở cửa sổ trên máy này…":"Đang kiểm tra OTP…";
      try{
        const result=await api({action:start?"setupOtp":"otpStatus"});
        if(!dialog.open)return;
        if(!start)defaultFull=result.fullAccessDefault===true;
        help.textContent=defaultFull
          ?"OTP dùng để mở thư mục bị giới hạn trong trình xem tệp. Toàn quyền của Agent đã được bật mặc định."
          :"OTP xác nhận quyền truy cập cho riêng dự án này. Cài OTP không tự bật Toàn quyền.";
        if(result.configured){
          confirmed=true;
          title.textContent="Đã thiết lập OTP";
          note.textContent=defaultFull
            ?"Khi mở tệp bị giới hạn, chọn thời hạn và nhập mã mới từ ứng dụng xác thực."
            :"Khi cần, chọn Toàn quyền trong thanh soạn tin. Chọn thời hạn và nhập mã mới từ ứng dụng xác thực.";
          launch.hidden=retry.hidden=true;
        }else if(!start&&!result.available){
          note.textContent=otpPlatform;
          launch.hidden=retry.hidden=true;
        }else if(!otpLocal()){
          note.textContent="Hãy mở Monitor trên máy đang chạy Chat để thiết lập OTP.";
          launch.hidden=true;
          retry.hidden=false;
        }else{
          if(start&&!result.opened)throw Error("Chưa mở được cửa sổ thiết lập OTP.");
          if(start)waitingUntil=Date.now()+300000;
          const waiting=waitingUntil>Date.now();
          launch.hidden=false;
          retry.hidden=!waiting;
          launch.textContent=waiting?"Mở lại cửa sổ":"Mở cửa sổ thiết lập";
          note.textContent=waiting
            ?"Trong cửa sổ AutoAI Monitor, bấm Tạo mã QR. Quét bằng ứng dụng xác thực rồi nhập 6 số trong cửa sổ đó."
            :waitingUntil?"Đã hết 5 phút thiết lập. Mở lại cửa sổ để tạo mã mới."
            :"Chuẩn bị ứng dụng xác thực trên điện thoại. Mã QR chỉ hiển thị trong cửa sổ riêng trên máy này.";
          if(waiting)timer=setTimeout(()=>update(false),2500);
        }
      }catch(error){
        if(!dialog.open)return;
        waitingUntil=0;
        note.textContent=error.message;
        retry.hidden=false;
      }finally{launch.disabled=retry.disabled=false}
    }
  }

  function timeLeft(){
    const seconds=remaining(),minutes=Math.ceil(seconds/60),hours=Math.floor(minutes/60);
    if(once)return Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0");
    return hours ? hours+" giờ"+(minutes%60?" "+minutes%60+" phút":"") : minutes+" phút";
  }
  function renderUnlock(){
    clearTimeout(countdown);
    const bar=byId("chatUnlock"),seconds=remaining();
    bar.hidden=!seconds;
    const label=once?(usable(active)?"Một lượt":"Một lượt ở phiên khác"):"Đã xác thực";
    byId("unlockRemaining").textContent=seconds?label+" · còn "+timeLeft():"";
    if(!seconds)return;
    countdown=setTimeout(()=>{
      if(remaining())renderUnlock();
      else setUnlock(0);
    },Math.min(once?1000:30000,seconds*1000));
  }
  function setUnlock(seconds,single=false,boundKey=null){
    ++statusTicket;
    const wasOpen=!!until;
    once=single&&seconds>0;
    onceKey=once?boundKey:null;
    until=Number.isInteger(seconds)&&seconds>0&&seconds<=(once?300:28800)?Date.now()+seconds*1000:0;
    renderUnlock();
    if(wasOpen&&!usable(active)){
      if(menu?.value?.permission==="full"&&!menu.otp)close();
      disarm(active);
      if(active)paint(active,!!(active.rid||active.pending));
    }
  }
  async function refreshUnlock(s=active){
    const ticket=++statusTicket,k=s&&key(s);
    const status=await api({action:"otpStatus",...(s?.engine?target(s):{})});
    if(ticket===statusTicket){
      configured=status.configured;
      setUnlock(configured?status.unlockSeconds:0,status.unlockOnce===true,status.unlockMatches===true?k:null);
    }
    return status;
  }
  function checkUnlock(){
    if(host.open&&active?.capable&&!active.fullAccessDefault&&!locking&&!menu?.verifying)refreshUnlock().catch(()=>{});
  }
  async function lockNow(){
    if(locking)return;
    const control=byId("revokeUnlock");
    locking=control.disabled=true;
    ++statusTicket;
    disarm(active);
    if(active)paint(active,!!(active.rid||active.pending));
    try{
      const result=await api({action:"revokeUnlock"});
      if(result.unlockSeconds!==0)throw Error();
      setUnlock(0);
    }catch{
      warn("Chưa khóa được quyền trên máy nguồn. Kiểm tra kết nối rồi bấm Khóa ngay lần nữa.",false);
    }finally{locking=control.disabled=false}
  }

  function selection(s) {
    return s?.capable === true ? {...defaults(s), ...choices.get(key(s))} : defaults();
  }

  const touch = () => navigator.maxTouchPoints > 0 || matchMedia("(pointer: coarse)").matches;

  function holdUntilClick(event) {
    // A WebKit tap blurs the field before click. Keep the buttons from moving
    // out from under the finger when the keyboard layout collapses.
    if(touch()&&document.activeElement?.matches(".otpDigits,.cc-answer"))event.preventDefault();
  }

  // Keep the document and the chat transcript stationary while a panel shrinks.
  function reveal(panel, field) {
    const box=panel.getBoundingClientRect(),target=field.getBoundingClientRect();
    if(target.top<box.top)panel.scrollTop+=target.top-box.top-4;
    else if(target.bottom>box.bottom)
      panel.scrollTop+=Math.min(target.top-box.top,target.bottom-box.bottom+4);
  }

  function showSheet(shell, header, caption, body, footer) {
    const scroll = el("div", "cc-scroll");
    scroll.append(header, caption, body);
    shell.append(scroll, footer);
    sheet.replaceChildren(shell);
    // Safari doesn't always focus tapped buttons. Otherwise dialog.close()
    // restores the composer and brings the keyboard back after a tap.
    if (touch() && document.activeElement?.matches("textarea,input,[contenteditable=true]"))
      menu.trigger.focus({preventScroll:true});
    if(!sheet.open)sheet.showModal();
    place();
  }

  function close() {
    if (!menu) return false;
    const {trigger, finish} = menu;
    trigger?.setAttribute("aria-expanded", "false");
    menu = null;
    sheet.close();
    sheet.replaceChildren();
    finish?.(null);
    return true;
  }

  function disarm(s) {
    if(!s)return;
    const value=choices.get(key(s));
    if(value?.permission==="full")choices.set(key(s),{...value,permission:"read"});
  }

  // This sheet only establishes the browser grant. No draft, attachment or
  // message is sent. Even the first turn must use the server's HttpOnly cookie.
  function openUnlock(previous) {
    const s=previous.session, selectedKey=key(s);
    if(menu!==previous||s!==active||!host.open||s.rid||s.queued||locking)return;
    const shell=el("div","cc-shell"),head=el("div","cc-bar"),body=el("div","cc-body otpBody");
    const title=el("h3","","Mở Toàn quyền");title.id="cc-title";
    const dismiss=button("cc-x","",close);
    dismiss.setAttribute("aria-label","Hủy");dismiss.append(icon("close"));head.append(title,dismiss);
    const code=el("input","otpDigits");
    code.id="turnOtp";code.type="password";code.inputMode="numeric";code.autocomplete="one-time-code";
    code.enterKeyHint="done";code.pattern="[0-9]{6}";
    code.placeholder="Nhập 6 số";code.maxLength=6;code.setAttribute("aria-label","Mã OTP 6 số");
    const caption=el("span","cc-caption",engineName(s.engine)+" · "+(s.title||"Phiên mới"));
    const warning=el("p","otpWarning","Agent có thể chạy lệnh, truy cập mạng và sửa hoặc xóa tệp ngoài dự án mà không hỏi lại.");
    const note=el("p","cc-note");
    const duration=el("fieldset","cc-efforts otpDuration");
    duration.append(el("legend","","Thời hạn xác thực"));
    const actions=el("div","cc-actions"),submitButton=button("cc-primary otpSend","",submit);
    duration.onmousedown=actions.onmousedown=holdUntilClick;
    const cancel=button("cc-secondary","Hủy",close);
    let hours=4, ready=false, setupTimer, setupUntil=0, setupRequest=0;
    function choose(n){
      hours=n;
      submitButton.textContent=n?"Mở "+n+" giờ":"Mở một lượt";
      note.textContent=(n?"Dùng cho workspace này trên trình duyệt hiện tại.":
        "Chỉ dùng cho phiên này, trong vòng 5 phút.")+
        (s.engine==="codex"?" Codex dùng nhánh tạm, không lưu vào phiên gốc.":"");
      if(code.isConnected&&touch())code.focus({preventScroll:true});
    }
    for(const n of [0,4,6,8])duration.append(radio("duration",n,hours,n?n+" giờ":"Một lượt",choose));
    choose(hours);
    const label=el("label","otpLabel","Mã OTP");label.htmlFor=code.id;
    const count=el("span","otpCount");
    count.id="otpCount";count.setAttribute("role","status");label.append(count);
    const field=el("div","otpField"),footer=el("div","otpFooter");
    const error=el("p","otpError");error.id="otpError";error.setAttribute("role","alert");
    code.setAttribute("aria-describedby","otpCount otpError");
    const setup=el("div","otpSetup");
    field.append(label,code,error);footer.append(field,actions);
    body.append(warning,duration,note,setup);
    actions.append(cancel,submitButton);
    s.confirming=true;
    const m=menu={trigger:permissionButton,session:s,otp:true,finish:()=>{
      clearTimeout(setupTimer);
      code.value="";s.confirming=false;schedule(s);
    }};
    const current=()=>menu===m&&s===active&&selectedKey===activeKey&&host.open;
    function sync(){
      const left=6-code.value.length;
      count.textContent=m.verifying?"Đang xác thực…":!ready?"Đang kiểm tra…":
        left===6?"Chưa nhập mã":left?"Còn "+left+" số":"Đã đủ 6 số";
      submitButton.disabled=!ready||!!left||m.verifying;
      duration.disabled=cancel.disabled=dismiss.disabled=code.readOnly=!!m.verifying;
    }
    function form(show){
      field.hidden=duration.hidden=note.hidden=submitButton.hidden=!show;
      setup.hidden=show;
      sync();place();
    }
    async function check(){
      clearTimeout(setupTimer);
      const request=++setupRequest;
      ready=false;
      try{
        const status=await refreshUnlock(s);
        if(!current()||request!==setupRequest)return;
        if(status.configured){
          ready=true;
          form(true);
          if(!touch())code.focus({preventScroll:true});
          return;
        }
        code.value="";
        const local=otpLocal();
        if(status.available&&local&&setupUntil>Date.now()){
          setupTimer=setTimeout(check,2500);
          return;
        }
        const info=el("p","cc-note",!status.available?otpPlatform:local?
          "Dùng ứng dụng xác thực trên điện thoại để quét mã QR trên máy này.":
          "Mở Monitor trên máy chạy Chat rồi chọn Thiết lập OTP.");
        setup.replaceChildren(info);
        if(status.available&&local)setup.append(button("cc-secondary","Thiết lập OTP",async()=>{
          const attempt=++setupRequest;
          try{
            clearTimeout(setupTimer);
            const result=await api({action:"setupOtp"});
            if(!current()||attempt!==setupRequest)return;
            if(result.configured)return check();
            if(!result.opened)throw Error("Chưa mở được cửa sổ thiết lập OTP.");
            setupUntil=Date.now()+300000;
            info.textContent="Trong cửa sổ AutoAI Monitor, bấm Tạo mã QR. Quét mã rồi nhập 6 số vào cửa sổ đó.";
            setupTimer=setTimeout(check,2500);
          }catch(e){
            if(!current()||attempt!==setupRequest)return;
            setupUntil=0;info.textContent=e.message;
          }
        }));
        setup.append(button("cc-secondary","Kiểm tra lại",check));
        form(false);
      }catch(e){
        if(!current()||request!==setupRequest)return;
        setupUntil=0;
        code.value="";
        setup.replaceChildren(el("p","cc-note",e.message),button("cc-secondary","Thử lại",check));
        form(false);
      }
    }
    async function submit(){
      if(!current()||!ready||m.verifying||locking||s.queued||s.rid||!/^\d{6}$/.test(code.value))return;
      m.verifying=true;
      ++statusTicket;
      const pending=api({action:"unlockFull",...target(s),otp:code.value,unlockHours:hours});
      code.value="";error.textContent="";sync();
      try{
        const result=await pending;
        if(!current()){checkUnlock();return}
        if(result.unlockOnce!==(hours===0)||!Number.isInteger(result.unlockSeconds)||
            result.unlockSeconds<=0||result.unlockSeconds>(hours?hours*3600:300))
          throw Error("Máy nguồn chưa xác nhận thời hạn. Hãy kiểm tra lại.");
        // A network response alone does not prove Safari accepted the cookie.
        const status=await refreshUnlock(s);
        if(!current())return;
        if(!usable(s)||once!==(hours===0)||status.unlockSeconds>result.unlockSeconds)
          throw Error("Trình duyệt chưa giữ được phiên xác thực. Kiểm tra cookie rồi thử lại.");
        choices.set(selectedKey,{...selection(s),permission:"full"});
        m.verifying=false;close();paint(s,false);
      }catch(e){
        if(!current())return;
        m.verifying=false;
        error.textContent=e.message;
        code.setAttribute("aria-invalid","true");
        sync();place();code.focus({preventScroll:true});
        if(!e.known)checkUnlock();
      }
    }
    code.oninput=()=>{
      code.value=code.value.replace(/[^0-9]/g,"");
      error.textContent="";code.removeAttribute("aria-invalid");sync();
    };
    code.onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing){e.preventDefault();submit()}};
    setup.append(el("p","cc-note","Đang kiểm tra OTP…"));
    form(configured!==false);
    showSheet(shell,head,caption,body,footer);
    // Keep focus in the tap handler. iOS won't summon a keypad after an await.
    if(!field.hidden)code.focus({preventScroll:true});
    check();
  }

  function authorization(s){
    if(s!==active||menu||!host.open||s.rid||s.queued||locking)return null;
    // The source chooses this policy. Never send the flag back as a credential.
    if(s.fullAccessDefault)return {};
    if(usable(s))return {useUnlock:true};
    disarm(s);
    warn("Quyền đã hết hạn. Chọn lại Toàn quyền để mở khóa trước khi gửi.",false);
    return null;
  }

  function fullResult(){
    if(once)setUnlock(0);
  }

  function place() {
    if (!menu || !sheet.open) return;
    const r = host.getBoundingClientRect(), t = menu.trigger.getBoundingClientRect();
    const mobile = r.width <= 820 || (r.width <= 1024 && touch());
    sheet.classList.toggle("cc-bottom",mobile);
    sheet.classList.toggle("cc-short",r.height <= 340);
    const x = menu.trigger === modelButton ? t.left : t.right - sheet.offsetWidth;
    sheet.style.left = (mobile ? r.left : Math.max(r.left + 10, Math.min(x, r.right - sheet.offsetWidth - 10))) + "px";
    // The host publishes both values as the visual viewport pans on iOS.
    // A top-only change won't fire ResizeObserver.
    sheet.style.top = mobile
      ? "calc(var(--top, 0px) + var(--screen, 100dvh) - "+sheet.offsetHeight+"px)"
      : Math.max(r.top + 10, Math.min(t.top - sheet.offsetHeight - 7, r.bottom - sheet.offsetHeight - 10))+"px";
  }

  function init(handlers) {
    ({api, warn, schedule, changed} = handlers);
    if (host) return;
    host = byId("agentChat");
    otpEntries();
    byId("revokeUnlock").onclick=lockNow;
    document.addEventListener("visibilitychange",()=>{if(!document.hidden)checkUnlock()});
    sheet = el("dialog", "cc-sheet");
    sheet.id = "chatSettings";
    sheet.setAttribute("aria-labelledby", "cc-title");
    sheet.oncancel = e => { e.preventDefault(); e.stopPropagation(); if(!menu?.verifying)close(); };
    sheet.onclick = e => { if (e.target === sheet&&!menu?.verifying) close(); };
    sheet.onkeydown = e => e.stopPropagation();
    host.append(sheet);
    const makeTrigger = id => {
      const b = button("cc-trigger", "", () => open(b));
      b.id = id;
      b.setAttribute("aria-haspopup", "dialog");
      b.setAttribute("aria-controls", sheet.id);
      b.setAttribute("aria-expanded", "false");
      byId(id).replaceWith(b);
      return b;
    };
    modelButton = makeTrigger("chatModel");
    permissionButton = makeTrigger("chatPermission");
    const observer = new ResizeObserver(place);
    observer.observe(sheet);
    observer.observe(host);
    host.addEventListener("chatviewport", () => {
      place();
      const answer=host.querySelector(".cc-answer:focus");
      if(answer)reveal(answer.closest(".cc-details"),answer);
    });
  }

  function paint(s, busy) {
    const k = key(s);
    if (s !== active || k !== activeKey || s.fullAccessDefault !== activePolicy) {
      const promoted=s===active&&s.id&&activeKey===s.engine+"/draft";
      if(activeKey&&activePolicy===false&&choices.get(activeKey)?.permission==="full"&&!(promoted&&remaining()))
        choices.set(activeKey,{...choices.get(activeKey),permission:"read"});
      close();
      // The same new draft receives its real session ID on the first reply.
      if (s===active&&s.forkedFrom&&activeKey===s.engine+"/"+s.forkedFrom&&choices.has(activeKey)) {
        choices.set(k, {...choices.get(activeKey)});
      } else if (promoted) {
        if (choices.has(activeKey)) choices.set(k, choices.get(activeKey));
        choices.delete("codex/draft");
        choices.delete("claude/draft");
      } else if (s !== active && !s.id && !s.queued && !s.files?.length && !s.uploads?.length && !byId("chatText").value) {
        choices.delete("codex/draft");
        choices.delete("claude/draft");
      }
      active = s;
      activeKey = k;
      if (activePolicy !== s.fullAccessDefault) {
        if (s.fullAccessDefault === false) disarm(s);
        activePolicy = s.fullAccessDefault;
        clearUnlock();
      }
      checkUnlock();
    }
    const disabled = s.capable !== true || !s.engine || !!busy || !!s.pending || !!s.reason || s.ready === false;
    if (disabled) close();
    modelButton.disabled = permissionButton.disabled = disabled;
    const value = busy && s.runningOptions ? s.runningOptions : selection(s);
    const model = catalogs.get(s.engine)?.find(m => m.id === value.model);
    const label = model?.label || value.model || "Mặc định CLI";
    const effort = value.effort ? " · " + effortLabel(value.effort) : "";
    const mode = modes[value.permission];
    const note = s.capable !== true ? "Máy nguồn chưa hỗ trợ tùy chọn này." : "";
    modelButton.title = note || (busy ? "Model và mức suy luận đang dùng" : "Model và mức suy luận cho lượt tiếp theo");
    modelButton.setAttribute("aria-label", modelButton.title + " · " + label + effort);
    modelButton.replaceChildren(el("span", "cc-label", label + effort), icon("down"));
    permissionButton.dataset.mode = value.permission;
    permissionButton.title = note || (busy ? "Quyền trong lượt đang chạy" : "Quyền của Agent cho lượt tiếp theo");
    permissionButton.setAttribute("aria-label", permissionButton.title + " · " + mode);
    const symbol=value.permission==="full"&&s.fullAccessDefault?"unlocked":value.permission;
    permissionButton.replaceChildren(icon(symbol), el("span", "cc-label", mode), icon("down"));
  }

  function open(trigger) {
    if (!active || !host.open || trigger.disabled || menu) return;
    const s = active, permissions = trigger === permissionButton;
    const shell = el("div", "cc-shell"), bar = el("div", "cc-bar"), body = el("div", "cc-body");
    const title = el("h3", "", permissions ? "Quyền của Agent" : "Model và mức suy luận");
    title.id = "cc-title";
    const dismiss = button("cc-x", "", close);
    dismiss.setAttribute("aria-label", "Đóng tùy chọn");
    dismiss.append(icon("close"));
    bar.append(title, dismiss);
    const footer = el("div", "cc-actions"), submit = button("cc-primary", "Áp dụng", () => {
      if (menu !== m || m.session !== active || m.trigger.disabled) return;
      if (m.value.permission==="full"&&!s.fullAccessDefault&&!usable(s)){openUnlock(m);return}
      choices.set(activeKey, {...m.value});
      close();
      paint(s, false);
      changed?.(s);
    });
    const m = menu = {trigger, session: s, value: selection(s), body, submit};
    const caption = el("div", "cc-caption", engineName(s.engine) + " · Lượt tiếp theo");
    footer.append(button("cc-secondary", "Hủy", close), submit);
    trigger.setAttribute("aria-expanded", "true");
    if (permissions) renderPermissions(m);
    else loadModels(m);
    if(menu===m)showSheet(shell,bar,caption,body,footer);
  }

  function radio(group, value, current, label, onChange, hint, symbol) {
    const row = el("label", "cc-choice"), input = el("input");
    input.type = "radio";
    input.name = "cc-" + group;
    input.value = value;
    input.checked = value === current;
    input.onchange = () => { if (input.checked) onChange(value); };
    const copy = el("span", "cc-copy");
    copy.append(el("span", "cc-name", label));
    if (hint) copy.append(el("span", "cc-note", hint));
    row.append(input);
    if (symbol) row.append(icon(symbol));
    row.append(copy, icon("check"));
    return row;
  }

  function renderPermissions(m) {
    const claude = m.session.engine === "claude";
    const notes = claude ? {
      read: "Đọc và tìm trong file. Không sửa file hoặc chạy lệnh.",
      plan: "Đọc code và đề xuất các bước. Không sửa file hoặc chạy lệnh.",
      ask: "Bạn duyệt từng yêu cầu sửa file hoặc chạy lệnh.",
      edit: "Tự sửa file trong dự án. Bạn duyệt từng yêu cầu chạy lệnh."
    } : {
      read: "Chỉ dùng lịch sử và file đính kèm. Không sửa file hoặc chạy lệnh.",
      plan: "Phân tích và đề xuất các bước. Không sửa file hoặc chạy lệnh.",
      ask: "Bạn duyệt từng bản sửa trong dự án. Không chạy lệnh hoặc truy cập mạng.",
      edit: "Tự sửa file và chạy lệnh trong môi trường cô lập của dự án. Không có mạng hoặc quyền bổ sung."
    };
    notes.full = m.session.fullAccessDefault
      ? "Mặc định trên máy này. Agent có thể chạy lệnh, truy cập mạng và sửa hoặc xóa tệp ngoài dự án mà không hỏi lại."
      : "Có thể chạy lệnh và thay đổi file ngoài project mà không hỏi lại.";
    const list = el("fieldset", "cc-list"), setup=el("div","otpSetup");
    list.setAttribute("aria-label", "Quyền của Agent");
    const set = value => {
      m.value.permission = value;
      m.submit.textContent = value === "full" ? "Dùng Toàn quyền" : value === "edit" ? "Cho phép sửa" : value === "ask" ? "Bật hỏi trước" : "Áp dụng";
      m.submit.disabled=false;
      setup.hidden=value!=="full";
      if(value!=="full")return;
      if(m.session.queued||locking){
        m.submit.disabled=true;
        setup.replaceChildren(el("p","cc-note",locking?"Đang khóa quyền…":"Hãy xóa tin chờ trước khi chọn Toàn quyền."));
      }else if(m.session.fullAccessDefault){
        setup.hidden=true;
        return;
      }else if(!usable(m.session)){
        openUnlock(m);
        return;
      }else{
        setup.replaceChildren(el("p","cc-note",(once?"Đã mở một lượt":"Đã xác thực trên trình duyệt này")+" · còn "+timeLeft()+"."),
          button("cc-secondary","Đổi thời hạn",()=>openUnlock(m)));
      }
      requestAnimationFrame(()=>{
        if(menu!==m||setup.hidden)return;
        const scroller=sheet.classList.contains("cc-short")?m.body.parentElement:m.body;
        reveal(scroller,setup);
      });
    };
    for (const [key, label] of Object.entries(modes)) {
      const symbol=key==="full"&&m.session.fullAccessDefault?"unlocked":key;
      list.append(radio("permission", key, m.value.permission, label, set, notes[key], symbol));
    }
    set(m.value.permission);
    m.body.append(list,setup);
  }

  async function loadModels(m) {
    const provider = m.session.engine;
    m.submit.disabled = true;
    const status = el("div", "cc-note", "Đang tải danh sách model…");
    status.setAttribute("role", "status");
    m.body.replaceChildren(status);
    try {
      if (!catalogs.has(provider)) {
        const {models} = await api({action: "catalog", provider});
        if (menu !== m) return;
        if (!Array.isArray(models)) throw Error();
        catalogs.set(provider, models.filter(row => typeof row?.id === "string" && row.id));
      }
      if (menu === m) renderModels(m, catalogs.get(provider));
    } catch {
      if (menu !== m) return;
      status.textContent = "Không tải được danh sách model từ máy nguồn.";
      m.body.append(button("cc-secondary", "Thử lại", () => loadModels(m)));
    }
  }

  function renderModels(m, models) {
    const {value, session: s} = m;
    const last = s.trace?.summary?.model || s.meta?.model;
    const list = el("fieldset", "cc-list cc-models"), row = el("fieldset", "cc-efforts");
    list.setAttribute("aria-label", "Model cho lượt tiếp theo");
    const previous = el("div", "cc-note cc-previous", last ? "Đã ghi nhận trong phiên · " + last :
      "Mặc định CLI dùng cấu hình hiện tại trên máy nguồn.");
    const update = () => {
      const model = models.find(item => value.model ? item.id === value.model : item.default);
      const available = Array.isArray(model?.efforts) ? model.efforts.filter(v => typeof v === "string" && v) : [];
      const legend = el("legend", "", "Mức suy luận");
      row.replaceChildren(legend);
      if (!available.includes(value.effort)) value.effort = "";
      const hint = model?.defaultEffort ? " · " + effortLabel(model.defaultEffort) : "";
      for (const id of ["", ...new Set(available)]) {
        const option = radio("effort", id, value.effort, id ? effortLabel(id) : "Mặc định" + hint,
          v => { value.effort = v; });
        if (id) option.title = id;
        row.append(option);
      }
      if (!available.length) {
        row.append(el("div", "cc-note", model ? "CLI tự chọn mức suy luận." : "Chọn model để xem các mức hỗ trợ."));
      }
      m.submit.disabled = !!value.model && !model;
    };
    const select = v => { value.model = v; value.effort = ""; update(); };
    const alias = models.find(m => m.id === "default" && m.default);
    list.append(radio("model", "", value.model, "Mặc định CLI", select,
      alias?.label && alias.label !== "Mặc định CLI" ? alias.label : ""));
    for (const model of models) {
      if (model === alias) continue;
      list.append(radio("model", model.id, value.model, model.label || model.id, select,
        model.label && model.label !== model.id ? model.id : ""));
    }
    update();
    m.body.replaceChildren(previous, list, row);
    const selected = list.querySelector("input:checked")?.parentElement;
    if (selected) list.scrollTop = Math.max(0, selected.offsetTop - 35);
  }

  function request(container, req, respond, busy) {
    if (!req) {
      cards.delete(container);
      container.replaceChildren();
      container.hidden = true;
      return;
    }
    let state = cards.get(container);
    if (!state || state.id !== req.id || state.kind !== req.kind) {
      state = buildCard(container, req);
      cards.set(container, state);
    }
    state.busy = !!busy;
    state.respond = respond;
    state.refresh();
  }

  function buildCard(container, req) {
    const questions = req.kind === "question", state = {id: req.id, kind: req.kind};
    const card = el("section", "cc-request"), head = el("div", "cc-request-head");
    const heading = el("strong", "", req.title || (questions ? "Agent cần câu trả lời" : "Agent cần bạn duyệt"));
    heading.id = "cc-request-" + (++serial);
    heading.setAttribute("role", "status");
    card.setAttribute("aria-labelledby", heading.id);
    head.append(icon(questions ? "question" : "ask"), heading);
    const body = el("div", "cc-details"), actions = el("div", "cc-actions");
    if (req.detail) body.append(el("div", "cc-detail", req.detail));
    const readers = [];
    for (const q of questions ? req.questions || [] : []) {
      const group = el("fieldset", "cc-question");
      const legend = el("legend");
      if (q.header) legend.append(el("small", "", q.header));
      legend.append(el("span", "", q.question));
      group.append(legend);
      const options = [], free = el("textarea", "cc-answer");
      const groupId = "cc-question-" + (++serial);
      if (q.multiSelect) group.append(el("div", "cc-note", "Có thể chọn nhiều mục."));
      for (const entry of q.options || []) {
        const label = el("label", "cc-option"), input = el("input"), copy = el("span", "cc-copy");
        input.type = q.multiSelect ? "checkbox" : "radio";
        input.name = groupId;
        input.value = entry.label;
        input.onchange = () => { if (!q.multiSelect) free.value = ""; state.refresh(); };
        options.push(input);
        copy.append(el("span", "cc-name", entry.label));
        if (entry.description) copy.append(el("span", "cc-note", entry.description));
        label.append(input, copy);
        group.append(label);
      }
      free.rows = 1;
      free.maxLength = 3000;
      free.autocomplete = "off";
      free.placeholder = options.length ? "Nhập câu trả lời khác…" : "Nhập câu trả lời…";
      free.setAttribute("aria-label", "Câu trả lời cho " + q.question);
      free.oninput = () => {
        if (!q.multiSelect && free.value.trim()) options.forEach(o => { o.checked = false; });
        state.refresh();
      };
      readers.push(() => [q.id, [...new Set([...options.filter(o => o.checked).map(o => o.value), free.value.trim()].filter(Boolean))]]);
      group.append(free);
      body.append(group);
    }
    const deny = button("cc-secondary", questions ? "Bỏ qua" : "Từ chối", () => send("deny"));
    const allow = button("cc-primary", questions ? "Gửi câu trả lời" : "Cho phép một lần", () => send("allow"));
    actions.onmousedown=holdUntilClick;
    actions.append(deny, allow);
    card.append(head, body, actions);
    container.replaceChildren(card);
    container.hidden = false;
    const inputs = card.querySelectorAll("input,textarea");
    state.refresh = () => {
      const locked = !!(state.sending || state.busy);
      inputs.forEach(input => { input.disabled = locked; });
      deny.disabled = locked;
      allow.disabled = locked || (questions ? !readers.length || readers.some(read => {
        const count = read()[1].length;
        return !count || count > 20;
      })
        : req.kind !== "approval");
    };
    async function send(decision) {
      if ((decision === "deny" ? deny : allow).disabled || cards.get(container) !== state) return;
      if(touch())card.querySelector(".cc-answer:focus")?.blur();
      state.sending = true;
      state.refresh();
      try {
        const answers = decision === "allow" ? Object.fromEntries(readers.map(read => read())) : {};
        await state.respond({decision, answers});
      } catch {
        if (cards.get(container) === state) warn("Không gửi được phản hồi. Hãy kiểm tra lại yêu cầu.", false);
      } finally {
        state.sending = false;
        if (cards.get(container) === state) state.refresh();
      }
    }
    return state;
  }

  function clearUnlock() {
    ++statusTicket;clearTimeout(countdown);until=0;once=false;onceKey=null;configured=undefined;byId("chatUnlock").hidden=true;
  }

  function reset() {
    close();
    activePolicy=undefined;
    clearUnlock();
    choices.clear();
    catalogs.clear();
    for (const container of cards.keys()) request(container, null);
    active = activeKey = null;
  }

  window.chatControls = {init, paint, selection, close, reset, request, disarm, authorization, fullResult, checkUnlock};
})();
