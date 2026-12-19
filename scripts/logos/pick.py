"""Elige el mejor candidato por marca y lo normaliza a PNG 512x256 con fondo transparente."""
import sys,os,json,re,subprocess,unicodedata,shutil
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from PIL import Image
import yaml

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)

BR=yaml.safe_load(open(_os.path.join(REPO,'data/brands.alpha.yaml')))['brands']
BY={b['brand_id']:b for b in BR}
OUT=os.path.join(TRABAJO,"norm"); os.makedirs(OUT,exist_ok=True)
BOX=(512,256)

def flat(s): return re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',(s or '').lower()).encode('ascii','ignore').decode())

SRC_RANK={"wikidata:P154":0,"json-ld:logo":1}
def rank(bid,c):
    src=c["fuente"]; base=SRC_RANK.get(src, 2 if src.startswith("html:img") else (3 if "manifest" in src or "link[" in src else 5))
    s=base*100
    # bonus si el nombre de la marca aparece en la URL del archivo
    names=[BY[bid]['name']]+(BY[bid].get('aliases') or [])
    u=flat(c["url"])
    if any(flat(n) and len(flat(n))>=4 and flat(n) in u for n in names): s-=40
    if c["fmt"]=="svg": s-=25
    if c.get("w") and c["w"]>=200: s-=10
    if c.get("w") and c["w"]<48: s+=40          # favicon chico
    if c["fuente"]=="html:og:image": s+=60
    return s

def to_png(c, dest):
    if c["fmt"]=="svg":
        p=subprocess.run(["rsvg-convert","-w",str(BOX[0]),"-a","-f","png","-o",dest,c["path"]],
                         capture_output=True)
        if p.returncode!=0 or not os.path.exists(dest) or os.path.getsize(dest)<200: return None
        im=Image.open(dest).convert("RGBA")
    else:
        try: im=Image.open(c["path"]).convert("RGBA")
        except Exception: return None
    w,h=im.size
    sc=min(BOX[0]/w, BOX[1]/h, 3.0)
    nw,nh=max(1,int(w*sc)),max(1,int(h*sc))
    im=im.resize((nw,nh), Image.LANCZOS)
    canvas=Image.new("RGBA",BOX,(0,0,0,0))
    canvas.paste(im,((BOX[0]-nw)//2,(BOX[1]-nh)//2),im)
    canvas.save(dest,"PNG",optimize=True)
    return {"w":nw,"h":nh,"src_w":w,"src_h":h}

if __name__=="__main__":
    H={r["brand_id"]:r for r in json.load(open(os.path.join(TRABAJO, 'harvest.json')))}
    ST={r["brand_id"]:r for r in json.load(open(os.path.join(TRABAJO, 'state.json')))}
    sel=[]
    for bid in [b['brand_id'] for b in BR]:
        got=(H.get(bid) or {}).get("got") or []
        if not got:
            sel.append({"brand_id":bid,"ok":False,"motivo":"sin-candidato-de-imagen"}); continue
        got=sorted(got,key=lambda c:rank(bid,c))
        chosen=None
        for c in got:
            dest=os.path.join(OUT,bid+".png")
            info=to_png(c,dest)
            if info: chosen={**c,**info,"png":dest}; break
        if not chosen:
            sel.append({"brand_id":bid,"ok":False,"motivo":"candidatos-no-renderizables"}); continue
        sel.append({"brand_id":bid,"ok":True,"fuente":chosen["fuente"],"url":chosen["url"],
                    "png":chosen["png"],"fmt_origen":chosen["fmt"],
                    "src_w":chosen["src_w"],"src_h":chosen["src_h"],
                    "n_cands":len(got)})
    json.dump(sel,open(os.path.join(TRABAJO, 'pick.json'),"w"),ensure_ascii=False,indent=1)
    import collections
    print("con png:",sum(1 for s in sel if s["ok"]),"/",len(sel))
    print(collections.Counter(s.get("fuente","(ninguna)") for s in sel))
