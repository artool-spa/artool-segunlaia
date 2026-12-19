"""Segunda recuperacion: wikidata en serie + <svg> inline + rastreo de /logo en el HTML."""
import sys,os,json,re,time,hashlib,urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import yaml, harvest as HV, pick as P
from bs4 import BeautifulSoup
from decisions import RECHAZO

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)

REPO=REPO
M={r['brand_id']:r for r in yaml.safe_load(open(_os.path.join(REPO,'data/brand_logos.yaml')))['logos']}
ST={r['brand_id']:r for r in json.load(open(os.path.join(TRABAJO, 'state.json')))}
NEW={}
pend=[b for b,r in M.items() if r['confianza']=='ninguna' and b not in RECHAZO]
print("pendientes tratables:",len(pend))

def commons(name):
    n=name.replace(" ","_"); h=hashlib.md5(n.encode()).hexdigest(); q=urllib.parse.quote(n)
    u=[f"https://upload.wikimedia.org/wikipedia/commons/{h[0]}/{h[:2]}/{q}"]
    if n.lower().endswith(".svg"):
        u.insert(0,f"https://upload.wikimedia.org/wikipedia/commons/thumb/{h[0]}/{h[:2]}/{q}/512px-{q}.png")
    return u

def save(b, blob, info, url, fuente, extra=None):
    ext={"svg":"svg","png":"png","jpeg":"jpg","webp":"webp"}.get(info["fmt"],"bin")
    raw=os.path.join(HV.RAW,f"{b}__r2.{ext}"); open(raw,"wb").write(blob)
    got=P.to_png({**info,"path":raw},os.path.join(P.OUT,b+".png"))
    if not got: return False
    NEW[b]={"ok":True,"fuente":fuente,"url":url,"png":os.path.join(P.OUT,b+".png"),
            "fmt_origen":info["fmt"],"src_w":got["src_w"],"src_h":got["src_h"],**(extra or {})}
    return True

# 1) wikidata
n1=0
for b in pend:
    cn=ST[b].get('wd_logo')
    if not cn: continue
    for url in commons(cn):
        blob,code,ct=HV.curl_bin(url); info=HV.validate(blob,ct,url)
        if info and save(b,blob,info,url,"wikidata:P154",{"wd_file":cn}): n1+=1
        if info: break
    time.sleep(1.0)
print("por wikidata:",n1)

# 2) <svg> inline en header + rutas /logo dentro del HTML
def inline_svg(html_path, base, b):
    try: html=open(html_path,encoding="utf-8",errors="ignore").read()
    except Exception: return False
    soup=BeautifulSoup(html,"lxml")
    scope=soup.find("header") or soup.find("nav") or soup
    for sv in scope.find_all("svg", limit=12):
        blob=str(sv)
        if 'xmlns' not in blob: blob=blob.replace("<svg","<svg xmlns='http://www.w3.org/2000/svg'",1)
        if len(blob)<300: continue
        blob=blob.encode()
        info=HV.validate(blob,"image/svg+xml","inline")
        if info and save(b,blob,info,base,"html:<svg> inline en el header"): return True
    return False

def hunt_paths(html_path, base, dom, b):
    try: html=open(html_path,encoding="utf-8",errors="ignore").read()
    except Exception: return False
    urls=[]
    for m in re.finditer(r'["\'(]([^"\'()\s]{4,220}?(?:logo|isotipo|logotipo|brand)[^"\'()\s]{0,80}?\.(?:svg|png|webp))["\')]', html, re.I):
        u=HV.absolutize(base,m.group(1))
        if u: urls.append(u)
    seen=set()
    for u in urls[:14]:
        if u in seen: continue
        seen.add(u)
        blob,code,ct=HV.curl_bin(u,referer=base); info=HV.validate(blob,ct,u)
        if info and (not info.get("w") or info["w"]>=40):
            if save(b,blob,info,u,f"ruta con marcador de logo en {dom}"): return True
    return False

n2=n3=0
for b in pend:
    if b in NEW: continue
    hp,dom=ST[b].get('html_path'),ST[b].get('dominio')
    if not (hp and os.path.exists(hp) and dom): continue
    base=f"https://{dom}/"
    if inline_svg(hp,base,b): n2+=1
    elif hunt_paths(hp,base,dom,b): n3+=1
print("por <svg> inline:",n2,"  por rastreo de rutas:",n3)
json.dump(NEW,open(os.path.join(TRABAJO, 'recover2.json'),'w'),ensure_ascii=False,indent=1)
print("total nuevas:",len(NEW))
