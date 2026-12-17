"use strict";
// Run before the stylesheets. Only the three-way preference is persisted.
(() => {
  const key = "autoai-monitor-theme";
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const names = {auto:"Theo hệ thống", light:"Sáng", dark:"Tối"};
  const icons = {
    auto:"M4 4h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V6q0-2 2-2ZM12 18v3M8 21h8",
    light:"M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5",
    dark:"M20.8 14.1A9.1 9.1 0 0 1 9.9 3.2a9.1 9.1 0 1 0 10.9 10.9Z",
  };
  const switches = [];
  const frameSelector = 'iframe.outDiagram[src="/diagram.html"]';
  let mode;
  function syncDiagram(frame) {
    frame.contentWindow?.postMessage({diagramTheme:root.dataset.theme}, "*");
  }
  function apply(value) {
    mode = value === "dark" || value === "light" ? value : "auto";
    const dark = mode === "auto" ? system.matches : mode === "dark";
    root.dataset.themeMode = mode;
    root.dataset.theme = dark ? "dark" : "light";
    root.style.colorScheme = root.dataset.theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = dark ? "#171e2a" : "#ffffff";
    for (const {label, select, path} of switches) {
      select.value = mode;
      label.title = "Giao diện · " + names[mode];
      path.setAttribute("d", icons[mode]);
    }
    document.querySelectorAll(frameSelector).forEach(syncDiagram);
  }
  function add(parent, before, id) {
    if (!parent) return;
    const label = document.createElement("label");
    label.className = "icon themeSwitcher";
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg.namespaceURI, "path");
    svg.append(path);
    const select = document.createElement("select");
    select.id = id;
    select.setAttribute("aria-label", "Giao diện");
    for (const [value, name] of Object.entries(names)) select.add(new Option(name, value));
    select.addEventListener("change", () => {
      apply(select.value);
      try { localStorage.setItem(key, mode); } catch { /* In-memory in private mode. */ }
    });
    label.append(svg, select);
    parent.insertBefore(label, before);
    switches.push({label, select, path});
  }

  let saved;
  try { saved = localStorage.getItem(key); } catch { /* Storage may be disabled. */ }
  apply(saved);
  document.addEventListener("DOMContentLoaded", () => {
    const help = document.getElementById("help");
    add(help?.parentNode, help, "themeSwitch");
    add(document.querySelector("#chatRail .railProject"), null, "chatThemeSwitch");
    apply(mode);
  }, {once:true});
  system.addEventListener("change", () => { if (mode === "auto") apply(mode); });
  window.addEventListener("storage", event => {
    if (event.key === key || event.key === null) apply(event.newValue);
  });
  // Sandboxed diagrams cannot read the preference or our document.
  document.addEventListener("load", event => {
    if (event.target.matches?.(frameSelector)) syncDiagram(event.target);
  }, true);
})();
