"use strict";
// One card per real session and per distinct event group. References never own subtrees.
(() => {
  function build(trace, nameOf, groupKey, linkedTitle) {
    const agents=new Map(), cards=new Map(), links=new Map();
    const rootId=trace.summary.id;
    for(const node of trace.nodes) {
      const key="n:"+node.id;
      const a={key,node,type:"agent",title:nameOf(node),entries:[],children:[],branches:[],groups:new Map(),calls:[],
        subtree:{agents:1,tokens:node.usage?.total??null,
          partial:node.usage?.total==null||!!node.warnings?.some(w=>w.includes("token")||w.includes("dòng"))}};
      agents.set(node.id,a); cards.set(key,a);
    }
    const root=agents.get(rootId)||agents.values().next().value;
    if(!root)return null;
    for(const child of agents.values()) {
      const owner=agents.get(child.node.parent);
      if(!owner||owner===child||child===root)continue;
      child.parentNode=owner.node;
      child.manual=child.node.manual===true;
      owner.children.push(child.node);owner.branches.push(child);
      const edge={key:"l:"+child.node.id,node:child.node,parentNode:owner.node,type:"edge",
        title:child.title,manual:child.manual,entries:[],children:child.children,subtree:child.subtree};
      links.set(edge.key,edge);
    }
    for(const a of agents.values()){
      const n=a.node;
      n.turns.forEach((t,i)=>{
        for(const e of t.events) {
          const entry={e,t,i};
          a.entries.push(entry);
          if(e.unresolved)a.subtree.partial=true;
          const link=e.target&&links.get("l:"+e.target);
          // A manually grouped session is not evidence that the parent spawned it.
          if(link?.parentNode===n&&!link.manual&&!e.ref&&!e.unresolved&&["bridge","agent"].includes(e.kind)){
            link.entries.push(entry);
            if(e.kind==="bridge"){
              if(!a.calls.includes(link))a.calls.push(link);
              if(e.viaExec)agents.get(e.target).viaExec=link.viaExec=true;
            }
            continue;
          }
          const group=groupKey(e);
          let b=a.groups.get(group);
          if(!b){
            const dest=n.provider==="codex"?"Claude":"Codex";
            const title=e.ref&&linkedTitle(e.ref,e.target)||(e.kind==="bridge"?dest:e.name);
            const key="g:"+n.id+"/"+group;
            b={key,node:n,type:"group",parentNode:n,title,entries:[],children:[],
              kind:e.kind,ref:e.ref,unresolved:e.unresolved,viaExec:e.viaExec,ephemeral:e.ephemeral,
              initialize:e.initialize,count:0,errors:0,ms:0,measured:0,usage:null};
            a.groups.set(group,b);cards.set(key,b);
            if(e.kind==="bridge")a.calls.push(b);
          }
          b.entries.push(entry);b.count++;
          if(e.error)b.errors++;
          if(e.start!=null&&e.end!=null&&e.end>=e.start){b.ms+=e.end-e.start;b.measured++}
          if(e.usage)b.usage=(b.usage??0)+e.usage.total;
        }
      });
      const priority=b=>b.kind==="bridge"||b.unresolved||b.ref?0:b.kind==="llm"?1:b.kind==="skill"?2:3;
      a.branches.push(...[...a.groups.values()].sort((x,y)=>priority(x)-priority(y)||y.count-x.count));
    }
    // Iterative postorder also handles unusually deep traces.
    const queue=[root],seen=new Set([root]);
    for(const owner of queue){
      owner.branches=owner.branches.filter(b=>{
        if(seen.has(b))return false;
        seen.add(b);
        if(b.type==="agent")queue.push(b);
        return true;
      });
    }
    for(let i=queue.length-1;i>0;--i){
      const a=queue[i],parent=agents.get(a.parentNode.id),u=parent.subtree;
      u.agents+=a.subtree.agents;u.partial||=a.subtree.partial;
      if(a.manual||a.subtree.manual)u.manual=true;
      if(a.subtree.tokens!=null)u.tokens=(u.tokens??0)+a.subtree.tokens;
    }
    return {root,cards,links,agents};
  }

  function layout(data,{vertical=false,onlyAgents=false,closed=new Set(),aspect=0}={}){
    const nodes=[], lines=[];
    const w=vertical?246:218, leafWidth=vertical?226:192;
    const gap=vertical?12:14, lane=65;
    function add(a,parent,depth){
      const leaf=a.type==="group";
      const n={a,parent,depth,kids:[],w:leaf?leafWidth:w,h:leaf?60:108,x:0,y:0,side:1};
      n.options=leaf?[]:a.branches.filter(b=>!onlyAgents||b.type==="agent"||b.kind==="bridge");
      nodes.push(n);
      if(parent)parent.kids.push(n);
      return n;
    }
    const root=add(data.root,null,0);
    for(const n of nodes){
      if(!closed.has(n.a.key))for(const b of n.options)add(b,n,n.depth+1);
    }
    let columns=1;
    if(vertical){
      // Each branch stays together. Use extra columns when a tall tree would shrink to a strip.
      let pitch=w+36;
      for(let i=nodes.length-1;i>=0;i--){
        const n=nodes[i];
        n.span=n.h+gap+n.kids.reduce((total,k)=>total+k.span,0);
        pitch=Math.max(pitch,n.depth*36+n.w+28);
      }
      let lanes=[root.kids],best=Math.max(pitch,aspect*root.span);
      if(aspect>0&&nodes.length>14&&root.kids.length>1){
        const ordered=root.kids.slice().sort((a,b)=>b.span-a.span);
        for(let count=2;count<=ordered.length&&pitch*count<best;count++){
          const trial=Array.from({length:count},()=>({height:0,kids:[]}));
          for(const k of ordered){
            const dest=trial.reduce((a,b)=>b.height<a.height?b:a);
            dest.kids.push(k);dest.height+=k.span;
          }
          const cost=Math.max(pitch*count,aspect*(root.h+60+Math.max(...trial.map(t=>t.height))));
          if(cost<best){best=cost;lanes=trial.map(t=>t.kids)}
        }
      }
      columns=lanes.length;
      root.x=(columns-1)*pitch/2;
      lanes.forEach((kids,col)=>{
        const stack=kids.slice().reverse();
        let y=root.h+(columns>1?58:gap);
        while(stack.length){
          const a=stack.pop();
          a.x=col*pitch+a.depth*36;a.y=y;y+=a.h+gap;
          for(let i=a.kids.length-1;i>=0;i--)stack.push(a.kids[i]);
        }
      });
    }else{
      for(let i=nodes.length-1;i>=0;i--){
        const n=nodes[i];
        n.span=Math.max(n.h,n.kids.reduce((s,k)=>s+k.span,0)+Math.max(0,n.kids.length-1)*gap);
      }
      // Balance wide fan-outs about the root. Keep each descendant on its parent's side.
      const wings=[[],[]],sums=[0,0];
      const split=root.kids.length>1&&(root.span>620||root.kids.length>=7);
      for(const n of root.kids){
        const side=split&&sums[1]<sums[0]?1:0;
        wings[side].push(n);sums[side]+=n.span+gap;
      }
      function spread(parent,kids,side){
        const length=kids.reduce((s,b)=>s+b.span,0)+(kids.length-1)*gap;
        let y=parent.y+(parent.h-length)/2;
        for(const child of kids){
          child.side=side;
          child.x=parent.x+(side===1?parent.w+lane:-child.w-lane);
          child.y=y+(child.span-child.h)/2;
          y+=child.span+gap;
        }
      }
      spread(root,wings[0],1);spread(root,wings[1],-1);
      for(let i=1;i<nodes.length;i++)spread(nodes[i],nodes[i].kids,nodes[i].side);
    }
    let left=0,top=0,right=0,bottom=0;
    for(const n of nodes){
      left=Math.min(left,n.x);top=Math.min(top,n.y);
      right=Math.max(right,n.x+n.w);bottom=Math.max(bottom,n.y+n.h);
    }
    for(const n of nodes){n.x-=left;n.y-=top}
    for(const n of nodes){
      const p=n.parent;if(!p)continue;
      const s=n.side, y=n.y+n.h/2, py=p.y+p.h/2;
      const x=s>0?n.x-1:n.x+n.w+1, px=s>0?p.x+p.w:p.x;
      const mid=(px+x)/2;
      const edge=n.a.type==="agent"?data.links.get("l:"+n.a.node.id):null;
      const bus=columns>1&&p===root;
      const start=bus?"M"+(p.x+p.w/2)+" "+(p.y+p.h)+"v26H"+(n.x-25):"M"+(p.x+12)+" "+(p.y+p.h);
      const d=vertical?start+"V"+(y-9)+"q0 9 9 9H"+x:
        "M"+px+" "+py+"C"+mid+" "+py+" "+mid+" "+y+" "+x+" "+y;
      // Shared trunks belong to several calls. Only their final branch is unambiguous.
      const hit=vertical?"M"+(n.x-24)+" "+(y-14)+"v5q0 9 9 9H"+x:d;
      lines.push({n,d,hit,edge,x,y,midX:vertical?x-12:mid,midY:vertical?y:(py+y)/2});
    }
    return {nodes,lines,width:right-left,height:bottom-top,vertical,columns};
  }
  const api={build,layout};
  if(typeof module==="object"&&module.exports)module.exports=api;
  else window.mapLayout=api;
})();
