/* A view of the normalized trace only. The map owns navigation and panel visibility. */
(() => {
  "use strict";
  const panels = new WeakMap();
  const types = {llm:"Model", skill:"Skill", tool:"Công cụ", bridge:"Gọi chéo CLI", agent:"Gọi agent", turn:"Lượt"};
  const glyphs = {llm:"token", skill:"skill", tool:"tool", bridge:"link", agent:"agent", turn:"clock"};
  const status = {done:"Hoàn tất", aborted:"Đã dừng", error:"Có lỗi", open:"Chưa có mốc kết thúc"};
  const parts = [["input","Đầu vào mới"], ["read","Đọc cache"], ["write","Ghi cache"], ["output","Đầu ra"]];
  const span = e => e.start != null && e.end != null && e.end >= e.start ? e.end - e.start : null;
  const stamp = ms => ms == null ? "—" : clock(ms) + "." + String(ms % 1000).padStart(3, "0");
  const when = ms => ms == null ? "—" : day(ms) + " · " + stamp(ms);
  const rowId = ({i, t, e}, index) => [i, t.start, index, e.kind, e.name, e.start ?? e.end].join("/");

  function el(tag, cls, text) {
    const element = document.createElement(tag);
    if (cls) element.className = "mdi-" + cls;
    if (text != null) element.textContent = text;
    return element;
  }
  function symbol(name, size=15) {
    const span = el("span", "symbol");
    // Only the app's built-in icon paths are markup. All trace strings use textContent.
    span.innerHTML = icon(name, size);
    return span;
  }
  function button(label, action, cls="link", glyph) {
    const button = el("button", cls);
    button.type = "button";
    if (glyph) button.append(symbol(glyph));
    button.append(el("span", "label", label));
    if (action) button.addEventListener("click", action);
    return button;
  }
  function copyId(id) {
    const b = button("ID", null, "copy", "copy");
    b.dataset.copy = id;
    b.title = "Sao chép ID · " + id;
    b.setAttribute("aria-label", b.title);
    return b;
  }
  function line(label, value, extra) {
    const row = el("div", "line");
    row.append(el("span", "label", label), el("b", extra, value));
    return row;
  }
  function section(parent, title, badge) {
    const block = el("div", "section"), heading = el("div", "caption");
    heading.append(el("h4", "heading", title));
    if (badge != null) heading.append(el("span", "badge", badge));
    block.append(heading);
    parent.append(block);
    return block;
  }
  function metrics(parent, labels) {
    const grid = el("div", "metrics");
    for (const [label, value] of labels) {
      const col = el("div", "metric");
      col.append(el("span", "label", label), el("strong", "", value));
      grid.append(col);
    }
    parent.append(grid);
  }
  function addUsage(total, u) {
    if (!u) return total;
    if (!total) total = {input:0, read:0, write:0, output:0, reasoning:0, total:0};
    for (const field of Object.keys(total)) total[field] += u[field] || 0;
    return total;
  }
  function breakdown(parent, usage) {
    const holder = section(parent, "Chi tiết token", fmt(usage?.total));
    if (!usage) {
      holder.append(el("p", "note", "Chưa có số liệu token cho phần này."));
      return;
    }
    if (usage.total) {
      const bar = el("div", "stack");
      bar.setAttribute("aria-hidden", "true");
      for (const [key] of parts) {
        if (!usage[key]) continue;
        const slice = el("span", key);
        slice.style.flexGrow = usage[key];
        bar.append(slice);
      }
      holder.append(bar);
    }
    for (const [key, label] of parts) {
      const row = line(label, fmt(usage[key]));
      row.prepend(el("i", key));
      holder.append(row);
    }
    if (usage.reasoning) holder.append(line("↳ Trong đó, suy luận", fmt(usage.reasoning)));
  }
  function more(parent, rows, initial, step, renderRow, onLimit, open) {
    let count = 0;
    const next = button("", () => draw(count + step, true), "more", "down");
    // A burst of new events can move an expanded row many pages down the list.
    // Keep just that row pinned at the end until pagination catches up to it.
    const pinned = new Map();
    if (open?.size) rows.forEach((row, i) => {
      if (i >= initial && open.has(row.uid)) pinned.set(i, renderRow(row));
    });
    function draw(limit, moveFocus=false) {
      const first = count;
      next.remove();
      for (const row of pinned.values()) row.remove();
      while (count < Math.min(limit, rows.length)) {
        parent.append(pinned.get(count) || renderRow(rows[count]));
        pinned.delete(count++);
      }
      if (count + pinned.size < rows.length) {
        next.lastElementChild.textContent = "Xem thêm · còn " + fmt(rows.length - count - pinned.size);
        parent.append(next);
      }
      for (const row of pinned.values()) parent.append(row);
      if (moveFocus) {
        onLimit(count);
        const added = parent.children[first];
        (added?.querySelector("summary") || added)?.focus({preventScroll:true});
      }
    }
    draw(initial);
  }

  function render(container, item, ctx) {
    const {node, parentNode, entries, children=[], subtree} = item;
    const agent = item.type === "agent", edge = item.type === "edge";
    const manual = (agent || edge) && node.manual === true && !!node.parent;
    const owner = edge && !manual ? parentNode : node;
    const first = entries[0]?.e;
    const identity = JSON.stringify([ctx.rootId, item.type, node.id, item.key, manual, parentNode?.id]);
    const old = panels.get(container), same = old?.identity === identity && container.firstElementChild;
    const state = same ? old : {identity, order:agent ? "turns" : "recent", limit:12, children:5};
    const requested = ctx.event ? entries.findIndex(({e}) => e === ctx.event) : -1;
    if (requested >= 0) {
      // A timeline jump must also work from the turns view or a stale error filter.
      state.order = "recent";
      state.target = rowId(entries[requested], requested);
    }
    panels.set(container, state);
    const scroll = same ? container.scrollTop : 0;
    const open = new Set(), previous = same && container.contains(document.activeElement) ? document.activeElement : null;
    const focusRow = previous?.closest("details")?.dataset.mdiRow;
    const focusClass = previous?.className;
    let anchor;
    if (requested >= 0) open.add(state.target);
    else if (same) {
      const top = container.getBoundingClientRect().top + 46;
      for (const row of container.querySelectorAll("details[data-mdi-row]")) {
        if (row.open) open.add(row.dataset.mdiRow);
        if (!anchor && scroll && row.getBoundingClientRect().bottom > top)
          anchor = {id:row.dataset.mdiRow, y:row.getBoundingClientRect().top};
      }
    }
    let usage = null, measured = 0, ms = 0, longest = 0, errors = 0, missing = 0;
    for (const {e} of entries) {
      const elapsed = span(e);
      if (elapsed != null) { measured++; ms += elapsed; longest = Math.max(longest, elapsed); }
      if (e.error) errors++;
      if (e.kind === "llm" && !e.usage) missing++;
      usage = addUsage(usage, e.usage);
    }
    const bridge = !agent && !manual && first?.kind === "bridge";
    const kind = manual ? (edge ? "Liên kết thủ công" : "Phiên · Thủ công")
      : agent ? (node.orphan ? "Agent con · Thiếu cha" : node.id === ctx.rootId ? "Phiên gốc" : "Agent con")
      : edge ? (first?.kind === "bridge" ? "Gọi chéo CLI" : "Liên kết agent") : types[first?.kind] || "Hoạt động";
    const panel = el("div", "panel"), top = el("div", "toolbar"), body = el("div", "body");
    panel.dataset.mdiTone = agent ? node.provider : bridge ? (owner.provider==="codex"?"claude":"codex") : "tool";
    const close = button("Đóng chi tiết", ctx.close, "close", "close");
    close.setAttribute("aria-label", "Đóng chi tiết");
    top.append(symbol(agent ? node.provider : edge ? "link" : glyphs[first?.kind] || "tool", 17),
               el("b", "kind", kind), copyId(node.id), close);
    panel.append(top, body);

    const ancestors = (ctx.path || []).filter(p => p.id !== node.id);
    const last = agent || edge ? parentNode : node;
    if (last && ancestors.at(-1)?.id !== last.id) ancestors.push({id:last.id, title:nodeName(last)});
    const crumbs = el("nav", "path");
    if (ancestors.length) {
      crumbs.setAttribute("aria-label", "Đường dẫn đến thành phần");
      ancestors.forEach((p, i) => {
        if (i) crumbs.append(symbol("right", 12));
        const go = button(p.title, () => ctx.focus(p.id), "crumb", i ? null : "left");
        go.title = p.title;
        crumbs.append(go);
      });
      body.append(crumbs);
    }
    body.append(el("h3", "title", item.title));
    const meta = agent || manual ? [brand(node.provider), node.model, status[node.turns.at(-1)?.status]]
      : bridge ? [cliRoute(owner,first),edge?node.model:cliState(first)]
      : edge ? [brand(parentNode.provider) + " → " + brand(node.provider), node.model]
      : [brand(node.provider), fmt(new Set(entries.map(x => x.i)).size) + " lượt", fmt(errors) + " lỗi"];
    body.append(el("p", "meta", meta.filter(Boolean).join(" · ")));
    if (agent || manual) metrics(body, [["Token riêng", fmt(node.usage?.total)], ["Xử lý riêng", duration(node.ms)]]);
    else if (first?.kind === "llm") metrics(body, [["Token", fmt(usage?.total)], ["Lần gọi", fmt(entries.length)]]);
    else metrics(body, [["Lần gọi", entries.length ? fmt(entries.length) : "—"],
                        ["Thời lượng cộng dồn", duration(measured ? ms : null)]]);
    const actions = el("div", "actions");
    const key = !agent && !manual && first && entries.every(r => toolKey(r.e) === toolKey(first)) ? toolKey(first) : null;
    actions.append(button("Dòng thời gian", () => ctx.timeline(owner.id, key, null), "action", "list"));
    if (manual && ctx.chatEnabled && !node.manualOrphan)
      actions.append(button("Mở Chat", ctx.chat, "action", "chat"));
    else if (agent && node.id === ctx.rootId && ctx.chatEnabled)
      actions.append(button("Chat", ctx.chat, "action", "chat"));
    if (edge) actions.append(button(manual ? "Xem phiên" : "Xem agent", () => ctx.focus(node.id), "action", "agent"));
    if ((manual || (agent && node.id === ctx.rootId)) && window.projectUI?.canParent?.(node.id)) {
      const edit = button(manual ? "Đổi / gỡ cha" : "Gắn vào phiên cha",
        () => window.projectUI.parent(node.id), "action", manual ? "edit" : "attach");
      edit.setAttribute("aria-haspopup", "dialog");
      actions.append(edit);
    }
    body.append(actions);
    if (manual && parentNode) {
      const relation = section(body, "Phiên cha", "Thủ công");
      relation.append(button(nodeName(parentNode), () => ctx.focus(parentNode.id), "route", "left"),
        el("p", "note", "Bạn đã gắn hai phiên độc lập vào cùng một nhánh. Liên kết nét đứt này không được tính là một lần gọi CLI."));
    }
    if (bridge && ctx.nextCall) body.append(button("Liên kết CLI tiếp theo", ctx.nextCall, "link", "right"));
    if (agent || (!edge && ["exec","functions.exec","exec_command"].includes(first?.name))) {
      const calls=(ctx.calls||[]).filter(call=>agent||call.viaExec);
      if(calls.length){
        const targets=section(body,"Liên kết CLI",fmt(calls.reduce((s,c)=>s+c.entries.length,0))+" lần gọi");
        for(const call of calls){
          const e=call.entries[0].e;
          const dest=call.type==="edge"||call.ref?call.title:cliState(e);
          targets.append(button(cliRoute(node,e)+" · "+dest,()=>ctx.inspect(call.key),"route","link"));
        }
      }
    }

    if (agent && parentNode && !manual) {
      const launches = [];
      parentNode.turns.forEach((t, i) => {
        for (const e of t.events) if (e.target === node.id) launches.push({e, i});
      });
      const source = section(body, "Được gọi từ", brand(parentNode.provider));
      source.append(button(nodeName(parentNode), () => ctx.focus(parentNode.id), "route", "left"));
      const launch = launches[0];
      if (launch) {
        source.append(line("Lần đầu", when(launch.e.start ?? launch.e.end)));
        source.append(button("Mở lượt " + (launch.i+1) + " của bên gọi",
          () => ctx.timeline(parentNode.id, toolKey(launch.e), launch.i)));
      } else source.append(el("p", "note", "Log chỉ có liên kết cha – con, thiếu thời điểm gọi."));
    }
    if (agent) {
      const activity = section(body, "Hoạt động", fmt(node.turns.length) + " lượt");
      activity.append(line("Gọi công cụ", fmt(node.tools)), line("Sự kiện lỗi", fmt(node.errors), node.errors ? "error" : ""));
      if (node.turns.length) {
        activity.append(line("Bắt đầu", when(node.turns[0].start)),
          line("Mốc cuối", when(node.turns.at(-1).end)));
      }
      for (const warning of node.warnings || []) activity.append(el("p", "warning", warning));
      breakdown(body, node.usage);
    } else if (!manual) {
      if (first?.ref) {
        body.append(button(first.reused ? "Mở phiên dùng lại" : "Mở phiên liên kết",
          () => ctx.linked(first.ref, first.target), "route", "link"));
        body.append(el("p", "note", first.ref === ctx.rootId
          ? "Phiên đích nằm trong cây hiện tại. Token của phiên này chỉ được tính một lần."
          : "Token của phiên liên kết được tính riêng."));
      } else if (first?.initialize) {
        body.append(el("p", "note", "Lệnh khởi tạo Claude CLI đã tắt lưu phiên. Log không ghi nhận lượt chat hoặc token. Thời lượng và lỗi bên dưới thuộc lệnh thực thi."));
      } else if (first?.ephemeral) {
        body.append(el("p", "note", "Claude chạy với chế độ không lưu phiên. Chỉ có thời lượng lệnh gọi, không có cây hội thoại để mở tiếp."));
      } else if (first?.unresolved) {
        if(first.target)body.append(el("p","warning","Đã có ID đích, chưa tìm thấy log của phiên trong dữ liệu đã đồng bộ."));
        else
        body.append(el("p", "warning", "Chưa nối được phiên đích. Tổng token có thể chưa đầy đủ."));
      }
      if (edge) {
        const route = section(body, "Agent đích", brand(node.provider));
        route.append(button(nodeName(node), () => ctx.focus(node.id), "route", "right"),
                     line("Token riêng", fmt(node.usage?.total)), line("Xử lý riêng", duration(node.ms)));
        if (!entries.length) route.append(el("p", "note", "Có liên kết cha – con nhưng thiếu bản ghi gọi."));
      }
      if (first?.kind === "llm") breakdown(body, usage);
      else if (!edge && !first?.ref && !first?.unresolved && !first?.ephemeral && !usage)
        body.append(el("p", "note", "Log không tách token riêng cho thao tác này."));
      if (entries.length) {
        const stats = section(body, "Thời lượng gọi", fmt(measured) + "/" + fmt(entries.length) + " có số liệu");
        if (measured) {
          if (first?.kind === "llm") stats.append(line("Cộng dồn", duration(ms)));
          stats.append(line("Lâu nhất", duration(longest)));
          if (measured > 1) stats.append(el("p", "note", "Thời lượng cộng dồn tính riêng cả những lần chạy song song."));
        }
        if (edge) stats.append(line("Lần gọi lỗi", fmt(errors), errors ? "error" : ""));
        if (measured < entries.length) stats.append(el("p", "note",
          fmt(entries.length - measured) + " lần thiếu mốc bắt đầu hoặc kết thúc."));
        if (missing) stats.append(el("p", "warning", fmt(missing) + " lần chưa có số liệu token."));
        if (owner.warnings?.some(w => w.includes("ước tính")))
          stats.append(el("p", "warning", "Một số mốc của agent này là ước tính."));
      }
    }
    if (agent && children.length) {
      const branch = section(body, "Toàn nhánh", fmt(subtree?.agents) + (subtree?.manual ? " phiên và agent" : " agent"));
      branch.append(line(subtree?.manual ? "Token gồm cả phiên gắn thủ công" : "Token gồm cả agent con", fmt(subtree?.tokens)));
      if (subtree?.partial) branch.append(el("p", "warning", "Số liệu của nhánh chưa đầy đủ."));
      branch.append(el("p", "note", children.some(n => n.manual) ? "Nhánh con trực tiếp · token riêng" : "Agent con trực tiếp · token riêng"));
      const nodes = [...children].sort((a, b) => (b.usage?.total ?? -1) - (a.usage?.total ?? -1));
      const group = el("div", "children");
      branch.append(group);
      more(group, nodes, state.children, 6, n => {
        const link = button(nodeName(n), () => ctx.focus(n.id), "child", n.provider);
        if (n.manual === true) link.append(el("span", "manual", "Thủ công"));
        link.append(el("b", "", fmt(n.usage?.total)), symbol("right", 13));
        return link;
      }, n => state.children = n);
    }

    const history = edge && manual ? null : section(body, "Lịch sử");
    const order = el("select", "sort");
    order.setAttribute("aria-label", "Cách xem lịch sử");
    const modes = [["recent", "Mới nhất"], ["slow", "Lâu nhất"], ["tokens", "Nhiều token"], ["error", "Có lỗi"]];
    if (agent) modes.unshift(["turns", "Theo lượt"]);
    for (const [id, label] of modes) {
      if ((id === "tokens" && !usage) || (id === "slow" && !measured) || (id === "error" && !errors)) continue;
      order.append(new Option(label, id));
    }
    order.value = state.order;
    if (!order.value) order.selectedIndex = 0;
    state.order = order.value;
    if (order.options.length > 1) history?.firstElementChild.append(order);
    const list = el("div", "history");
    history?.append(list);

    function eventRow(row) {
      const {e, i, t, ms, uid} = row;
      const turn = e.kind === "turn", details = el("details", "entry"), summary = el("summary", "summary");
      details.dataset.mdiRow = uid;
      if (uid === state.target) details.setAttribute("aria-current", "true");
      if (e.error) details.classList.add("mdi-failed");
      const info = el("div", "call");
      info.append(el("b", "", turn ? "Lượt " + (i+1) : e.kind==="bridge"?cliRoute(owner,e):e.name),
        el("span", "sub", [turn ? status[t.status] : "Lượt " + (i+1), stamp(e.start ?? e.end)]
          .filter(Boolean).join(" · ")));
      const amount = el("div", "amount");
      if (e.usage) amount.append(el("b", "", compact(e.usage.total) + " tok"));
      amount.append(el("span", e.error ? "error" : "", e.error ? "Có lỗi" : duration(ms)));
      summary.append(symbol(glyphs[e.kind] || "tool"), info, amount, symbol("down", 13));
      details.append(summary);
      function fill() {
        if (details.children.length > 1) return;
        const body = el("div", "call-info");
        body.append(line("Bắt đầu", when(e.start)), line(turn && t.status === "open" ? "Mốc cuối" : "Kết thúc", when(e.end)),
                    line(turn ? "Xử lý" : "Thời lượng", ms == null ? "—" : fmt(ms) + " ms"));
        if (turn) body.append(line("Sự kiện", fmt(t.events.length)));
        if (e.usage || e.kind === "llm") breakdown(body, e.usage);
        if (e.ephemeral) body.append(el("p", "note", "Không lưu phiên Claude."));
        else if (e.unresolved) body.append(el("p", "warning", e.target?"Chưa có log đích.":"Chưa nối được ID đích."));
        else if (e.ref) body.append(button("Mở phiên liên kết", () => ctx.linked(e.ref, e.target), "route", "link"));
        else if (e.target && byId(e.target)) body.append(button(nodeName(byId(e.target)),
          () => ctx.focus(e.target), "route", "agent"));
        body.append(button("Mở lượt " + (i+1) + " trong dòng thời gian",
          () => ctx.timeline(owner.id, turn ? null : toolKey(e), i), "link", "list"));
        details.append(body);
      }
      details.addEventListener("toggle", () => {
        if (details.open) fill();
        else if (uid === state.target && details.isConnected) {
          state.target = null;
          panel.style.paddingBottom = "";
          details.removeAttribute("aria-current");
        }
      });
      if (open.has(uid)) { fill(); details.open = true; }
      return details;
    }

    function drawHistory() {
      let rows;
      if (state.order === "turns") {
        rows = node.turns.map((t, i) => ({i, t, uid:"t/" + i + "/" + t.start, ms:t.ms,
          e:{kind:"turn", start:t.start, end:t.end, error:t.status === "error",
             usage:t.events.reduce((u, e) => addUsage(u, e.usage), null)}})).reverse();
      } else {
        rows = entries.map((entry, index) => ({...entry, index, ms:span(entry.e),
          at:entry.e.start ?? entry.e.end ?? entry.t.start, uid:rowId(entry, index)}));
        if (state.order === "error") rows = rows.filter(r => r.e.error);
        rows.sort((a, b) => (state.order === "slow" ? (b.ms ?? -1) - (a.ms ?? -1)
          : state.order === "tokens" ? (b.e.usage?.total ?? -1) - (a.e.usage?.total ?? -1) : 0)
          || b.at - a.at || b.index - a.index);
      }
      list.replaceChildren();
      if (!rows.length) list.append(el("p", "note", "Chưa có bản ghi phù hợp."));
      more(list, rows, state.limit, 16, eventRow, n => state.limit = n, open);
    }
    order.onchange = () => {
      state.order = order.value; state.limit = 12; state.target = null; open.clear();
      panel.style.paddingBottom = ""; drawHistory();
    };
    if (history) drawHistory();
    container.replaceChildren(panel);
    crumbs.scrollLeft = crumbs.scrollWidth;
    const target = state.target && [...list.children].find(r => r.dataset.mdiRow === state.target);
    if (target?.open) {
      // Leave enough trailing room to align even the last call under the sticky
      // toolbar. Only this panel scrolls. Refreshes keep the user's own position.
      container.scrollTop = 0;
      const offset = target.getBoundingClientRect().top - top.getBoundingClientRect().bottom - 5;
      const extra = Math.ceil(offset + container.clientHeight - container.scrollHeight);
      if (extra > 0) panel.style.paddingBottom = extra + "px";
      if (requested >= 0) {
        container.scrollTop = Math.max(0, offset);
        return;
      }
    }
    if (previous) {
      const area = focusRow ? [...list.children].find(r => r.dataset.mdiRow === focusRow) : panel;
      [...(area?.querySelectorAll("button,select,summary") || [])]
        .find(b => b.className === focusClass && b.textContent === previous.textContent)?.focus({preventScroll:true});
    }
    container.scrollTop = scroll;
    if (anchor) {
      const row = [...list.children].find(r => r.dataset.mdiRow === anchor.id);
      if (row) container.scrollTop += row.getBoundingClientRect().top - anchor.y;
    }
  }
  window.mapDetails = {render};
})();
