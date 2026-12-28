"use strict";
(() => {
  // Only validated web URLs navigate. Local files use the workspace preview handler.
  const make = (tag, cls, value) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (value != null) node.textContent = value;
    return node;
  };

  function link(label, raw) {
    const live=window.monitorArtifacts?.idFor?.(raw);
    if(live){
      const button=make("button","md-local-file",label||"Mở artifact");
      button.type="button";button.dataset.ext="live";button.title="Mở trong thư viện Artifacts";
      button.onclick=()=>{if(window.monitorArtifacts.idFor(raw)===live)window.monitorArtifacts.open(live)};
      return button;
    }
    // A pasted link for another workspace must not open an unrelated daemon.
    if(/^https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?\/a\/art_/i.test(raw))return null;
    if (!/^https?:\/\//i.test(raw) || /[\s\\\x00-\x1f\x7f]/.test(raw)) return null;
    let url;
    try { url = new URL(raw); } catch { return null; }
    if (!url.hostname || url.username || url.password) return null;
    const a = make("a", "", label || raw);
    a.href = url.href;
    a.target = "_blank";
    a.rel = "noopener noreferrer nofollow";
    a.referrerPolicy = "no-referrer";
    a.title = url.href;
    return a;
  }

  const extensions = new Set(("html htm md markdown mdx rst pdf " +
    "py pyi js jsx mjs cjs ts tsx mts cts vue svelte css scss sass less rs go c h cpp hpp cc cs java kt " +
    "swift dart rb php lua scala ex exs ps1 psm1 sh bash zsh bat cmd").split(" "));
  function fileButton(label, raw) {
    if (raw.length > 2048) return null;
    if (raw.startsWith("<") && raw.endsWith(">")) raw = raw.slice(1, -1);
    try { raw = decodeURIComponent(raw); } catch { return null; }
    if (/^file:\/\/\/(?![\\/])/i.test(raw)) raw = raw.slice(7).replace(/^\/(?=[a-z]:[\\/])/i, "");
    const m = /^(.+\.([a-z0-9]+))(?:#L([1-9]\d{0,8})(?:-L?([1-9]\d{0,8}))?|:([1-9]\d{0,8})(?::\d{1,9})?|#page=([1-9]\d{0,8}))?$/i.exec(raw);
    if (!m || !extensions.has(m[2].toLowerCase())) return null;
    const path = m[1], ext = m[2].toLowerCase(), line = m[3] || m[5];
    // Reject authorities, other URI schemes, queries and control characters after decoding.
    const local = path.replace(/^[a-z]:[\\/]/i, "");
    if (/^(?:\\|\/[\\/]|www\.)/i.test(path) || !/^[\p{L}\p{M}\p{N}_.+%()@~ \[\]\\/-]+$/u.test(local) ||
        (!/[\\/]/.test(path) && path.includes("@")) || (m[4] && +m[4] < +line) || (m[6] && ext !== "pdf")) return null;
    const button = make("button", "md-local-file", label || raw);
    button.type = "button";
    button.title = raw;
    button.dataset.localFile = path;
    button.dataset.ext = ext;
    if (line) button.dataset.line = line;
    if (m[4]) button.dataset.endLine = m[4];
    if (m[6]) button.dataset.page = m[6];
    return button;
  }

  // A path prefix allows spaces. For an unquoted bare filename, don't absorb preceding prose.
  const boundary = /(?<![^\s"'“‘\x60(<\[])/;
  // Consume other URI candidates whole so parentheses within them cannot start a file mention.
  const remote = /(?!file:\/\/\/(?!\/))(?:[a-z][a-z0-9+.-]+:(?!\d)|\/\/|\\\\|www\.)[^\s<>"\x60]+/;
  const prefix = /(?:file:\/\/\/(?:[a-z]:\/)?|[a-z]:[\\/]|\/(?![\\/])|[\p{L}\p{M}\p{N}_.+%~@-]+[\\/])/u;
  const pathTail = /[\p{L}\p{M}\p{N}_.+%()@~ \[\]\\/-]{1,1536}?/u;
  const bare = /(?!\()[\p{L}\p{M}\p{N}_.+%()@~-]{1,256}?/u;
  const ending = /\.[a-z0-9]{1,12}(?:#L\d+(?:-L?\d+)?|:\d+(?::\d+)?|#page=\d+)?(?=$|[\s"'”’\x60)>\],;!]|[.?:](?=$|\s))/;
  const mention = boundary.source + "(?:(" + remote.source + ")|((?:" + prefix.source + pathTail.source +
    "|" + bare.source + ")" + ending.source + "))";
  function localText(parent, text) {
    text = String(text ?? "");
    let at = 0;
    for (const m of text.matchAll(new RegExp(mention, "giu"))) {
      if (!m[2]) continue;
      const button = fileButton(m[0], m[0]);
      if (!button) continue;
      if (m.index > at) parent.append(text.slice(at, m.index));
      parent.append(button);
      at = m.index + m[0].length;
    }
    if (at < text.length) parent.append(text.slice(at));
  }

  function reference(text) {
    const label = /^([^\]\n]{0,512})\]\(/.exec(text);
    if (!label) return null;
    // Balance nested parentheses in filenames without interpreting any HTML.
    let level = 1;
    for (let i = label[0].length; i < text.length; i++) {
      if (text[i] === "(") level++;
      if (text[i] === ")" && !--level) return [text.slice(0, i + 1), label[1], text.slice(label[0].length, i)];
    }
    return null;
  }

  const markup = /\\[\\\x60*_[\]~|!()<>]|!?\[|<?https?:\/\/[^\s<>"\x60]+|\x60+|\*+|_+|~~/;
  function inline(parent, text, depth = 0) {
    if (depth > 5) { parent.append(text); return; }
    const marks = new RegExp(markup.source + "|" + mention, "giu");
    let at = 0, m;
    while ((m = marks.exec(text))) {
      const token = m[0], from = marks.lastIndex;
      let end = from, part;
      if (m[1]) {
        part = token;
      } else if (m[2]) {
        part = fileButton(token, token);
      } else if (token[0] === "\\") {
        part = token[1];
      } else if (token === "[" || token === "![") {
        // Limit look-ahead on unfinished links while a reply is streaming.
        const ref = reference(text.slice(from, from + 3072));
        if (!ref) continue;
        end += ref[0].length;
        part = token === "![" ? (window.chatOutputs?.image(ref[1], ref[2]) || make("span", "md-image", ref[1] || "Ảnh"))
          : link(ref[1], ref[2]) || fileButton(ref[1], ref[2]) || text.slice(m.index, end);
      } else if (/^<?https?:/i.test(token)) {
        let raw = token.replace(/^</, "").replace(/[.,;:!?]+$/, "");
        const extra = (raw.match(/\)/g) || []).length - (raw.match(/\(/g) || []).length;
        let cut = raw.length;
        while (raw.length - cut < extra && raw[cut - 1] === ")") cut--;
        raw = raw.slice(0, cut);
        end = m.index + raw.length + Number(token[0] === "<");
        if (token[0] === "<" && text[end] === ">") end++;
        part = link(raw, raw);
      } else {
        const code = token[0] === "\x60";
        if (!code && (token.length > 3 || /\s/.test(text[from]) ||
            (token[0] === "_" && /\w/.test(text[m.index - 1] || "")))) continue;
        const rest = text.slice(from, from + 8192);
        let close = rest.indexOf(token);
        while (!code && close >= 0 && (rest[close - 1] === token[0] ||
               rest[close + token.length] === token[0] || /\s/.test(rest[close - 1] || ""))) {
          close = rest.indexOf(token, close + token.length);
        }
        if (close <= 0) continue;
        const value = rest.slice(0, close);
        end = from + close + token.length;
        if (code) {
          part = make("code");
          const file = fileButton(value, value);
          if (file) part.append(file);
          else part.textContent = value;
        }
        else {
          part = make(token === "~~" ? "del" : token.length === 1 ? "em" : "strong");
          const inner = token.length === 3 ? make("em") : part;
          if (inner !== part) part.append(inner);
          inline(inner, value, depth + 1);
        }
      }
      if (!part) continue;
      if (m.index > at) parent.append(text.slice(at, m.index));
      parent.append(part);
      at = marks.lastIndex = end;
    }
    if (at < text.length) parent.append(text.slice(at));
  }

  const keywords = new Set(("as async await break case catch class const continue def do else elif enum except export " +
    "extends false finally fn for from function if import in interface let match new none null of package pass " +
    "private public raise return static struct switch this throw true try type undefined using var while with yield " +
    "select insert update delete join where into order by limit values create table group having and or not").split(" "));
  function highlight(code, source, language) {
    if (!language || /^(text|txt|plain|plaintext|log|output|diff)$/i.test(language)) {
      code.textContent = source;
      return;
    }
    const lexical = /\/\/[^\n]*|#[^\n]*|--[ \t][^\n]*|\/\*[\s\S]*?(?:\*\/|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|\x60(?:\\.|[^\x60\\])*\x60?|\b(?:0x[\da-f]+|\d+(?:\.\d+)?)\b|[A-Za-z_$][\w$]*/gi;
    let at = 0, m, count = 0;
    while ((m = lexical.exec(source)) && count < 3000) {
      const value = m[0];
      let cls;
      if (/^(?:#|\/|--)/.test(value)) cls = "comment";
      else if (/^["'\x60]/.test(value)) cls = source[lexical.lastIndex] === ":" ? "field" : "string";
      else if (/^\d/.test(value)) cls = "number";
      else if (keywords.has(value.toLowerCase())) cls = "keyword";
      else if (source[lexical.lastIndex] === "(") cls = "fn";
      else continue;
      if (m.index > at) code.append(source.slice(at, m.index));
      code.append(make("span", "md-" + cls, value));
      at = lexical.lastIndex;
      count++;
    }
    if (at < source.length) code.append(source.slice(at));
  }

  function snippet(parent, source, info, onError) {
    const name = info.trim().split(/\s+/, 1)[0];
    const language = /^[\w.+#-]{1,36}$/.test(name) ? name : "";
    const frame = make("div", "md-snippet"), bar = make("div", "md-codebar");
    const pre = make("pre"), code = make("code"), copy = make("button", "md-copy", "Sao chép");
    copy.type = "button";
    copy.setAttribute("aria-label", "Sao chép đoạn mã");
    copy.setAttribute("aria-live", "polite");
    let reset;
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(source);
        copy.textContent = "Đã sao chép";
        clearTimeout(reset);
        reset = setTimeout(() => { copy.textContent = "Sao chép"; }, 1600);
      } catch {
        onError?.("Không thể sao chép tự động. Hãy chọn đoạn mã để sao chép.", false);
      }
    };
    bar.append(make("span", "", language || "Mã nguồn"), copy);
    highlight(code, source, language);
    pre.tabIndex = 0;
    pre.append(code);
    frame.append(bar, pre);
    window.chatOutputs?.snippet(frame, pre, source, language);
    parent.append(frame);
  }

  // Escaped pipes and pipes inside inline code belong to their original cell.
  function cells(line) {
    const row = [], text = line.trim();
    let start = text[0] === "|" ? 1 : 0, quoting = false;
    for (let i = start; i < text.length; i++) {
      if (text[i] === "\\") i++;
      else if (text[i] === "\x60") quoting = !quoting;
      else if (text[i] === "|" && !quoting) {
        row.push(text.slice(start, i).trim());
        start = i + 1;
      }
    }
    if (start < text.length) row.push(text.slice(start).trim());
    return row;
  }

  function tableAt(lines, i) {
    if (!lines[i]?.includes("|") || !lines[i + 1]?.includes("|")) return null;
    const rules = cells(lines[i + 1]);
    if (!rules.length || rules.length > 40 || !rules.every(c => /^:?-+:?$/.test(c))) return null;
    return cells(lines[i]).length === rules.length ? rules : null;
  }

  function table(parent, lines, i, rules) {
    const wrap = make("div", "md-grid"), element = make("table");
    const head = make("thead"), body = make("tbody");
    wrap.tabIndex = 0;
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", "Bảng nội dung");
    function add(target, values) {
      const tr = make("tr");
      for (const [index, rule] of rules.entries()) {
        const cls = rule.endsWith(":") ? (rule.startsWith(":") ? "md-center" : "md-right") : "";
        const cell = make(target === head ? "th" : "td", cls);
        if (target === head) cell.scope = "col";
        inline(cell, values[index] || "");
        tr.append(cell);
      }
      target.append(tr);
    }
    add(head, cells(lines[i]));
    i += 2;
    while (i < lines.length && lines[i].includes("|") && !fence.test(lines[i])) {
      const row = cells(lines[i]);
      if (row.length !== rules.length) break;
      add(body, row);
      i++;
    }
    element.append(head, body);
    wrap.append(element);
    parent.append(wrap);
    return i;
  }

  const fence = /^ {0,3}(\x60{3,}|~{3,})(.*)$/;
  const heading = /^ {0,3}(#{1,6})\s+(.+)$/;
  const quote = /^ {0,3}> ?/;
  const rule = /^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/;
  const item = /^([ \t]*)([-+*]|\d{1,9}[.)])([ \t]+)(.*)$/;
  function blocks(parent, lines, onError, depth = 0) {
    if (depth >= 8) { parent.append(make("p", "", lines.join("\n"))); return; }
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      let m;
      if (!line.trim()) { i++; continue; }
      if ((m = fence.exec(line))) {
        const start = ++i;
        while (i < lines.length) {
          const close = fence.exec(lines[i]);
          if (close && close[1][0] === m[1][0] && close[1].length >= m[1].length && !close[2].trim()) break;
          i++;
        }
        const source = lines.slice(start, i).join("\n") + (i < lines.length && i > start ? "\n" : "");
        snippet(parent, source, m[2], onError);
        i++;
      } else if ((m = heading.exec(line))) {
        const title = make("h" + m[1].length);
        inline(title, m[2].replace(/\s+#+\s*$/, ""));
        parent.append(title);
        i++;
      } else if (rule.test(line)) {
        parent.append(make("hr"));
        i++;
      } else if (quote.test(line)) {
        const content = [], block = make("blockquote");
        while (i < lines.length && quote.test(lines[i])) content.push(lines[i++].replace(quote, ""));
        blocks(block, content, onError, depth + 1);
        parent.append(block);
      } else if ((m = item.exec(line))) {
        const indent = m[1].length, ordered = /^\d/.test(m[2]);
        const list = make(ordered ? "ol" : "ul");
        if (ordered) list.start = parseInt(m[2], 10);
        while (i < lines.length && (m = item.exec(lines[i])) &&
               m[1].length === indent && /^\d/.test(m[2]) === ordered) {
          const li = make("li"), content = [m[4]];
          const padding = indent + m[2].length + m[3].length;
          i++;
          while (i < lines.length) {
            if (!lines[i].trim()) { content.push(""); i++; continue; }
            const spaces = /^[ \t]*/.exec(lines[i])[0].length;
            if (spaces <= indent) break;
            content.push(lines[i++].slice(Math.min(spaces, padding)));
          }
          blocks(li, content, onError, depth + 1);
          list.append(li);
        }
        parent.append(list);
      } else if ((m = tableAt(lines, i))) {
        i = table(parent, lines, i, m);
      } else {
        const p = make("p");
        do {
          if (p.childNodes.length) p.append(make("br"));
          inline(p, lines[i++]);
        } while (i < lines.length && lines[i].trim() && !fence.test(lines[i]) &&
                 !heading.test(lines[i]) && !quote.test(lines[i]) && !rule.test(lines[i]) &&
                 !item.test(lines[i]) && !tableAt(lines, i));
        parent.append(p);
      }
    }
  }

  function render(node, text, onError) {
    const fragment = document.createDocumentFragment();
    blocks(fragment, String(text ?? "").replace(/\r\n?/g, "\n").split("\n"), onError);
    node.classList.add("markdown");
    node.replaceChildren(fragment);
  }
  window.chatMarkdown = Object.freeze({render,highlight,localText});
})();

"use strict";
(() => {
  const count = value => Number.isSafeInteger(value) && value >= 0 ? value : null;
  const stamp = value => count(value) !== null && value <= 8640000000000000;
  const clock = new Intl.DateTimeFormat("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh", hourCycle: "h23", hour: "2-digit", minute: "2-digit", second: "2-digit"
  });
  const allowed = new Set(["tool", "skill", "agent", "bridge"]);
  const identifier = value => typeof value === "string" && /^[\w.@:-]{1,100}$/.test(value) ? value : "";

  function rootOf(trace) {
    if (!Array.isArray(trace?.nodes)) return null;
    const roots = trace.nodes.filter(n => n && !n.parent && (!trace.summary?.id || n.id === trace.summary.id));
    return roots.length === 1 ? roots[0] : null;
  }

  function summary(trace) {
    const root = rootOf(trace), info = trace?.summary;
    // A trace's combined token count includes child agents. Chat describes this root only.
    return {
      model: identifier(root?.model) || identifier(info?.model),
      tokens: count(root ? root.usage?.total : info?.count === 1 ? info.total : null),
      turns: Array.isArray(root?.turns) ? root.turns.length : count(info?.turns)
    };
  }

  function duration(ms) {
    if (ms < 1000) return ms + " ms";
    if (ms < 60000) return (ms / 1000).toLocaleString("vi-VN", {maximumFractionDigits: 1}) + " giây";
    const seconds = Math.floor(ms / 1000);
    return Math.floor(seconds / 60) + " phút " + seconds % 60 + " giây";
  }

  function name(event) {
    const id = identifier(event.name);
    if (event.kind === "bridge") {
      const cli = {codex: "Codex", claude: "Claude Code"}[id.toLowerCase()];
      return typeof cli === "string" ? "Gọi " + cli : "Gọi CLI";
    }
    if (event.kind === "tool") return id || "Công cụ";
    return [event.kind === "skill" ? "Skill" : "Agent", id].filter(Boolean).join(" · ");
  }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function activity(events, key, opened) {
    const panel = el("details", "chatActivity");
    panel.dataset.interval = key;
    const head = el("summary", "", events.length.toLocaleString("vi-VN") + " lần gọi");
    const list = el("ol");
    // Parallel calls count once in the overall tool duration.
    let total = 0, until = 0, errors = 0, measured = true;
    for (const e of events) {
      if (e.error) errors++;
      if (!stamp(e.end)) { measured = false; continue; }
      total += Math.max(0, e.end - Math.max(e.start, until));
      until = Math.max(until, e.end);
    }
    if (measured) {
      const span = el("span", "activityTotal", duration(total));
      span.title = "Thời gian gọi công cụ, không tính trùng các khoảng chạy song song";
      head.append(span);
    }
    if (errors) head.append(el("span", "activityError", errors + " lỗi"));
    panel.append(head, list);
    function populate() {
      if (!panel.open || list.childElementCount) return;
      for (const e of events) {
        const row = el("li");
        const time = el("time", "", clock.format(e.start));
        time.dateTime = new Date(e.start).toISOString();
        const label = el("span", "activityName", name(e));
        if (e.error) label.append(el("span", "activityError", " · Lỗi"));
        if (e.unresolved) label.append(el("span", "activityNote", " · Chưa nối phiên"));
        row.append(time, label, el("span", "activityDuration", stamp(e.end) ? duration(e.end - e.start) : "—"));
        list.append(row);
      }
    }
    panel.addEventListener("toggle", populate);
    if (opened) { panel.open = true; populate(); }
    return panel;
  }

  function decorate(container, trace, provider) {
    if (!container) return;
    const rows = [], opened = new Set();
    for (const node of Array.from(container.children)) {
      if (node.classList.contains("chatActivity")) {
        if (node.open) opened.add(node.dataset.interval);
        node.remove();
      } else if (node.classList.contains("chatMsg")) {
        const ms = node.dataset.time;
        rows.push({node, mine: node.classList.contains("mine"), time: ms?.trim() ? Number(ms) : null});
      }
    }
    const root = rootOf(trace);
    if (!root || root.provider !== provider || !Array.isArray(root.turns)) return;
    const turns = root.turns.filter(t => stamp(t?.start) && stamp(t.end) && t.start <= t.end);
    for (let i = 1; i < rows.length; i++) {
      const user = rows[i - 1], reply = rows[i];
      if (!user.mine || reply.mine || !stamp(user.time) || !stamp(reply.time) || user.time >= reply.time) continue;
      // The history API omits hidden messages. Never bridge adjacent turns,
      // ambiguous overlaps or a turn with multiple human inputs/replies.
      const overlaps = turns.filter(t => t.start <= reply.time && t.end >= user.time);
      if (overlaps.length !== 1) continue;
      const turn = overlaps[0];
      if (turn.start > user.time || turn.end < reply.time || !Array.isArray(turn.events)) continue;
      if (rows.some(r => r !== user && r !== reply && stamp(r.time) && r.time >= turn.start && r.time <= turn.end)) continue;
      const events = turn.events.filter(e => allowed.has(e?.kind) && stamp(e.start) &&
        e.start >= user.time && e.start <= reply.time &&
        (e.end == null || (stamp(e.end) && e.start <= e.end && e.end <= reply.time)))
        .sort((a, b) => a.start - b.start);
      if (!events.length) continue;
      const key = [root.id, user.time, reply.time].join("/");
      const panel=activity(events, key, opened.has(key));
      window.chatOutputs?.older(panel,root.id,user.time,reply.time);
      container.insertBefore(panel, reply.node);
    }
  }

  window.chatActivity = {decorate, summary};
})();

"use strict";
(() => {
  if(!document.getElementById?.("agentChat"))return;
  const dialog=$("agentChat"), log=$("chatLog"), box=$("chatText"), action=$("chatAction");
  let current, timer, searchTimer, fileTicket=0;
  const projectMove=$("chatProjectMove"), pendingProjects=new Map();
  // The source assigns a session ID asynchronously. A job recovered via info
  // belongs to this browser's draft only if we issued its exact request ID.
  function assigned(job){
    if(!job)return;
    if(job.session&&!drafts.has(job.session)){
      const draft=takeDraft("job/"+job.requestId);
      if(draft)drafts.set(job.session,draft);
    }
    if(!pendingProjects.has(job.requestId))return;
    if(!job.session&&(!job.state||["running","stopping"].includes(job.state)))return;
    const project=pendingProjects.get(job.requestId);
    pendingProjects.delete(job.requestId);
    if(job.session&&!["error","stopped"].includes(job.state))
      Promise.resolve().then(()=>window.projectUI?.newSession?.(job.session,project))
      .catch(()=>{if(current?.id===job.session)warn("Chưa thể xếp phiên mới vào dự án.",false)});
  }
  // Switching conversations cancels the regular poll, sometimes before the
  // first session ID arrives. Keep only the request ID, never the draft text.
  function finishAssignment(rid,attempt=0){
    if(!pendingProjects.has(rid)||attempt>=6)return;
    setTimeout(async()=>{
      if(!pendingProjects.has(rid)||current?.rid===rid)return;
      try{await api({action:"poll",requestId:rid,updates:0})}
      catch(e){if(e.known)pendingProjects.delete(rid)}
      finishAssignment(rid,attempt+1);
    },1200*(attempt+1));
  }
  const make=(tag, cls, text)=>{
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(text!=null)node.textContent=text;
    return node;
  };
  async function api(request){
    const abort=new AbortController(), timeout=setTimeout(()=>abort.abort(),20000);
    try{
      const r=await fetch("/api/chat",{method:"POST",cache:"no-store",redirect:"error",
        headers:{"Content-Type":"application/json","X-AutoAI-Chat":"1",
          ...(request.action==="artifactSave"?{"X-AutoAI-Artifact":"save"}:{}),
          ...(request.action==="uploadChunk"?{"X-AutoAI-Upload":"chunk"}:{})},
        body:JSON.stringify(request),signal:abort.signal});
      const data=await r.json();
      if(data.error || !r.ok){
        const err=new Error(data.error||(r.status===403?"Truy cập bị từ chối. Hãy mở đúng địa chỉ Monitor.":"Tính năng chat chưa sẵn sàng."));
        err.known=r.status<500;
        err.conflict=!!data.conflict;
        if(data.folderChallenge)err.folderChallenge=data.folderChallenge;
        throw err;
      }
      assigned(data.job);
      if(request.action==="info")for(const job of data.running||[])assigned(job);
      return data;
    }catch(e){
      if("known" in e)throw e;
      throw new Error("Mất kết nối với máy chạy CLI. Hãy kiểm tra mạng và máy nguồn.");
    }finally{clearTimeout(timeout)}
  }
  const forkChat=make("button","","Tiếp tục ở nhánh mới");
  forkChat.id="forkChat";forkChat.type="button";forkChat.hidden=true;
  const recoverChat=make("button","","Lấy lại bản nháp");
  recoverChat.id="recoverChat";recoverChat.type="button";recoverChat.hidden=true;
  recoverChat.setAttribute("aria-label","Lấy lại bản nháp");
  const checkChat=make("button","","Kiểm tra lại"), lockReason=make("small");
  checkChat.id="checkChat";checkChat.type="button";checkChat.hidden=true;
  checkChat.title="Cập nhật trạng thái phiên, không gửi tin nhắn";
  lockReason.id="chatLockReason";lockReason.hidden=true;
  $("chatWarning").after(lockReason);
  $("reloadChat").before(checkChat,recoverChat,forkChat);
  checkChat.onclick=()=>{
    const s=current;
    if(!s||checkChat.hidden||checkChat.disabled||s.pending||s.rid)return;
    pauseQueue(s);load(s);
  };
  function occupied(s){return !!(box.value||s.files.length||s.uploads.length)}
  function syncRecovery(s){
    recoverChat.hidden=!s?.recovery||!!s.rid||!!s.pending;
    if(recoverChat.hidden)return;
    recoverChat.disabled=occupied(s);
    recoverChat.textContent=recoverChat.disabled?"Cần để trống ô soạn":"Lấy lại bản nháp";
    recoverChat.title=recoverChat.disabled?"Hãy để trống ô soạn trước khi lấy lại bản nháp.":"Chỉ đưa nội dung trở lại ô soạn";
  }
  recoverChat.onclick=()=>{
    const s=current;
    if(!s?.recovery||s.pending||s.rid||occupied(s))return;
    const draft=s.recovery;
    s.recovery=null;s.restoredError=s.warning;
    restore(s,draft);warn(s.warning);paint(s);focusInput();
  };
  // Only let a deliberate click retry the exact, unsent draft in its own session.
  function forkDraft(s){
    return JSON.stringify([box.value,s.files,s.uploads.map(file=>file.id),controls.selection(s)]);
  }
  function canFork(s){
    const offer=s?.forkOffer;
    return !!offer&&s.fullAccessDefault&&s.engine==="codex"&&s.id===offer.id&&
      controls.selection(s).permission==="full"&&forkDraft(s)===offer.draft;
  }
  function syncFork(s){
    if(s!==current)return;
    if(s?.forkOffer&&!canFork(s))s.forkOffer=null;
    forkChat.hidden=!s?.forkOffer||$("chatRestored").hidden||!!s.rid||!!s.pending;
    forkChat.disabled=action.disabled||!s?.ready||!!s?.reason||!!s?.queued;
  }
  forkChat.onclick=()=>{
    if(!forkChat.hidden&&!forkChat.disabled&&canFork(current))send(null,current.forkOffer);
  };
  function warn(text,retry=true){
    const recovery=current?.recovery&&!current.pending&&!current.rid;
    const issue=current&&!current.pending&&!current.rid&&(current.historyError||current.reason);
    if(recovery&&!text)text=current.warning;
    if(!text&&issue)text=issue;
    // A failed turn and a current read-only reason are independent. Checking
    // the session must not consume a draft or resubmit the previous message.
    checkChat.hidden=!issue;
    lockReason.hidden=!issue||issue===text;
    lockReason.textContent=lockReason.hidden?"":issue;
    const restored=!!text&&current?.restoredError===text;
    $("chatWarning").textContent=text||"";
    $("chatHint").hidden=!text;
    $("chatRestored").hidden=!restored;
    $("reloadChat").textContent=recovery?"Bỏ nháp":restored?"Đóng":"Tải lại";
    $("reloadChat").hidden=!retry||!!issue&&!recovery&&!restored;
    syncFork(current);syncRecovery(current);
  }
  const mobile=matchMedia("(max-width:820px), (pointer:coarse) and (max-width:1024px) and (max-height:530px)");
  const fine=matchMedia("(pointer:fine)");
  const controls=window.chatControls, outputs=window.chatOutputs;
  controls.init({api,warn,schedule,changed:syncFork});
  outputs.init({api,warn,open,session:()=>current});
  function decision(s,req){
    s.request=req;
    controls.request($("chatRequest"),req,async reply=>{
      if(s!==current||s.responding||!s.rid||s.request?.id!==req.id)return;
      const rid=s.rid;
      s.responding=true;
      decision(s,req);
      clearTimeout(timer);++s.seq;
      try{
        await api({action:"respond",requestId:rid,id:req.id,...reply});
        if(s===current&&s.rid===rid){decision(s,null);warn("")}
      }catch(e){
        if(s===current)warn(e.message);
      }finally{
        s.responding=false;
        if(s===current&&s.rid===rid)poll(s);
      }
    },!!s.responding);
  }
  const drafts=new Map(), historyBox=$("chatHistory"), picker=$("filePicker");
  const sentFiles=new Map();
  const pathOf=file=>typeof file==="string"?file:file.path;
  let menu, matches=[], matchIndex=-1;
  const button=(name,title,handler)=>{
    const b=make("button","icon");
    b.title=title;b.setAttribute("aria-label",title);b.innerHTML=icon(name,16);b.onclick=handler;
    return b;
  };
  const attachments=window.chatAttachments.init({
    api,session:()=>current,paint,project:()=>menuOpen("files"),closePicker,make,button
  });
  function clearDraft(s){
    box.value="";s.files=[];s.uploads=[];chips(s);resize();
  }
  function restore(s,draft){
    box.value=draft?.text||"";
    s.files=draft?.files||[];s.uploads=draft?.uploads||[];
    chips(s);resize();
  }
  function discard(draft){
    attachments.release(draft?.uploads);
    attachments.release(draft?.queued?.uploads);
    attachments.release(draft?.recovery?.uploads);
  }
  const atBottom=()=>log.scrollHeight-log.scrollTop-log.clientHeight<95;
  let followEnd=true,logHeight=0;
  function jump(){followEnd=true;log.scrollTop=log.scrollHeight;$("jumpChat").hidden=true}
  log.onscroll=()=>{
    // WebKit can clamp scrollTop during textarea measurement and deliver
    // that scroll before the observer sees the new height.
    if(log.clientHeight!==logHeight)return;
    followEnd=log.scrollHeight-log.scrollTop-log.clientHeight<8;
    $("jumpChat").hidden=atBottom();
  };
  // The keyboard, growing draft and attachment tray all resize the same log.
  // Follow the last line only if the reader had not scrolled away from it.
  new ResizeObserver(()=>{
    if(!dialog.open||!log.clientHeight)return;
    logHeight=log.clientHeight;
    picker.style.setProperty("--picker-room",logHeight+"px");
    if(followEnd)jump();
    else $("jumpChat").hidden=atBottom();
  }).observe(log);
  $("jumpChat").onclick=jump;
  function focusInput(){if(!box.disabled)box.focus({preventScroll:true})}
  function resize(){
    const scroll=box.scrollTop;
    const caretAtEnd=document.activeElement===box&&box.selectionStart===box.value.length&&
      box.scrollHeight-box.clientHeight-scroll<4;
    box.style.height="auto";
    const limit=dialog.classList.contains("keyboard-open")?
      Math.max(36,(dialog.clientHeight-parseFloat(getComputedStyle(dialog).paddingTop))*.22):
      Math.max(68,dialog.clientHeight*.23);
    box.style.height=Math.min(box.scrollHeight+1,limit,195)+"px";
    if(caretAtEnd)box.scrollTop=box.scrollHeight;
    else if(scroll)box.scrollTop=scroll;
    if(followEnd&&log.clientHeight)jump();
  }
  function message(s,m){
    const mine=m.role==="user",row=make("article",mine?"chatMsg mine":"chatMsg");
    if(m.time)row.dataset.time=m.time;
    const meta=make("div","msgBy"),body=make("div","msgBody");
    if(!mine)meta.innerHTML=logo(s.engine);
    meta.append(make("b","",mine?"Bạn":brand(s.engine)));
    if(m.time){
      const stamp=make("time","",clock(m.time).slice(0,5));
      stamp.title=day(m.time)+" · "+clock(m.time);
      meta.append(stamp);
    }
    const copy=button("copy","Sao chép tin nhắn",async()=>{
      try{await navigator.clipboard.writeText(m.text);copy.innerHTML=icon("check",15);setTimeout(()=>copy.innerHTML=icon("copy",15),1300)}
      catch{warn("Hãy chọn nội dung cần sao chép.",false)}
    });
    meta.append(copy);
    if(mine){
      meta.append(button("edit","Dùng lại câu hỏi",()=>{
        if(box.disabled)return;
        box.value=(box.value?box.value+"\n":"")+m.text;
        focusInput();resize();paint(s);
      }));
      window.chatMarkdown.localText(body,m.text);
    }else window.chatMarkdown.render(body,m.text,warn);
    row.append(meta);
    if(mine&&m.uploads?.length)row.append(attachments.badges(m.uploads));
    row.append(body);
    return row;
  }

  function rail(on){
    dialog.classList.toggle("withRail",on);
    $("chatScrim").hidden=!(mobile.matches&&on);
    $("showRail").setAttribute("aria-expanded",String(on));
    $("chatPane").inert=mobile.matches&&(on||!$("sourcePreview").hidden);
    if(on&&mobile.matches)$("hideRail").focus();
  }
  function threads(){
    const s=current;
    if(!s)return;
    const term=fold($("railQuery").value.trim());
    let last="";
    const items=[];
    for(const family of sessionList.find("railMode",term,"all",threads,s.id)){
      const t=family.s;
      const title=displayTitle(t), project=window.projectUI?.name?.(t.id)||"";
      const d=sessionList.dateLabel(t.end),heading=family.pinned?"Đã ghim":d;
      if(heading!==last)items.push(make("div",family.pinned?"railDay pinnedDay":"railDay",heading));
      last=heading;
      const b=make("button","railItem");b.title=[title,project].filter(Boolean).join(" · ");
      b.innerHTML=logo(t.provider);
      const name=make("span","railText");
      const meta=[family.pinned?d:"",sessionList.badge(t),brand(t.provider),clock(t.end).slice(0,5),project].filter(Boolean);
      name.append(make("b","",title),make("small","railMeta",meta.join(" · ")));
      if(t.unresolved)name.append(make("small","railMeta",fmt(t.unresolved)+" lệnh chưa nối được"));
      b.append(name);
      if(t.id===s.id)b.setAttribute("aria-current","true");
      if(isRecent(t)||t.id===s.id&&s.rid)b.append(make("i","dot"));
      if(drafts.has(t.id))b.append(make("small","","Nháp"));
      if(t.orphan)b.dataset.rootMap=t.id;
      else b.onclick=()=>{if(s===current&&s.id===t.id){if(mobile.matches)rail(false)}else open(t)};
      const group=make("div","sessionFamily"+(family.mode==="children"&&!t.orphan?" asContext":""));
      group.append(b);
      group.insertAdjacentHTML("beforeend",sessionList.actions(family)+sessionList.children(family,s.id||null));
      items.push(group);
    }
    const container=$("chatThreads");
    sessionList.repaint(container,()=>container.replaceChildren(...(items.length?items:[make("div","railDay","Không tìm thấy phiên")])));
  }
  sessionList.bind("railMode",$("chatThreads"),threads);
  function summary(s){
    const meta=window.chatActivity.summary(s.trace);
    $("chatLimit").textContent=[s.uploads.length?s.uploads.length+"/8 tệp":null,s.files.length?s.files.length+"/4 mã nguồn":null,meta.turns!=null?fmt(meta.turns)+" lượt":null,
      meta.tokens!=null?compact(meta.tokens)+" token":null].filter(Boolean).join(" · ")||"@ file   / lệnh";
    $("chatLimit").title=meta.tokens!=null?fmt(meta.tokens)+" token đã dùng ở phiên gốc":"";
  }
  function decorate(s){
    const bottom=atBottom();
    window.chatActivity.decorate(historyBox,s.trace,s.engine);
    summary(s);
    if(bottom)jump();
  }
  async function getTrace(s){
    const id=s.id;if(!id)return;
    const ticket=++s.traceTicket;
    try{
      const data=await read("/api/session?id="+encodeURIComponent(id));
      if(s!==current||s.id!==id||s.traceTicket!==ticket||data?.summary?.id!==id)return;
      s.trace=data;decorate(s);
    }catch{} // The phone archive can lag behind an already usable local transcript.
  }
  function paint(s){
    if(s!==current)return;
    const busy=!!s.rid,locked=s.pending||s.unconfirmed||!s.ready||!!s.reason||!!s.request||
      (busy&&s.runningOptions?.permission==="full"),hasText=!!box.value.trim()||!!s.uploads.length;
    const blocked=s.uploads.length&&(!s.canUpload||s.uploads.some(f=>f.state!=="ready"));
    dialog.dataset.engine=s.engine||"";
    $("chatSymbol").innerHTML=s.engine?logo(s.engine):icon("chat",22);
    $("chatTitle").textContent=s.title||"Phiên mới";
    $("chatMode").textContent=[s.engine==="claude"?"Claude Code":s.engine?"Codex":"Chọn Agent",$("scope").textContent].join(" · ");
    $("chatMap").hidden=!s.id;
    if(projectMove)projectMove.hidden=!s.id||!window.projectUI?.move;
    $("agentTasks").hidden=!(s.id&&s.capable);
    controls.paint(s,busy||!!s.pending);
    window.monitorArtifacts?.syncChat(s.artifactWorkspace);
    $("artPermissionHint").hidden=!s.ready||!window.monitorArtifacts?.available()||!/^[/\$]artifact(?:\s|$)/i.test(box.value.trimStart());
    $("chatStart").hidden=!!s.id||busy||!s.ready||!$("chatTemporary").hidden;
    $("olderChat").hidden=!s.before;
    $("olderChat").disabled=s.loading||!!s.historyRequest;
    checkChat.disabled=!!(s.loading||s.historyRequest||s.pending||s.rid||s.confirming);
    checkChat.textContent=checkChat.disabled?"Đang kiểm tra…":"Kiểm tra lại";
    box.disabled=locked;
    box.placeholder=s.reason||s.historyError?"Chưa thể gửi tin nhắn":busy?"Soạn tin tiếp theo…":"Hỏi "+(s.engine?brand(s.engine):"Agent")+"…  @ file, / lệnh";
    $("attachCode").disabled=locked;
    attachments.sync(s,locked);
    $("chatSlash").disabled=s.pending;
    $("stopChat").hidden=!busy||!hasText;
    $("stopChat").disabled=s.stopping;
    const stopping=busy&&!hasText;
    action.disabled=stopping?s.stopping:locked||!s.engine||!hasText||!!blocked||s.stopping||!!s.queued;
    syncFork(s);syncRecovery(s);
    action.classList.toggle("stop",stopping);
    action.innerHTML=icon(stopping?"stop":busy?"queue":"send",19);
    action.title=stopping?"Dừng trả lời":blocked?"Tệp chưa sẵn sàng":busy?"Gửi sau khi Agent trả lời":"Gửi tin nhắn";
    action.setAttribute("aria-label",action.title);
    $("chatKeys").textContent=s.request?"Chờ phản hồi":busy?"Đang trả lời":fine.matches&&!locked?"Enter gửi · Shift+Enter xuống dòng":"";
    $("chatState").classList.toggle("working",busy||!!s.pending);
    for(const b of $("engines").children){
      b.setAttribute("aria-pressed",b.dataset.engine===s.engine);
      b.disabled=!s.providers?.includes(b.dataset.engine)||s.pending;
    }
    summary(s);
  }
  function schedule(s){
    if(s!==current)return;
    clearTimeout(timer);
    if(document.hidden)return;
    if(s.responding||s.confirming)return;
    if(s.rid)timer=setTimeout(()=>poll(s),remote?1050:550);
    else if(s.id&&!s.pending)timer=setTimeout(()=>load(s),s.historyRequest?1000:5000);
  }
  function renderHistory(s,data,before){
    const oldHeight=log.scrollHeight, atEnd=atBottom()||!s.rev;
    if(!before){
      s.rev=data.revision;
      historyBox.replaceChildren();
      $("chatLive").replaceChildren();
    }
    const messages=data.messages;
    if(!before&&data.job&&messages.at(-1)?.role==="user"&&messages.at(-1).text===data.job.prompt)messages.pop();
    historyBox.prepend(...messages.map(m=>message(s,m)));
    s.before=data.before;
    $("olderChat").hidden=!s.before;
    window.chatActivity.decorate(historyBox,s.trace,s.engine);
    if(before)log.scrollTop+=log.scrollHeight-oldHeight;
    else if(atEnd)jump();
    if(!$("findBar").hidden)searchText(false);
    if(!before&&s.id&&(!s.trace||s.hadHistory))getTrace(s);
    s.hadHistory=true;
  }
  async function load(s,before=null){
    if(s!==current||s.loading||s.pending||s.rid||s.confirming||document.hidden&&s.historyRequest)return;
    clearTimeout(timer);
    const seq=s.seq,request=s.historyRequest||(s.id
      ?{action:"history",id:s.id,before,revision:s.rev,asyncHistory:true}:{action:"info"});
    before=request.before??null;
    s.loading=true;
    paint(s);
    try{
      const data=await api(request);
      if(s!==current||s.pending||s.rid||seq!==s.seq)return;
      // Repeat the exact cursor and revision on the shared timer. A pending
      // result has no metadata and must not reset an open, editable chat.
      if(request.action==="history"&&data.historyLoading===true){
        s.historyRequest=request;
        if(!s.ready&&!s.hadFocus)$("chatState").textContent="Đang đọc lịch sử…";
        return;
      }
      s.historyRequest=null;s.historyError="";
      s.preview=!!data.filePreview;
      s.canUpload=data.uploads===true;
      s.artifactWorkspace=data.artifacts===true;
      window.monitorArtifacts?.syncChat(s.artifactWorkspace);
      s.capable=!!data.controls;
      s.fullAccessDefault=s.capable&&data.fullAccessDefault===true;
      if(!before&&data.recent&&!data.job)outputs.render(data.recent);
      if(!s.id){
        s.providers=data.providers;
        s.engine=s.providers.includes(s.engine)?s.engine:s.providers[0];
        s.reason=s.engine?"":"Chưa tìm thấy CLI trên máy nguồn.";
        $("activeChats").replaceChildren(...data.running.map(job=>{
          const t=nativeCatalog.find(item=>item.id===job.session);
          const b=make("button","",brand(job.provider)+" đang trả lời · "+(t?displayTitle(t):"Xem lượt này"));
          b.onclick=()=>{
            if(s!==current||s.pending||s.rid)return;
            if(t){open(t);return}
            stash(s);
            const draft=takeDraft("job/"+job.requestId);
            attachments.dismiss();
            s.draftProject=null;s.queued=draft?.queued;s.recovery=null;
            restore(s,draft);queueBar(s);
            s.rid=job.requestId;s.engine=job.provider;s.reason="";s.warning="";
            warn("");paint(s);poll(s);
          };
          return b;
        }));
      }else{
        s.engine=data.provider;s.reason=data.reason;
        if(data.job){
          s.rid=data.job.requestId;s.reason="";s.runningOptions=data.job.options;
          s.updates=data.job.events?data.job.updates:undefined;
          outputs.render(data.job);
        }
        if(data.messages)renderHistory(s,data,before);
      }
      const initial=!s.ready&&!s.hadFocus;
      s.ready=true;s.hadFocus=true;
      $("chatState").textContent=s.end||"";
      if(!s.end&&!s.rid&&s.id&&!historyBox.children.length)$("chatState").textContent="Phiên này chưa có tin nhắn hiển thị.";
      warn(s.warning||s.reason);
      paint(s);
      if(initial&&fine.matches&&$("findBar").hidden&&!s.reason&&dialog.open&&
          [dialog,$("showRail"),$("chatCreate"),$("closeChat"),$("chatLog")].includes(document.activeElement))focusInput();
      if(s.queued&&s.completed){
        const prev=data.messages?.at(-1), job=s.completed;
        s.completed=null;
        if(!s.reason&&!data.job&&prev?.role==="assistant"&&prev.text===job.text&&data.messages.at(-2)?.text===job.prompt){
          const next=s.queued;s.queued=null;queueBar(s);
          s.loading=false;send(next);
        }else pauseQueue(s);
      }
    }catch(e){
      if(s===current&&seq===s.seq){
        s.historyRequest=null;s.ready=false;s.historyError=e.message;
        pauseQueue(s);warn(s.warning||e.message);$("chatState").textContent="";
      }
    }finally{
      s.loading=false;
      if(s===current){paint(s);if(!s.pending)schedule(s)}
    }
  }
  function queueBar(s){
    const q=$("chatQueue");
    q.hidden=!s.queued;q.replaceChildren();
    if(!s.queued)return;
    const items=s.queued.uploads||[];
    const label=make("span","",(items.length?items.length+" tệp · ":"")+s.queued.text);
    label.title=[s.queued.text,...items.map(f=>f.name)].join("\n");
    q.append(make("b","",s.queued.paused?"Chưa gửi":"Chờ gửi"),label,
      button("edit","Sửa tin chờ",()=>{
        if(s.pending||s.unconfirmed||box.value||s.files.length||s.uploads.length){warn("Hãy để trống ô soạn trước khi sửa tin chờ.",false);return}
        restore(s,s.queued);s.queued=null;queueBar(s);paint(s);focusInput();
      }),
      button("close","Bỏ tin chờ",()=>{discard(s.queued);s.queued=null;queueBar(s);paint(s)}));
  }
  function pauseQueue(s){
    if(!s.queued)return;
    s.completed=null;
    s.queued.paused=true;queueBar(s);
  }
  async function poll(s,stop=false){
    if(s!==current||!s.rid)return;
    const rid=s.rid, seq=++s.seq;
    clearTimeout(timer);
    if(stop){s.stopping=true;pauseQueue(s);paint(s)}
    try{
      const {job}=await api({action:stop?"stop":"poll",requestId:rid,updates:s.updates});
      if(s!==current||s.rid!==rid||seq!==s.seq)return;
      if(s.unconfirmed){
        s.unconfirmed=false;
        if(!s.sentQueued)clearDraft(s);
      }
      warn("");show(s,job);
    }catch(e){
      if(s!==current||seq!==s.seq)return;
      s.stopping=false;pauseQueue(s);
      if(e.known){
        if(s.unconfirmed&&s.sentQueued){s.queued=s.sent;pauseQueue(s)}
        pendingProjects.delete(rid);s.rid=null;s.ready=false;s.unconfirmed=false;decision(s,null);
      }
      warn(e.message);paint(s);
      if(s.rid)timer=setTimeout(()=>poll(s),3500);
    }
  }
  function show(s,job){
    const atEnd=atBottom(), live=$("chatLive");
    // Only a matching request made in this open Chat can restore its local
    // File objects after switching away and then returning to a failed job.
    if(sentFiles.has(job.requestId))s.sent=sentFiles.get(job.requestId);
    s.runningOptions=job.options;
    if(job.events)s.updates=job.updates;
    if(job.events||!["running","stopping"].includes(job.state))outputs.render(job);
    decision(s,job.request||null);
    if(job.session){
      if(job.forkedFrom&&s.id===job.forkedFrom&&job.session!==s.id){
        s.forkedFrom=s.id;s.meta=s.trace=s.before=s.rev=null;
        s.title="Nhánh mới · "+job.prompt.split("\n")[0].slice(0,80);
        ++s.traceTicket;
        closeSource();find(false);
      }else if(!s.id)s.title=job.prompt.split("\n")[0].slice(0,90);
      s.id=job.session;
    }
    if(s.last!==job.text){
      if(s.last==null)live.replaceChildren(message(s,{role:"user",text:job.prompt,uploads:job.uploads}));
      if(job.text){
        const answer=message(s,{role:"assistant",text:job.text});
        if(live.children.length>1)live.lastElementChild.replaceWith(answer);else live.append(answer);
      }
      s.last=job.text;
    }
    s.stopping=job.state==="stopping";
    if(["running","stopping"].includes(job.state)){
      if(s.sent?.uploads?.length){
        sentFiles.set(job.requestId,s.sent);
        if(sentFiles.size>4)sentFiles.delete(sentFiles.keys().next().value);
      }
      s.rid=job.requestId;s.end="";
      $("chatState").textContent=s.stopping?"Đang dừng…":(job.tool||"Đang chờ Agent").replace(/[…\.]+$/,"")+"…";
      paint(s);schedule(s);
    }else{
      sentFiles.delete(job.requestId);
      s.rid=null;s.rev=null;s.last=null;s.runningOptions=null;
      if(job.provider==="codex"&&job.options?.permission==="full"&&!s.fullAccessDefault&&job.text){
        const tmp=$("chatTemporary");
        tmp.hidden=false;
        tmp.append(make("div","temporaryLabel","Codex · Nhánh tạm · Không lưu vào phiên gốc"),...live.children);
      }
      s.warning=job.error||"";
      s.end=job.state==="stopped"?"Đã dừng lượt trả lời.":
        job.state==="done"&&job.forkedFrom&&job.session!==job.forkedFrom?"Đã chuyển sang nhánh mới.":"";
      if(job.state==="done"&&s.queued&&!s.queued.paused)s.completed=job;
      else pauseQueue(s);
      if(job.toolStarted&&(job.state==="error"||job.state==="stopped")){
        // The tool may have changed files before the CLI failed. Keep the
        // actual session and never prime Enter or the queue to repeat it.
        discard(s.recovery);
        s.recovery=s.sent||{text:job.prompt};
        attachments.returned(s.recovery.uploads);
        s.restoredError="";s.forkOffer=null;
        s.warning=["Đã có công cụ chạy. Kiểm tra kết quả trước khi gửi lại.",job.error].filter(Boolean).join(" ");
      }else if(job.state==="error"||job.state==="stopped"&&(s.startedNew||s.sent?.uploads?.length)){
        attachments.returned(s.sent?.uploads);
        if(!box.value&&!s.files.length&&!s.uploads.length){
          restore(s,s.sent||{text:job.prompt});
          s.restoredError=s.warning;
          if(job.canFork===true&&job.state==="error"&&job.session&&job.session===s.id&&
              job.provider==="codex"&&s.fullAccessDefault&&job.options?.permission==="full"&&
              s.sent&&s.sent.requestId===job.requestId&&!s.sent.fork){
            s.forkOffer={id:s.id,requestId:job.requestId,draft:forkDraft(s)};
          }
        }else if(s.sent?.uploads?.length&&!s.queued){
          s.queued=s.sent;pauseQueue(s);
        }else discard(s.sent);
        if(s.startedNew){s.id=null;s.title="";s.trace=null;live.replaceChildren()}
      }
      s.startedNew=false;s.sent=null;
      $("chatState").textContent=s.end;
      warn(s.warning);s.ready=false;paint(s);
      load(s);
      update(true).then(()=>{if(current===s){threads();if(s.id)getTrace(s)}});
    }
    if(atEnd)jump();
  }
  async function send(queued=null,fork=null){
    const s=current;
    if(!s||s.pending||s.confirming||(!queued&&action.disabled))return;
    if(fork&&(fork!==s.forkOffer||!canFork(s)||queued||s.rid||s.queued||s.reason))return;
    if(!fork&&!queued&&menu&&menu.rows.length){choose();return}
    const input=queued||{text:box.value.trim(),files:s.files.slice(),uploads:s.uploads.slice(),options:{...controls.selection(s)}};
    if(input.uploads.length){
      if(!s.canUpload||!attachments.valid(input.uploads)){
        if(queued){s.queued=queued;pauseQueue(s)}
        warn(queued?"Tệp chưa sẵn sàng. Sửa tin chờ để kiểm tra.":"Hãy tải lại hoặc bỏ tệp chưa sẵn sàng.",false);return;
      }
      if(!input.text)input.text="Hãy đọc và mô tả các tệp đính kèm.";
    }
    if(/^[/\$]artifacts?(?:\s|$)/i.test(input.text)&&!window.monitorArtifacts?.available()){
      if(queued){s.queued=queued;pauseQueue(s)}
      if(!$("chatArtSetup").hidden)window.monitorArtifacts?.setup();
      else warn("Thư viện chưa sẵn sàng cho phiên này. Hãy mở một phiên mới tại thư mục dự án.",false);
      return;
    }
    if(!queued&&/^\/artifacts$/i.test(input.text)){
      box.value="";resize();paint(s);window.monitorArtifacts.open();return;
    }
    if(/^[/\$]artifact$/i.test(input.text)){
      warn("Hãy mô tả artifact bạn muốn tạo sau tên lệnh.",false);return;
    }
    if(input.options?.permission==="full"&&(queued||s.rid)){
      if(s.rid&&!input.text)return poll(s,true);
      warn("Lượt toàn quyền không được xếp hàng.",false);return;
    }
    if(s.rid){
      if(!input.text)return poll(s,true);
      s.queued=input;clearDraft(s);queueBar(s);paint(s);return;
    }
    if(!input.text||input.text.length>12000){warn("Tin nhắn tối đa 12.000 ký tự.",false);return}
    let authorization;
    if(input.options.permission==="full"){
      authorization=controls.authorization(s);
      if(!authorization||s.rid||s.reason||!s.ready){paint(s);schedule(s);return}
      s.runningOptions=input.options;
    }
    const rid=crypto.randomUUID();
    ++s.seq;s.historyRequest=null;
    input.requestId=rid;input.fork=!!fork;s.forkOffer=null;
    discard(s.recovery);s.recovery=null;
    if(!s.id&&s.draftProject&&s.draftProject!=="all"){
      pendingProjects.set(rid,s.draftProject);
      if(pendingProjects.size>24)pendingProjects.delete(pendingProjects.keys().next().value);
    }
    s.updates=undefined;
    outputs.render(null);
    s.pending=true;s.warning="";s.restoredError="";s.end="";s.startedNew=!s.id;s.sent=input;s.sentQueued=!!queued;
    clearTimeout(timer);closePicker();warn("");paint(s);
    $("chatState").textContent="Đang gửi…";
    try{
      const {job}=await api({action:"send",id:s.id,provider:s.engine,requestId:rid,
        text:input.text,revision:s.rev,files:input.files,options:input.options,
        ...(fork?{forkFromLocked:true,forkRequestId:fork.requestId}:{}),
        ...(input.uploads.length?{uploads:input.uploads.map(item=>item.id)}:{}),...authorization});
      for(const item of input.uploads)item.submitted=true;
      if(s!==current){finishAssignment(rid);return}
      if(authorization)controls.fullResult();
      if(!queued)clearDraft(s);
      s.pending=false;
      jump();show(s,job);
      if(fine.matches)focusInput();
    }catch(e){
      if(authorization)controls.checkUnlock();
      if(e.known)pendingProjects.delete(rid);
      if(s!==current){finishAssignment(rid);return}
      s.pending=false;$("chatState").textContent="";
      if(!e.known){
        for(const item of input.uploads)item.submitted=true;
        s.rid=rid;s.unconfirmed=true;
        warn("Đang kiểm tra xem máy nguồn đã nhận tin nhắn chưa…",false);
        paint(s);poll(s);
      }else{
        if(queued){s.queued=queued;pauseQueue(s)}
        if(input.uploads.length)attachments.recheck(input.uploads);
        s.sent=null;
        s.runningOptions=null;s.warning=e.message;warn(e.message);paint(s);schedule(s);
      }
    }
  }
  function chips(s){
    attachments.render(s);
    $("pickedFiles").replaceChildren(...s.files.map(file=>{
      const path=pathOf(file),chip=make("span","fileChip");
      const b=make("button","",path.split("/").pop()+(file.start?" · "+file.start+"–"+file.end:""));
      b.title=path;b.disabled=!s.preview;
      b.onclick=()=>showSource(path,file);
      const remove=button("close","Bỏ "+path,()=>{s.files=s.files.filter(f=>f!==file);chips(s);paint(s)});
      chip.append(b,remove);
      return chip;
    }));
  }
  function addFile(file){
    const s=current, path=pathOf(file);
    if(s.pending||!s.ready||s.reason)return;
    const i=s.files.findIndex(f=>pathOf(f)===path);
    if(i<0&&s.files.length>=4){warn("Mỗi tin nhắn chỉ đính kèm tối đa 4 file.",false);return}
    if(i<0)s.files.push(file);else s.files[i]=file;
    clearMention();closePicker();closeSource();warn("");chips(s);paint(s);focusInput();resize();
  }
  const documents=window.chatDocuments.init({
    api,addFile,session:()=>current,mobile,focusInput,rail,
    prepare(){outputs.close();closePicker();rail(false)}
  });
  function closeSource(){documents.close()}
  function showSource(path,selection){
    if(current?.preview)documents.source(path,selection,menu?.mention);
  }
  function closePicker(){
    clearTimeout(searchTimer);fileTicket++;
    menu=null;picker.hidden=true;
    $("attachCode").setAttribute("aria-expanded","false");
    $("fileItems").replaceChildren();$("fileQuery").value="";
    box.removeAttribute("aria-activedescendant");
    $("fileQuery").removeAttribute("aria-activedescendant");
  }
  function clearMention(){
    const m=menu?.mention||documents.mention;
    if(m&&box.value.slice(m.start,m.end)===m.text)box.setRangeText("",m.start,m.end,"end");
  }
  function highlight(){
    if(!menu)return;
    const rows=$("fileItems").children;
    for(const [i,row] of Array.from(rows).entries())row.setAttribute("aria-selected",String(i===menu.index));
    const active=rows[menu.index];
    if(active){
      // Scrolling the whole page here makes Safari pan the focused input.
      const list=$("fileItems"),area=list.getBoundingClientRect(),row=active.getBoundingClientRect();
      if(row.top<area.top)list.scrollTop+=row.top-area.top;
      else if(row.bottom>area.bottom)list.scrollTop+=row.bottom-area.bottom;
      (menu.mode==="files"?$("fileQuery"):box).setAttribute("aria-activedescendant",active.id);
    }
  }
  function choose(){menu?.rows[menu.index]?.run()}
  function options(items){
    const list=$("fileItems");
    menu.rows=items;menu.index=0;
    list.replaceChildren(...items.map((item,i)=>{
      const row=make("div","suggestion"),b=make("button");
      b.innerHTML=icon(item.icon||"file",16);
      const body=make("span");body.append(make("b","",item.label));
      if(item.sub)body.append(make("small","",item.sub));
      b.append(body);b.onclick=item.run;
      row.id="suggestion-"+i;row.setAttribute("role","option");row.append(b);
      if(item.peek)row.append(button("eye","Xem code và chọn dòng",item.peek));
      return row;
    }));
    if(!items.length)list.textContent="Không tìm thấy kết quả.";
    highlight();
  }
  async function files(){
    const ticket=++fileTicket,s=current,m=menu;
    if(!m)return;
    try{
      const data=await api({action:"files",query:m.mode==="files"?$("fileQuery").value:m.mention.text.slice(1)});
      if(ticket!==fileTicket||s!==current||m!==menu)return;
      options(data.files.map(path=>({
        label:path.split("/").pop(),sub:path.includes("/")?path.slice(0,path.lastIndexOf("/")):"",run:()=>addFile(path),
        peek:s.preview?()=>showSource(path):null
      })));
    }catch(e){if(ticket===fileTicket)$("fileItems").textContent=e.message}
  }
  function menuOpen(mode,mention){
    closePicker();menu={mode,mention,rows:[],index:0};
    picker.hidden=false;$("fileSearch").hidden=mode!=="files";
    $("attachCode").setAttribute("aria-expanded","true");
    $("fileHelp").textContent=(current.preview?"Chọn biểu tượng mắt để xem từng dòng. ":"")+"Tối đa 4 file · 48 KiB. Code sẽ lưu trong phiên.";
    if(mode==="commands"){
      $("fileHelp").textContent="Lệnh của Monitor · Không chạy lệnh terminal";
      const actions=[
        ["new","Phiên mới","plus",()=>open(null)],
        ["resume","Mở phiên khác","rail",()=>{closeSource();rail(true);$("railQuery").focus()}],
        ["find","Tìm trong hội thoại","search",()=>find(true)],
        ["file","Chọn file từ project","file",()=>menuOpen("files")],
        ...(window.monitorArtifacts?.available() ? [
          ["artifact","Tạo hoặc sửa với Agent · chọn quyền Cho sửa","skill",()=>composeArtifact()],
          ["artifacts","Mở thư viện · xem và chỉnh sửa","artifact",()=>window.monitorArtifacts.open()]
        ] : !$("chatArtSetup").hidden ? [
          ["artifacts","Cách cài Open Artifacts","artifact",()=>window.monitorArtifacts.setup()]
        ] : []),
        ["model","Model và mức suy luận","agent",()=>$("chatModel").click()],
        ["permissions","Quyền của Agent","eye",()=>$("chatPermission").click()],
        ...(current.id&&current.capable?[["agents","Quản lý Agent phụ","agent",()=>outputs.agents()]]:[]),
        ["map","Xem bản đồ phiên","map",()=>goMap()],
        ["stop","Dừng lượt đang trả lời","stop",()=>poll(current,true)]
      ].filter(([key])=>(key!=="map"||current.id)&&(key!=="stop"||current.rid)&&(key!=="file"||!box.disabled));
      const items=actions.filter(([key])=>key.startsWith(mention?.text.slice(1).toLowerCase()||""));
      if(!items.length){closePicker();return}
      options(items.map(([key,label,icon,fn])=>({label:"/"+key,sub:label,icon,run:()=>{clearMention();closePicker();paint(current);fn()}})));
    }else{
      $("fileItems").textContent="Đang tìm…";
      if(mode==="files"){$("fileQuery").focus();files()}
      else searchTimer=setTimeout(files,145);
    }
  }
  function suggest(){
    const value=box.value.slice(0,box.selectionStart),m=value.match(/(?:^|\s)(@[^@\s]{0,128})$/)||value.match(/^(\/[a-z]*)$/i);
    if(!m||box.selectionStart!==box.selectionEnd){closePicker();return}
    menuOpen(m[1][0]==="@"?"mention":"commands",{start:value.length-m[1].length,end:value.length,text:m[1]});
  }
  function clearMarks(){
    const parents=new Set();
    for(const mark of matches){
      if(!mark.parentNode)continue;
      parents.add(mark.parentNode);mark.replaceWith(document.createTextNode(mark.textContent));
    }
    for(const p of parents)p.normalize();
    matches=[];matchIndex=-1;
  }
  function moveMatch(delta,scroll=true){
    if(matches.length){
      matches[matchIndex]?.classList.remove("currentHit");
      matchIndex=(matchIndex+delta+matches.length)%matches.length;
      const hit=matches[matchIndex];hit.classList.add("currentHit");
      if(scroll)hit.scrollIntoView({block:"center",inline:"nearest"});
    }
    $("findCount").textContent=$("findText").value?(matchIndex+1)+"/"+matches.length+(current?.before?" +":""):"";
    $("findCount").title=current?.before?"Còn tin nhắn cũ chưa tải. Bấm Xem tin nhắn trước để tìm thêm.":"";
    $("findOlder").hidden=!current?.before;
    $("findNext").disabled=$("findPrev").disabled=!matches.length;
  }
  function searchText(scroll=true){
    clearMarks();
    const term=$("findText").value.trim();
    if(term){
      const pattern=new RegExp(term.replace(/[.*+?^`{}()|[\]\\$]/g,"\\$&"),"giu");
      for(const root of log.querySelectorAll(".msgBody")){
        const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
        const nodes=[];
        while(walker.nextNode())if(!walker.currentNode.parentElement.closest("button:not(.md-local-file)"))nodes.push(walker.currentNode);
        for(const node of nodes){
          const value=node.nodeValue,parts=document.createDocumentFragment();
          let start=0;
          for(const match of value.matchAll(pattern)){
            const mark=make("mark","",match[0]);
            parts.append(value.slice(start,match.index),mark);
            matches.push(mark);start=match.index+match[0].length;
            if(matches.length>=1500)break;
          }
          if(start){parts.append(value.slice(start));node.replaceWith(parts)}
          if(matches.length>=1500)break;
        }
        if(matches.length>=1500)break;
      }
    }
    moveMatch(1,scroll);
  }
  function find(on){
    $("findBar").hidden=!on;
    if(on){closePicker();$("findText").focus();$("findText").select()}
    else{clearMarks();$("findText").value="";$("findCount").textContent=""}
  }
  function stash(s){
    if(!s||s.pending)return;
    finishAssignment(s.rid);
    const key=s.id||(s.rid?"job/"+s.rid:"new/"+s.draftProject);
    const draft={text:box.value,files:s.files,uploads:s.uploads,engine:s.engine,queued:s.queued?{...s.queued,paused:true}:null};
    if(s.recovery){draft.recovery=s.recovery;draft.warning=s.warning}
    discard(drafts.get(key));
    if(draft.text||draft.files.length||draft.uploads.length||draft.queued||draft.recovery)drafts.set(key,draft);else drafts.delete(key);
    if(drafts.size>12)discard(takeDraft(drafts.keys().next().value));
  }
  function takeDraft(key){
    const draft=drafts.get(key);
    drafts.delete(key);
    return draft;
  }
  function open(t){
    if(current?.pending){warn("Đang gửi tin nhắn. Hãy chờ máy nguồn xác nhận.",false);return}
    const previous=current;
    controls.close();outputs.close();outputs.render(null);attachments.dismiss();
    controls.request($("chatRequest"),null);
    stash(previous);
    clearTimeout(timer);drawer(false);closePicker();closeSource();find(false);
    const draftProject=t?.id?null:(window.projectUI?.current?.()??"all");
    const draft=takeDraft(t?.id||"new/"+draftProject);
    const s=current={id:t?.id||null,draftProject,engine:t?.provider||draft?.engine||previous?.engine,title:t&&displayTitle(t),
      files:draft?.files||[],uploads:draft?.uploads||[],queued:draft?.queued,seq:0,ready:false,rev:null,meta:t,traceTicket:0,
      recovery:draft?.recovery,warning:draft?.warning,
      trace:t&&trace?.summary?.id===t.id&&familyTree.members(t.id).length===1?trace:null};
    box.value=draft?.text||"";
    chips(s);queueBar(s);warn("");
    historyBox.replaceChildren();$("chatLive").replaceChildren();$("activeChats").replaceChildren();
    $("chatTemporary").replaceChildren();$("chatTemporary").hidden=true;
    $("railName").textContent=$("welcomeProject").textContent=$("scope").textContent;
    $("railSource").textContent=remote?"Homelab":"Cục bộ";
    $("chatState").textContent="Đang kết nối với máy nguồn…";$("jumpChat").hidden=true;
    if(!dialog.open){dialog.showModal();rail(!mobile.matches)}
    else if(mobile.matches)rail(false);
    followEnd=true;
    threads();viewport();resize();load(s);
    $("chatLog").focus({preventScroll:true});
    if(!previous){
      $("chatThreads").querySelector('[aria-current="true"]')?.scrollIntoView({block:"nearest"});
      if(running)update();
    }
  }
  // Safari moves the visual viewport as well as shrinking it. Its resize,
  // scroll and focus events can arrive in different frames or stop early
  // when returning from an authenticator app. Leave pinch zoom to the browser.
  let frame=0,settle=0,restHeight=0,restWidth=0;
  function viewport(){
    const vv=window.visualViewport;
    if(!dialog.open||document.hidden||Math.abs((vv?.scale||1)-1)>.02)return;
    const width=window.innerWidth, height=Math.round(vv?.height??innerHeight);
    if(!height)return;
    const layout=Math.max(window.innerHeight,document.documentElement.clientHeight);
    if(width!==restWidth){restWidth=width;restHeight=layout}
    const editing=dialog.contains(document.activeElement)&&document.activeElement.matches("input,textarea,[contenteditable=true]");
    if(!editing&&layout-height<90)restHeight=layout;
    const keyboard=Math.max(layout,editing?restHeight:0)-height>90;
    const top=Math.max(0,Math.min(Math.round(vv?.offsetTop||0),Math.max(0,layout-height)));
    const changed=dialog.style.getPropertyValue("--screen")!==height+"px"||
      dialog.classList.contains("keyboard-open")!==keyboard;
    dialog.classList.toggle("keyboard-open",keyboard);
    dialog.classList.toggle("keyboard-compact",keyboard&&height<=340);
    dialog.style.setProperty("--screen",height+"px");
    dialog.style.setProperty("--top",top+"px");
    if(changed)resize();
    dialog.dispatchEvent(new Event("chatviewport"));
  }
  function queueViewport(){
    if(!dialog.open||frame)return;
    frame=requestAnimationFrame(()=>{frame=0;viewport()});
  }
  function settleViewport(){
    if(!dialog.open)return;
    queueViewport();
    clearTimeout(settle);
    settle=setTimeout(queueViewport,420);
  }
  async function goMap(){
    const id=current?.id;
    dialog.close();
    if(!id)return;
    try{
      await select(id);window.sessionTree.expand();
      if(id!==trace.summary.id&&byId(id))window.sessionTree.focus(id);
    }catch{notice("Bản đồ phiên đang chờ đồng bộ. Hãy làm mới sau vài giây.")}
  }
  window.visualViewport?.addEventListener("resize",queueViewport);
  window.visualViewport?.addEventListener("scroll",queueViewport);
  for(const name of ["resize","orientationchange","pageshow"])window.addEventListener(name,settleViewport);
  for(const name of ["focusin","focusout"])dialog.addEventListener(name,settleViewport);
  mobile.addEventListener("change",()=>{if(dialog.open)rail(!mobile.matches&&$("sourcePreview").hidden)});
  for(const engine of ["codex","claude"]){
    const b=make("button");
    b.innerHTML=logo(engine)+(engine==="claude"?"Claude Code":"Codex");
    b.dataset.engine=engine;
    b.onclick=()=>{current.engine=engine;paint(current);focusInput()};
    $("engines").append(b);
  }
  $("welcomeLogo").innerHTML=icon("agent",34);
  $("newChat").onclick=$("chatPlus").onclick=$("chatCreate").onclick=()=>open(null);
  $("artPermissionHint").onclick=()=>$("chatPermission").click();
  function composeArtifact(id){
    if(!dialog.open||current?.reason)open(null);
    if(!current||current.pending||current.confirming)return;
    if(mobile.matches)rail(false);
    closePicker();closeSource();
    const draft=box.value.trimStart().replace(/^[/\$]artifact(?:\s+|$)/i,"");
    box.value="/artifact "+(id?"Cập nhật open-artifacts://artifact/"+id+" — ":"")+draft;
    paint(current);resize();focusInput();
  }
  window.monitorArtifacts?.init({api,compose:composeArtifact});
  $("showRail").onclick=()=>{closeSource();rail(true);threads();if(running)update()};
  $("chatScrim").onclick=$("hideRail").onclick=()=>{rail(false);$("showRail").focus()};
  $("railQuery").oninput=threads;
  if(projectMove)projectMove.onclick=()=>{if(current?.id)window.projectUI?.move?.([current.id])};
  for(const event of ["projectchange","catalogchange"])
    document.addEventListener(event,()=>{if(current&&dialog.open)threads()});
  $("closeChat").onclick=()=>dialog.close();
  $("chatMap").onclick=goMap;
  $("agentTasks").onclick=()=>outputs.agents();
  $("olderChat").onclick=()=>load(current,current.before);
  $("reloadChat").onclick=()=>{
    const s=current,restored=!$("chatRestored").hidden||!recoverChat.hidden;
    if(!recoverChat.hidden){discard(s.recovery);s.recovery=null}
    s.warning="";s.restoredError="";s.forkOffer=null;warn("");
    if(restored)return;
    if(s.rid)poll(s);else load(s);
  };
  $("chatFind").onclick=()=>find($("findBar").hidden);
  $("findText").oninput=()=>searchText();
  $("findText").onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();moveMatch(e.shiftKey?-1:1)}};
  $("findPrev").onclick=()=>moveMatch(-1);
  $("findNext").onclick=()=>moveMatch(1);
  $("findOlder").onclick=async()=>{
    const s=current;
    if(!s?.before||s.historyRequest)return;
    $("findOlder").disabled=true;
    await load(s,s.before);
    $("findOlder").disabled=false;
    if(current===s&&!$("findBar").hidden)searchText();
  };
  $("findClose").onclick=()=>{find(false);focusInput()};
  $("attachCode").onclick=()=>menu?.mode==="files"?closePicker():attachments.open();
  $("chatSlash").onclick=()=>{if(menu?.mode==="commands")closePicker();else{focusInput();menuOpen("commands")}};
  $("closeFiles").onclick=()=>{closePicker();focusInput()};
  $("fileQuery").oninput=()=>{
    clearTimeout(searchTimer);fileTicket++;menu.rows=[];$("fileItems").textContent="Đang tìm…";searchTimer=setTimeout(files,180);
  };
  dialog.addEventListener("pointerdown",e=>{
    if(menu&&!e.target.closest("#filePicker,#chatText,#attachCode,#chatSlash,#chatAction"))closePicker();
  });
  // Keep Safari from moving the tapped control on blur before its click fires.
  dialog.addEventListener("mousedown",e=>{
    if(!fine.matches&&document.activeElement===box&&e.target.closest(".composeTools button,#forkChat,#recoverChat,#checkChat"))
      e.preventDefault();
  });
  box.oninput=()=>{resize();paint(current);suggest()};
  box.onclick=()=>{if(menu&&menu.mode!=="files")suggest()};
  dialog.addEventListener("keydown",e=>{
    if(e.isComposing)return;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="f"){e.preventDefault();find(true);return}
    if(menu&&[box,$("fileQuery")].includes(e.target)&&["ArrowUp","ArrowDown","Enter","Tab"].includes(e.key)&&!e.shiftKey){
      if(!menu.rows.length&&e.key!=="Enter")return;
      e.preventDefault();
      if(e.key==="Enter"||e.key==="Tab")choose();
      else{menu.index=(menu.index+(e.key==="ArrowDown"?1:-1)+menu.rows.length)%menu.rows.length;highlight()}
      return;
    }
    if(e.target===box&&e.key==="Enter"&&!e.shiftKey&&(fine.matches||e.ctrlKey||e.metaKey)){
      e.preventDefault();
      if(box.value.trim()||current?.uploads.length)send();
    }
  });
  action.onclick=()=>send();
  $("stopChat").onclick=()=>poll(current,true);
  dialog.oncancel=e=>{
    if(controls.close()||outputs.close())e.preventDefault();
    else if(menu){e.preventDefault();closePicker();focusInput()}
    else if(!$("sourcePreview").hidden){e.preventDefault();documents.dismiss()}
    else if(!$("findBar").hidden){e.preventDefault();find(false);focusInput()}
    else if(mobile.matches&&dialog.classList.contains("withRail")){e.preventDefault();rail(false)}
  };
  dialog.onclose=()=>{
    if(dialog.open)return;
    cancelAnimationFrame(frame);clearTimeout(settle);frame=restHeight=restWidth=0;
    dialog.classList.remove("keyboard-open","keyboard-compact");
    finishAssignment(current?.rid);
    if(projectMove)projectMove.hidden=true;
    attachments.dismiss();
    if(!current?.pending)discard(current);
    for(const draft of drafts.values())discard(draft);
    current=null;clearTimeout(timer);closePicker();closeSource();find(false);drafts.clear();sentFiles.clear();
    controls.reset();controls.request($("chatRequest"),null);outputs.close();outputs.render(null);
    box.value="";$("railQuery").value="";
    $("chatTemporary").replaceChildren();$("chatTemporary").hidden=true;
    for(const id of ["chatHistory","chatLive","chatTitle","pickedFiles","chatWarning","chatState","activeChats","chatThreads","chatQueue"])$(id).replaceChildren();
  };
  document.addEventListener("visibilitychange",()=>{if(current){schedule(current);settleViewport()}});
  window.agentUI={open};
})();
