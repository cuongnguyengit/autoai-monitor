"use strict";
(() => {
  const el=id=>document.getElementById(id);
  const home=el("mapHome"), map=el("sessionMap"), dialog=el("treeDialog");
  const viewport=el("treeViewport"), scene=el("treeScene"), info=el("mapInfo"), overview=el("treeOverview");
  const search=el("treeFind"), query=el("treeQuery"), folds=new Set();
  let source, data, tree, title, selected, found, matches=[], match=0, agentsOnly=false;
  let vertical, autoFit=true, saved, previousSize, positions, activePath, initialized=false, aspect;
  let x=0,y=0,z=1,calls=[];
  const label=(b,s)=>{b.title=s;b.setAttribute("aria-label",s)};
  const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
  const item=key=>data.cards.get(key)||data.links.get(key);
  const spot=key=>positions.get(key)||positions.get("n:"+item(key)?.node.id);
  function pathOf(a){
    const path=[];
    for(let p=spot(a.key);p;p=p.parent)if(p.a.type==="agent")path.unshift({id:p.a.node.id,title:p.a.title});
    return path;
  }
  function tone(a){
    if(a.kind==="bridge")return a.node.provider==="codex"?"claude":"codex";
    if(a.type!=="group"||a.kind==="llm")return a.node.provider==="codex"?"codex":"claude";
    return a.errors?"fault":a.unresolved?"warning":a.kind==="skill"?"skill":"tool";
  }
  function card(n){
    const a=n.a, u=a.node, isAgent=a.type==="agent", root=a===data.root;
    const cls=(root?" is-root":"")+(isAgent?" is-agent":" is-leaf")+(a.manual?" tc-attached":"")+" "+tone(a);
    let contents;
    if(isAgent){
      const badge=root?(source.summary.orphan?"Thiếu cha":"Gốc"):a.manual?"Thủ công":a.viaExec?"qua exec":a.children.length?fmt(a.children.length)+" con":"Agent";
      contents=`<span class="tc-top">${logo(u.provider)}<b>${brand(u.provider)}</b><em>${badge}</em></span>
        <strong>${esc(a.title)}</strong>
        <span class="tc-model">${esc(u.model||role(u))}</span>
        <span class="tc-stats">${icon("token",13)}${compact(u.usage?.total)}<i></i>${icon("clock",13)}${duration(u.ms)}</span>`;
    }else if(a.kind==="bridge"){
      const dest=tone(a);
      contents=`<span class="tc-glyph">${icon(dest,18)}</span>
        <span class="tc-text"><strong>${a.viaExec?"exec → ":""}${brand(dest)}</strong>
        <span>${cliState(a.entries[0].e)||"Gọi CLI"}</span></span><em>×${compact(a.count)}</em>`;
    }else{
      const type={llm:"Model",tool:"Công cụ",skill:"Skill",agent:"Agent",bridge:"Gọi CLI"}[a.kind]||"Sự kiện";
      const stat=a.unresolved?"Chưa nối ID":a.ref?"Phiên liên kết":a.errors?fmt(a.errors)+" lỗi":
        a.usage!=null?compact(a.usage)+" token":a.measured?duration(a.ms)+(a.measured<a.count?" *":""):"";
      contents=`<span class="tc-glyph">${icon(a.errors?"alert":a.ref?"link":kinds[a.kind],17)}</span>
        <span class="tc-text"><strong>${esc(a.title)}</strong><span>${type}${stat?" · "+stat:""}</span></span>
        <em>×${compact(a.count)}</em>`;
    }
    const foldButton=n.options.length?`<button class="tc-fold${n.side===-1?" left":""}" data-fold="${esc(a.key)}"
        aria-label="${n.kids.length?"Thu gọn":"Mở"} nhánh ${esc(a.title)}" aria-expanded="${!!n.kids.length}"
        title="${n.kids.length?"Thu gọn nhánh":"Mở nhánh"}">${icon(n.kids.length?"minus":"plus",13)}</button>`:"";
    return `<div class="tc-node${cls}" style="left:${n.x}px;top:${n.y}px;width:${n.w}px;height:${n.h}px">
      <button class="tc-face" title="${esc(a.title)}" data-card="${esc(a.key)}" aria-controls="mapInfo">${contents}</button>${foldButton}</div>`;
  }
  function draw(reflow=false){
    if(reflow||!aspect)aspect=viewport.clientWidth/Math.max(150,viewport.clientHeight-108);
    tree=mapLayout.layout(data,{vertical,onlyAgents:agentsOnly,closed:folds,aspect});
    positions=new Map(tree.nodes.map(n=>[n.a.key,n]));
    const {width:w,height:h,nodes,lines}=tree;
    const curves=lines.map(({n,d,hit,x,y,edge})=>`<g class="${edge?.manual?"tc-manual":tone(n.a)}${edge?" tc-link":""}${n.a.unresolved?" tc-dashed":""}" data-line="${esc(n.a.key)}">
      <path d="${d}"/><circle cx="${x}" cy="${y}" r="3"/>${edge?`<path class="tc-hit" d="${hit}" data-edge="${esc(edge.key)}"/>`:""}</g>`).join("");
    const arrows=lines.filter(l=>l.edge).map(({n,edge,midX,midY})=>{
      const dir=vertical||n.side>0?"right":"left";
      const text=edge.manual?"Liên kết thủ công · "+nodeName(edge.parentNode)+" và "+edge.title:
        edge.viaExec?"Codex → exec → Claude · "+edge.title:"Xem liên kết từ "+nodeName(edge.parentNode)+" đến "+edge.title;
      const transport=edge.viaExec&&!vertical;
      return `<button class="tc-arrow ${edge.manual?"tc-manual":tone(edge)}${transport?" tc-transport":""}" data-card="${esc(edge.key)}" style="left:${midX}px;top:${midY}px" title="${esc(text)}" aria-label="${esc(text)}">${transport?"exec":icon(edge.manual||edge.parentNode.provider!==edge.node.provider?"link":dir,13)}</button>`;
    }).join("");
    scene.style.width=w+"px";scene.style.height=h+"px";
    scene.innerHTML=`<svg class="tc-wires" width="${w}" height="${h}" aria-hidden="true">${curves}</svg>`+arrows+nodes.map(card).join("");
    const mini=overview.querySelector("svg");
    mini.setAttribute("viewBox",`0 0 ${w} ${h}`);
    mini.innerHTML=nodes.map(n=>`<rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="8" class="${tone(n.a)}"/>`).join("");
    mini.setAttribute("preserveAspectRatio","none");
    el("treeCount").textContent=fmt(data.agents.size)+(data.root.subtree.manual?" phiên và agent · ":" agent · ")+fmt(nodes.length)+" nút";
    el("treeAgents").hidden=data.agents.size===1&&!calls.length;
    const shortcut=el("treeCalls");
    shortcut.hidden=!calls.length;
    if(calls.length){
      shortcut.innerHTML=icon("link",17)+"<span>Gọi CLI</span>";
      label(shortcut,calls.length>1?"Xem liên kết CLI tiếp theo":"Xem liên kết CLI");
    }
    el("treeAgents").setAttribute("aria-pressed",String(agentsOnly));
    const direction=el("treeDirection");
    direction.innerHTML=icon(vertical?"map":"treeList",18);
    label(direction,vertical?"Chuyển sang cây ngang":"Chuyển sang cây dọc");
    el("treeExpand").innerHTML=icon(dialog.open?"close":"expand",17)+(dialog.open?"":"<span>Mở rộng</span>");
    label(el("treeExpand"),dialog.open?"Đóng bản đồ toàn màn hình":"Mở rộng bản đồ");
    updateMatches();highlight();
  }
  function highlight(){
    const key=selected||found;
    activePath=new Set();
    if(key){
      for(let n=spot(key);n;n=n.parent)activePath.add(n.a.key);
    }
    scene.classList.toggle("tc-tracing",!!key);
    for(const b of scene.querySelectorAll("[data-card]")){
      const k=b.dataset.card;
      const box=b.closest(".tc-node")||b;
      box.classList.toggle("tc-related",activePath.has(k.startsWith("l:")?"n:"+k.slice(2):k));
      box.classList.toggle("tc-selected",k===key);
      b.setAttribute("aria-expanded",String(k===selected));
    }
    for(const g of scene.querySelectorAll("[data-line]")){
      const related=activePath.has(g.dataset.line);
      g.classList.toggle("tc-related",related);
      if(related)g.parentElement.append(g);
    }
  }

  // Coordinates remain in CSS pixels. Zoom around a fixed point under the cursor or fingertips.
  function size(){
    const w=viewport.clientWidth,h=viewport.clientHeight;
    const pad=dialog.open?28:24,top=search.hidden?44:64,bottom=64;
    return {w,h,cx:w/2,cy:(h+top-bottom)/2,fit:Math.min(1.18,(w-pad*2)/tree.width,(h-top-bottom)/tree.height)};
  }
  function paint(){
    const s=size();
    if(!s.w||!s.h)return;
    previousSize=s;
    // Always leave a portion of the map in reach.
    x=clamp(x,48-tree.width*z,s.w-48);y=clamp(y,55-tree.height*z,s.h-58);
    scene.style.transform=`translate3d(${x}px,${y}px,0) scale(${z})`;
    scene.classList.toggle("tc-compact",z<.73);
    scene.classList.toggle("tc-overview",z<.37);
    scene.classList.toggle("tc-small",z<.19);
    el("treeHint").textContent=z<.55?"Chọn một nhánh để phóng tới và xem chi tiết":"Kéo để di chuyển · Chọn một nút để xem chi tiết";
    el("treeScale").textContent=(z<.1?+(z*100).toFixed(1):Math.round(z*100))+"%";
    el("treeIn").disabled=z>=2.6;
    el("treeOut").disabled=z<=s.fit*.65;
    const overflow=tree.width*z>s.w||tree.height*z>s.h;
    overview.hidden=!overflow||tree.nodes.length<4||s.w<300||s.h<215;
    el("treeHint").hidden=!overview.hidden||s.w<650;
    if(!overview.hidden){
      const maxW=s.w<540?75:125,maxH=s.w<540?58:86;
      const scale=Math.min(maxW/tree.width,maxH/tree.height);
      overview.style.width=Math.max(36,tree.width*scale)+"px";
      overview.style.height=Math.max(30,tree.height*scale)+"px";
      const frame=overview.querySelector("i");
      frame.style.left=-x/(tree.width*z)*100+"%";frame.style.top=-y/(tree.height*z)*100+"%";
      frame.style.width=s.w/(tree.width*z)*100+"%";frame.style.height=s.h/(tree.height*z)*100+"%";
    }
  }
  function zoom(value,cx=size().cx,cy=size().cy){
    autoFit=false;
    const next=clamp(value,size().fit*.65,2.6);
    x=cx-(cx-x)*next/z;y=cy-(cy-y)*next/z;z=next;paint();
  }
  function center(n,scale){
    if(!n)return;
    const s=size();
    autoFit=false;z=scale??clamp(z,.95,1.3);
    x=s.cx-(n.x+n.w/2)*z;y=s.cy-(n.y+n.h/2)*z;paint();
  }
  function fit(initial=false){
    const s=size();
    if(!s.w||!s.h)return;
    if(initial&&s.fit<.55&&!dialog.open){
      if(vertical&&tree.columns===1){
        autoFit=false;z=Math.min(1,(s.w-40)/tree.width);
        x=s.cx-tree.width*z/2;y=47;paint();
      }else if(tree.columns>1||tree.nodes.length>35){
        fit();
      }else center(tree.nodes[0],.85);
      return;
    }
    autoFit=true;z=s.fit;x=s.cx-tree.width*z/2;y=s.cy-tree.height*z/2;paint();
  }
  function restore(p){
    if(!p)return fit();
    ({x,y,z,autoFit}=p);
    if(autoFit)fit();else paint();
  }
  const pose=()=>({x,y,z,autoFit});
  let prior;
  function clearDetails(returnFocus=false){
    if(!selected)return;
    const key=selected;
    selected=null;info.hidden=true;info.replaceChildren();
    highlight();restore(prior);prior=null;
    if(returnFocus){
      const button=[...scene.querySelectorAll("[data-card]")].find(b=>b.dataset.card===key);
      (button||viewport).focus({preventScroll:true});
    }
  }
  function details(event){
    const a=item(selected);
    window.mapDetails.render(info,a,{
      rootId:data.root.node.id,path:pathOf(a),event,close:()=>clearDetails(true),focus,
      calls:data.agents.get(a.node.id).calls,inspect:key=>inspect(key),
      nextCall:calls.length>1?()=>openCall():null,
      timeline:(id,key,turn)=>{
        if(dialog.open)shrink();
        if(el("agentChat").open)el("agentChat").close();
        showEvents(id,key,turn);
      },
      linked:async (id,target)=>{
        if(target&&byId(target))return focus(target);
        try{
          await select(id);
          if(target&&byId(target))focus(target);
        }catch{if(dialog.open)shrink();notice("Phiên liên kết chưa có trong dữ liệu đã đồng bộ.")}
      },
      chatEnabled:!!window.agentUI&&!el("newChat").hidden&&!el("agentChat").open&&
        (a.manual?!!window.sessionList?.openChat&&!a.node.manualOrphan:!source.summary.orphan),
      chat:()=>{
        if(dialog.open)shrink();
        if(a.manual||(a===data.root&&a.subtree.manual))return window.sessionList.openChat(a.node.id);
        window.agentUI.open(source.summary);
      }
    });
  }
  function reveal(a){
    let changed=false;
    if(agentsOnly&&a.type==="group"&&a.kind!=="bridge"){agentsOnly=false;changed=true}
    let parent=a.type==="group"?a.node:a.parentNode;
    const seen=new Set();
    while(parent&&!seen.has(parent)){
      seen.add(parent);
      if(folds.delete("n:"+parent.id))changed=true;
      parent=data.agents.get(parent.id)?.parentNode;
    }
    if(changed)draw();
  }
  function inspect(key,keyboard=false,event){
    const a=item(key);if(!a)return;
    reveal(a);
    if(!selected)prior=pose();
    selected=a.key;info.hidden=false;
    details(event);highlight();
    const n=spot(key);
    if(a.type==="edge"&&n.parent){
      const p=n.parent;
      const spanW=Math.abs(p.x-n.x)+n.w,spanH=Math.abs(p.y-n.y)+n.h;
      const s=size();
      const scale=Math.min((s.w-50)/spanW,(s.h-110)/spanH);
      if(scale<.6)center(n);
      else center({x:Math.min(n.x,p.x),y:Math.min(n.y,p.y),w:spanW,h:spanH},Math.min(scale,1.1));
    }else center(n);
    if(keyboard)info.querySelector(".mdi-close")?.focus({preventScroll:true});
  }
  function focus(id){inspect("n:"+id)}
  function openCall(id){
    if(!calls.length)return;
    if(id){
      const target=calls.find(a=>a.type==="edge"&&a.node.id===id);
      if(target){expand();inspect(target.key);return}
    }
    const index=calls.findIndex(a=>a.key===selected);
    inspect(calls[(index+1)%calls.length].key);
  }
  function event(owner,turn,ordinal){
    const a=data.agents.get(owner), e=a?.node.turns[turn]?.events[ordinal];if(!e)return;
    const link=data.links.get("l:"+e.target);
    const group=link?.entries.some(v=>v.e===e)?link:a.groups.get(toolKey(e));
    inspect((group||a).key,false,e);
  }
  function expand(){
    if(dialog.open||!data)return;
    clearDetails();
    saved={pose:pose(),folds:[...folds],vertical,agentsOnly,aspect,id:data.root.node.id};
    home.style.height=home.getBoundingClientRect().height+"px";
    dialog.append(map);dialog.showModal();
    folds.clear();agentsOnly=false;found=null;
    draw(true);fit();viewport.focus({preventScroll:true});
  }
  function shrink(){
    if(!dialog.open)return;
    clearDetails();hideSearch();
    dialog.close();home.append(map);home.style.height="";
    const same=saved?.id===data.root.node.id;
    folds.clear();
    if(same){
      saved.folds.forEach(k=>folds.add(k));vertical=saved.vertical;agentsOnly=saved.agentsOnly;aspect=saved.aspect;
    }
    draw();restore(same?saved.pose:null);saved=null;
    el("treeExpand").focus({preventScroll:true});
  }
  function fullTree(){
    clearDetails();folds.clear();found=null;agentsOnly=false;draw(true);fit();
  }
  function updateMatches(){
    const phrase=fold(query.value.trim());
    matches=phrase?[...data.cards.values()].filter(a=>{
      if(agentsOnly&&a.type!=="agent"&&a.kind!=="bridge")return false;
      const detail=a.type==="agent"?[brand(a.node.provider),a.node.model,a.node.label,a.node.id]:[a.kind];
      return fold([a.title,...detail,a.manual?"Thủ công":a.viaExec?"Codex exec Claude":""].join(" ")).includes(phrase);
    }):[];
    match=Math.max(0,matches.findIndex(a=>a.key===found));
    if(found&&!matches.some(a=>a.key===found))found=null;
    el("treeMatches").textContent=phrase?(matches.length?match+1+"/"+matches.length:"0/0"):"";
    el("treeNext").disabled=el("treePrev").disabled=matches.length<2;
  }
  function find(delta){
    clearDetails();
    if(!delta)found=null;
    updateMatches();
    if(matches.length){
      match=(match+delta+matches.length)%matches.length;
      const a=matches[match];
      found=a.key;reveal(a);updateMatches();center(spot(found),1.05);
    }
    highlight();
  }
  function hideSearch(){
    search.hidden=true;el("treeSearch").setAttribute("aria-expanded","false");
    query.value="";found=null;
    if(data)highlight();
  }

  function gestures(){
    const pointers=new Map();
    let prev,drag=false,block=false;
    function gesture(){
      const [a,b]=pointers.values();
      if(!b)return a;
      return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.hypot(a.x-b.x,a.y-b.y)};
    }
    const point=e=>{
      const r=viewport.getBoundingClientRect();return {x:e.clientX-r.left,y:e.clientY-r.top};
    };
    viewport.onpointerdown=e=>{
      if(e.button!==0||pointers.size>1)return;
      if(!pointers.size){block=false;drag=false}
      pointers.set(e.pointerId,point(e));prev=gesture();
      // Capture the original element so an ordinary tap still activates its button.
      if(e.isTrusted)e.target.setPointerCapture?.(e.pointerId);
      if(pointers.size===2)block=drag=true;
    };
    viewport.onpointermove=e=>{
      if(!pointers.has(e.pointerId))return;
      pointers.set(e.pointerId,point(e));
      const cur=gesture(), dx=cur.x-prev.x,dy=cur.y-prev.y;
      if(!drag&&Math.hypot(dx,dy)<5)return;
      block=drag=true;autoFit=false;viewport.classList.add("tc-grab");
      x+=dx;y+=dy;
      if(cur.d&&prev.d)zoom(z*cur.d/prev.d,cur.x,cur.y);else paint();
      prev=cur;
    };
    viewport.onlostpointercapture=viewport.onpointerup=viewport.onpointercancel=e=>{
      if(!pointers.delete(e.pointerId))return;
      prev=gesture();
      if(!pointers.size)viewport.classList.remove("tc-grab");
    };
    viewport.onclick=e=>{
      if(block&&e.detail){block=false;return}
      const b=e.target.closest("[data-card],[data-edge],[data-fold]");
      if(!b){clearDetails();return}
      if(b.dataset.fold){
        const key=b.dataset.fold;
        clearDetails();found=null;
        const anchor=spot(key);
        if(!folds.delete(key))folds.add(key);
        draw();
        const next=spot(key);
        if(autoFit)fit();
        else{x+=(anchor.x-next.x)*z;y+=(anchor.y-next.y)*z;paint()}
        if(!e.detail)[...scene.querySelectorAll("[data-fold]")].find(b=>b.dataset.fold===key)?.focus({preventScroll:true});
      }else inspect(b.dataset.card||b.dataset.edge,!e.detail);
    };
    viewport.addEventListener("wheel",e=>{
      if(!dialog.open&&!e.ctrlKey&&!e.metaKey&&!map.contains(document.activeElement))return;
      e.preventDefault();
      const p=point(e);
      zoom(z*Math.exp(-clamp(e.deltaY*(e.deltaMode?15:1),-200,200)*.0025),p.x,p.y);
    },{passive:false});
    for(const type of ["gesturestart","gesturechange","gestureend"])viewport.addEventListener(type,e=>e.preventDefault(),{passive:false});
    viewport.onkeydown=e=>{
      if(e.ctrlKey||e.metaKey||e.altKey)return;
      const d={ArrowUp:[0,48],ArrowDown:[0,-48],ArrowRight:[-48,0],ArrowLeft:[48,0]}[e.key];
      if(d){autoFit=false;x+=d[0];y+=d[1];paint()}
      else if(["+","="].includes(e.key))zoom(z*1.25);
      else if(e.key==="-")zoom(z/1.25);
      else if(e.key==="0")fullTree();
      else return;
      e.preventDefault();
    };
    // Prevent browser auto-scrolling the clipped viewport when tabbing to an offscreen node.
    viewport.onfocusin=e=>{
      if(!e.target.matches(":focus-visible")||!e.target.dataset.card)return;
      const n=spot(e.target.dataset.card),s=size();
      if(n&&(x+n.x*z<0||x+(n.x+n.w)*z>s.w||y+n.y*z<32||y+(n.y+n.h)*z>s.h-60))center(n);
    };
    overview.onclick=e=>{
      const r=overview.getBoundingClientRect(),s=size();
      x=s.cx-(e.clientX-r.left)/r.width*tree.width*z;
      y=s.cy-(e.clientY-r.top)/r.height*tree.height*z;autoFit=false;paint();
    };
  }
  function init(){
    initialized=true;
    Object.assign(paths,{
      minus:"M5 12h14",expand:"M8 4H4v4m12-4h4v4M4 16v4h4m8 0h4v-4M4 4l5 5m11 11-5-5",
      fit:"M9 4H4v5m16 0V4h-5M4 15v5h5m6 0h5v-5M9 9h6v6H9Z",
      treeList:"M5 4v12q0 2 2 2h3M5 10h5M3 3h4v3H3zM11 8h9v4h-9zM11 16h9v4h-9z",
      alert:"M12 3 2 20h20ZM12 9v4m0 3v.3"
    });
    el("treeFit").innerHTML=icon("fit",17)+"<span>Vừa khung</span>";
    el("treeOut").innerHTML=icon("minus");
    el("treeFit").onclick=fullTree;
    el("treeIn").onclick=()=>zoom(z*1.25);
    el("treeOut").onclick=()=>zoom(z/1.25);
    el("treeScale").onclick=()=>zoom(1);
    el("treeExpand").onclick=()=>dialog.open?shrink():expand();
    el("treeCalls").onclick=()=>openCall();
    el("treeAgents").onclick=()=>{
      clearDetails();agentsOnly=!agentsOnly;found=null;folds.clear();draw();fit();
    };
    el("treeDirection").onclick=()=>{clearDetails();vertical=!vertical;draw(true);fit()};
    el("treeSearch").onclick=()=>{
      if(!search.hidden){hideSearch();return}
      search.hidden=false;el("treeSearch").setAttribute("aria-expanded","true");query.focus({preventScroll:true});
    };
    el("treePrev").onclick=()=>find(-1);el("treeNext").onclick=()=>find(1);
    el("treeFindClose").onclick=()=>{hideSearch();el("treeSearch").focus({preventScroll:true})};
    query.oninput=()=>find(0);
    query.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();find(e.shiftKey?-1:1)}};
    map.onkeydown=e=>{
      if(e.key==="Escape"){
        if(selected)clearDetails(true);
        else if(!search.hidden)el("treeFindClose").click();
        else if(dialog.open)shrink();
        e.preventDefault();
      }else if((e.ctrlKey||e.metaKey)&&e.key==="f"&&dialog.open){
        e.preventDefault();if(search.hidden)el("treeSearch").click();query.select();
      }
    };
    dialog.oncancel=e=>{e.preventDefault();if(selected)clearDetails(true);else shrink()};
    gestures();
    new ResizeObserver(()=>{
      if(!tree||!viewport.clientWidth||!viewport.clientHeight)return;
      const s=size(),p=previousSize;
      if(p&&s.w===p.w&&s.h===p.h)return;
      if(autoFit||!p){if(vertical&&!selected)draw(true);fit()}
      else if(selected)center(spot(selected),z);
      else{x+=s.cx-p.cx;y+=s.cy-p.cy;paint()}
    }).observe(viewport);
  }
  function reset(){
    if(dialog.open)shrink();
    clearDetails();hideSearch();source=tree=data=null;folds.clear();
    scene.replaceChildren();previousSize=null;
  }
  function show(next){
    if(!initialized)init();
    const name=displayTitle(next.summary);
    if(next===source&&name===title)return;
    const same=source?.summary.id===next.summary.id;
    const anchor=same&&spot(selected||found||data.root.key);
    if(!same){
      selected=found=prior=saved=null;folds.clear();agentsOnly=false;
      info.hidden=true;info.replaceChildren();hideSearch();
      vertical=viewport.clientWidth<560;
    }
    source=next;title=name;el("treeSession").textContent=name;
    data=mapLayout.build(source,nodeName,toolKey,(id,target)=>{
      if(target&&byId(target))return nodeName(byId(target));
      const s=nativeCatalog.find(v=>v.id===target)||catalog.find(v=>v.id===id);return s&&displayTitle(s);
    });
    if(!data){reset();return}
    const rank=a=>a.type==="edge"?0:a.ref?1:a.initialize?3:2;
    calls=[...data.agents.values()].flatMap(a=>a.calls).sort((a,b)=>rank(a)-rank(b));
    if(!same&&data.cards.size>35)vertical=true;
    if(selected&&!item(selected)){selected=null;info.hidden=true;info.replaceChildren()}
    const focused=scene.contains(document.activeElement)?document.activeElement.dataset.card:null;
    draw(!same);
    if(selected)details();
    if(!same||autoFit)fit(!same);
    else{
      const n=anchor&&spot(anchor.a.key);
      if(n){x+=(anchor.x-n.x)*z;y+=(anchor.y-n.y)*z}
      paint();
    }
    if(focused)[...scene.querySelectorAll("[data-card]")].find(b=>b.dataset.card===focused)?.focus({preventScroll:true});
  }
  window.sessionTree={show,focus,event,expand,reset,openCall};
})();
