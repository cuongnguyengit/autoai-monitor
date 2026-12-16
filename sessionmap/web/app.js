"use strict";
const $ = id => document.getElementById(id);
const paths = {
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
const crossCLI = s => !!(s.cliCalls?.codex || s.cliCalls?.claude || s.providers.length>1);
const callDirection = s => Object.entries(s.cliCalls||{}).map(([from,count])=>
  `${brand(from)} → ${from==="codex"?"Claude":"Codex"} · ${fmt(count)} lần gọi`).join(" / ");
const fold = value => value.toLowerCase().normalize("NFD").replace(/\p{M}/gu,"").replaceAll("đ","d");
let catalog=[], trace, focusId, provider="all", page=0, limit=80, chosen=null, version=0, running=true, fetching=false, selection=0;
let sourceTime=null, online=null, installPrompt;

function syncTime(){
  const age=Date.now()-sourceTime;
  const stale=sourceTime!==null && age>120000;
  const when=sourceTime===null?"":(day(sourceTime)===day(Date.now())?"":day(sourceTime).slice(0,5)+" ")+clock(sourceTime);
  $("updated").classList.toggle("stale",stale || online===false);
  $("updated").textContent=online===false?"Mất kết nối"+(when?" · "+when:""):
    stale?"Dữ liệu cũ · "+when:when?"Đã kiểm tra "+when:
    "Đang kết nối…";
  $("updated").title=sourceTime==null?"":"Kiểm tra gần nhất"+" · "+day(sourceTime)+" "+clock(sourceTime)+" UTC+7";
}
function overview(data){
  document.title=`${data.scope} · AutoAI Monitor`;
  online=true;
  sourceTime=Date.now();
  $("sourceName").textContent=$("scopeMode").textContent="Cục bộ";
  $("sourceIcon").innerHTML=icon("device",15);
  $("footerMode").textContent="Log cục bộ · Chỉ đọc";
  $("connection").hidden=true;
  $("live").classList.remove("lost");
  syncTime();
  $("periods").hidden=!data.periods;
  if(data.periods){
    for(const key of ["today","week","month"]){
      const n=data.periods[key];
      const el=$(key);
      el.textContent=fmt(n);
      el.title=fmt(n)+" token";
    }
  }
}
function unavailable(){
  online=false;
  syncTime();
  $("connection").hidden=false;
  $("live").classList.add("lost");
  $("message").textContent=trace?"Chưa lấy được dữ liệu mới. Bạn đang xem lần tải gần nhất.":"Chưa kết nối được với máy chủ.";
  if(!trace){
    $("emptyTitle").textContent="Chưa thể tải các phiên";
    $("emptyText").textContent="Kiểm tra tiến trình AutoAI Monitor trong terminal. Dữ liệu phiên không được lưu ngoại tuyến.";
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
  const results=catalog.filter(s=>(provider==="all" || (provider==="mixed" ? crossCLI(s) : s.providers.includes(provider)))
    && (!term || fold([alias(s.id),sourceTitle(s),brand(s.provider),callDirection(s),...s.members.flat()].join(" ")).includes(term)));
  $("found").textContent=results.length;
  let last="", html="";
  for(const s of results){
    const d=day(s.end);
    if(d!==last) html+=`<div class="day">${d===day(Date.now())?"Hôm nay":d===day(Date.now()-86400000)?"Hôm qua":d}</div>`;
    last=d;
    const title=displayTitle(s), direction=callDirection(s);
    html+=`<button class="session ${s.id===trace?.summary.id?"active":""}" data-id="${s.id}" title="${esc(title)} · ${brand(s.provider)} · ${s.model}">
      <div class="row">${logo(s.provider)}<strong>${esc(title)}</strong>${isRecent(s)?'<i class="dot"></i>':""}<span class="mono push">${clock(s.end).slice(0,5)}</span></div>
      ${direction?`<div class="row direction">${icon("link",14)}${direction}</div>`:""}
      <div class="row sub"><span>${direction?"":brand(s.provider)+" · "}${compact(s.total)} tok · ${duration(s.ms)}</span>${s.count>1 ? icon("map",14)+(s.count-1):""}</div></button>`;
  }
  $("sessions").innerHTML=html||'<div class="empty">Không tìm thấy phiên phù hợp.</div>';
}
function headline(){
  const s=trace.summary, u=s.usage;
  const state={done:"Đã kết thúc",open:isRecent(s)?"Chưa kết thúc":"Thiếu mốc kết thúc",aborted:"Đã dừng",error:"Gặp lỗi"}[s.status]||"Chưa rõ";
  $("headline").innerHTML=`<div class="headline"><h1>${esc(displayTitle(s))}</h1>
    <button id="rename" class="push" aria-haspopup="dialog">Đổi tên</button></div>
    <div class="sid"><b>${brand(s.provider)}</b>
    <span class="status ${s.status==="error"?"error":s.status==="done"||isRecent(s)?"":"quiet"}"><i class="dot"></i>${state}</span>
    <time>${day(s.start)} ${clock(s.start)} → ${day(s.start)===day(s.end)?"":day(s.end)} ${clock(s.end)}</time>${copy(s.id,"Sao chép ID")}</div>`;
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
   +stat("clock","Thời gian xử lý",duration(s.ms),est?"Có khoảng ước tính":`${fmt(s.turns)} lượt ở phiên gốc`,est,`${fmt(s.ms)} ms · Từ đầu đến cuối ${duration(s.end-s.start)}`)
   +stat("agent","Agent con",s.count-1,s.unresolved?`${s.unresolved} lệnh chưa nối ID`:`${fmt(s.requests)} bản ghi token`,!!s.unresolved)
   +stat("tool","Lần gọi công cụ",fmt(s.tools),s.errors?`${fmt(s.errors)} sự kiện lỗi`:"Chưa ghi nhận lỗi",!!s.errors);
}
const kinds={llm:"token",tool:"tool",agent:"agent",bridge:"link",skill:"skill",turn:"clock"};
const roles={"ai-implementer":"Lập trình","ai-reviewer":"Review mã","ai-planner":"Lập kế hoạch","web-fetch":"Đọc trang web","general-purpose":"Agent tổng hợp"};
const role=n=>Object.hasOwn(roles,n.label)?roles[n.label]:n.label?.replaceAll("_"," ") || brand(n.provider);
function nodeName(n){
  if(n.id===trace.summary.id)return displayTitle(trace.summary);
  const name=n.title || role(n);
  const peers=trace.nodes.filter(x=>x.parent && (x.title || role(x))===name);
  return peers.length>1?name+" "+(peers.indexOf(n)+1):name;
}
const agentName=n=>n.parent?nodeName(n):brand(n.provider);
const byId=id=>trace.nodes.find(n=>n.id===id);
const nodeEvents=n=>n.turns.flatMap(t=>t.events);
function inspect(n){
  const u=n.usage;
  const fields=[["input","Đầu vào mới","#5261d9"],["read","Đọc cache","#25a49a"],["write","Ghi cache","#efac47"],["output","Đầu ra","#9570db"]];
  const title=esc(nodeName(n));
  $("inspector").innerHTML=`<div class="tile-name">${logo(n.provider)}<b title="${title}">${title}</b>${copyInspector(n)}</div>
    <div class="sid">${n.model||"Chưa rõ model"}</div>
    <h3>Token riêng <span style="float:right">${fmt(u?.total)}</span></h3>
    <div class="stack">${fields.map(([key,,color])=>u?.[key]?`<i style="flex:${u[key]};background:${color}"></i>`:"").join("")}</div>
    ${fields.map(([key,name,color])=>`<div class="tokenrow"><i style="background:${color}"></i>${name}<b>${fmt(u?.[key])}</b></div>`).join("")}
    ${u?.reasoning?`<div class="tokenrow">↳ Trong đó, suy luận<b>${fmt(u.reasoning)}</b></div>`:""}
    <div class="detailrow"><div title="${fmt(n.ms)} ms">Xử lý riêng<strong>${duration(n.ms)}</strong></div><div>Công cụ<strong>${fmt(n.tools)}</strong></div><div>Lỗi<strong>${fmt(n.errors)}</strong></div></div>
    ${n.warnings.length?`<div class="warning">${n.warnings.map(esc).join(" ")}</div>`:""}`;
}
function copyInspector(n){
  return `<span class="sid push" style="margin:0 0 0 auto">${copy(n.id,"ID")}</span>`;
}
function graph(){
  const n=byId(focusId)||trace.nodes[0];
  inspect(n);
  const family=[];
  for(let p=byId(n.parent);p;p=byId(p.parent))family.unshift(p);
  $("crumbs").innerHTML=family.map(p=>`<button data-node="${p.id}">${icon("left",13)}<span>${esc(nodeName(p))}</span></button>`).join("")+(family.length?" / "+esc(nodeName(n)):"");
  const branches=trace.nodes.filter(c=>c.parent===n.id).map(child=>({child}));
  const tools=new Map();
  for(const e of nodeEvents(n)){
    if(e.target && byId(e.target)?.parent===n.id)continue;
    const key=toolKey(e);
    const group=tools.get(key)||{key,e,count:0,ms:0,measured:0};
    group.count++;
    if(e.start!=null && e.end!=null){group.ms+=Math.max(0,e.end-e.start);group.measured++}
    tools.set(key,group);
  }
  const weight=x=>x.e.unresolved||x.e.ref?3:x.e.kind==="skill"?2:x.e.kind==="llm"?0:1;
  branches.push(...Array.from(tools.values()).sort((a,b)=>weight(b)-weight(a)||b.count-a.count));
  const pages=Math.max(1,Math.ceil(branches.length/4));
  page=Math.min(page,pages-1);
  $("pager").innerHTML=pages<=1?"":`<button class="icon" id="prev" aria-label="Nhánh trước" ${page===0?"disabled":""}>${icon("left")}</button>${page+1} / ${pages}<button class="icon" id="next" aria-label="Nhánh sau" ${page+1===pages?"disabled":""}>${icon("right")}</button>`;
  if(pages>1){$("prev").onclick=()=>{page--;graph()};$("next").onclick=()=>{page++;graph()}}
  const out=branches.slice(page*4,page*4+4);
  const width=$("graph").clientWidth;
  const tree=width<480;
  $("graph").classList.toggle("tree",tree);
  $("graph").style.height=tree?(112+out.length*74)+"px":"";
  const box=tree?width-24:Math.min(242,width*.39), right=tree?width-64:Math.min(255,width*.41);
  const margin=tree?12:Math.max(9,(width-box-right-Math.min(154,width*.135))/2);
  const x1=margin+box,x2=width-margin-right,mid=(x1+x2)/2;
  const title=esc(nodeName(n));
  let html=`<button data-node="${n.id}" class="tile root ${n.provider}" style="left:${out.length?margin:(width-box)/2}px;width:${box}px;top:${tree?"56px":"50%"}" title="${title}">
    <div class="tile-name">${logo(n.provider)}<b>${title}</b><span class="tag push">${n.parent?"AGENT":"GỐC"}</span></div>
    <div class="nodemeta">${n.model||brand(n.provider)}</div>
    <div class="numbers">${compact(n.usage?.total)} tok · ${duration(n.ms)}</div>
    <div class="nodemeta">${n.turns.length} lượt · ${fmt(n.tools)} lần gọi</div></button>`;
  let lines="";
  const height=$("graph").clientHeight;
  out.forEach(({child,key,e,count,ms,measured},i)=>{
    const y=tree?148+i*74:height/2+(i-(out.length-1)/2)*Math.min(height/4,100);
    const color=child?.provider||"tool";
    const stroke=e?.unresolved?"#c7973c":child?"var(--"+color+")":"#9287d6";
    const edge=tree?`M27 ${i?y-84:103}V${y-10}Q27 ${y} 37 ${y}H${x2-5}`:
      `M${x1} ${height/2} C${mid} ${height/2} ${mid} ${y} ${x2-5} ${y}`;
    lines+=`<path d="${edge}" stroke="${stroke}" stroke-opacity=".72" stroke-width="1.6" fill="none" ${e?.unresolved?'stroke-dasharray="4 3"':""}/><path d="M${x2-8} ${y-4}l7 4-7 4" fill="${stroke}"/>`;
    const info=child?`${compact(child.usage?.total)} tok · ${duration(child.ms)}${child.turns.at(-1)?.status==="error"?" · Lỗi":""}`:
      e.unresolved?`${fmt(count)} lần · Chưa nối ID`:e.ref?"Phiên dùng lại · mở riêng":e.kind==="llm"?`${fmt(count)} bản ghi token`:
      `${fmt(count)} lần${measured?" · "+duration(ms)+" cộng dồn":""}`;
    const linked=e?.ref && catalog.find(s=>s.id===e.ref);
    const name=esc(child?nodeName(child):linked?displayTitle(linked):e.kind==="bridge"?brand(e.name.toLowerCase()):e.name);
    const attrs=child?`data-node="${child.id}"`:e.ref?`data-ref="${e.ref}"`:`data-key="${esc(key)}"`;
    html+=`<button class="tile ${color} ${e?.unresolved?"problem":""} ${chosen===key?"active":""}" ${attrs} style="right:${margin}px;width:${right}px;top:${y}px" title="${name} · ${info}">
      <div class="tile-name">${child?logo(color):`<span class="glyph">${icon(kinds[e.kind],15)}</span>`}<b>${name}</b><span class="push"></span>${child?icon("right",15):`<span class="tag">${e.unresolved?"?":e.kind==="skill"?"SKILL":e.kind==="llm"?"LLM":"× "+fmt(count)}</span>`}</div>
      <div class="nodemeta">${info}</div></button>`;
  });
  $("graph").innerHTML=`<svg aria-hidden="true">${lines}</svg>`+html;
}
function filters(owner){
  $("owner").innerHTML='<option value="all">Mọi agent</option>'+trace.nodes.map(n=>`<option value="${n.id}">${esc(n.parent?nodeName(n):brand(n.provider)+" · Phiên gốc")}</option>`).join("");
  $("owner").value=owner;
  turns();
}
function turns(){
  const n=byId($("owner").value);
  $("turn").hidden=!n || n.turns.length<2;
  $("turn").innerHTML='<option value="all">Mọi lượt</option>'+(n?.turns.map((t,i)=>`<option value="${i}">Lượt ${i+1} · ${clock(t.start)}</option>`).join("")||"");
}
function toolKey(e){return [e.kind,e.name,e.ref,e.unresolved].join("|")}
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
      for(const e of t.events){
        if(chosen && chosen!==toolKey(e))continue;
        if(kind!=="all" && !(kind==="error"?e.error:kind==="agent"?["agent","bridge"].includes(e.kind):kind===e.kind))continue;
        rows.push({n,i,e,ts:e.start??e.end,ms:e.start!=null && e.end!=null?e.end-e.start:null});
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
  $("rows").innerHTML=rows.slice(0,limit).map(({n,i,e,ts,ms})=>{
    const target=byId(e.target);
    const sub=e.kind==="turn"?`<button data-turn="${i}" data-agent="${n.id}">Chi tiết →</button>`:e.ref?`<button data-ref="${e.ref}">↗ Mở phiên</button>`:target?`<button data-node="${target.id}">→ ${esc(nodeName(target))}</button>`:e.unresolved?" · Chưa nối ID":"";
    const u=e.usage;
    const tooltip=u?`Mới ${fmt(u.input)} · Đọc cache ${fmt(u.read)} · Ghi cache ${fmt(u.write)} · Đầu ra ${fmt(u.output)}`:"";
    return `<tr><td title="${day(ts)} ${clock(ts)}.${String(ts%1000).padStart(3,"0")} · ${e.start==null?"Kết thúc":"Bắt đầu"}">${day(trace.summary.start)!==day(trace.summary.end)?day(ts).slice(0,5)+" ":""}${clock(ts)}</td>
      <td><button class="row" data-node="${n.id}" title="${esc(nodeName(n))}"><i class="dot ${n.provider}"></i>${esc(agentName(n))}</button></td><td>${i+1}</td>
      <td><div class="row ${e.error?"error":""}"><span class="glyph ${e.kind==="llm"?n.provider:"tool"}">${icon(kinds[e.kind],14)}</span>${e.kind==="skill"?"Skill · ":""}${e.kind==="bridge"?(target?"Gọi CLI":"Gọi "+brand(e.name.toLowerCase())):esc(e.name)}${e.error?" · Lỗi":""}${sub}</div></td>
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
  const ticket=++selection;
  const next=await read("/api/session?id="+encodeURIComponent(id));
  if(ticket!==selection)return;
  const oldOwner=$("owner").value, oldTurn=$("turn").value;
  trace=next;
  if(!refresh){focusId=id;page=0;chosen=null;limit=80;$("kind").value="all";window.scrollTo(0,0)}
  if(!byId(focusId))focusId=id;
  $("detail").hidden=false;$("empty").hidden=true;
  filters(refresh&&byId(oldOwner)?oldOwner:"all");
  if(refresh&&[...$("turn").options].some(o=>o.value===oldTurn))$("turn").value=oldTurn;
  list();headline();graph();timeline();
  if(!refresh)history.replaceState(null,"","#"+id);
}
async function update(force=false){
  if(fetching)return;
  fetching=true;
  $("refresh").classList.add("busy");
  $("retry").disabled=true;
  try{
    const data=await read("/api/sessions");
    $("scope").textContent=data.scope;
    overview(data);
    const missing=Object.keys(data.sources||{}).filter(k=>!data.sources[k]);
    notice([missing.length?"Thiếu nguồn log "+missing.map(brand).join(", "):"",data.failed?`${data.failed} file chưa đọc được.`:""].filter(Boolean).join(" · "));
    if(data.revision===version&&!force&&trace)return;
    catalog=data.sessions;
    const id=trace?.summary.id||location.hash.slice(1);
    const current=catalog.find(s=>s.id===id)||catalog[0];
    if(!force && current && JSON.stringify(current)===JSON.stringify(trace?.summary))list();
    else if(current)await select(current.id,trace?.summary.id===current.id);
    else{
      trace=null;list();$("detail").hidden=true;$("empty").hidden=false;
      $("emptyTitle").textContent=`Chưa tìm thấy phiên trong ${data.scope}.`;
      $("emptyText").textContent="Mở Codex hoặc Claude Code trong thư mục project. Phiên sẽ xuất hiện khi CLI ghi log.";
    }
    version=data.revision;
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
    filters(d.agent);$("turn").value=d.turn;$("kind").value="all";limit=80;timeline();
    document.querySelector(".timeline").scrollIntoView({block:"start"});
  }else if(d.node||d.key){
    const fromTable=b.closest("table");
    if(d.node){focusId=d.node;page=0}
    chosen=d.key||null;limit=80;$("kind").value="all";
    filters(focusId);graph();timeline();
    if(d.key)document.querySelector(".timeline").scrollIntoView({block:"nearest"});
    else if(fromTable)$("workspace").scrollIntoView({block:"center"});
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
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!$("scrim").hidden)$("closeMenu").click()});
matchMedia("(max-width:1010px)").addEventListener("change",()=>drawer(false));
$("help").onclick=()=>$("guide").showModal();
$("dismiss").onclick=()=>$("guide").close();
new ResizeObserver(()=>{if(trace)graph()}).observe($("graph"));
setInterval(()=>{if(!document.hidden){syncTime();if(running)update()}},5000);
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
