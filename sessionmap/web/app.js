"use strict";
const $ = id => document.getElementById(id);
const paths = {
  upload:"M12 16V3m-5 5 5-5 5 5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
  camera:"M3 7h4l2-3h6l2 3h4v13H3zM16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  photos:"M3 4h18v16H3zM3 16l5-5 5 5 3-3 5 5M17 9a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0",
  artifact:"M12 3 2 8l10 5 10-5zM2 12l10 5 10-5M2 16l10 5 10-5",
  play:"M6 4v16l14-8z",
  expandDoc:"M9 4H4v5M15 4h5v5M4 15v5h5M20 15v5h-5", shrinkDoc:"M4 9h5V4M15 4v5h5M9 20v-5H4M15 20v-5h5",
  minus:"M5 12h14",
  attach:"M6 5v13M6 9q0 4 5 4h3m-3-3 3 3-3 3M18 3v6m-3-3h6M8 4a2 2 0 1 1-4 0 2 2 0 1 1 4 0M8 20a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  rail:"M3 5h18v14H3zM9 5v14",plus:"M5 12h14M12 5v14",slash:"M16 4 8 20",
  up:"m6 15 6-6 6 6",down:"m6 9 6 6 6-6",eye:"M2 12q10-16 20 0-10 16-20 0ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  edit:"M15 5l4 4m-15 7 13-13 4 4-13 13-5 1z",file:"M6 3h8l5 5v13H6zM14 3v6h5M9 13h7m-7 4h5",
  queue:"M4 6h16M4 12h10M4 18h7m6-3v6m-3-3h6",
  chat:"M6 18l-3 3V6a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3H6zM8 8h8m-8 5h5",
  send:"M12 20V4m-7 7 7-7 7 7",stop:"M6 6H18V18H6Z",
  install:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  device:"M3 4h18v13H3zM8 21h8m-4-4v4",
  server:"M3 3h18v7H3zM3 14h18v7H3zM7 6.5h.1M7 17.5h.1",
  offline:"M3 3l18 18M2 8q2-2 4-2m4-1q7-1 12 3M5 12q3-2 5-2m5 0 4 2M8 16q4-3 8 0M12 20h.1",
  map:"M8 12h4m0 0V5h5m-5 7v7h5M3 9h5v6H3zM17 2.5h5v5h-5zM17 16.5h5v5h-5z",
  menu:"M3 6h18M3 12h18M3 18h18", close:"M6 6l12 12M6 18 18 6",
  refresh:"M20 10a8 8 0 1 0-1 7M20 4v6h-6", help:"M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 4 3c-1 .4-1 1-1 2m0 3h.01",
  search:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
  link:"M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2",
  folder:"M2 6q0-2 2-2h5l3 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2z",
  list:"M8 6h13M8 12h13M8 18h13M3 6h.2M3 12h.2M3 18h.2",
  codex:"m7 7 5 5-5 5m6 0h5M5 3h14q3 0 3 3v12q0 3-3 3H5q-3 0-3-3V6q0-3 3-3Z",
  claude:"M12 2v20M2 12h20M7 3.4l10 17.2M3.4 7l17.2 10M3.4 17 20.6 7M7 20.6 17 3.4",
  token:"M3 7l9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5",
  clock:"M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2",
  tool:"m8 6-6 6 6 6m8-12 6 6-6 6M14 4l-4 16",
  skill:"m12 2 3 7 7 3-7 3-3 7-3-7-7-3 7-3Z", agent:"M6 7v10M6 12h7l4-4m-4 4 4 4M8 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0M8 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0M20 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M20 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  copy:"M9 9h12v12H9zM15 6V3H3v12h3", right:"m9 6 6 6-6 6", left:"m15 6-6 6 6 6", check:"m5 12 5 5L20 7",
};
const icon = (name, size=17) => `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name] || paths.tool}"/></svg>`;
document.querySelectorAll("[data-i]").forEach(el => el.innerHTML=icon(el.dataset.i));
const brand = p => p==="codex" ? "Codex" : "Claude";
const logo = p => `<span class="logo ${p}">${icon(p)}</span>`;
const fmt = n => n==null ? "—" : n.toLocaleString("vi-VN");
const compact = n => {
  if(n==null) return "—";
  const [d,u] = n>=1e9?[1e9,"B"]:n>=1e6?[1e6,"M"]:n>=1e3?[1e3,"K"]:[1,""];
  return (n/d).toLocaleString("vi-VN",{maximumFractionDigits:2})+u;
};
function duration(ms){
  if(ms==null || ms<0) return "—";
  if(ms<1000) return ms+" ms";
  if(ms<60000) return (ms/1000).toLocaleString("vi-VN",{maximumFractionDigits:2})+" s";
  const s=Math.floor(ms/1000);
  return s>=3600 ? `${Math.floor(s/3600)}g ${Math.floor(s%3600/60)}p ${s%60}s` : `${Math.floor(s/60)}p ${s%60}s`;
}
const date = new Intl.DateTimeFormat("vi-VN",{day:"2-digit",month:"2-digit",year:"numeric",timeZone:"Asia/Ho_Chi_Minh"});
const time = new Intl.DateTimeFormat("vi-VN",{hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23",timeZone:"Asia/Ho_Chi_Minh"});
const day = ms => date.format(ms);
const clock = ms => time.format(ms);
const esc = txt => String(txt).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
const copy = (id, text) => `<button aria-label="Sao chép ID" title="Sao chép ID · ${esc(id)}" data-copy="${esc(id)}"><span>${esc(text)}</span>${icon("copy",13)}</button>`;
const isRecent = s => s.status==="open" && Date.now()-s.end<120000;
const alias = id => {try{return localStorage.getItem("alias/"+id)}catch{return null}};
const sourceTitle = s => s.title || `Phiên ${brand(s.provider)} · ${day(s.start)} ${clock(s.start).slice(0,5)}`;
const displayTitle = s => alias(s.id) || sourceTitle(s);
const crossCLI = s => !!(s.cliCalls?.codex || s.cliCalls?.claude ||
  (s.providers.length>1&&!s.branches?.some(b=>b.manual)));
const callDirection = s => Object.entries(s.cliCalls||{}).map(([from,count])=>
  `${brand(from)} → ${from==="codex"?"Claude":"Codex"} · ${fmt(count)} lần gọi`).join(" / ");
const fold = value => value.toLowerCase().normalize("NFD").replace(/\p{M}/gu,"").replaceAll("đ","d");
let catalog=[], trace, provider="all", limit=80, chosen=null, version=0, running=true, fetching=false, selection=0;
// Native CLI roots remain separately addressable by Chat and the monitor API.
let nativeCatalog=[],familyTree=manualTree.create([],{}),loadedSummary="",projectRevision="";
let sourceTime=null, remote=false, online=null, installPrompt;

function syncTime(){
  const age=Date.now()-sourceTime;
  const stale=sourceTime!==null && age>120000;
  const when=sourceTime===null?"":(day(sourceTime)===day(Date.now())?"":day(sourceTime).slice(0,5)+" ")+clock(sourceTime);
  $("updated").classList.toggle("stale",stale || online===false);
  $("updated").textContent=online===false?"Mất kết nối"+(when?" · "+when:""):
    stale?"Dữ liệu cũ · "+when:when?(remote?"Đồng bộ ":"Đã kiểm tra ")+when:
    remote?"Chưa đồng bộ":"Đang kết nối…";
  $("updated").title=sourceTime==null?"":(remote?"Máy nguồn đồng bộ":"Kiểm tra gần nhất")+" · "+day(sourceTime)+" "+clock(sourceTime)+" UTC+7";
}
function overview(data){
  $("newChat").hidden=$("chatHelp").hidden=!data.chatEnabled;
  window.monitorArtifacts?.sync(data);
  if($("openChat"))$("openChat").hidden=!data.chatEnabled||!!trace?.summary.orphan;
  document.title=`${data.scope} · AutoAI Monitor`;
  online=true;
  sourceTime=Number.isFinite(data.sourceUpdated)?data.sourceUpdated:remote?null:Date.now();
  $("sourceName").textContent=$("scopeMode").textContent=remote?"Homelab":"Cục bộ";
  $("sourceIcon").innerHTML=icon(remote?"server":"device",15);
  $("footerMode").textContent=(remote?"Homelab":"Log cục bộ")+(data.chatEnabled?" · Chat và đọc code":" · Chỉ đọc");
  $("connection").hidden=true;
  $("live").classList.remove("lost");
  syncTime();
  $("periods").hidden=!data.periods;
  projectUI.sync(data);
}
function unavailable(){
  online=false;
  syncTime();
  $("connection").hidden=false;
  $("live").classList.add("lost");
  $("message").textContent=trace?"Chưa lấy được dữ liệu mới. Bạn đang xem lần tải gần nhất.":"Chưa kết nối được với máy chủ.";
  if(!trace){
    $("emptyTitle").textContent="Chưa thể tải các phiên";
    $("emptyText").textContent="Kiểm tra kết nối mạng và máy chủ AutoAI. Dữ liệu phiên không được lưu ngoại tuyến.";
    $("empty").hidden=false;
  }
}
function drawer(open){
  $("sidebar").classList.toggle("open",open);
  $("scrim").hidden=!open;
  $("menu").setAttribute("aria-expanded",String(open));
  document.querySelector("main").inert=open;
  document.body.classList.toggle("menuOpen",open);
  if(open) $("closeMenu").focus();
}
function list(){
  const term=fold($("query").value.trim());
  const results=sessionList.find("listMode",term,provider,list);
  const childView=["children","manual"].includes(results[0]?.mode);
  $("found").textContent=childView?results.reduce((n,f)=>n+f.rows.length+Number(!!f.orphanHit)+(f.legacy?f.s.count-1:0),0):results.length;
  $("found").title=childView?"Agent con phù hợp":"Số cây phiên phù hợp";
  let last="", html="";
  for(const family of results){
    const {s,pinned}=family;
    const d=sessionList.dateLabel(s.end),heading=pinned?"Đã ghim":d;
    if(heading!==last)html+=`<div class="day${pinned?" pinnedDay":""}">${heading}</div>`;
    last=heading;
    const title=displayTitle(s), direction=callDirection(s);
    const project=projectUI.current()==="all"&&projectUI.name(s.id);
    html+=`<div class="sessionFamily${childView&&!s.orphan?" asContext":""}"><button class="session ${s.id===trace?.summary.id?"active":""}" data-id="${esc(s.id)}" title="${esc(title)} · ${sessionList.summary(s)} · ${brand(s.provider)} · ${esc(s.model)}">
      <div class="row">${logo(s.provider)}<strong>${esc(title)}</strong>${isRecent(s)?'<i class="dot"></i>':""}<span class="mono push">${clock(s.end).slice(0,5)}</span></div>
      ${project?`<div class="pjSessionTag">${icon("folder",12)}<span>${esc(project)}</span></div>`:""}
      ${direction?`<div class="row direction">${icon("link",14)}${direction}</div>`:""}
      ${s.unresolved?`<span class="unlinkedCall">${fmt(s.unresolved)} lệnh chưa nối được</span>`:""}
      <div class="row sub"><span class="sessionRole${s.orphan?" orphan":""}">${sessionList.badge(s)}</span>${pinned?`<span>${d}</span>`:""}
        <span>${compact(s.total)} tok${s.ms==null?"":" · "+duration(s.ms)}</span></div></button>${sessionList.actions(family)}${sessionList.children(family)}</div>`;
  }
  const canFill=!html&&projectUI.canFill()&&catalog.length&&!catalog.some(s=>projectUI.matches(s.id));
  const container=$("sessions");
  sessionList.repaint(container,()=>{
    container.innerHTML=html||(canFill?'<div class="empty">Dự án chưa có phiên.<button class="projectPrimary" id="projectFillRail">Thêm phiên</button></div>':'<div class="empty">Không tìm thấy phiên phù hợp.</div>');
  });
  if(canFill)$("projectFillRail").onclick=projectUI.fill;
}
sessionList.bind("listMode",$("sessions"),list);
function headline(){
  const s=trace.summary, u=s.usage;
  const state={done:"Đã kết thúc",open:isRecent(s)?"Chưa kết thúc":"Thiếu mốc kết thúc",aborted:"Đã dừng",error:"Gặp lỗi"}[s.status]||"Chưa rõ";
  $("headline").innerHTML=`<div class="headline"><h1>${esc(displayTitle(s))}</h1>
    <button id="rename" class="push" aria-haspopup="dialog">Đổi tên</button>
    <button id="openChat" aria-haspopup="dialog">${icon("chat",16)}Chat</button></div>
    <div class="sid"><b>${brand(s.provider)}</b><button id="projectMove" aria-haspopup="dialog" hidden></button>
    <button id="parentMove" aria-haspopup="dialog" hidden>${icon("attach",15)}Gắn vào phiên cha</button>
    <span class="sessionRole${s.orphan?" orphan":""}">${sessionList.badge(s)}</span>
    <span class="status ${s.status==="error"?"error":s.status==="done"||isRecent(s)?"":"quiet"}"><i class="dot"></i>${state}</span>
    <time>${day(s.start)} ${clock(s.start)} → ${day(s.start)===day(s.end)?"":day(s.end)} ${clock(s.end)}</time>${copy(s.id,"Sao chép ID")}</div>`;
  $("openChat").hidden=$("newChat").hidden||!!s.orphan;
  projectUI.toolbar();
  $("openChat").onclick=()=>sessionList.openChat(s.id);
  $("rename").onclick=()=>{
    $("titleForm").dataset.id=s.id;
    $("sessionTitle").value=displayTitle(s);
    $("originalTitle").textContent=sourceTitle(s);
    $("restoreTitle").hidden=!alias(s.id);
    $("titleError").hidden=true;
    $("titleEditor").showModal();
    $("sessionTitle").select();
  };
  const est=trace.nodes.some(n=>n.warnings.some(w=>w.includes("ước tính")));
  const stat=(i,label,value,sub,warn=false,title="")=>`<div class="stat" title="${esc(title)}"><div class="statlabel">${icon(i,16)}${label}</div><strong>${value}</strong><small class="${warn?"warning":""}">${sub}</small></div>`;
  $("metrics").innerHTML=stat("token","Tổng token",fmt(s.total),s.partial?"Dữ liệu chưa đầy đủ":u?.total?`${(u.read*100/u.total).toFixed(1).replace(".",",")}% đọc từ cache`:"Chưa có dữ liệu",s.partial,u?`Mới ${fmt(u.input)} · Đọc cache ${fmt(u.read)} · Ghi cache ${fmt(u.write)} · Đầu ra ${fmt(u.output)}`:"")
   +stat("clock","Thời gian xử lý",duration(s.ms),est?"Có khoảng ước tính":`${fmt(s.turns)} lượt ở ${s.orphan?"agent con":"phiên gốc"}`,est,`${fmt(s.ms)} ms · Từ đầu đến cuối ${duration(s.end-s.start)}`)
   +stat("agent",s.branches?.some(b=>b.manual)?"Phiên con":"Agent con",s.count-1,s.unresolved?`${s.unresolved} lệnh chưa nối ID`:`${fmt(s.requests)} bản ghi token`,!!s.unresolved)
   +stat("tool","Lần gọi công cụ",fmt(s.tools),s.errors?`${fmt(s.errors)} sự kiện lỗi`:"Chưa ghi nhận lỗi",!!s.errors);
}
const kinds={llm:"token",tool:"tool",agent:"agent",bridge:"link",skill:"skill",turn:"clock"};
const roles={"ai-implementer":"Lập trình","ai-reviewer":"Review mã","ai-planner":"Lập kế hoạch","web-fetch":"Đọc trang web","general-purpose":"Agent tổng hợp"};
const role=n=>Object.hasOwn(roles,n.label)?roles[n.label]:n.label?.replaceAll("_"," ") || brand(n.provider);
let nodesById=new Map(), peerNames=new Map();
function indexNames(){
  nodesById=new Map(trace.nodes.map(n=>[n.id,n]));
  peerNames=sessionList.names(trace.nodes.filter(n=>n.parent));
}
const nodeName=n=>n.id===trace.summary.id?displayTitle(trace.summary):peerNames.get(n.id)||n.title||role(n);
const agentName=n=>n.parent?nodeName(n):brand(n.provider);
const byId=id=>nodesById.get(id);
function graph(){window.sessionTree.show(trace)}
function showEvents(id,key,turn){
  filters(id);chosen=key;limit=80;
  $("turn").value=turn==null?"all":String(turn);
  $("kind").value="all";timeline();
  document.querySelector(".timeline").scrollIntoView({block:"start"});
}
function filters(owner){
  $("owner").innerHTML='<option value="all">Mọi agent</option>'+trace.nodes.map(n=>`<option value="${n.id}">${esc(n.parent?nodeName(n):brand(n.provider)+" · "+sessionList.badge(trace.summary))}</option>`).join("");
  $("owner").value=owner;
  turns();
}
function turns(){
  const n=byId($("owner").value);
  $("turn").hidden=!n || n.turns.length<2;
  $("turn").innerHTML='<option value="all">Mọi lượt</option>'+(n?.turns.map((t,i)=>`<option value="${i}">Lượt ${i+1} · ${clock(t.start)}</option>`).join("")||"");
}
function toolKey(e){
  const target=!e.unresolved&&["agent","bridge"].includes(e.kind)?e.target:null;
  return [e.kind,e.name,e.ref,e.unresolved,target,e.viaExec,e.ephemeral,e.initialize].join("|");
}
const cliRoute=(n,e)=>brand(n.provider)+(e.viaExec?" → exec":"")+" → "+(n.provider==="codex"?"Claude":"Codex");
const cliState=e=>e.initialize?"Khởi tạo CLI":e.ephemeral?"Không lưu phiên":e.ref?"Phiên liên kết":
  e.unresolved?(e.target?"Thiếu log đích":"Thiếu ID"):"";
function timeline(){
  const owner=$("owner").value, turn=$("turn").value, kind=$("kind").value;
  const rows=[];
  for(const n of trace.nodes){
    if(owner!=="all" && n.id!==owner) continue;
    n.turns.forEach((t,i)=>{
      if(turn!=="all" && +turn!==i)return;
      if(kind==="turn"){
        const usage=t.events.filter(e=>e.usage).reduce((sum,e)=>{
          for(const [key,value] of Object.entries(e.usage))sum[key]=(sum[key]||0)+value;
          return sum;
        },{});
        const tools=t.events.filter(e=>e.kind!=="llm").length;
        const state={done:"Hoàn tất",open:"Chưa kết thúc",aborted:"Đã dừng",error:"Kết thúc"}[t.status];
        const e={kind:"turn",start:t.start,name:`${state} · ${fmt(tools)} lần gọi`,error:t.status==="error",
                 usage:usage.total==null?null:usage};
        rows.push({n,i,e,ts:t.start,ms:t.ms});
        return;
      }
      for(const [j,e] of t.events.entries()){
        if(chosen && chosen!==toolKey(e))continue;
        if(kind!=="all" && !(kind==="error"?e.error:kind==="agent"?["agent","bridge"].includes(e.kind):kind===e.kind))continue;
        rows.push({n,i,j,e,ts:e.start??e.end,ms:e.start!=null && e.end!=null?e.end-e.start:null});
      }
      if(t.status==="error" && !chosen && ["all","error"].includes(kind))
        rows.push({n,i,e:{name:"Kết thúc lượt",kind:"tool",error:true},ts:t.end,ms:t.end-t.start});
    });
  }
  rows.sort((a,b)=>a.ts-b.ts);
  const max=rows.reduce((a,b)=>Math.max(a,b.ms||0),1);
  $("events").textContent=fmt(rows.length);
  $("selection").hidden=!chosen;
  $("selection").innerHTML=chosen?`<button id="clear">${esc(chosen.split("|")[1])} ${icon("close",14)}</button>`:"";
  if(chosen)$("clear").onclick=()=>{chosen=null;graph();timeline()};
  $("rows").innerHTML=rows.slice(0,limit).map(({n,i,j,e,ts,ms})=>{
    const target=byId(e.target);
    const linked=e.ref&&e.target&&familyTree.rootOf(e.target)===e.ref?e.target:e.ref;
    const sub=e.kind==="turn"?`<button data-turn="${i}" data-agent="${n.id}">Chi tiết →</button>`:e.ref?`<button data-ref="${esc(linked)}">↗ Mở phiên</button>`:target?`<button data-node="${target.id}">→ ${esc(nodeName(target))}</button>`:cliState(e)?" · "+cliState(e):"";
    const action=e.kind==="bridge"?cliRoute(n,e):esc(e.name);
    const u=e.usage;
    const tooltip=u?`Mới ${fmt(u.input)} · Đọc cache ${fmt(u.read)} · Ghi cache ${fmt(u.write)} · Đầu ra ${fmt(u.output)}`:"";
    return `<tr><td title="${day(ts)} ${clock(ts)}.${String(ts%1000).padStart(3,"0")} · ${e.start==null?"Kết thúc":"Bắt đầu"}">${day(trace.summary.start)!==day(trace.summary.end)?day(ts).slice(0,5)+" ":""}${clock(ts)}</td>
      <td><button class="row" data-node="${n.id}" title="${esc(nodeName(n))}"><i class="dot ${n.provider}"></i>${esc(agentName(n))}</button></td><td>${i+1}</td>
      <td><div class="row ${e.error?"error":""}">${j==null?"":'<button class="treeEvent" title="Xem trên bản đồ" data-map-owner="'+esc(n.id)+'" data-map-turn="'+i+'" data-map-index="'+j+'">'}<span class="glyph ${e.kind==="llm"?n.provider:"tool"}">${icon(kinds[e.kind],14)}</span>${e.kind==="skill"?"Skill · ":""}${action}${e.error?" · Lỗi":""}${j==null?"":"</button>"}${sub}</div></td>
      <td title="${ms==null?"Thiếu mốc thời gian":fmt(ms)+" ms"}">${ms==null?"":`<span class="duration"><i style="width:${Math.max(2,ms*100/max)}%"></i></span>`}${duration(ms)}</td><td title="${tooltip}">${fmt(u?.total)}</td></tr>`;
  }).join("")||'<tr><td colspan="6" class="empty">Không có sự kiện phù hợp.</td></tr>';
  $("more").hidden=rows.length<=limit;
  $("more").textContent=`Xem thêm · còn ${fmt(rows.length-limit)} sự kiện`;
}
async function read(url){
  const controller=new AbortController();
  const timer=setTimeout(()=>controller.abort(),18000);
  let res;
  try{res=await fetch(url,{cache:"no-store",signal:controller.signal})}
  finally{clearTimeout(timer)}
  if(!res.ok)throw Error(res.status);
  return res.json();
}
function notice(text){$("notice").hidden=!text;$("notice").textContent=text}
async function select(id,refresh=false){
  const ticket=++selection, tree=familyTree;
  const root=tree.rootOf(id), ids=tree.members(root), parts=[];
  if(!ids.length)throw Error("Không tìm thấy phiên.");
  // Bound concurrent requests on a phone, even for a deeply nested manual tree.
  let cursor=0;
  await Promise.all(Array.from({length:Math.min(ids.length,4)},async()=>{
    while(cursor<ids.length&&ticket===selection){
      const i=cursor++,part=await read("/api/session?id="+encodeURIComponent(ids[i]));
      if(part.summary.id!==ids[i])throw Error("Dữ liệu phiên đã thay đổi.");
      parts[i]=part;
    }
  }));
  if(ticket!==selection)return;
  const next=tree.merge(root,parts);
  const oldOwner=$("owner").value, oldTurn=$("turn").value;
  trace=next;loadedSummary=JSON.stringify(tree.summary(root));indexNames();
  if(!refresh)projectUI.reveal(root);
  if(!refresh){chosen=null;limit=80;$("kind").value="all";window.scrollTo(0,0)}
  $("detail").hidden=false;$("empty").hidden=true;$("projectFill").hidden=true;
  filters(refresh&&byId(oldOwner)?oldOwner:"all");
  if(refresh&&[...$("turn").options].some(o=>o.value===oldTurn))$("turn").value=oldTurn;
  list();headline();graph();timeline();
  if(!refresh)history.replaceState(null,"","#"+root);
  if(!refresh&&id!==root&&byId(id))window.sessionTree.focus(id);
}
function emptyGroup(){
  selection++;window.sessionTree.reset();trace=null;loadedSummary="";list();
  $("detail").hidden=true;$("empty").hidden=false;
  const project=projectUI.current()!=="all";
  $("emptyTitle").textContent=project?projectUI.title():"Chưa tìm thấy phiên trong "+$("scope").textContent+".";
  $("emptyText").textContent=project?"Chưa có phiên trong nhóm này.":remote?"Chờ máy nguồn đồng bộ dữ liệu.":"Mở Codex hoặc Claude Code trong thư mục project. Phiên sẽ xuất hiện khi CLI ghi log.";
  $("projectFill").hidden=!catalog.length||!projectUI.canFill();
  if(project)history.replaceState(null,"",location.pathname+location.search);
}
async function reconcileProject(event){
  list();projectUI.toolbar();
  const attached=event?.detail?.child;
  if(attached){
    try{
      const root=familyTree.rootOf(attached);
      await select(root);
      if(trace?.summary.id!==root)return;
      if(byId(attached)&&($("treeDialog").open||!$("agentChat").open&&attached!==root))window.sessionTree.focus(attached);
      sessionList.scrollToSession(attached);
    }catch{notice("Đã lưu quan hệ. Hãy tải lại để xem cây phiên mới.")}
    return;
  }
  if($("agentChat").open)return;
  if(trace&&projectUI.matches(trace.summary.id))return;
  const first=catalog.find(s=>projectUI.matches(s.id));
  if(!first){emptyGroup();return}
  try{await select(first.id)}catch{notice("Chưa tải được phiên trong dự án này.")}
}
document.addEventListener("projectchange",reconcileProject);
$("agentChat").addEventListener("close",reconcileProject);
let initialRefresh;
async function update(force=false){
  if(fetching)return;
  fetching=true;
  $("refresh").classList.add("busy");
  $("retry").disabled=true;
  try{
    const data=await read("/api/sessions");
    clearTimeout(initialRefresh);
    if(data.refreshing&&!data.revision){
      $("scope").textContent=data.scope;
      $("newChat").hidden=$("chatHelp").hidden=!data.chatEnabled;
      notice("Đang đọc danh sách phiên trên máy nguồn…");
      initialRefresh=setTimeout(()=>update(true),2000);
      return;
    }
    const projects=JSON.stringify([data.scope,data.projects?.version,!!data.canEditProjects]);
    const changed=data.revision!==version||projects!==projectRevision||force;
    if(changed)nativeCatalog=data.sessions;
    $("scope").textContent=data.scope;
    overview(data);
    const missing=Object.keys(data.sources||{}).filter(k=>!data.sources[k]);
    notice([missing.length?"Thiếu nguồn log "+missing.map(brand).join(", "):"",data.failed?`${data.failed} file chưa đọc được.`:""].filter(Boolean).join(" · "));
    if(!changed)return;
    document.dispatchEvent(new Event("catalogchange"));
    const [requested,section,child]=location.hash.slice(1).split("/");
    const id=familyTree.rootOf(trace?.summary.id||requested);
    const showCall=!trace&&section==="cli";
    if(!trace&&requested&&catalog.some(s=>s.id===id))projectUI.reveal(id);
    const current=catalog.find(s=>s.id===id&&projectUI.matches(s.id))||catalog.find(s=>projectUI.matches(s.id));
    if(!force && current && JSON.stringify(current)===loadedSummary)list();
    else if(current){
      await select(current.id,trace?.summary.id===current.id);
      if(showCall&&current.id===id&&trace?.summary.id===id)window.sessionTree.openCall(child);
      else if(requested&&requested!==id&&current.id===id&&byId(requested))window.sessionTree.focus(requested);
    }
    else emptyGroup();
    version=data.revision;projectRevision=projects;
  }catch{unavailable()}
  finally{fetching=false;$("refresh").classList.remove("busy");$("retry").disabled=false}
}
document.addEventListener("click",async event=>{
  const b=event.target.closest("button");if(!b)return;
  const d=b.dataset;
  if(d.id||d.ref){
    drawer(false);
    try{await select(d.id||d.ref)}catch{notice("Phiên này chưa đọc được. Hãy làm mới danh sách.")}
  }else if(d.provider){
    provider=d.provider;
    document.querySelectorAll("#filters button").forEach(el=>el.classList.toggle("active",el===b));list();
  }else if(d.copy){
    try{await navigator.clipboard.writeText(d.copy);const prev=b.innerHTML;b.innerHTML=icon("check");setTimeout(()=>b.innerHTML=prev,1100)}
    catch{prompt("ID phiên",d.copy)}
  }else if(d.turn!==undefined){
    showEvents(d.agent,null,+d.turn);
  }else if(d.node){
    chosen=null;limit=80;$("kind").value="all";
    filters(d.node);timeline();window.sessionTree.focus(d.node);
    $("sessionMap").scrollIntoView({block:"center"});
  }else if(d.mapOwner){
    window.sessionTree.event(d.mapOwner,+d.mapTurn,+d.mapIndex);
    $("sessionMap").scrollIntoView({block:"center"});
  }
});
$("query").oninput=list;
$("cancelTitle").onclick=()=>$("titleEditor").close();
$("restoreTitle").onclick=()=>{$("sessionTitle").value="";$("titleForm").requestSubmit()};
$("titleForm").onsubmit=event=>{
  event.preventDefault();
  const id=event.currentTarget.dataset.id;
  const value=$("sessionTitle").value.trim();
  try{
    if(value && value!==$("originalTitle").textContent)localStorage.setItem("alias/"+id,value);
    else localStorage.removeItem("alias/"+id);
  }catch{$("titleError").hidden=false;return}
  $("titleEditor").close();
  list();
  if(trace){headline();graph();timeline()}
};
$("owner").onchange=()=>{chosen=null;limit=80;turns();graph();timeline()};
$("kind").onchange=()=>{chosen=null;limit=80;graph();timeline()};
$("turn").onchange=()=>{limit=80;timeline()};
$("more").onclick=()=>{limit+=100;timeline()};
$("live").onclick=()=>{
  running=!running;$("live").classList.toggle("off",!running);
  $("live").setAttribute("aria-pressed",String(running));
  $("live").querySelector("span").textContent=running?"Tự cập nhật":"Tạm dừng";
  if(running)update();
};
$("refresh").onclick=$("retry").onclick=()=>update(true);
$("menu").onclick=()=>drawer(!$("sidebar").classList.contains("open"));
$("closeMenu").onclick=$("scrim").onclick=()=>{drawer(false);$("menu").focus()};
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!$("scrim").hidden&&!$("projectDialog").open)$("closeMenu").click()});
matchMedia("(max-width:1010px)").addEventListener("change",()=>drawer(false));
$("help").onclick=()=>$("guide").showModal();
$("dismiss").onclick=()=>$("guide").close();
setInterval(()=>{if(!document.hidden){syncTime();if(running&&!$("agentChat").open)update()}},5000);
document.addEventListener("visibilitychange",()=>{if(running&&!document.hidden)update()});
window.addEventListener("offline",unavailable);
window.addEventListener("online",()=>{if(running)update(true)});

const standalone=matchMedia("(display-mode: standalone)");
function installState(){$("install").hidden=standalone.matches || !!navigator.standalone}
installState();
standalone.addEventListener("change",installState);
$("secureHint").hidden=window.isSecureContext;
$("install").onclick=()=>{
  $("nativeInstall").hidden=!installPrompt;
  $("installation").showModal();
};
$("closeInstall").onclick=()=>$("installation").close();
window.addEventListener("beforeinstallprompt",e=>{
  e.preventDefault();installPrompt=e;$("nativeInstall").hidden=false;
});
$("nativeInstall").onclick=async()=>{
  if(!installPrompt)return;
  const prompt=installPrompt;
  installPrompt=null;
  $("nativeInstall").hidden=true;
  await prompt.prompt();
  if((await prompt.userChoice).outcome==="accepted")$("installation").close();
};
window.addEventListener("appinstalled",()=>{$("install").hidden=true;$("installation").close()});
if("serviceWorker" in navigator && window.isSecureContext){
  navigator.serviceWorker.register("/sw.js",{updateViaCache:"none"}).catch(()=>{
    $("secureHint").textContent="Không đăng ký được chế độ ngoại tuyến. Hãy kiểm tra quyền lưu trữ của trình duyệt.";
    $("secureHint").hidden=false;
  });
}
update();
