"""PLACSP: licitacions obertes de l'Estat, les comunitats autònomes i els ens locals.

Llegeix els dos canals de dades obertes del Ministeri d'Hisenda: els perfils allotjats a la plataforma estatal i
les plataformes autonòmiques agregades. Cada canal és una cadena de fitxers ATOM, del més nou al més antic, amb els
canvis de cada expedient. Es llegeix només el que ha canviat des de l'última recollida; el que no hi cap en el temps
disponible queda apuntat a l'estat («trams») i es continua l'endemà. La primera vegada es baixen els fitxers mensuals
comprimits, que porten tots els canvis fins al dia anterior. El servidor limita cada baixada a uns 130 KB/s.
"""
import gzip, io, time, zipfile, urllib.error, urllib.request, xml.etree.ElementTree as ET
from datetime import timedelta

BASE = "https://contrataciondelsectorpublico.gob.es/sindicacion/"
CANALS = {
    "perfils": BASE + "sindicacion_643/licitacionesPerfilesContratanteCompleto3.atom",
    "agregades": BASE + "sindicacion_1044/PlataformasAgregadasSinMenores.atom",
}
CONTRACTES = {"1": "Subministraments", "2": "Serveis", "3": "Obres", "7": "Administratiu especial", "8": "Privat",
              "21": "Gestió de serveis públics", "22": "Concessió de serveis", "31": "Concessió d'obres", "50": "Patrimonial"}


def nom(e):
    return e.tag.rsplit("}", 1)[-1]


def fills(e, n):
    return [x for x in e if nom(x) == n]


def cami(e, *noms):
    """Text del primer element que segueix el camí de fills indicat."""
    for n in noms:
        e = next(iter(fills(e, n)), None) if e is not None else None
    return (e.text or "").strip() if e is not None else ""


def baixa(url, agent, espera=90):
    url = url.replace("https://contrataciondelestado.es/sindicacion/", BASE)
    if not url.startswith(BASE):
        raise RuntimeError("adreça inesperada: " + url[:120])
    req = urllib.request.Request(url, headers={"User-Agent": agent, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=espera) as r:
        cos = r.read()
    return gzip.decompress(cos) if cos[:2] == b"\x1f\x8b" else cos


def entrada(e, canal):
    """Dades d'un expedient. Els noms i els CPV dels lots van a part del títol."""
    d = {"id": f"placsp-{canal[0]}{cami(e, 'id').rsplit('/', 1)[-1]}", "act": cami(e, "updated")[:19], "tit": cami(e, "title"),
         "url": next((x.get("href") or "" for x in fills(e, "link")), ""), "lots": [], "cpv": [], "nuts": []}
    c = next(iter(fills(e, "ContractFolderStatus")), None)
    if c is None:
        return d
    d["exp"] = cami(c, "ContractFolderID")
    d["estat"] = cami(c, "ContractFolderStatusCode")
    d["org"] = cami(c, "LocatedContractingParty", "Party", "PartyName", "Name")
    p = next(iter(fills(c, "ProcurementProject")), None)
    if p is not None:
        d["tc"] = CONTRACTES.get(cami(p, "TypeCode"), "")
        d["imp"] = cami(p, "BudgetAmount", "TaxExclusiveAmount") or cami(p, "BudgetAmount", "EstimatedOverallContractAmount")
        d["nuts"] = [x.text or "" for x in p.iter() if nom(x) == "CountrySubentityCode"]
        d["cpv"] = [(x.text or "")[:8] for x in p.iter() if nom(x) == "ItemClassificationCode"]
    for lot in fills(c, "ProcurementProjectLot"):
        q = next(iter(fills(lot, "ProcurementProject")), None)
        if q is not None:
            d["lots"].append(cami(q, "Name"))
            d["cpv"] += [(x.text or "")[:8] for x in q.iter() if nom(x) == "ItemClassificationCode"]
    d["cpv"] = list(dict.fromkeys(x for x in d["cpv"] if len(x) == 8))
    t = next(iter(fills(c, "TenderingProcess")), None)
    if t is not None:
        dia, hora = cami(t, "TenderSubmissionDeadlinePeriod", "EndDate")[:10], cami(t, "TenderSubmissionDeadlinePeriod", "EndTime")[:5]
        d["tanca"] = dia + ("T" + hora if dia and hora else "")
    d["pub"] = min((x.text[:10] for n in fills(c, "ValidNoticeInfo") for x in n.iter() if nom(x) == "IssueDate" and x.text), default="") or d["act"][:10]
    return d


def mesos(avui, dies):
    """Mesos (AAAAMM) que cobreixen els darrers dies, del més nou al més antic."""
    return sorted({(avui - timedelta(days=n)).strftime("%Y%m") for n in range(1, dies + 1)}, reverse=True)


def elements(cos, es_zip):
    """Elements d'un fitxer ATOM o, d'un en un, dels que hi ha dins d'un ZIP mensual (massa grans per tenir-los alhora a la memòria)."""
    if es_zip:
        with zipfile.ZipFile(io.BytesIO(cos)) as z:
            for n in z.namelist():
                if n.endswith(".atom"):
                    yield from ET.fromstring(z.read(n))
    else:
        yield from ET.fromstring(cos)


def recull(previs, estat, avui, fer_item, agent, minuts=15, dies=28):
    """Retorna (convocatòries, estat nou, baixes, resum). fer_item(entrada) classifica i retorna None si no és del sector."""
    inici_t = time.time()
    final = inici_t + minuts * 60
    vius = {i["id"]: i for i in previs}
    tancats, fins, baixes = dict(estat.get("tancats", {})), dict(estat.get("fins", {})), set()
    inici = (avui - timedelta(days=dies)).isoformat()
    # primer les novetats de cada canal; després, el que havia quedat pendent
    trams = []
    for c, u in CANALS.items():
        trams.append([c, u, fins.get(c) or (avui - timedelta(days=1)).isoformat()])
    trams += [list(t) for t in estat.get("trams", [])]
    for c, u in CANALS.items():
        if c not in fins:
            trams += [[c, u.replace(".atom", f"_{x}.zip"), inici] for x in mesos(avui, dies)]
    pendents, info, caps = [], {"fitxers": 0, "expedients": 0, "errors": []}, 0
    while trams and time.time() < final:
        canal, url, stop = trams.pop(0)
        cap = url == CANALS[canal]
        try:
            cos = baixa(url, agent)
            if not url.endswith(".zip"):
                ET.fromstring(cos)  # si arriba tallat, es tracta com un error de baixada
        except Exception as e:
            info["errors"].append(f"{canal}: {str(e)[:150]}")
            if not cap and not (isinstance(e, urllib.error.HTTPError) and e.code in (404, 410)):
                pendents.append([canal, url, stop])
            continue
        info["fitxers"] += 1
        dates, seg = [], None
        for x in elements(cos, url.endswith(".zip")):
            if nom(x) == "link" and x.get("rel") == "next" and not url.endswith(".zip"):
                seg = x.get("href")
            if nom(x) == "deleted-entry":
                iid = f"placsp-{canal[0]}{(x.get('ref') or '').rsplit('/', 1)[-1]}"
                if iid in vius and vius[iid].get("_act", "") < (x.get("when") or "")[:19]:
                    del vius[iid]
                    baixes.add(iid)
                continue
            if nom(x) != "entry":
                continue
            d = entrada(x, canal)
            dates.append(d["act"])
            info["expedients"] += 1
            iid = d["id"]
            if vius.get(iid, {}).get("_act", "") >= d["act"] or tancats.get(iid, "") >= d["act"]:
                continue  # ja en tenim una versió més nova
            it = fer_item(d)
            if it and d.get("estat") == "PUB":
                vius[iid] = dict(it, _act=d["act"])
                baixes.discard(iid)
            else:
                if vius.pop(iid, None):
                    baixes.add(iid)
                if it:
                    tancats[iid] = d["act"]
        if cap:
            caps += 1
            if dates:
                fins[canal] = max(dates)
        if seg and dates and min(dates) > stop:
            # les novetats de tots els canals van abans que els trams antics
            trams.insert(sum(1 for t in trams if t[1] in CANALS.values()), [canal, seg, stop])
    if not caps:
        raise RuntimeError("; ".join(info["errors"]) or "sense resposta")
    info["segons"] = round(time.time() - inici_t)
    vell = (avui - timedelta(days=60)).isoformat()
    nou = {"fins": fins, "tancats": {k: v for k, v in tancats.items() if v >= vell},
           "trams": [t for t in trams + pendents if t[1] != CANALS[t[0]]]}
    info["trams_pendents"] = nou["trams"]
    return list(vius.values()), nou, baixes, info
