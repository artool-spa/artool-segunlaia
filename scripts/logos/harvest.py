"""Recolecta candidatos de logo por marca desde el sitio verificado + Wikidata, los descarga y valida."""
import sys, os, json, re, subprocess, unicodedata, urllib.parse, hashlib, concurrent.futures as cf
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import yaml
from bs4 import BeautifulSoup
from PIL import Image
import io

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)


UA=("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
RAW=os.path.join(TRABAJO,"raw"); os.makedirs(RAW,exist_ok=True)

def curl_bin(url, referer=None):
    args=["curl","-sSL","--compressed","--max-time","40","-A",UA]
    if referer: args+=["-H",f"Referer: {referer}"]
    args+=["-w","\n<<<M>>>%{http_code}|%{content_type}","--",url]
    p=subprocess.run(args,capture_output=True)
    out=p.stdout
    code=ctype=b""
    i=out.rfind(b"<<<M>>>")
    if i!=-1:
        meta=out[i+7:]; out=out[:i].rstrip(b"\n")
        parts=meta.split(b"|"); code,ctype=(parts+[b"",b""])[:2]
    return out, code.decode(errors="ignore"), ctype.decode(errors="ignore").strip()

def absolutize(base, src):
    if not src: return None
    src=src.strip()
    if src.startswith("data:"): return None
    return urllib.parse.urljoin(base, src)

def cands_from_html(html_path, base_url, brand):
    """Devuelve [(prioridad, url, fuente)] ordenado."""
    out=[]
    try: html=open(html_path,encoding="utf-8",errors="ignore").read()
    except Exception: return out
    soup=BeautifulSoup(html,"lxml")
    # 1. JSON-LD logo (declarado por el dueño del sitio)
    for s in soup.find_all("script", attrs={"type":re.compile("ld\\+json",re.I)}, limit=25):
        try: data=json.loads(s.string or "{}")
        except Exception: continue
        stack=[data]
        while stack:
            n=stack.pop()
            if isinstance(n,list): stack.extend(n); continue
            if not isinstance(n,dict): continue
            lg=n.get("logo")
            if isinstance(lg,str): out.append((10, absolutize(base_url,lg), "json-ld:logo"))
            elif isinstance(lg,dict) and lg.get("url"): out.append((10, absolutize(base_url,lg["url"]), "json-ld:logo"))
            for v in n.values():
                if isinstance(v,(dict,list)): stack.append(v)
    # 2. <img> con pista de logo, preferentemente en header/nav
    for scope,pri in ((soup.find("header"),20),(soup.find("nav"),22),(soup,30)):
        if not scope: continue
        for i in scope.find_all("img", limit=80):
            blob=" ".join([str(i.get("alt") or ""),str(i.get("src") or ""),
                           str(i.get("data-src") or "")," ".join(i.get("class") or []),
                           str((i.parent.get("class") if i.parent else None) or "")]).lower()
            if "logo" not in blob and "isotipo" not in blob and "brand" not in blob: continue
            src=i.get("src") or i.get("data-src") or i.get("data-lazy-src")
            if (i.get("srcset") or "") and not src:
                src=(i.get("srcset").split(",")[0] or "").strip().split(" ")[0]
            u=absolutize(base_url,src)
            if u: out.append((pri-(5 if u.lower().endswith(".svg") else 0), u, f"html:img[logo]@{ 'header' if pri==20 else ('nav' if pri==22 else 'body') }"))
    # 3. <link rel=icon/apple-touch-icon> más grande
    for l in soup.find_all("link", rel=True, limit=60):
        rel=" ".join(l.get("rel") or []).lower()
        if not any(k in rel for k in ("icon","apple-touch-icon","mask-icon")): continue
        u=absolutize(base_url,l.get("href"))
        if not u: continue
        sz=(l.get("sizes") or "").lower()
        n=0
        m=re.match(r'(\d+)x(\d+)',sz)
        if m: n=int(m.group(1))
        pri = 40 - min(9, n//64)
        out.append((pri,u,f"html:link[{rel}{' '+sz if sz else ''}]"))
    # 4. manifest
    for l in soup.find_all("link", rel=lambda v: v and "manifest" in " ".join(v).lower(), limit=3):
        u=absolutize(base_url,l.get("href"))
        if u: out.append((45,u,"manifest"))
    # 5. og:image (último recurso: suele ser banner de campaña)
    m=soup.find("meta",attrs={"property":"og:image"})
    if m and m.get("content"):
        u=absolutize(base_url,m["content"])
        if u: out.append((60,u,"html:og:image"))
    seen=set(); res=[]
    for pri,u,src in sorted(out,key=lambda x:x[0]):
        if not u or u in seen: continue
        seen.add(u); res.append((pri,u,src))
    return res[:12]

def expand_manifest(url):
    body,code,ct=curl_bin(url)
    try: data=json.loads(body.decode("utf-8",errors="ignore"))
    except Exception: return []
    icons=data.get("icons") or []
    def area(ic):
        s=(ic.get("sizes") or "0x0").split()[0]
        m=re.match(r'(\d+)x(\d+)',s); return int(m.group(1))*int(m.group(2)) if m else 0
    icons.sort(key=area,reverse=True)
    return [(42, urllib.parse.urljoin(url, ic["src"]), "manifest:icon") for ic in icons[:3] if ic.get("src")]

def wikidata_logo_url(commons_name):
    if not commons_name: return None
    return "https://commons.wikimedia.org/wiki/Special:FilePath/"+urllib.parse.quote(commons_name.replace(" ","_"))

def validate(blob, ctype, url):
    """Devuelve dict con info o None si no es imagen usable."""
    if not blob or len(blob)<200: return None
    head=blob[:400].lstrip()
    is_svg = head[:5].lower()==b"<?xml" or b"<svg" in head.lower() or "svg" in (ctype or "").lower()
    if is_svg and b"<svg" in blob[:4000].lower():
        if len(blob) > 3_000_000: return None
        return {"fmt":"svg","w":None,"h":None,"bytes":len(blob)}
    try:
        im=Image.open(io.BytesIO(blob)); im.load()
    except Exception:
        return None
    w,h=im.size
    if w<16 or h<16: return None           # placeholders 1x1
    if w*h > 40_000_000: return None
    # imagen totalmente uniforme = placeholder
    try:
        ex=im.convert("RGBA").getextrema()
        if all(a==b for a,b in ex[:3]): return None
    except Exception: pass
    return {"fmt":(im.format or "").lower(),"w":w,"h":h,"bytes":len(blob),
            "mode":im.mode,"has_alpha":im.mode in ("RGBA","LA","P") and "transparency" in (im.info or {}) or im.mode in ("RGBA","LA")}

def harvest(rec):
    bid=rec["brand_id"]; out={"brand_id":bid,"got":[]}
    cands=[]
    if rec.get("wd_logo"):
        cands.append((5, wikidata_logo_url(rec["wd_logo"]), "wikidata:P154"))
    hp, dom = rec.get("html_path"), rec.get("dominio")
    if hp and os.path.exists(hp) and dom:
        base=f"https://{dom}/"
        hc=cands_from_html(hp, base, rec)
        expanded=[]
        for pri,u,src in hc:
            if src=="manifest": expanded.extend(expand_manifest(u))
            else: expanded.append((pri,u,src))
        cands.extend(expanded)
    seen=set()
    for pri,u,src in sorted(cands,key=lambda x:x[0]):
        if not u or u in seen: continue
        seen.add(u)
        blob,code,ct=curl_bin(u, referer=f"https://{dom}/" if dom else None)
        info=validate(blob,ct,u)
        if not info: continue
        h=hashlib.sha256(blob).hexdigest()[:16]
        ext={"svg":"svg","png":"png","jpeg":"jpg","jpg":"jpg","webp":"webp","gif":"gif","ico":"ico"}.get(info["fmt"],"bin")
        p=os.path.join(RAW,f"{bid}__{h}.{ext}")
        open(p,"wb").write(blob)
        out["got"].append({"url":u,"fuente":src,"pri":pri,"path":p,**info})
        if len(out["got"])>=4: break
    return out

if __name__=="__main__":
    ST={r["brand_id"]:r for r in json.load(open(os.path.join(TRABAJO, 'state.json')))}
    # aplicar correcciones de round3
    try:
        for r in json.load(open(os.path.join(TRABAJO, 'round3.json'))):
            ok=[t for t in r["tries"] if t.get("raw_hits")]
            if ok and r["brand_id"] in ST:
                ST[r["brand_id"]]["dominio"]=ok[0]["domain"]
                ST[r["brand_id"]]["html_path"]=ok[0].get("html_path")
                ST[r["brand_id"]].setdefault("motivo","round3:raw-hit")
    except FileNotFoundError: pass
    json.dump(list(ST.values()),open(os.path.join(TRABAJO, 'state.json'),"w"),ensure_ascii=False,indent=1)
    recs=list(ST.values())
    res=[]
    with cf.ThreadPoolExecutor(max_workers=10) as ex:
        for i,r in enumerate(ex.map(harvest,recs),1):
            res.append(r)
            if i%40==0: print(f"  ...{i}/{len(recs)}",file=sys.stderr)
    json.dump(res,open(os.path.join(TRABAJO, 'harvest.json'),"w"),ensure_ascii=False,indent=1)
    n=sum(1 for r in res if r["got"])
    print(f"harvest.json  marcas_con_candidato={n}/{len(res)}")
