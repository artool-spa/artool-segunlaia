"""Ultimo recurso: imagen de ficha (infobox) del articulo de Wikipedia en es/en."""
import sys,os,json,re,time,urllib.parse,subprocess,concurrent.futures as cf
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import yaml, harvest as HV, pick as P
import unicodedata

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)

def _f(x):
    return re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',(x or '').lower()).encode('ascii','ignore').decode())
REPO=REPO
M={r['brand_id']:r for r in yaml.safe_load(open(_os.path.join(REPO,'data/brand_logos.yaml')))['logos']}
B={b['brand_id']:b for b in yaml.safe_load(open(_os.path.join(REPO,'data/brands.alpha.yaml')))['brands']}
OUT=os.path.join(TRABAJO,"wp"); os.makedirs(OUT,exist_ok=True)
UA="SegunlaiaLogoHarvester/1.0 (https://mi-dominio.example; administrador@ejemplo.org)"
def api(url):
    p=subprocess.run(["curl","-sSL","--compressed","--max-time","30","-A",UA,"--",url],
                     capture_output=True,text=True,errors="ignore")
    try: return json.loads(p.stdout)
    except Exception: return {}
def wmget(url):
    p=subprocess.run(["curl","-sSL","--compressed","--max-time","40","-A",UA,
                      "-w","\n<<<M>>>%{http_code}|%{content_type}","--",url],capture_output=True)
    out=p.stdout; code=ct=b""
    i=out.rfind(b"<<<M>>>")
    if i!=-1:
        meta=out[i+7:]; out=out[:i].rstrip(b"\n"); parts=meta.split(b"|"); code,ct=(parts+[b"",b""])[:2]
    return out, code.decode(), ct.decode().strip()

def buscar(lang, term):
    u=(f"https://{lang}.wikipedia.org/w/api.php?action=query&format=json&generator=search"
       f"&gsrlimit=3&gsrsearch={urllib.parse.quote(term)}&prop=pageimages&piprop=original")
    d=api(u).get("query",{}).get("pages",{})
    out=[]
    for pg in d.values():
        img=(pg.get("original") or {}).get("source")
        if img: out.append((pg.get("title",""), img))
    return out
def run(bid):
    b=B[bid]; nombres=[b["name"]]+ (b.get("aliases") or [])[:1]
    for lang in ("es","en"):
        for n in nombres:
            term=n if "chile" in n.lower() else f"{n} Chile"
            for titulo,img in buscar(lang,term) or []:
                limpio=img.split("?")[0]
                # Solo vectores/PNG: las fotos de edificios que devuelve la API son JPG.
                if not re.search(r'\.(svg|png)$', limpio, re.I): continue
                # El titulo del articulo debe calzar con la marca: la busqueda
                # devuelve articulos genericos ("Banco") con fotos ajenas.
                ft, fb = _f(titulo), _f(b["name"])
                if not (fb and ft and (fb in ft or ft in fb)): continue
                # El nombre del archivo debe sonar a logo, no a fotografia.
                if not re.search(r'logo|logotipo|isotipo|imagotipo|wordmark|escudo',
                                 limpio.rsplit("/",1)[-1], re.I): continue
                blob,code,ct=wmget(limpio)
                info=HV.validate(blob,ct,img)
                if not info: continue
                ext={"svg":"svg","png":"png","jpeg":"jpg","webp":"webp"}.get(info["fmt"],"bin")
                raw=os.path.join(HV.RAW,f"{bid}__wp.{ext}"); open(raw,"wb").write(blob)
                dest=os.path.join(OUT,bid+".png")
                got=P.to_png({**info,"path":raw},dest)
                if got: return bid,{"png":dest,"url":limpio,"articulo":titulo,"lang":lang}
            time.sleep(0.3)
    return bid,None
if __name__=="__main__":
    pend=[b for b,r in M.items() if r['confianza']=='ninguna']
    print("a buscar en wikipedia:",len(pend))
    res={}
    with cf.ThreadPoolExecutor(max_workers=5) as ex:
        for i,(bid,v) in enumerate(ex.map(run,pend),1):
            if v: res[bid]=v
            if i%12==0: print(f"  ...{i}/{len(pend)}",file=sys.stderr)
    json.dump(res,open(os.path.join(TRABAJO, 'wikipedia.json'),'w'),ensure_ascii=False,indent=1)
    print("con imagen de wikipedia:",len(res))
    for k,v in sorted(res.items()): print(f"  {k:26} [{v['lang']}] {v['articulo'][:38]:40} {v['url'].rsplit('/',1)[-1][:46]}")
