import sys, json, re, os, unicodedata, concurrent.futures as cf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import requests, yaml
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


UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
H = {"User-Agent": UA, "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
     "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
BR = yaml.safe_load(open(_os.path.join(REPO,'data/brands.alpha.yaml')))['brands']
BY = {b['brand_id']: b for b in BR}

def norm(s):
    s = unicodedata.normalize('NFKD', (s or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', ' ', s.lower()).strip()

def toks(s):
    STOP = {'de','la','el','los','las','y','del','chile','sa','s','spa','ltda','cia',
            'com','cl','the','of','company','group','grupo','inc'}
    return {t for t in norm(s).split() if t and t not in STOP and len(t) > 1}

def probe(domain):
    out = {"domain": domain}
    for scheme_host in (f"https://www.{domain}", f"https://{domain}"):
        try:
            r = requests.get(scheme_host, headers=H, timeout=25, allow_redirects=True)
        except Exception as e:
            out.setdefault("errors", []).append(f"{scheme_host}: {type(e).__name__}")
            continue
        out["status"] = r.status_code
        out["final_url"] = r.url
        if r.status_code >= 400 or not r.text:
            out.setdefault("errors", []).append(f"{scheme_host}: HTTP {r.status_code}")
            continue
        soup = BeautifulSoup(r.text, "lxml")
        def meta(**kw):
            m = soup.find("meta", attrs=kw)
            return (m.get("content") or "").strip() if m else ""
        out["title"] = (soup.title.string or "").strip()[:200] if soup.title else ""
        out["og_site"] = meta(property="og:site_name")[:150]
        out["og_title"] = meta(property="og:title")[:200]
        out["desc"] = (meta(name="description") or meta(property="og:description"))[:300]
        out["html_len"] = len(r.text)
        out["html_path"] = None
        # persist html for logo extraction
        p = os.path.join(TRABAJO, "html", domain.replace('/', '_') + ".html")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8", errors="ignore").write(r.text)
        out["html_path"] = p
        return out
    return out

def score(bid, ev):
    b = BY[bid]
    names = [b['name']] + (b.get('aliases') or [])
    hay = toks(" ".join([ev.get('title',''), ev.get('og_site',''), ev.get('og_title',''), ev.get('desc','')]))
    if not hay: return 0.0, "sin-texto"
    best, why = 0.0, ""
    for n in names:
        nt = toks(n)
        if not nt: continue
        ov = len(nt & hay) / len(nt)
        if ov > best: best, why = ov, n
    # bonus: grupo mencionado
    g = b.get('grupo') or ''
    gb = 0.15 if g and toks(g) and (toks(g) & hay) else 0.0
    return round(min(1.0, best + gb), 3), why

def run(bid):
    res = {"brand_id": bid, "name": BY[bid]['name'], "cands": []}
    for d in SEEDS[bid]:
        ev = probe(d)
        sc, why = score(bid, ev)
        ev["score"], ev["matched_alias"] = sc, why
        res["cands"].append(ev)
        if sc >= 0.8:
            break
    res["cands"].sort(key=lambda e: -e.get("score", 0))
    return res

if __name__ == "__main__":
    ids = sys.argv[1:] or list(SEEDS)
    out = []
    with cf.ThreadPoolExecutor(max_workers=16) as ex:
        for i, r in enumerate(ex.map(run, ids), 1):
            out.append(r)
            if i % 40 == 0: print(f"  ...{i}/{len(ids)}", file=sys.stderr)
    out.sort(key=lambda r: r["brand_id"])
    json.dump(out, open(os.path.join(TRABAJO, 'probe.json'), "w"),
              ensure_ascii=False, indent=1)
    print("escrito probe.json", len(out))
