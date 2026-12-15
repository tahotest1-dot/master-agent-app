const CACHE='master-agent-v2';
const ASSETS=['/','/manifest.json','/icons/icon-192.png','/icons/icon-512.png'];
const API=['/status','/health','/master','/settings'];
self.addEventListener('install',e=>{
  e.waitUntil(caches.open(CACHE).then(c=>Promise.allSettled(ASSETS.map(a=>c.add(a)))));
  self.skipWaiting();
});
self.addEventListener('activate',e=>{
  e.waitUntil(caches.keys()
    .then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k))))
    .then(()=>clients.claim()));
});
self.addEventListener('fetch',e=>{
  if(e.request.method!=='GET') return;
  const url=new URL(e.request.url);
  if(url.origin!==location.origin || API.includes(url.pathname)) return;
  e.respondWith(fetch(e.request).then(r=>{
      if(r.ok){const c=r.clone();caches.open(CACHE).then(x=>x.put(e.request,c)).catch(()=>{});}
      return r;
    }).catch(()=>caches.match(e.request).then(m=>m||caches.match('/'))));
});
