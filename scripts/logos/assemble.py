"""Ensambla data/brand_logos.yaml y copia los archivos al repo."""
import sys,os,json,shutil,re,hashlib,time,urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import yaml, harvest as HV, pick as P
from decisions import RECHAZO, MEDIA

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)

try:
    EST=json.load(open(os.path.join(TRABAJO, 'estimate.json')))
except Exception:
    EST={}
try:
    ESTOK=json.load(open(os.path.join(HERE, 'decisiones', 'estimate_ok.json')))
except Exception:
    ESTOK={}
try:
    ESTNO=json.load(open(os.path.join(HERE, 'decisiones', 'estimate_rechazo.json')))
except Exception:
    ESTNO={}
RECHAZO={**RECHAZO, **ESTNO}
REPO=REPO
ASSETS=os.path.join(REPO,"assets","logos")
BR=yaml.safe_load(open(os.path.join(REPO,'data/brands.alpha.yaml')))['brands']
ST={r['brand_id']:r for r in json.load(open(os.path.join(TRABAJO, 'state.json')))}
SEL={s['brand_id']:s for s in json.load(open(os.path.join(TRABAJO, 'pick.json')))}
RET=json.load(open(os.path.join(TRABAJO, 'retry.json')))
REC=json.load(open(os.path.join(TRABAJO, 'recover.json')))
REC2=json.load(open(os.path.join(TRABAJO, 'recover2.json')))

def commons_urls(name):
    n=name.replace(" ","_"); h=hashlib.md5(n.encode()).hexdigest(); q=urllib.parse.quote(n)
    u=[f"https://upload.wikimedia.org/wikipedia/commons/{h[0]}/{h[:2]}/{q}"]
    if n.lower().endswith(".svg"):
        u.insert(0,f"https://upload.wikimedia.org/wikipedia/commons/thumb/{h[0]}/{h[:2]}/{q}/512px-{q}.png")
    return u

def last_wikidata_try():
    todo=[b for b in ST if b not in RECHAZO
          and not (REC.get(b,{}).get('ok') or RET.get(b,{}).get('ok') or SEL.get(b,{}).get('ok'))
          and ST[b].get('wd_logo')]
    n=0
    for b in todo:
        for url in commons_urls(ST[b]['wd_logo']):
            blob,code,ct=HV.curl_bin(url); info=HV.validate(blob,ct,url)
            if not info: continue
            ext={"svg":"svg","png":"png","jpeg":"jpg","webp":"webp"}.get(info["fmt"],"bin")
            raw=os.path.join(HV.RAW,f"{b}__wd2.{ext}"); open(raw,"wb").write(blob)
            got=P.to_png({**info,"path":raw},os.path.join(P.OUT,b+".png"))
            if got:
                REC[b]={"ok":True,"fuente":"wikidata:P154","url":url,"png":os.path.join(P.OUT,b+".png"),
                        "fmt_origen":info["fmt"],"src_w":got["src_w"],"src_h":got["src_h"],
                        "wd_file":ST[b]['wd_logo'],"pendiente_verificacion_visual":True}
                n+=1
            break
        time.sleep(0.5)
    json.dump(REC,open(os.path.join(TRABAJO, 'recover.json'),'w'),ensure_ascii=False,indent=1)
    return n

def best(bid):
    for src in (REC2, REC, RET):
        if src.get(bid,{}).get("ok"): return src[bid]
    s=SEL.get(bid) or {}
    return s if s.get("ok") else None

FUENTE_TXT={
 "wikidata:P154":"Wikimedia Commons via propiedad P154 (logo) del item de Wikidata",
 "json-ld:logo":"campo schema.org 'logo' declarado en el JSON-LD del sitio oficial",
}
def fuente_txt(f,url,dom):
    if f in FUENTE_TXT: return f"{FUENTE_TXT[f]}: {url}"
    if f.startswith("html:img"): return f"elemento <img> identificado como logo en {dom}: {url}"
    if f.startswith("html:link"): return f"icono declarado en <link> de {dom}: {url}"
    if f.startswith("css:"): return f"imagen de fondo CSS con marcador de logo en {dom}: {url}"
    if f=="html:og:image": return f"meta og:image de {dom}: {url}"
    if f.startswith("manifest"): return f"icono del manifest.json de {dom}: {url}"
    if f=="html:url-con-logo": return f"ruta con marcador de logo en el HTML de {dom}: {url}"
    if "inline" in f: return f"elemento <svg> inline del header de {dom}"
    return f"{f}: {url}"

def verificado_como(bid):
    st=ST.get(bid,{})
    for k in ("site_title","wd_label"):
        v=(st.get(k) or "").strip()
        if v and not re.search(r'just a moment|cloudflare|radware|captcha|error|blocked|pardon|verifying',v,re.I):
            return v[:120]
    return None

if __name__=="__main__":
    # recuperacion cerrada: todo lo descargado ya paso por verificacion visual
    print('sin nuevas descargas; ensamblando')
    os.makedirs(ASSETS,exist_ok=True)
    for f in os.listdir(ASSETS):
        if f.endswith(".png"): os.remove(os.path.join(ASSETS,f))
    recs=[]; stats={"alta":0,"media":0,"estimada":0,"ninguna":0}
    for b in BR:
        bid=b['brand_id']; st=ST.get(bid,{})
        ch=None if bid in RECHAZO else best(bid)
        if ch and os.path.exists(ch.get("png","")):
            dest=os.path.join(ASSETS,bid+".png")
            shutil.copy2(ch["png"],dest)
            conf = "media" if (bid in MEDIA or ch["fuente"] in ("html:og:image",) or
                               ch["fuente"].startswith("html:link")) else "alta"
            rec={"brand_id":bid,
                 "archivo":f"assets/logos/{bid}.png",
                 "fuente":fuente_txt(ch["fuente"],ch["url"],st.get("dominio","")),
                 "confianza":conf}
            vc=verificado_como(bid)
            if vc: rec["verificado_como"]=vc
            if bid in MEDIA: rec["nota"]=MEDIA[bid]
        elif bid in ESTOK:
            e=EST[bid]; d=ESTOK[bid]; dest=os.path.join(ASSETS,bid+".png")
            shutil.copy2(e["png"],dest)
            conf=d["confianza"]
            pref="estimacion sin verificar" if conf=="estimada" else "sondeo de rutas del dominio"
            rec={"brand_id":bid,
                 "archivo":f"assets/logos/{bid}.png",
                 "fuente":f"{pref}: {e['url']}","confianza":conf}
            vc=verificado_como(bid)
            if vc: rec["verificado_como"]=vc
            if d.get("nota"): rec["nota"]=d["nota"]
        else:
            motivo = RECHAZO.get(bid) or ("no se obtuvo ningun candidato de imagen desde "
                     + (st.get("dominio") or "ningun dominio resuelto"))
            rec={"brand_id":bid,"archivo":None,
                 "fuente":f"no resuelto: {motivo}","confianza":"ninguna",
                 "nota":motivo}
            vc=verificado_como(bid)
            if vc: rec["verificado_como"]=vc
        stats[rec["confianza"]]+=1
        recs.append(rec)
    hdr=("# Identidad visual de las marcas del universo Alpha (427).\n"
         "# Generado por el harvester (scripts/logos/).\n"
         "# confianza: alta  = logo de la marca, fuente declarativa, verificado visualmente\n"
         "#            media = es la marca correcta pero el activo es suboptimo (ver 'nota')\n"
         "#            estimada = mejor apuesta SIN verificar que sea esa marca; el panel la marca\n"
         "#            ninguna = no hay nada defendible; el panel dibuja el monograma de iniciales\n"
         "# 'nota' explica por que un registro no es 'alta'. Es obligatoria en toda 'estimada'.\n"
         "# 'archivo' es la ruta DESDE LA RAIZ del repo; no anteponerle la raiz otra vez.\n")
    with open(os.path.join(REPO,"data","brand_logos.yaml"),"w",encoding="utf-8") as f:
        f.write(hdr)
        yaml.safe_dump({"logos":recs},f,allow_unicode=True,sort_keys=False,width=100)
    print(stats, "total", len(recs))
