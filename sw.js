/* Rota Verde: guarda o app e o mapa para funcionar sem internet.
   Nada da TomTom, do Google ou da CARTO é guardado (os endereços levam a chave do usuário). */
const APP='rv-app-1',MAP='rv-map-1',MAX=1500;
const SHELL=['./','manifest.webmanifest','icone.svg'];
const CDN='https://cdn.jsdelivr.net/npm/maplibre-gl@4.7.1/dist/maplibre-gl.';
self.addEventListener('install',e=>{self.skipWaiting();
  e.waitUntil(caches.open(APP).then(c=>Promise.all([...SHELL,CDN+'js',CDN+'css'].map(u=>c.add(new Request(u,{cache:'reload'})).catch(()=>{})))))});
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>/^rv-/.test(k)&&k!==APP&&k!==MAP).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
const ok=r=>r&&r.ok&&r.status===200;
async function put(name,req,res){const c=await caches.open(name);await c.put(req,res);
  if(name===MAP&&Math.random()<.03){const k=await c.keys();if(k.length>MAX)await Promise.all(k.slice(0,k.length-MAX).map(x=>c.delete(x)))}}
/* página e dados do site: rede primeiro; sem resposta em 5 s, usa a cópia */
async function netFirst(e,key){
  const net=fetch(e.request).then(r=>{if(ok(r)){const c=r.clone();e.waitUntil(put(APP,key,c).catch(()=>{}))}return r});
  const hit=await caches.match(key);if(!hit)return net;
  return Promise.race([net.catch(()=>hit),new Promise(f=>setTimeout(()=>f(hit),5000))]).then(r=>r.status>=500?hit:r)}
/* biblioteca e pedaços do mapa: cópia primeiro */
async function cacheFirst(e,name){const hit=await caches.match(e.request.url);if(hit)return hit;
  const r=await fetch(e.request);if(ok(r)){const c=r.clone();e.waitUntil(put(name,e.request.url,c).catch(()=>{}))}return r}
self.addEventListener('fetch',e=>{
  if(e.request.method!=='GET')return;const u=new URL(e.request.url);
  if(u.origin===self.location.origin){e.respondWith(netFirst(e,e.request.mode==='navigate'?new URL('./',self.registration.scope).href:u.origin+u.pathname));return}
  if(u.host==='cdn.jsdelivr.net'){e.respondWith(cacheFirst(e,APP));return}
  if(u.host==='tiles.openfreemap.org'){
    /* estilo e índice mudam com o tempo; peças do mapa, letras e ícones não */
    e.respondWith(/\.(pbf|mvt|png|json)$/.test(u.pathname)&&/\/\d+\/\d+\/\d+|fonts|sprites|natural_earth/.test(u.pathname)?cacheFirst(e,MAP):netFirst(e,u.href))}
});
