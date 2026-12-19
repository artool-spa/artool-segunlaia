"""Recupera logos faltantes: (1) Wikidata en serie con backoff, (2) extraccion ampliada del HTML."""
import sys,os,json,re,time,urllib.parse,subprocess
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import pick as P, harvest as HV
from bs4 import BeautifulSoup

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)

ST={r['brand_id']:r for r in json.load(open(os.path.join(TRABAJO, 'state.json')))}
SEL={s['brand_id']:s for s in json.load(open(os.path.join(TRABAJO, 'pick.json')))}
RET=json.load(open(os.path.join(TRABAJO, 'retry.json')))
missing=[b for b,s in SEL.items() if not s.get('ok')]
rec={}

# --- 1. Wikidata en serie ---
for b in missing:
    cn=ST[b].get('wd_logo')
    if not cn: continue
    url="https://commons.wikimedia.org/wiki/Special:FilePath/"+urllib.parse.quote(cn.replace(" ","_"))
    for attempt in range(3):
        blob,code,ct=HV.curl_bin(url)
        info=HV.validate(blob,ct,url)
        if info: break
        time.sleep(2.0*(attempt+1))
    if not info: continue
    ext={"svg":"svg","png":"png","jpeg":"jpg","webp":"webp"}.get(info["fmt"],"bin")
    raw=os.path.join(HV.RAW,f"{b}__wd.{ext}"); open(raw,"wb").write(blob)
    c={**info,"path":raw,"url":url,"fuente":"wikidata:P154"}
    dest=os.path.join(P.OUT,b+".png")
    got=P.to_png(c,dest)
    if got: rec[b]={"ok":True,"fuente":"wikidata:P154","url":url,"png":dest,
                    "fmt_origen":info["fmt"],"src_w":got["src_w"],"src_h":got["src_h"],
                    "wd_file":cn}
    time.sleep(0.6)
print("recuperadas por wikidata:",len(rec))

# --- 2. Extraccion ampliada del HTML guardado ---
def wide_cands(html_path, base):
    out=[]
    try: html=open(html_path,encoding="utf-8",errors="ignore").read()
    except Exception: return out
    soup=BeautifulSoup(html,"lxml")
    scope=soup.find("header") or soup.find("nav") or soup
    for i in scope.find_all("img", limit=25):
        src=i.get("src") or i.get("data-src") or i.get("data-lazy-src")
        if not src and i.get("srcset"): src=i["srcset"].split(",")[0].strip().split(" ")[0]
        u=HV.absolutize(base,src)
        if u: out.append((20,u,"html:img@header(ampliado)"))
    for m in re.finditer(r'url\((["\']?)([^)"\']+\.(?:svg|png))\1\)', html[:300000], re.I):
        u=HV.absolutize(base,m.group(2))
        if u and "logo" in u.lower(): out.append((15,u,"css:background-image[logo]"))
    for m in re.finditer(r'["\']([^"\']*logo[^"\']*\.(?:svg|png|webp))["\']', html[:300000], re.I):
        u=HV.absolutize(base,m.group(1))
        if u: out.append((12,u,"html:url-con-logo"))
    seen=set(); res=[]
    for pri,u,s in sorted(out,key=lambda x:x[0]):
        if u in seen: continue
        seen.add(u); res.append((pri,u,s))
    return res[:10]

still=[b for b in missing if b not in rec]
n2=0
for b in still:
    hp,dom=ST[b].get('html_path'),ST[b].get('dominio')
    if not (hp and os.path.exists(hp) and dom): continue
    for pri,u,src in wide_cands(hp,f"https://{dom}/"):
        blob,code,ct=HV.curl_bin(u, referer=f"https://{dom}/")
        info=HV.validate(blob,ct,u)
        if not info: continue
        if info.get("w") and info["w"]<40: continue
        ext={"svg":"svg","png":"png","jpeg":"jpg","webp":"webp"}.get(info["fmt"],"bin")
        raw=os.path.join(HV.RAW,f"{b}__wide.{ext}"); open(raw,"wb").write(blob)
        c={**info,"path":raw,"url":u,"fuente":src}
        dest=os.path.join(P.OUT,b+".png")
        got=P.to_png(c,dest)
        if got:
            rec[b]={"ok":True,"fuente":src,"url":u,"png":dest,"fmt_origen":info["fmt"],
                    "src_w":got["src_w"],"src_h":got["src_h"]}
            n2+=1; break
print("recuperadas por extraccion ampliada:",n2)
json.dump(rec,open(os.path.join(TRABAJO, 'recover.json'),'w'),ensure_ascii=False,indent=1)
print("total recuperadas:",len(rec),"de",len(missing))
