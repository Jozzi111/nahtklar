"""Baut aus index.html (Vorschau) die Web-App-Version in site/ (eigene Schriften, Manifest, Offline)."""
import re, json, hashlib, pathlib
root = pathlib.Path(__file__).parent
repo = root.parent
src = (root/'index.html').read_text()
site = repo/'docs'
fonts = """<style>
@font-face{font-family:Nunito;font-weight:600;font-display:swap;src:url(fonts/nunito-latin-600-normal.woff2) format('woff2')}
@font-face{font-family:Nunito;font-weight:800;font-display:swap;src:url(fonts/nunito-latin-800-normal.woff2) format('woff2')}
@font-face{font-family:Nunito;font-weight:900;font-display:swap;src:url(fonts/nunito-latin-900-normal.woff2) format('woff2')}
@font-face{font-family:"Nunito Sans";font-weight:400;font-display:swap;src:url(fonts/nunito-sans-latin-400-normal.woff2) format('woff2')}
@font-face{font-family:"Nunito Sans";font-weight:600;font-display:swap;src:url(fonts/nunito-sans-latin-600-normal.woff2) format('woff2')}
@font-face{font-family:"Nunito Sans";font-weight:700;font-display:swap;src:url(fonts/nunito-sans-latin-700-normal.woff2) format('woff2')}
</style>
<link rel="manifest" href="manifest.webmanifest">
<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Nahtklar">"""
out = re.sub(r'<link rel="preconnect"[^>]*>\s*<link href="https://fonts.googleapis.com[^>]*>', fonts, src)
assert 'fonts.googleapis' not in out
out = re.sub(r'<link rel="icon" href="data:[^"]*">', '<link rel="icon" href="icons/icon.svg" type="image/svg+xml">', out)
out = out.replace('</body>', '<script>if("serviceWorker" in navigator)addEventListener("load",()=>navigator.serviceWorker.register("sw.js"));</script>\n</body>')
(site/'index.html').write_text(out)
(site/'CNAME').write_text('nahtklar.de\n') if (root/'domain.txt').exists() is False else (site/'CNAME').write_text((root/'domain.txt').read_text().strip()+'\n')
(site/'.nojekyll').write_text('')
manifest = {"name":"Nahtklar","short_name":"Nahtklar","description":"Die App, die dir Nähen beibringt","lang":"de",
  "start_url":"./","scope":"./","display":"standalone","background_color":"#fffdf8","theme_color":"#cdeee0",
  "icons":[{"src":"icons/icon-192.png","sizes":"192x192","type":"image/png"},{"src":"icons/icon-512.png","sizes":"512x512","type":"image/png"},
           {"src":"icons/maskable-512.png","sizes":"512x512","type":"image/png","purpose":"maskable"}]}
(site/'manifest.webmanifest').write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
files = ['./','index.html','manifest.webmanifest'] + sorted(str(p.relative_to(site)) for d in ('fonts','icons','schnitte') for p in (site/d).iterdir())
ver = hashlib.sha1(''.join((site/f).read_bytes().hex()[:2000] if f!='./' else '' for f in files).encode()+out.encode()).hexdigest()[:10]
sw = f"""const V="nahtklar-{ver}",FILES={json.dumps(files)};
self.addEventListener("install",e=>{{e.waitUntil(caches.open(V).then(c=>c.addAll(FILES)));self.skipWaiting()}});
self.addEventListener("activate",e=>{{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==V).map(x=>caches.delete(x)))));self.clients.claim()}});
self.addEventListener("fetch",e=>{{if(e.request.method!=="GET")return;
 e.respondWith(fetch(e.request).then(r=>{{const c=r.clone();caches.open(V).then(x=>x.put(e.request,c));return r}}).catch(()=>caches.match(e.request,{{ignoreSearch:true}})))}});
"""
(site/'sw.js').write_text(sw)
print('ok', ver, len(files), 'Dateien')

# ===== Kurze Adressen für das Schulpaket: nahtklar.de/klasse/N -> Video (Ziele in quelle/klasse.json) =====
import html as _h, re as _re, shutil as _sh
_src = (root/'index.html').read_text()
_titles = {f:t for t,f in _re.findall(r'title:"([^"]*)",file:"([^"]*)"', _src)}
_klasse = json.loads((root/'klasse.json').read_text())
_kd = site/'klasse'
if _kd.exists(): _sh.rmtree(_kd)
_kd.mkdir()
_css = "body{font-family:Nunito,system-ui,sans-serif;background:#fffdf8;color:#2b3a34;max-width:560px;margin:0 auto;padding:28px 20px;line-height:1.5}h1{font-size:1.5rem;color:#1f6b57}a{color:#1f6b57}ol{padding-left:0;list-style:none}li{margin:10px 0}li a{display:block;padding:14px 16px;border:2px solid #cdeee0;border-radius:14px;background:#fff;text-decoration:none;font-weight:700}li span{display:inline-block;min-width:2.2em;color:#ff8fab}"
for n, f in _klasse.items():
    assert f in _titles, f
    url = f"/#video/{f}"
    d = _kd/n; d.mkdir()
    (d/'index.html').write_text(f'<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Station {n}: {_h.escape(_titles[f])}</title><meta http-equiv="refresh" content="0;url={url}"><script>location.replace("{url}")</script><style>{_css}</style></head><body><p>Weiter zum Video <a href="{url}">{_h.escape(_titles[f])}</a> …</p></body></html>')
_items = "".join(f'<li><a href="/#video/{f}"><span>{n}</span>{_h.escape(_titles[f])}</a></li>' for n, f in sorted(_klasse.items(), key=lambda x:int(x[0])))
(_kd/'index.html').write_text(f'<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Nähmaschinenführerschein: Videos</title><style>{_css}</style></head><body><h1>Nähmaschinenführerschein: Videos</h1><p>Tippe auf die Nummer deiner Station.</p><ol>{_items}</ol></body></html>')
print('klasse', len(_klasse), 'Stationen')
