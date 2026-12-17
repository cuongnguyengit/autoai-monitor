"use strict";
// This document has an opaque origin, no network access and no access to Chat.
const view=document.getElementById("view");
const report=()=>parent.postMessage({diagramHeight:view.offsetHeight},"*");
let src, theme="light", rendering=false;
new ResizeObserver(report).observe(view);
addEventListener("message",e=>{
  if(e.source!==parent)return;
  const next=e.data?.diagramTheme;
  if(next==="light"||next==="dark"){
    if(next===theme)return;
    document.documentElement.dataset.theme=theme=next;
  }else if(src===undefined&&typeof e.data?.diagram==="string"){
    src=e.data.diagram;
    if(src.length>16000||/^\s*(?:%%\{|---\s*$|click\s)/mi.test(src)){
      src=null;
      view.textContent="Không dựng được sơ đồ này. Mở mã nguồn để xem cú pháp.";
      return;
    }
  }else return;
  if(typeof src==="string"&&!rendering)render();
});
async function render(){
  const current=theme;
  rendering=true;
  try{
    mermaid.initialize({startOnLoad:false,securityLevel:"strict",htmlLabels:false,theme:current==="dark"?"dark":"neutral",
      maxTextSize:16000,maxEdges:240,suppressErrorRendering:true,flowchart:{htmlLabels:false}});
    const {svg}=await mermaid.render("graph",src);
    const node=new DOMParser().parseFromString(svg,"image/svg+xml").documentElement;
    if(node.localName!=="svg")throw new Error();
    node.querySelectorAll("script,foreignObject,iframe,object,embed,image,animate,set").forEach(n=>n.remove());
    for(const n of [node,...node.querySelectorAll("*")])for(const a of [...n.attributes])
      if(/^on/i.test(a.name)||a.localName==="href"&&!a.value.startsWith("#"))n.removeAttributeNode(a);
    view.replaceChildren(document.importNode(node,true));
  }catch{
    view.textContent="Không dựng được sơ đồ này. Mở mã nguồn để xem cú pháp.";
  }
  rendering=false;
  if(theme!==current)render();
  else report();
}
