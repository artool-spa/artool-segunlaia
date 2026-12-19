import json, os, re, sys, unicodedata
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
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

BR = yaml.safe_load(open(_os.path.join(REPO,'data/brands.alpha.yaml')))['brands']
BY = {b['brand_id']: b for b in BR}

INTERSTITIAL = re.compile(
    r'just a moment|attention required|cloudflare|radware|captcha|pardon our interruption|'
    r'verifying your browser|security checkpoint|internet connection error|ingreso concedido|'
    r'web server is returning|connection timed out|blocked|access denied|perfdrive|'
    r'error 5\d\d|\b5\d\d:|index of /|are you a robot|bot manager', re.I)

def is_interstitial(ev):
    blob = " ".join([ev.get('title',''), ev.get('desc',''), ev.get('h1','')])
    if INTERSTITIAL.search(blob): return True
    if (ev.get('final_host') or '').endswith('perfdrive.com'): return True
    return False

def load(p):
    try: return {r['brand_id']: r for r in json.load(open(os.path.join(TRABAJO,p)))}
    except Exception: return {}

P1, P2 = load('probe.json'), load('probe2.json')
WD = load('wikidata.json')

rows = []
for b in BR:
    bid = b['brand_id']
    ev = None
    for src in (P2, P1):
        r = src.get(bid)
        if r and r.get('cands'):
            c = r['cands'][0]
            if ev is None or c.get('score',0) > ev.get('score',0): ev = dict(c)
    ev = ev or {}
    inter = is_interstitial(ev) if ev else False
    site_ok = bool(ev) and not inter and ev.get('score',0) >= 0.8
    wd = (WD.get(bid) or {}).get('wd') or {}
    wd_ok = bool(wd.get('domain_match')) and wd.get('wd_score',0) >= 0.7
    dom = ev.get('domain') or (SEEDS[bid][0] if SEEDS.get(bid) else '')
    # dominio confirmado si: sitio coincide  O  wikidata confirma el dominio semilla
    if site_ok and wd_ok:      state, why = 'confirmado-2fuentes', 'sitio+wikidata'
    elif site_ok:              state, why = 'confirmado-sitio', 'sitio'
    elif wd_ok:                state, why = 'confirmado-wikidata', 'wikidata'
    elif inter:                state, why = 'bloqueado', 'interstitial/bot-block'
    elif ev.get('score',0)>0:  state, why = 'parcial', f"score={ev.get('score')}"
    else:                      state, why = 'sin-evidencia', ev.get('status') or 'sin-respuesta'
    rows.append({
        "brand_id": bid, "name": b['name'], "category_id": b['category_id'],
        "grupo": b.get('grupo',''), "riesgo": b['riesgo_matching'],
        "dominio": dom, "estado": state, "motivo": why,
        "site_score": ev.get('score'), "site_title": (ev.get('title') or '')[:90],
        "final_host": ev.get('final_host') or '', "interstitial": inter,
        "html_path": ev.get('html_path'),
        "wd_qid": wd.get('qid'), "wd_label": wd.get('label'), "wd_desc": wd.get('desc'),
        "wd_sites": wd.get('sites'), "wd_logo": (wd.get('logos') or [None])[0],
        "wd_domain_match": wd.get('domain_match'), "wd_chile": wd.get('country_chile'),
    })
json.dump(rows, open(os.path.join(TRABAJO, 'state.json'),'w'), ensure_ascii=False, indent=1)
import collections

print(collections.Counter(r['estado'] for r in rows))
print("con logo wikidata:", sum(1 for r in rows if r['wd_logo']))
