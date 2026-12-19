"""Reintenta las marcas rechazadas visualmente con el siguiente candidato disponible."""
import sys,os,json
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import pick as P

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)

REJ=json.load(open(os.path.join(HERE, 'decisiones', 'rejected.json')))
H={r["brand_id"]:r for r in json.load(open(os.path.join(TRABAJO, 'harvest.json')))}
SEL={s["brand_id"]:s for s in json.load(open(os.path.join(TRABAJO, 'pick.json')))}
out={}
for bid,motivo in REJ.items():
    prev=SEL.get(bid,{}).get("url")
    got=[c for c in (H.get(bid) or {}).get("got") or [] if c["url"]!=prev]
    got=sorted(got,key=lambda c:P.rank(bid,c))
    chosen=None
    for c in got:
        dest=os.path.join(P.OUT,bid+".png")
        info=P.to_png(c,dest)
        if info: chosen={**c,**info,"png":dest}; break
    if chosen:
        out[bid]={"ok":True,"fuente":chosen["fuente"],"url":chosen["url"],"png":chosen["png"],
                  "fmt_origen":chosen["fmt"],"src_w":chosen["src_w"],"src_h":chosen["src_h"],
                  "reintento_de":motivo}
    else:
        p=os.path.join(P.OUT,bid+".png")
        if os.path.exists(p): os.remove(p)
        out[bid]={"ok":False,"motivo":motivo}
json.dump(out,open(os.path.join(TRABAJO, 'retry.json'),"w"),ensure_ascii=False,indent=1)
print("con alternativa:",sum(1 for v in out.values() if v["ok"]),"/",len(out))
for k,v in sorted(out.items()):
    print(("ALT  " if v["ok"] else "NADA "),f"{k:26}",v.get("fuente",""),(v.get("url","") or "")[:70])
