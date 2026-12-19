import sys, json, re, os, subprocess, unicodedata, concurrent.futures as cf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yaml
from bs4 import BeautifulSoup
from seeds import SEEDS

import os as _os
# Raiz del repo y directorio de trabajo, derivados de la ubicacion del script
# para que el harvester corra en cualquier checkout. TRABAJO guarda los
# artefactos intermedios (html/, raw/, norm/, sheets/ y los .json de estado).
REPO = _os.environ.get("SEGUNLAIA_REPO") or _os.path.dirname(_os.path.dirname(
    _os.path.dirname(_os.path.abspath(__file__))))
TRABAJO = _os.environ.get("LOGOS_TRABAJO") or _os.path.join(REPO, ".pytest_cache", "logos-trabajo")
_os.makedirs(TRABAJO, exist_ok=True)

HERE = os.path.dirname(os.path.abspath(__file__))
BR = yaml.safe_load(open(_os.path.join(REPO,'data/brands.alpha.yaml')))['brands']
BY = {b['brand_id']: b for b in BR}
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

def norm(s):
    s = unicodedata.normalize('NFKD', (s or '')).encode('ascii','ignore').decode()
    return re.sub(r'[^a-z0-9]+',' ',s.lower()).strip()
def flat(s): return re.sub(r'[^a-z0-9]+','',norm(s))
STOP={'de','la','el','los','las','y','del','chile','sa','s','spa','ltda','cia','com','cl',
      'the','of','company','group','grupo','inc','sitio','oficial','home','inicio'}
def toks(s): return {t for t in norm(s).split() if t and t not in STOP and len(t)>1}

def curl(url):
    p = subprocess.run(["curl","-sSL","--compressed","--max-time","30",
        "-A",UA,"-H","Accept-Language: es-CL,es;q=0.9,en;q=0.8",
        "-H","Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "-w","\n<<<META>>>%{http_code}|%{url_effective}|%{content_type}","--", url],
        capture_output=True, text=True, errors="ignore")
    body = p.stdout
    code, eff, ctype = "", "", ""
    if "<<<META>>>" in body:
        body, meta = body.rsplit("<<<META>>>",1)
        parts = meta.split("|")
        code, eff, ctype = (parts+["","",""])[:3]
    return body, code, eff.strip(), ctype, p.stderr.strip()[:120]

def extract(body):
    soup = BeautifulSoup(body, "lxml")
    def meta(**kw):
        m = soup.find("meta", attrs=kw); return (m.get("content") or "").strip() if m else ""
    d = {"title": (soup.title.get_text() or "").strip()[:250] if soup.title else "",
         "og_site": meta(property="og:site_name")[:150],
         "og_title": meta(property="og:title")[:250],
         "desc": (meta(name="description") or meta(property="og:description"))[:300]}
    # h1 + alt de imágenes con 'logo'
    h1 = soup.find("h1"); d["h1"] = (h1.get_text(" ", strip=True)[:120] if h1 else "")
    alts = []
    for i in soup.find_all("img", limit=60):
        blob = " ".join([str(i.get("alt") or ""), str(i.get("src") or ""),
                         " ".join(i.get("class") or [])]).lower()
        if "logo" in blob or "brand" in blob:
            alts.append(str(i.get("alt") or "") + " " + str(i.get("src") or ""))
    d["logo_alts"] = " ".join(alts)[:300]
    return d, soup

def score(bid, ev):
    b = BY[bid]; names = [b['name']] + (b.get('aliases') or [])
    blob = " ".join([ev.get(k,"") for k in ("title","og_site","og_title","desc","h1","logo_alts")])
    hay, hayflat = toks(blob), flat(blob)
    best, why = 0.0, ""
    for n in names:
        nt = toks(n)
        if not nt: continue
        ov = len(nt & hay)/len(nt)
        if flat(n) and flat(n) in hayflat: ov = max(ov, 1.0)   # "michilquinta" contiene "chilquinta"
        if ov > best: best, why = ov, n
    g = b.get('grupo') or ''
    if g and toks(g) & hay: best = min(1.0, best+0.15)
    return round(best,3), why

def probe(bid):
    res = {"brand_id": bid, "name": BY[bid]['name'], "cands": []}
    for d in SEEDS[bid]:
        for url in (f"https://{d}", f"https://www.{d}"):
            body, code, eff, ctype, err = curl(url)
            if not body.strip() or (code and code.startswith(("4","5")) and len(body) < 500):
                continue
            ev, soup = extract(body)
            ev.update({"domain": d, "tried": url, "status": code, "final_url": eff, "ctype": ctype})
            ev["final_host"] = re.sub(r'^https?://(www\.)?([^/]+).*', r'\2', eff or url)
            ev["redirected_offsite"] = flat(d).replace("com","").replace("cl","") not in flat(ev["final_host"])
            sc, why = score(bid, ev); ev["score"], ev["matched_alias"] = sc, why
            p = os.path.join(TRABAJO,"html", d.replace('/','_')+".html")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p,"w",encoding="utf-8",errors="ignore").write(body)
            ev["html_path"] = p
            res["cands"].append(ev)
            break
        if res["cands"] and res["cands"][-1]["score"] >= 0.8: break
    res["cands"].sort(key=lambda e: -e.get("score",0))
    return res

if __name__=="__main__":
    ids = sys.argv[1:]
    out=[]
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        for i,r in enumerate(ex.map(probe, ids),1):
            out.append(r)
            if i%20==0: print(f"  ...{i}/{len(ids)}", file=sys.stderr)
    json.dump(out, open(os.path.join(TRABAJO, 'probe2.json'),"w"), ensure_ascii=False, indent=1)
    print("probe2.json", len(out))
