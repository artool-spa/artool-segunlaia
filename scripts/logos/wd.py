import sys, json, os, re, time, urllib.parse, subprocess, unicodedata, concurrent.futures as cf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yaml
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
UA = "SegunlaiaLogoHarvester/1.0 (administrador@ejemplo.org)"

def get(url):
    for _ in range(3):
        p = subprocess.run(["curl","-sSL","--compressed","--max-time","30","-A",UA,"--",url],
                           capture_output=True, text=True, errors="ignore")
        if p.returncode == 0 and p.stdout.strip():
            try: return json.loads(p.stdout)
            except Exception: pass
        time.sleep(1.2)
    return {}

def search(term, lang="es"):
    u = ("https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&limit=8"
         f"&language={lang}&uselang={lang}&type=item&search={urllib.parse.quote(term)}")
    return [x["id"] for x in get(u).get("search", [])]

def entities(qids):
    if not qids: return {}
    u = ("https://www.wikidata.org/w/api.php?action=wbgetentities&format=json"
         "&props=claims|descriptions|labels|sitelinks&languages=es|en&ids=" + "|".join(qids[:40]))
    return get(u).get("entities", {})

def claim_vals(ent, pid):
    out = []
    for c in (ent.get("claims") or {}).get(pid, []):
        dv = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if dv is None: continue
        out.append(dv["id"] if isinstance(dv, dict) and "id" in dv else dv)
    return out

def host(u):
    m = re.match(r'^https?://(?:www\.)?([^/]+)', (u or "").strip())
    return (m.group(1).lower() if m else "")

def resolve(b):
    bid, name = b["brand_id"], b["name"]
    terms = [name] + (b.get("aliases") or [])[:2]
    qids, seen = [], set()
    for t in terms[:3]:
        for lang in ("es", "en"):
            for q in search(t, lang):
                if q not in seen: seen.add(q); qids.append(q)
        if len(qids) >= 12: break
    ents = entities(qids)
    seed_hosts = {d.lower() for d in SEEDS.get(bid, [])}
    best = None
    for q in qids:
        e = ents.get(q) or {}
        sites = [host(u) for u in claim_vals(e, "P856")]
        logos = [v for v in claim_vals(e, "P154") if isinstance(v, str)]
        country = claim_vals(e, "P17")
        desc = ((e.get("descriptions") or {}).get("es") or (e.get("descriptions") or {}).get("en") or {}).get("value","")
        label = ((e.get("labels") or {}).get("es") or (e.get("labels") or {}).get("en") or {}).get("value","")
        dom_match = bool(seed_hosts & set(sites))
        sc = 0.0
        if dom_match: sc += 0.7
        if "Q298" in country: sc += 0.15      # Chile
        if logos: sc += 0.1
        nm = re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',name.lower()).encode('ascii','ignore').decode())
        lb = re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',label.lower()).encode('ascii','ignore').decode())
        if nm and lb and (nm in lb or lb in nm): sc += 0.2
        cand = {"qid": q, "label": label, "desc": desc[:140], "sites": sites,
                "logos": logos, "country_chile": "Q298" in country,
                "domain_match": dom_match, "wd_score": round(sc,3)}
        if best is None or cand["wd_score"] > best["wd_score"]: best = cand
    return {"brand_id": bid, "name": name, "wd": best, "n_qids": len(qids)}

if __name__ == "__main__":
    out = []
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        for i, r in enumerate(ex.map(resolve, BR), 1):
            out.append(r)
            if i % 40 == 0: print(f"  ...{i}/{len(BR)}", file=sys.stderr)
    out.sort(key=lambda r: r["brand_id"])
    json.dump(out, open(os.path.join(TRABAJO, 'wikidata.json'),"w"), ensure_ascii=False, indent=1)
    got = sum(1 for r in out if r["wd"] and r["wd"]["logos"])
    dm  = sum(1 for r in out if r["wd"] and r["wd"]["domain_match"])
    print(f"wikidata.json {len(out)}  con_logo={got}  dominio_coincide={dm}")
