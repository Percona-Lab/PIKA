/* PIKA service worker. It caches nothing and never touches the live stream or
   the buttons. Its only job: when the app is opened while PIKA is not running,
   show a page that says how to start it, then reload once it is up. */
const OFFLINE = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>PIKA</title>
<script>(function(){var t="dark";try{t=localStorage.getItem("p-theme")||"dark"}catch(e){}
document.documentElement.setAttribute("data-theme",t==="light"?"light":"dark")})();</script>
<style>
:root[data-theme="dark"]{color-scheme:dark;--bg:#282727;--card:#2f2e2e;--tx:#fff;--mu:#b9b8b8;--hair:#3a3939}
:root[data-theme="light"]{color-scheme:light;--bg:#fff;--card:#fff;--tx:#282727;--mu:#5e5d5d;--hair:#e9e9e9}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:1.5rem;background:var(--bg);
color:var(--tx);font:300 17px/1.55 Poppins,-apple-system,system-ui,sans-serif}
main{width:100%;max-width:30rem;background:var(--card);border:1px solid var(--hair);border-radius:8px;overflow:hidden}
.band{background:radial-gradient(360px 160px at 90% -20%,rgba(123,91,245,.4),transparent 70%),#1f1e1e;color:#fff;
padding:1.5rem 1.5rem 2.2rem;clip-path:polygon(0 0,100% 0,100% calc(100% - 18px),calc(100% - 31px) 100%,0 100%)}
h1{font-weight:700;text-transform:uppercase;letter-spacing:-.02em;font-size:2rem;line-height:1;margin:0}
.acro{margin:.8rem 0 0;font-size:12px;font-weight:600;letter-spacing:.1em;text-transform:uppercase;color:rgba(255,255,255,.62)}
.acro b{color:#f6fe54;font-size:1.3em}.acro i{font-style:normal;color:rgba(255,255,255,.28)}.acro span{white-space:nowrap}
.body{padding:1.5rem}b{font-weight:600}small{color:var(--mu)}</style></head>
<body><main><div class="band"><h1>PIKA isn't running</h1>
<p class="acro"><span><b>P</b>rivate</span> <i>/</i> <span><b>I</b>n-the-moment</span> <i>/</i> <span><b>K</b>nowledge</span> <i>/</i> <span><b>A</b>ssistant</span></p></div>
<div class="body"><p>Open the <b>PIKA</b> app (press <b>&#8984; Space</b> and type <b>PIKA</b>), or in Claude Code say <b>&ldquo;start PIKA&rdquo;</b>.</p>
<p><small>This window reloads by itself once PIKA is up.</small></p></div></main>
<script>setInterval(()=>fetch("/ui/manifest.webmanifest",{cache:"no-store"}).then(r=>{if(r.ok)location.reload()}).catch(()=>{}),3000)</script>
</body></html>`;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() =>
    new Response(OFFLINE, {headers: {"Content-Type": "text/html; charset=utf-8"}})));
});
