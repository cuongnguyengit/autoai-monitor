// The shell is public. Never handle API requests or cache session URLs or headers.
const CACHE = "autoai-monitor-shell-local-1.3.1";
const SHELL = new Map([
  ["/", "text/html"], ["/app.js", "javascript"], ["/style.css", "text/css"],
  ["/chat.js", "javascript"], ["/chat.css", "text/css"],
  ["/attachments.js", "javascript"], ["/attachments.css", "text/css"],
  ["/documents.js", "javascript"], ["/documents.css", "text/css"],
  ["/artifact.html", "text/html"], ["/artifacts.js", "javascript"], ["/artifacts.css", "text/css"],
  ["/artifact-editor.min.js", "javascript"],
  ["/controls.js", "javascript"], ["/controls.css", "text/css"],
  ["/theme.js", "javascript"], ["/theme.css", "text/css"],
  ["/map-layout.js", "javascript"], ["/map-details.js", "javascript"], ["/session-tree.js", "javascript"],
  ["/projects.js", "javascript"], ["/projects.css", "text/css"],
  ["/lineage.js", "javascript"], ["/lineage.css", "text/css"], ["/manual-tree.js", "javascript"],
  ["/session-tree.css", "text/css"], ["/map-details.css", "text/css"],
  ["/outputs.js", "javascript"], ["/outputs.css", "text/css"],
  ["/diagram.html", "text/html"], ["/diagram.js", "javascript"], ["/mermaid.min.js", "javascript"],
  ["/map.svg", "image/svg+xml"], ["/manifest.webmanifest", "manifest+json"],
  ["/icon-192.png", "image/png"], ["/icon-512.png", "image/png"], ["/apple-touch-icon.png", "image/png"]
]);

async function network(path, cache) {
  // The phone may have internet access while the private server is unreachable.
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 7000);
  let response;
  try {
    response = await fetch(path, {cache:"no-store", redirect:"error", signal:controller.signal});
  } finally {
    clearTimeout(timer);
  }
  if (response.ok && (response.headers.get("content-type") || "").includes(SHELL.get(path))) {
    // Store only the static body and its type, never proxy-supplied response headers.
    const copy = response.clone();
    const headers = {"Content-Type":copy.headers.get("content-type")};
    if (copy.headers.has("content-security-policy")) headers["Content-Security-Policy"]=copy.headers.get("content-security-policy");
    if (copy.headers.has("cross-origin-resource-policy")) headers["Cross-Origin-Resource-Policy"]=copy.headers.get("cross-origin-resource-policy");
    await cache.put(path, new Response(copy.body, {headers})).catch(()=>{});
  }
  return response;
}

self.addEventListener("install", event => event.waitUntil((async () => {
  const cache = await caches.open(CACHE);
  await Promise.all([...SHELL.keys()].map(path => network(path, cache)));
  await self.skipWaiting();
})()));

self.addEventListener("activate", event => event.waitUntil((async () => {
  for (const key of await caches.keys()) {
    if (key.startsWith("autoai-monitor-shell-") && key !== CACHE) await caches.delete(key);
  }
  await self.clients.claim();
})()));

self.addEventListener("fetch", event => {
  const request = event.request, url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin || url.search || !SHELL.has(url.pathname)) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {
      const response = await network(url.pathname, cache);
      if (response.status < 500) return response;
      return (await cache.match(url.pathname)) || response;
    } catch {
      return (await cache.match(url.pathname)) || Response.error();
    }
  })());
});
