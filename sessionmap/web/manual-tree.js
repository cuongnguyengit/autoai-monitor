"use strict";
// Manual links change the presentation of native roots, never their event history.
(() => {
  const usageFields=["input","read","write","output","reasoning","total"];
  const totalOf=s=>s.total??s.usage?.total;
  const countOf=s=>s.count??(s.members?.length || 1+(s.branches?.length||0));

  function ownTotal(s){
    const branches=s.branches||[];
    if(!Number.isFinite(totalOf(s))||branches.length!==countOf(s)-1||
       branches.some(b=>!Number.isFinite(b.total)))return null;
    const own=totalOf(s)-branches.reduce((sum,b)=>sum+b.total,0);
    return own<0||(!own && s.partial && branches.length)?null:own;
  }

  // Match index.normalize: Codex reports turn bounds, Claude reports event bounds.
  function activeTime(nodes){
    const spans=[];
    for(const n of nodes)for(const t of n.turns||[]){
      for(const {start,end} of n.provider==="codex"?[t]:(t.events||[])){
        if(Number.isFinite(start)&&Number.isFinite(end)&&end>=start)spans.push([start,end]);
      }
    }
    if(!spans.length)return null;
    spans.sort((a,b)=>a[0]-b[0]);
    let total=0,last=-Infinity;
    for(const [start,end] of spans){
      total+=Math.max(0,end-Math.max(start,last));
      last=Math.max(last,end);
    }
    return total;
  }

  function create(sessions,parents){
    const native=new Map(sessions.map(s=>[s.id,s])),children=new Map(),parent=new Map();
    const owner=new Map();
    for(const s of native.values()){
      for(const [id] of s.members||[])owner.set(id,s.id);
      for(const b of s.branches||[])owner.set(b.id,s.id);
    }
    for(const [id,to] of Object.entries(parents||{})){
      if(id===to||!native.has(id)||!native.has(to))continue;
      parent.set(id,to);
      if(!children.has(to))children.set(to,[]);
      children.get(to).push(id);
    }
    // Start from known roots. A component trapped in a cycle has no trusted
    // root, so leave each of its original sessions independent.
    const top=new Map(),families=new Map();
    for(const id of native.keys()){
      if(parent.has(id))continue;
      const family=[id];
      for(const member of family){
        top.set(member,id);
        for(const child of children.get(member)||[])family.push(child);
      }
      families.set(id,family);
    }
    for(const id of native.keys()){
      if(top.has(id))continue;
      parent.delete(id);
      top.set(id,id);
      families.set(id,[id]);
    }
    const rootOf=id=>top.get(id)??top.get(owner.get(id))??id;
    const members=id=>(families.get(rootOf(id))||[]).slice();

    // A move carries the entire branch. Detach removes only the explicitly selected edges.
    function selection(ids){
      const blocked=new Set(),ancestors=new Set();
      let linked=0,nested=false;
      for(const id of ids){
        if(!parent.has(id)){
          for(const member of families.get(id)||[])if(member!==id)blocked.add(member);
          continue;
        }
        linked++;
        blocked.add(rootOf(id));
        for(let p=parent.get(id);p&&!ancestors.has(p);p=parent.get(p)){
          ancestors.add(p);
          if(ids.has(p))nested=true;
        }
      }
      return {blocked,linked,nested};
    }

    function project(group,details){
      const first=group[0];
      if(group.length===1 && (!parent.size||!first.links?.some(r=>rootOf(r.root)!==r.root)))return first;
      const links=new Map();
      for(const s of group)for(const {from,root,target} of s.links||[]){
        const link={from,root:rootOf(root),target};
        links.set(JSON.stringify([from,link.root,target]),link);
      }
      if(group.length===1)return {...first,links:[...links.values()]};
      const usage={},cliCalls={},providers=new Set();
      const out={...first,ms:null,usage:null,total:null,members:[],branches:[],count:0,
        tools:0,requests:0,errors:0,unresolved:0,partial:false};
      for(const s of group){
        out.start=Math.min(out.start,s.start);
        out.end=Math.max(out.end,s.end);
        out.count+=countOf(s);
        for(const key of ["tools","requests","errors","unresolved"])out[key]+=s[key]||0;
        out.partial||=!!s.partial||!Number.isFinite(totalOf(s));
        if(Number.isFinite(totalOf(s)))out.total=(out.total??0)+totalOf(s);
        if(s.usage)for(const key of usageFields)usage[key]=(usage[key]||0)+(s.usage[key]||0);
        for(const p of s.providers||[s.provider])providers.add(p);
        for(const p of ["codex","claude"]){
          if(s.cliCalls?.[p])cliCalls[p]=(cliCalls[p]||0)+s.cliCalls[p];
        }
        if(s.members?.length){
          for(const [id,label,model] of s.members)out.members.push([id,label,model]);
        }else out.members.push([s.id,s.label,s.model]);
        if(s!==first){
          const {id,title,label,model,provider}=s;
          const total=details?.has(id)?(details.get(id).usage?.total??null):ownTotal(s);
          const branch={id,title,label,model,provider,total,parent:parent.get(id),manual:true};
          if(s.orphan||native.get(id)?.orphan||details?.get(id)?.orphan)branch.manualOrphan=true;
          out.branches.push(branch);
        }
        for(const b of s.branches||[])out.branches.push(b);
      }
      if(Object.keys(usage).length)out.usage={...usage,total:out.total};
      out.providers=[...providers].sort();
      if(Object.keys(cliCalls).length)out.cliCalls=cliCalls;
      if(links.size)out.links=[...links.values()];
      return out;
    }

    const summaries=new Map();
    for(const [id,family] of families)summaries.set(id,project(family.map(uid=>native.get(uid))));
    const roots=[...summaries.values()].sort((a,b)=>b.end-a.end);
    const summary=id=>summaries.get(rootOf(id));

    function projectNode(node,source){
      let out=node;
      if(node.id===source.id && parent.has(node.id)){
        out={...node,parent:parent.get(node.id),manual:true};
        if(node.orphan||source.orphan||native.get(node.id)?.orphan)out.manualOrphan=true;
        delete out.orphan;
      }
      // A link remains a reference even when its target now lives in the
      // same tree. Dropping ref would turn an existing call into a spawn.
      let turns;
      node.turns?.forEach((t,i)=>{
        if(!t.events?.some(e=>e.ref&&rootOf(e.ref)!==e.ref))return;
        turns??=node.turns.slice();
        turns[i]={...t,events:t.events.map(e=>e.ref&&rootOf(e.ref)!==e.ref?{...e,ref:rootOf(e.ref)}:e)};
      });
      return turns?{...out,turns}:out;
    }

    function merge(id,traces){
      const available=new Map(traces.filter(t=>t?.summary).map(t=>[t.summary.id,t]));
      const group=members(id).map(uid=>available.get(uid));
      if(!group.length||group.some(t=>!t?.nodes?.some(n=>n.id===t.summary.id)))
        throw Error("Thiếu dữ liệu phiên để ghép cây.");
      if(group.length===1 && !parent.size)return group[0];
      const byId=new Map();
      for(const t of group)for(const n of t.nodes){
        // A live native relink during the separate reads can otherwise make
        // both responses claim the same child and add its tokens twice.
        if(byId.has(n.id))throw Error("Cây phiên đã thay đổi. Hãy tải lại dữ liệu.");
        byId.set(n.id,projectNode(n,t.summary));
      }
      const nodes=[...byId.values()];
      const projected=project(group.map(t=>t.summary),byId);
      if(group.length===1){
        const only=group[0];
        if(projected===only.summary&&nodes.every((n,i)=>n===only.nodes[i]))return only;
        return {summary:projected,nodes};
      }
      return {summary:{...projected,ms:activeTime(nodes)},nodes};
    }
    return {roots,rootOf,members,summary,merge,selection};
  }
  window.manualTree={create};
})();
