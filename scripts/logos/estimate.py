"""Estimaciones para las marcas sin logo verificado: rutas convencionales + servicios de iconos."""
import sys,os,json,re,time,concurrent.futures as cf
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import yaml, harvest as HV, pick as P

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
OUT=os.path.join(TRABAJO,"est"); os.makedirs(OUT,exist_ok=True)

RUTAS=["/apple-touch-icon.png","/apple-touch-icon-precomposed.png",
       "/logo.svg","/img/logo.svg","/images/logo.svg","/assets/logo.svg",
       "/static/logo.svg","/assets/images/logo.svg","/wp-content/themes/logo.svg",
       "/logo.png","/img/logo.png","/images/logo.png","/assets/img/logo.png",
       "/favicon-256.png","/icon.png","/favicon.ico"]

def intentar(dom):
    """Devuelve lista de (url, blob, info) validos, mejor primero."""
    res=[]
    for r in RUTAS:
        url=f"https://{dom}{r}"
        blob,code,ct=HV.curl_bin(url, referer=f"https://{dom}/")
        if not code.startswith("2"): continue
        info=HV.validate(blob,ct,url)
        if not info: continue
        if info["fmt"]!="svg" and (info.get("w") or 0)<48: continue
        res.append((url,blob,info))
        if info["fmt"]=="svg" or (info.get("w") or 0)>=180: break
    # servicios de iconos como ultimo recurso
    if not res:
        for url in (f"https://icons.duckduckgo.com/ip3/{dom}.ico",
                    f"https://t2.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON"
                    f"&fallback_opts=TYPE,SIZE,URL&url=https://{dom}&size=256"):
            blob,code,ct=HV.curl_bin(url)
            info=HV.validate(blob,ct,url)
            if info and (info.get("w") or 0)>=32:
                res.append((url,blob,info)); break
    return res

def run(bid):
    dom=(M[bid].get('dominio') or ST.get(bid,{}).get('dominio') or "").strip()
    if not dom: return bid,None
    try: cands=intentar(dom)
    except Exception: return bid,None
    if not cands: return bid,None
    url,blob,info=cands[0]
    ext={"svg":"svg","png":"png","jpeg":"jpg","webp":"webp","ico":"ico"}.get(info["fmt"],"bin")
    raw=os.path.join(HV.RAW,f"{bid}__est.{ext}"); open(raw,"wb").write(blob)
    dest=os.path.join(OUT,bid+".png")
    got=P.to_png({**info,"path":raw},dest)
    if not got: return bid,None
    return bid,{"png":dest,"url":url,"dominio":dom,"fmt":info["fmt"],
                "src_w":got["src_w"],"src_h":got["src_h"],
                "ruta":url.replace(f"https://{dom}",""),
                "servicio":("duckduckgo" if "duckduckgo" in url else
                            ("google" if "gstatic" in url else None))}
if __name__=="__main__":
    pend=[b for b,r in M.items() if r['confianza']=='ninguna']
    print("a estimar:",len(pend))
    res={}
    with cf.ThreadPoolExecutor(max_workers=10) as ex:
        for i,(bid,v) in enumerate(ex.map(run,pend),1):
            if v: res[bid]=v
            if i%20==0: print(f"  ...{i}/{len(pend)}",file=sys.stderr)
    json.dump(res,open(os.path.join(TRABAJO, 'estimate.json'),'w'),ensure_ascii=False,indent=1)
    print("con estimacion:",len(res),"/",len(pend))
