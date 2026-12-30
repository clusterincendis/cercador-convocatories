#!/usr/bin/env python3
"""Recollida diària de convocatòries de seguretat contra incendis per al CLÚSIC.

Fonts: PSCP (Generalitat: licitacions de tot Catalunya), CIDO (Diputació de Barcelona, complementària),
TED (Unió Europea) i BDNS (Base de Dades Nacional de Subvencions).
Només fa servir la biblioteca estàndard de Python. Escriu docs/data.json i docs/diagnostic.json.
"""
import json, os, re, sys, time, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

from criteri import exclosa, fragment, motiu, norm
from placsp import recull

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "collector" / "config.json").read_text(encoding="utf-8"))
OUT = ROOT / "docs" / "data.json"
DIAG = ROOT / "docs" / "diagnostic.json"
TODAY = datetime.now(timezone.utc).date()
UA = "CLUSIC-cercador-convocatories/1.0 (+https://clusterincendis.com)"
diag = {"execucio": datetime.now(timezone.utc).isoformat(timespec="seconds"), "fonts": {}}


TEM = {t: [norm(k) for k in ks] for t, ks in CFG["tematiques"].items()}
CPV = CFG["cpv_sector"]


def http(url, data=None, headers=None, tries=3, cos=None, espera=60):
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    body = cos if cos is not None else (json.dumps(data).encode() if data is not None else None)
    if data is not None:
        h["Content-Type"] = "application/json"
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=body, headers=h, method="POST" if body else "GET")
            with urllib.request.urlopen(req, timeout=espera) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:300]!r}"
            if e.code in (400, 401, 403, 404):
                break
        except Exception as e:  # xarxa, temps d'espera, JSON
            last = repr(e)
        time.sleep(3 * (i + 1))
    raise RuntimeError(last)


def cpv_list(v):
    if not v:
        return []
    if isinstance(v, dict):
        v = list(v.values())
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            out += cpv_list(x)
        return out
    return re.findall(r"\d{8}", str(v))


def hit(k, t):
    """Coincidència d'una paraula clau: les curtes (PCI, BIE, EPI...) han de ser paraula sencera."""
    if len(k) <= 4:
        return re.search(r"(^|[^a-z0-9])" + re.escape(k) + r"([^a-z0-9]|$)", t) is not None
    return re.search(r"(^|[^a-z0-9])" + re.escape(k), t) is not None


def tematiques(text):
    t = norm(text)
    out = [name for name, ks in TEM.items() if any(hit(k, t) for k in ks)]
    return out or ["Manteniment i inspecció (RIPCI)"] if "manten" in t else out


CTRL = CFG["inspeccio_control"]
CTRL_NOM = "Entitats d'inspecció i control (OCA, ECI, EAC)"
CTRL_TEMA = "Manteniment i inspecció (RIPCI)"


def es_control(text, cpvs=()):
    """Contracte propi d'una entitat d'inspecció i control, sigui d'incendis o no."""
    t = norm(text)
    return any(hit(norm(k), t) for k in CTRL["expressions"]) or any(c.startswith(p) for c in cpvs for p in CTRL["cpv"])


def dest_control(tit):
    """Destinataris d'un contracte d'inspecció: s'hi afegeix la mantenidora només si el títol també demana manteniment."""
    return sorted({CTRL_NOM} | ({"Instal·ladores i mantenidores"} if re.search(r"manten|mainten|manuten", norm(tit)) else set()))


def destinataris(text, tip, tipus_contracte=""):
    t = norm(text + " " + tipus_contracte)
    d = set()
    if tip == "Subvenció o ajut":
        if any(k in t for k in ["ajuntament", "ens local", "entidades locales", "municipi", "ayuntamiento"]):
            d.add("Ens locals (oportunitat indirecta)")
        d.add("Qualsevol empresa o pime")
        return sorted(d)
    if any(k in t for k in ["manten", "revisi", "conservaci", "instal", "obra", "reparaci"]):
        d.add("Instal·ladores i mantenidores")
    if any(k in t for k in ["subministr", "suministr", "adquisici", "recanvi", "recambio", "vehicle", "vehiculo", "remolc"]):
        d.add("Fabricants i distribuïdors")
    if any(k in t for k in ["redacci", "projecte", "proyecto", "direcci", "consultor", "estudi", "assistencia tecnica", "assistència tècnica", "enginyer", "ingenier"]):
        d.add("Enginyeries i consultories")
    if any(k in t for k in ["formaci", "curs", "capacitaci"]):
        d.add("Centres formatius")
    if es_control(text):  # aquí el CPV no compta: molts contractes d'enginyeria el porten com a secundari
        d.add(CTRL_NOM)
        if not re.search(r"manten|reparaci|obra|subministr|suministr", t):
            d.discard("Instal·ladores i mantenidores")  # «inspecció de les instal·lacions» no és una feina d'instal·ladora
    return sorted(d) or ["Qualsevol empresa o pime"]


def ambit_catala(org):
    o = norm(org)
    if "diputacio" in o:
        return "Provincial (Diputació)"
    if any(k in o for k in ["ajuntament", "consell comarcal", "mancomunitat", "consorci", "entitat municipal", "area metropolitana", "patronat municipal", "institut municipal"]):
        return "Local"
    return "Catalunya"


def iso_date(v):
    if not v:
        return None
    s = str(v)
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    m = re.search(r"(\d{4})(\d{2})(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def money(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("€", "").replace(" ", "")
    if re.search(r",\d{1,2}$", s):
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(re.sub(r"[^\d.]", "", s))
    except ValueError:
        return None


def first_text(v, langs=("cat", "spa", "eng", "fra", "por")):
    """Treu un text d'un camp del TED, que pot ser cadena, llista o diccionari per idioma."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return first_text(v[0]) if v else ""
    if isinstance(v, dict):
        for l in langs:
            if l in v:
                return first_text(v[l])
        for x in v.values():
            return first_text(x)
    return str(v)


# ---------------------------------------------------------------- CIDO
CIDO = "https://api.diba.cat/dadesobertes/cido/v1/"
# Clau d'identificació demanada pel CIDO (29/12/2026). Es desa com a secret de GitHub, mai al codi: el repositori és públic.
CIDO_CLAU = os.environ.get("CIDO_API_KEY", "").strip()
CIDO_H = {"API-Key": CIDO_CLAU} if CIDO_CLAU else {}


def attrs_list(js):
    return [dict(d.get("attributes", {}), _id=d.get("id")) for d in js.get("data", [])]


def cido_contractes():
    rows, offset = [], 0
    while True:
        url = CIDO + "contractacions?" + urllib.parse.urlencode({"filter[idEstat]": "2,3", "page[limit]": 2000, "page[offset]": offset})
        js = http(url, headers=CIDO_H, tries=1, espera=30)
        batch = attrs_list(js)
        rows += batch
        if len(batch) < 2000 or offset > 20000:
            break
        offset += 2000
    diag["fonts"]["CIDO contractació"] = {"rebuts": len(rows), "mostra": rows[:2]}
    out = []
    for r in rows:
        tit = r.get("titol") or ""
        cpvs = cpv_list(r.get("cpv"))
        if not motiu(tit, cpvs):
            continue
        org = r.get("institucioDesenvolupat") or ""
        tanca = iso_date(r.get("dataFinalitzacio"))
        hora = (r.get("horaFinalitzacio") or "")[:5]
        tc = r.get("tipusContracte") or ""
        out.append({
            "id": f"cido-c-{r.get('_id') or r.get('id')}",
            "tip": "Licitació pública",
            "tit": tit.strip(),
            "org": org,
            "amb": ambit_catala(org),
            "tem": tematiques(tit),
            "dest": destinataris(tit, "Licitació pública", tc),
            "imp": money(r.get("importIvaExclos")),
            "pub": iso_date(r.get("dataInici")) or iso_date(r.get("dataPublicacio")),
            "tanca": tanca + ("T" + hora if re.match(r"\d\d:\d\d", hora) else "") if tanca else None,
            "font": "CIDO",
            "cpv": cpvs,
            "url": r.get("urlCido") or r.get("urlWeb") or "https://cido.diba.cat/contractacio",
            "exp": r.get("expedient") or "",
            "tc": tc,
            "proc": r.get("procediment") or r.get("procedimento") or "",
            "estatFont": r.get("estat") or "",
        })
    return out


def cido_subvencions():
    rows, offset = [], 0
    while True:
        url = CIDO + "subvencions?" + urllib.parse.urlencode({"filter[idEstat]": "2,3", "page[limit]": 2000, "page[offset]": offset})
        js = http(url, headers=CIDO_H, tries=1, espera=30)
        batch = attrs_list(js)
        rows += batch
        if len(batch) < 2000 or offset > 20000:
            break
        offset += 2000
    diag["fonts"]["CIDO subvencions"] = {"rebuts": len(rows), "mostra": rows[:2]}
    out = []
    for r in rows:
        tit = r.get("titol") or ""
        extra = json.dumps(r.get("materies") or r.get("materia") or "", ensure_ascii=False)
        if not motiu(tit):
            continue
        org = r.get("institucioDesenvolupat") or r.get("institucio") or ""
        tanca = iso_date(r.get("dataFinalitzacio"))
        out.append({
            "id": f"cido-s-{r.get('_id') or r.get('id')}",
            "tip": "Subvenció o ajut",
            "tit": tit.strip(),
            "org": org,
            "amb": ambit_catala(org),
            "tem": tematiques(tit),
            "dest": destinataris(tit + " " + extra, "Subvenció o ajut"),
            "imp": money(r.get("import") or r.get("importTotal")),
            "pub": iso_date(r.get("dataInici")) or iso_date(r.get("dataPublicacio")),
            "tanca": tanca,
            "font": "CIDO",
            "cpv": [],
            "url": r.get("urlCido") or r.get("urlWeb") or "https://cido.diba.cat/subvencions",
            "exp": r.get("identificador") or "",
            "estatFont": r.get("estat") or "",
        })
    return out


# ---------------------------------------------------------------- PSCP (Generalitat de Catalunya)
PSCP = "https://analisi.transparenciacatalunya.cat/resource/ybgg-dgi6.json"
PSCP_CAMPS = ["id_intern", "codi_expedient", "nom_ambit", "nom_departament_ens", "nom_organ", "denominacio", "codi_cpv",
              "tipus_contracte", "procediment", "data_publicacio_anunci", "termini_presentacio_ofertes",
              "pressupost_licitacio_sense_1", "enllac_publicacio", "objecte_contracte", "descripcio_lot", "url_json_licitacio"]


def pscp_control(tit, r):
    """Contracte d'inspecció que inclou incendis. Si el títol, l'objecte i els lots no ho diuen, es mira el fitxer oficial de l'anunci."""
    if exclosa(tit) or not es_control(tit + " " + r["lots"] + " " + r["objecte"], r["cpvs"]):
        return ""
    f = fragment(r["lots"] + " | " + r["objecte"])
    if f:
        return f"Inclou: {f}"
    url = (r.get("url_json_licitacio") or {}).get("url") or ""
    d = diag["fonts"]["PSCP"].setdefault("inspeccions", {"consultades": 0, "errors": 0})
    if not url.startswith("https://contractaciopublica.cat/") or d["consultades"] >= 60:
        return ""
    d["consultades"] += 1
    try:
        f = fragment(json.dumps(http(url, tries=2, espera=20), ensure_ascii=False))
        return f"Inclou: {f}" if f else ""
    except Exception as e:  # si l'anunci no respon, no s'atura la recollida
        d["errors"] += 1
        d["error"] = str(e)[:300]
        return ""


def pscp():
    """Licitacions obertes de tots els òrgans de contractació de Catalunya (dades obertes de la Generalitat)."""
    rows = http(PSCP + "?" + urllib.parse.urlencode({
        "$select": ",".join(PSCP_CAMPS), "$order": "id_intern", "$limit": 50000,
        "$where": f"termini_presentacio_ofertes>='{TODAY.isoformat()}T00:00:00' and fase_publicacio='Anunci de licitació'"}))
    diag["fonts"]["PSCP"] = {"rebuts": len(rows), "mostra": rows[:2]}
    grups = {}
    for r in rows:  # una fila per lot: s'agrupen per expedient
        g = grups.setdefault(str(r.get("id_intern") or "").split("_")[0] or r.get("codi_expedient"), dict(r, cpvs=[], lots="", objecte=r.get("objecte_contracte") or ""))
        g["lots"] += " | " + (r.get("descripcio_lot") or "")
        g["cpvs"] += [c for c in cpv_list(r.get("codi_cpv")) if c not in g["cpvs"]]
        g["termini_presentacio_ofertes"] = max(g["termini_presentacio_ofertes"], r["termini_presentacio_ofertes"])
    out = []
    for k, r in grups.items():
        tit = (r.get("denominacio") or "").strip()
        directa = motiu(tit, r["cpvs"], r["lots"], r["objecte"])
        mot = directa or pscp_control(tit, r)
        if not mot:
            continue
        org = r.get("nom_organ") or r.get("nom_departament_ens") or ""
        if "diputacio" in norm(org + " " + (r.get("nom_departament_ens") or "")):
            amb = "Provincial (Diputació)"
        else:
            amb = "Local" if "local" in norm(r.get("nom_ambit")) else "Catalunya"
        tc = r.get("tipus_contracte") or ""
        out.append({
            "id": f"pscp-{k}",
            "tip": "Licitació pública",
            "tit": tit,
            "org": org,
            "amb": amb,
            "tem": tematiques(tit + " " + mot) if directa else sorted(set(tematiques(tit)) | {CTRL_TEMA}),
            "dest": destinataris(tit, "Licitació pública", tc) if directa else dest_control(tit),
            "imp": money(r.get("pressupost_licitacio_sense_1")),
            "pub": iso_date(r.get("data_publicacio_anunci")),
            "tanca": r["termini_presentacio_ofertes"][:16],
            "font": "PSCP",
            "cpv": r["cpvs"],
            "url": (r.get("enllac_publicacio") or {}).get("url") or "https://contractaciopublica.cat",
            "exp": r.get("codi_expedient") or "",
            "tc": tc,
            "proc": r.get("procediment") or "",
            "motiu": mot,
        })
    return out


def clau(it):
    """Mateix expedient i mateix dia de termini: és la mateixa licitació, vingui del PSCP o del CIDO."""
    e = re.sub(r"[^a-z0-9]", "", norm(it.get("exp")))
    return (e, it["tanca"][:10]) if len(e) >= 4 and it.get("tanca") else None


# ---------------------------------------------------------------- TED
TED = "https://api.ted.europa.eu/v3/notices/search"
TED_FIELDS = ["publication-number", "publication-date", "notice-title", "buyer-name", "buyer-country",
              "classification-cpv", "deadline-receipt-tender-date-lot", "place-of-performance",
              "estimated-value-lot", "notice-type", "links", "title-lot"]


def ted():
    cfg = CFG["ted"]
    desde = (TODAY - timedelta(days=cfg["dies_enrere"])).strftime("%Y%m%d")
    cpvq = " ".join(c if len(c) == 8 else c + "*" for c in CPV)
    paisos = " ".join(cfg["paisos"])
    base = f"buyer-country IN ({paisos}) AND publication-date>={desde}"
    titols = " OR ".join(f'notice-title ~ "{f}"' for f in cfg["titols"])
    query = f"(classification-cpv IN ({cpvq}) OR {titols}) AND {base}"

    def cerca(q, camps):
        rows, page = [], 1
        while page <= 10:
            js = http(TED, {"query": q, "fields": camps, "limit": 100, "page": page,
                            "scope": "ACTIVE", "paginationMode": "PAGE_NUMBER", "onlyLatestVersions": True})
            batch = js.get("notices") or js.get("results") or []
            rows += batch
            if len(batch) < 100:
                break
            page += 1
        return rows

    rows = cerca(query, TED_FIELDS)
    diag["fonts"]["TED"] = {"consulta": query, "rebuts": len(rows), "mostra": rows[:2]}
    # segona consulta: inspeccions reglamentàries (OCA, ECI, EAC) que esmenten incendis a l'anunci
    cpvc = " ".join(c if len(c) == 8 else c + "*" for c in CTRL["cpv"])
    frases = " OR ".join(f'FT ~ "{f}"' for f in cfg["frases_control"])
    foc = " OR ".join(f'FT ~ "{f}"' for f in cfg["paraules_incendis"])
    # només a l'Estat: l'acreditació d'aquestes entitats no val per a les inspeccions reglamentàries d'altres països
    query2 = f"(classification-cpv IN ({cpvc}) OR {frases}) AND ({foc}) AND buyer-country IN (ESP) AND publication-date>={desde}"
    vistes = {r.get("publication-number") for r in rows}
    extra = [dict(r, _control=True) for r in cerca(query2, TED_FIELDS + ["description-lot", "description-proc"])
             if r.get("publication-number") not in vistes]
    diag["fonts"]["TED"].update({"consulta_control": query2, "rebuts_control": len(extra)})
    rows += extra
    out = []
    for r in rows:
        nt = first_text(r.get("notice-type"))
        if nt and not re.match(r"(cn|pin-cfc|pin-tran|qu-sy|subco)", nt):
            continue  # descarta anuncis d'adjudicació i similars
        dl = r.get("deadline-receipt-tender-date-lot")
        dls = sorted(d for d in (iso_date(x) for x in (dl if isinstance(dl, list) else [dl])) if d)
        tanca = dls[-1] if dls else None
        tit = first_text(r.get("notice-title"))
        tit = tit.split(" – ")[-1].strip() if tit.count(" – ") >= 2 else tit  # treu «País – CPV –»
        pais = first_text(r.get("buyer-country"))
        place = json.dumps(r.get("place-of-performance") or "")
        if pais == "FRA" and not any(reg in place for reg in cfg.get("regions_franca", [])):
            continue
        cpvs = cpv_list(r.get("classification-cpv"))
        directa = mot = motiu(tit, cpvs, json.dumps(r.get("title-lot") or "", ensure_ascii=False))
        if not directa:
            desc = json.dumps([r.get("description-lot"), r.get("description-proc")], ensure_ascii=False)
            # el CPV sol no n'hi ha prou: l'anunci ha de parlar d'inspecció i d'instal·lacions contra incendis
            f = fragment(desc) if r.get("_control") and not exclosa(tit) and es_control(tit + " " + desc) else ""
            if not f:
                continue
            mot = f"Inclou: {f}"
        if pais == "ESP":
            amb = "Catalunya" if "ES51" in place else "Estat"
        else:
            amb = "Unió Europea"
        pn = r.get("publication-number") or ""
        links = r.get("links") or {}
        url = f"https://ted.europa.eu/ca/notice/-/detail/{pn}" if pn else "https://ted.europa.eu"
        if isinstance(links, dict) and isinstance(links.get("html"), dict):
            url = links["html"].get("CAT") or links["html"].get("SPA") or links["html"].get("ENG") or url
        val = r.get("estimated-value-lot")
        vals = [money(x) for x in (val if isinstance(val, list) else [val])]
        vals = [v for v in vals if v]
        temes = tematiques(tit) + ([] if directa else [CTRL_TEMA]) + ([] if pais == "ESP" else ["Internacionalització"])
        out.append({
            "id": f"ted-{pn}",
            "tip": "Licitació pública",
            "tit": tit.strip() or "(sense títol)",
            "org": first_text(r.get("buyer-name")),
            "amb": amb,
            "pais": pais,
            "tem": sorted(set(temes)),
            "dest": destinataris(tit, "Licitació pública") if directa else dest_control(tit),
            "imp": sum(vals) if vals else None,
            "pub": iso_date(r.get("publication-date")),
            "tanca": tanca,
            "font": "TED",
            "cpv": list(dict.fromkeys(cpvs)),
            "motiu": mot,
            "url": url,
            "exp": pn,
        })
    return out


# ---------------------------------------------------------------- PLACSP (Estat, comunitats autònomes i ens locals)
PLACSP_ESTAT, PLACSP_PREVIS, PLACSP_BAIXES = {}, [], set()


def placsp_item(e):
    tit, cpvs, lots = e["tit"], e["cpv"], " | ".join(e["lots"])
    if "contractaciopublica" in e["url"]:
        return None  # Catalunya ja ve de la PSCP
    mot = motiu(tit, cpvs, lots)
    control = not mot and not exclosa(tit) and es_control(tit + " " + lots, cpvs) and bool(fragment(lots))
    if control:
        mot = f"Inclou: {fragment(lots)}"
    if not mot:
        return None
    tem = set(tematiques(tit + " " + mot)) | ({CTRL_TEMA} if control else set())
    return {
        "id": e["id"], "tip": "Licitació pública", "tit": tit, "org": e.get("org") or "",
        "amb": "Catalunya" if any(n.startswith("ES51") for n in e["nuts"]) else "Estat",
        "tem": sorted(tem), "dest": dest_control(tit) if control else destinataris(tit, "Licitació pública", e.get("tc") or ""),
        "imp": money(e.get("imp")), "pub": iso_date(e.get("pub")), "tanca": e.get("tanca") or None, "font": "PLACSP",
        "cpv": cpvs[:12], "url": e["url"], "exp": e.get("exp") or "", "tc": e.get("tc") or "", "proc": "", "motiu": mot,
    }


def placsp():
    items, estat, baixes, info = recull(PLACSP_PREVIS, PLACSP_ESTAT, TODAY, placsp_item, UA, float(os.environ.get("PLACSP_MINUTS") or 15))
    PLACSP_ESTAT.clear()
    PLACSP_ESTAT.update(estat)
    PLACSP_BAIXES.update(baixes)
    diag["fonts"]["PLACSP"] = info
    return items


def repetida(it, altres):
    """La mateixa licitació ja surt en una altra font: termini amb un dia de marge com a màxim i títols molt semblants."""
    def mots(x):
        return {w for w in re.findall(r"[a-z0-9]+", norm(x["tit"])) if len(w) > 3}
    a, dia = mots(it), (it.get("tanca") or "")[:10]
    if not dia or len(a) < 3:
        return False
    for o in altres:
        d = (o.get("tanca") or "")[:10]
        if d and abs((datetime.fromisoformat(d) - datetime.fromisoformat(dia)).days) <= 1:
            b = mots(o)
            if len(b) >= 3 and len(a & b) >= 0.75 * min(len(a), len(b)):
                return True
    return False


# ---------------------------------------------------------------- BDNS
BDNS = "https://www.infosubvenciones.es/bdnstrans/api/"


def bdns():
    vistos, out, mostres = set(), [], []
    desde = (TODAY - timedelta(days=120)).strftime("%d/%m/%Y")
    for q in CFG["bdns"]["cerques"]:
        url = BDNS + "convocatorias/busqueda?" + urllib.parse.urlencode({
            "vpd": "GE", "descripcion": q, "descripcionTipoBusqueda": 1, "fechaDesde": desde,
            "page": 0, "pageSize": 50, "order": "fechaRecepcion", "direccion": "desc"})
        js = http(url)
        rows = js.get("content") or js.get("convocatorias") or []
        mostres += rows[:1]
        for r in rows:
            num = str(r.get("numeroConvocatoria") or r.get("codigoBDNS") or r.get("id") or "")
            if not num or num in vistos:
                continue
            vistos.add(num)
            tit = r.get("descripcion") or r.get("titulo") or ""
            if not motiu(tit):
                continue
            tanca, imp, org = None, None, " · ".join(x for x in [r.get("nivel1"), r.get("nivel2"), r.get("nivel3")] if x)
            try:
                d = http(BDNS + "convocatorias?" + urllib.parse.urlencode({"vpd": "GE", "numConv": num}))
                tanca = iso_date(d.get("fechaFinSolicitud"))
                imp = money(d.get("presupuestoTotal"))
                if not mostres or len(mostres) < 3:
                    mostres.append({"detall": d})
            except Exception:
                pass
            nivel1 = norm(r.get("nivel1") or "")
            o = norm(org)
            catala = any(k in o for k in ["catalu", "barcelona", "girona", "lleida", "lerida", "tarragona"])
            if "estado" in nivel1:
                amb = "Estat"
            elif catala:
                amb = "Local" if "local" in nivel1 else "Catalunya"
            else:
                continue  # altres comunitats autònomes: fora d'abast
            out.append({
                "id": f"bdns-{num}",
                "tip": "Subvenció o ajut",
                "tit": tit.strip(),
                "org": org,
                "amb": amb,
                "tem": tematiques(tit),
                "dest": destinataris(tit + " " + org, "Subvenció o ajut"),
                "imp": imp,
                "pub": iso_date(r.get("fechaRecepcion")),
                "tanca": tanca,
                "font": "BDNS",
                "cpv": [],
                "url": f"https://www.infosubvenciones.es/bdnstrans/GE/es/convocatorias/{num}",
                "exp": num,
            })
        time.sleep(1)
    diag["fonts"]["BDNS"] = {"rebuts": len(vistos), "mostra": mostres[:3]}
    return out


# ---------------------------------------------------------------- Funding & Tenders (programes europeus)
FT = "https://api.tech.ec.europa.eu/search-api/prod/rest/search"


def multipart(fields):
    """Cos multipart/form-data amb parts JSON, com el que fa servir el portal europeu."""
    b = "----clusic" + str(int(time.time() * 1000))
    body = b""
    for name, value in fields.items():
        body += (f"--{b}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"blob\"\r\n"
                 f"Content-Type: application/json\r\n\r\n").encode() + json.dumps(value).encode() + b"\r\n"
    body += f"--{b}--\r\n".encode()
    return body, f"multipart/form-data; boundary={b}"


def es_programa(tit):
    """El títol d'un programa europeu parla de foc i no és d'incendis forestals."""
    t = norm(tit)
    return bool(re.search(r"\bfires?\b|firefight", t)) and not re.search(r"wildfire|forest", t)


def funding_tenders():
    cfg = CFG.get("funding_tenders", {})
    cerques = cfg.get("cerques", ["fire", "wildfire", "wildfires", "firefighting", "firefighters"])
    excl = [norm(x) for x in cfg.get("exclusions", ["indirect fire", "fire support", "fire control system"])]
    query = {"bool": {"must": [{"terms": {"type": ["1", "2", "8"]}}, {"terms": {"status": ["31094501", "31094502"]}}]}}
    vistos, out, mostres = set(), [], []
    for t in cerques:
        body, ctype = multipart({"query": query, "languages": ["en"]})
        url = FT + "?" + urllib.parse.urlencode({"apiKey": "SEDIA", "text": t, "pageSize": 100, "pageNumber": 1})
        js = http(url, cos=body, headers={"Content-Type": ctype})
        for res in js.get("results", []):
            m = res.get("metadata", {})
            ident = (m.get("identifier") or [res.get("reference")])[0]
            if not ident or ident in vistos:
                continue
            vistos.add(ident)
            tit = (m.get("title") or [res.get("summary") or ""])[0]
            if any(e in norm(tit) for e in excl) or not es_programa(tit):
                continue  # la cerca del portal és a tot el text: només compten les que en parlen al títol
            if len(mostres) < 2:
                mostres.append({k: m.get(k) for k in ("identifier", "title", "deadlineDate", "startDate", "status", "type", "callTitle")})
            dl = sorted(iso_date(x) for x in (m.get("deadlineDate") or []) if iso_date(x))
            imp = None
            try:
                bo = json.loads((m.get("budgetOverview") or ["{}"])[0])
                for accions in (bo.get("budgetTopicActionMap") or {}).values():
                    for a in accions:
                        if str(a.get("action", "")).startswith(ident):
                            imp = (imp or 0) + sum(float(v) for v in (a.get("budgetYearMap") or {}).values())
            except Exception:
                pass
            tipus = (m.get("type") or [""])[0]
            estat = "Propera" if (m.get("status") or [""])[0] == "31094501" else "Oberta"
            prog = (m.get("callTitle") or [""])[0]
            out.append({
                "id": f"ft-{ident}",
                "tip": "Licitació pública" if tipus == "2" else "Projecte col·laboratiu (R+D+i)",
                "tit": tit.strip(),
                "org": "Comissió Europea" + (f" · {prog}" if prog else "") + f" · {ident}",
                "amb": "Unió Europea",
                "tem": sorted(set(tematiques(tit) + ["Digitalització i innovació"])),
                "dest": ["Enginyeries i consultories", "Fabricants i distribuïdors", "Qualsevol empresa o pime"],
                "imp": imp,
                "pub": iso_date((m.get("startDate") or [None])[0]),
                "tanca": dl[-1] if dl else None,
                "estat": estat,
                "font": "F&T",
                "cpv": [],
                "url": (m.get("url") or [res.get("url")])[0],
                "exp": ident,
                "tc": "Convocatòria europea" + (" (encara no oberta)" if estat == "Propera" else ""),
            })
        time.sleep(1)
    diag["fonts"]["F&T (programes UE)"] = {"rebuts": len(vistos), "mostra": mostres}
    return out


# ---------------------------------------------------------------- execució
def vigent(it):
    """Oberta avui, o sense termini però publicada fa menys de 60 dies."""
    if it.get("tanca"):
        return it["tanca"][:10] >= TODAY.isoformat()
    return (it.get("pub") or TODAY.isoformat()) >= (TODAY - timedelta(days=60)).isoformat()


# El CIDO és complementari: les licitacions ja arriben de la PSCP. Si no respon, no es reintenta; només s'avisa per correu al tercer dia laborable seguit (vegeu recollida.yml).
FONTS = [("PSCP", pscp), ("CIDO contractació", cido_contractes), ("CIDO subvencions", cido_subvencions), ("TED", ted),
         ("BDNS", bdns), ("F&T (programes UE)", funding_tenders), ("PLACSP", placsp)]
COMPLEMENTARIES = {"CIDO contractació", "CIDO subvencions", "PLACSP"}


def font_correcta(nom, f):
    """La font ha respost bé (o és complementària). La PSCP sense cap resultat es considera una fallada."""
    if nom in COMPLEMENTARIES:
        return bool(f)
    return bool(f.get("ok")) and not (nom == "PSCP" and not f.get("n"))


def valida(it):
    """Torna a aplicar els criteris a una convocatòria ja desada i n'actualitza el motiu."""
    it["tem"] = [t for t in it.get("tem") or [] if t in TEM]  # temàtiques que ja no existeixen
    if it.get("font") == "F&T":
        it["motiu"] = "El títol parla de seguretat contra incendis" if es_programa(it["tit"]) else ""
    elif not (it.get("motiu") or "").startswith("Inclou: ") or exclosa(it["tit"]):
        it["motiu"] = motiu(it["tit"], it.get("cpv") or [])
    return bool(it["motiu"])


def main():
    anterior = {}
    if OUT.exists():
        try:
            anterior = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:
            anterior = {}
    previ = {i["id"]: i for i in anterior.get("items", [])}
    fonts_previ = anterior.get("fonts", {})
    # «--reintent» (segona recollida del dia): només torna a consultar les fonts que avui han fallat
    reintent = "--reintent" in sys.argv and str(anterior.get("actualitzat", ""))[:10] == TODAY.isoformat()
    if reintent and all(font_correcta(nom, fonts_previ.get(nom, {})) for nom, _ in FONTS):
        print("Totes les fonts ja han respost avui: no cal repetir la recollida")
        return 0
    if reintent and DIAG.exists():
        try:
            diag["fonts"] = json.loads(DIAG.read_text(encoding="utf-8")).get("fonts", {})
        except Exception:
            pass
    PLACSP_ESTAT.update(anterior.get("placsp") or {})
    PLACSP_PREVIS.extend(i for i in previ.values() if i.get("_font_nom") == "PLACSP" and vigent(i) and valida(i))
    nous, estat, repetides = {}, {}, set()
    ids_previs = {clau(it): k for k, it in previ.items() if it.get("font") in ("PSCP", "CIDO") and clau(it)}
    for nom, fn in FONTS:
        if reintent and font_correcta(nom, fonts_previ.get(nom, {})):
            estat[nom] = dict(fonts_previ[nom])
            if nom in COMPLEMENTARIES:
                estat[nom]["complementaria"] = True
            for k, it in previ.items():
                if it.get("_font_nom") == nom:
                    nous.setdefault(k, it)
            continue
        try:
            items = [it for it in fn() if vigent(it)]
            if nom == "PSCP":  # si ja la teníem pel CIDO, conserva l'identificador (i les «Desades» dels usuaris)
                for it in items:
                    it["id"] = ids_previs.pop(clau(it), it["id"])
            elif nom == "CIDO contractació":  # només hi afegeix el que no és a la PSCP
                ja_hi_son = {clau(it) for it in nous.values()} - {None}
                items = [it for it in items if clau(it) not in ja_hi_son]
            elif nom == "TED":  # les catalanes que ja venen de la PSCP no es repeteixen
                de_pscp = [it for it in nous.values() if it.get("font") == "PSCP"]
                repetides = {it["id"] for it in items if it["amb"] == "Catalunya" and repetida(it, de_pscp)}
                items = [it for it in items if it["id"] not in repetides]
            elif nom == "PLACSP":  # les que ja surten al TED no es repeteixen
                del_ted = [it for it in nous.values() if it.get("font") == "TED"]
                items = [it for it in items if not repetida(it, del_ted)]
            estat[nom] = {"ok": True, "n": len(items), "darrera": TODAY.isoformat()}
            for it in items:
                it["vist"] = TODAY.isoformat()
                it["primer"] = previ.get(it["id"], {}).get("primer") or TODAY.isoformat()
                nous[it["id"]] = it
        except Exception as e:
            # darrer dia amb dades bones d'aquesta font (la pàgina ho mostra com a avís)
            darrera = fonts_previ.get(nom, {}).get("darrera") or max(
                (it.get("vist", "") for it in previ.values() if it.get("_font_nom") == nom), default="") or None
            estat[nom] = {"ok": False, "n": 0, "error": str(e)[:400], "darrera": darrera}
            if nom in COMPLEMENTARIES:
                estat[nom]["complementaria"] = True
            diag["fonts"].setdefault(nom, {})["error"] = str(e)[:2000]
            # si una font falla, es conserven les seves convocatòries anteriors
            for k, it in previ.items():
                if it.get("_font_nom") == nom:
                    nous.setdefault(k, it)
        for it in nous.values():
            it.setdefault("_font_nom", nom)
    # conserva 30 dies les convocatòries que ja no surten (per veure-les com a tancades)
    nous = {k: it for k, it in nous.items() if valida(it)}
    limit = (TODAY - timedelta(days=30)).isoformat()
    for k, it in previ.items():
        if k in repetides:
            continue
        if k in PLACSP_BAIXES and (it.get("tanca") or "9999")[:10] >= TODAY.isoformat():
            continue  # anul·lada o retirada abans del termini
        if k not in nous and estat.get(it.get("_font_nom"), {}).get("ok") and (it.get("tanca") or "")[:10] >= TODAY.isoformat():
            continue  # la font ja no la dona per oberta, o ja no compleix els criteris
        if k not in nous and not valida(it):
            continue
        if k not in nous and (it.get("tanca") or it.get("vist", "")) >= limit:
            nous[k] = it
    items = sorted(nous.values(), key=lambda x: (x.get("tanca") or "9999"))
    OUT.write_text(json.dumps({"actualitzat": datetime.now(timezone.utc).isoformat(timespec="minutes"),
                               "fonts": estat, "placsp": PLACSP_ESTAT, "items": items}, ensure_ascii=False, indent=0), encoding="utf-8")
    DIAG.write_text(json.dumps(diag, ensure_ascii=False, indent=1, default=str)[:400000], encoding="utf-8")
    print(json.dumps(estat, ensure_ascii=False, indent=1))
    print(f"Total: {len(items)} convocatòries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
