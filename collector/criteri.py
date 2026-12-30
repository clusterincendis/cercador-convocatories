"""Criteri d'entrada al cercador: compta QUÈ es contracta, no QUI ho contracta.

Una convocatòria només hi entra si es pot dir per què. La funció motiu() retorna aquesta explicació, que la pàgina mostra
a cada fitxa, o una cadena buida si no hi ha prou base. Per ordre:
  1. El títol parla de seguretat contra incendis. No compten els noms d'organismes: «sal per al Consorci de Bombers» no hi entra.
  2. És material propi d'extinció (autobombes, equips de respiració, escumogen...).
  3. El codi CPV principal és del sector.
  4. Un lot, o l'objecte d'un servei o subministrament, és de contra incendis.
  5. És un manteniment, una reforma o un projecte d'edificis que declara un codi CPV d'instal·lacions contra incendis.
Els incendis forestals no hi entren, tampoc els plans municipals de prevenció (PPI).
Les llistes de paraules i codis són a config.json.
"""
import json, re, unicodedata
from pathlib import Path

CFG = json.loads((Path(__file__).parent / "config.json").read_text(encoding="utf-8"))


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def troba(llista, t):
    """Primera expressió de la llista que surt al text, al començament d'una paraula (sencera si és curta)."""
    for k in llista:
        if re.search(r"(?<![a-z0-9])" + re.escape(k) + (r"(?![a-z0-9])" if len(k) <= 4 else ""), t):
            return k
    return ""


C = CFG["criteri"]
TITOL, FORA = [norm(k) for k in CFG["paraules_clau"]], [norm(k) for k in CFG["exclusions"]]
FORA_SI_NO, EQUIP, LOT = [norm(k) for k in CFG["exclusions_si_no_incendis"]], [norm(k) for k in C["equip_extincio"]], [norm(k) for k in C["lots"]]

# noms d'organismes: preposició + tipus d'organisme + fins a «bombers» o «incendis», sense passar per cap feina ni producte
PREP = r"(?:para (?:el|la|los|las|[ao]s?)|d'|dels?|de les|de la|de los|de las|de|als?|a la|para|per als?|per a la|per|pels?|do|da|dos|das|ao|du|des|en el|en la)"
ORG = (r"(?:servei|servicio|servizo|servico|service|consorci|consorcio|direccio|direccion|dispositiu|dispositivo|departament|departamento|cos|cuerpo|"
       r"parc|parque|area|jefatura|unitat|unidad|agencia|brigada|associacao|personal|profesionales|sala|regidoria|concejalia)s?")
FEINA = r"(?!manten|instal|sistem|revisi|inspec|subministr|suministr|equip|protecc(?!io\w* civil)|analisi|\bplan?\b|autoprotec)"
ORGANISME = re.compile(rf"\b{PREP}\s*{ORG}\b(?:{FEINA}[^.;()]){{0,100}}?(?:\bbomb(?:er|eir)\w*|\w*incendi\w*|\bdgpeis\b)"
                       r"(?:,? ?(?:forestal\w*|(?:i|y|e|et) (?:salvament\w*|secours|forestal\w*|analogos)))*")
SIGLES = re.compile(r"\bdgpeis\b|\bspeis\b|s\.p\.e\.i\.s\.?|\bsdis\b|services? departementa\w* d'incendie(?: et de secours)?|"
                    r"(?:direccio\w* general de )?prevencio\w*,? extincio\w* d(?:'|e )incendi\w* [iy] salvament\w*")
EDIFICI = re.compile(r"manten|mainten|manuten|conserv|reform|adequa|adecua|rehabilit|instal|\bobr[ae]s?\b|millora|mejora|auditor|projecte|proyecto|legalit|legaliz")
OBRA = re.compile(r"\bobr[ae]s?\b|execuci|ejecuci|remodel|edifica|construcci|urbanit|urbaniz")
# incendis forestals: fora de l'abast del cercador, també els plans municipals de prevenció (PPI)
FORESTAL = re.compile(r"\bfl?orest\w*|\bwildfires?\b|\bfranjas? (?:perimetral|de proteccio)\w*|\bfranges\b|\bhabitat\b|\bsilvicol\w*|\bppp\b|\bppi\b|\bplan?e?s? municipal\w* de prevencio\w*|"
                      r"punt\w* d(?:'|e )(?:aigua|agua)|infraestructur\w* de (?:prevencio|defensa)\w* (?:d'|de |contra )(?:los )?incendi")
INSTALLACIO = re.compile(r"\bpci\b|\bextint(?:or|eur)|\bextincteur|(?<!franja de )(?<!franjas de )(?:proteccio\w*|sistem\w*|instal\S*) contra ?incendi\w*(?! forest)")
# un pla d'autoprotecció d'un edifici o recinte sí que hi entra, encara que el títol digui «forestal»
AUTOPROTECCIO = re.compile(r"autoprotec")
INCENDI_FORESTAL = re.compile(r"(?:incendi|foc|fuego|fogo)\w* fl?orest")
CATALEG = re.compile(r"sistema dinamic|homologaci|acord marc|acuerdo marco")


def sense_organismes(text):
    return SIGLES.sub(" ", ORGANISME.sub(" ", norm(text)))


def forestal(text):
    t = norm(text)
    return bool(FORESTAL.search(t)) and not INSTALLACIO.search(t) and not (AUTOPROTECCIO.search(t) and not INCENDI_FORESTAL.search(t))


def exclosa(tit):
    t = norm(tit)
    if troba(FORA, t) or forestal(sense_organismes(tit)):
        return True
    # les assegurances només hi entren si cobreixen incendis
    return bool(troba(FORA_SI_NO, t)) and not re.search(r"(asseguran|segur|polis|poliz)\w*\W+(\w+\W+){0,3}?incendi", sense_organismes(t))


def fragment(textos, llista=LOT):
    """Primer lot o frase que parla de contra incendis, tal com surt a l'anunci."""
    for s in re.split(r"[|;\n\"]|\\n|\. ", str(textos or "")):
        if troba(llista, sense_organismes(s)) and not forestal(s):
            return re.sub(r"^\w[).]\s*", "", re.sub(r"\s+", " ", s).strip(" -,."))[:160]
    return ""


def del_sector(cpv, llista):
    return next((c for c in cpv if any(c.startswith(p) for p in llista)), "")


def motiu(tit, cpvs=(), lots="", objecte=""):
    """Per què la convocatòria és del sector, o cadena buida. El primer CPV és el principal."""
    if exclosa(tit):
        return ""
    t, cpvs = norm(tit), list(dict.fromkeys(cpvs))
    k = troba(TITOL, sense_organismes(tit))
    if k:
        return "El títol parla de seguretat contra incendis"
    # ERA (equip de respiració autònoma) només en majúscules i en context: en minúscules és una paraula corrent
    if troba(EQUIP, t) or (re.search(r"\bERA\b", tit) and re.search(r"dgpeis|bomber|respira", t)):
        return "Material propi d'extinció d'incendis"
    c = del_sector(cpvs[:1], CFG["cpv_sector"])
    if c:
        return f"Codi CPV principal {c}"
    if not (CATALEG.search(t) and not EDIFICI.search(t.replace("materiales de mantenimiento", ""))):
        f = fragment(lots) if EDIFICI.search(t) else ""
        if not f and not OBRA.search(t):
            f = fragment(objecte)
        if f:
            return f"Inclou: {f}"
    c = del_sector(cpvs, C["cpv_edificis"])
    if c and len(cpvs) <= 15 and EDIFICI.search(t) and not re.search(r"vigilan", t):
        return f"Inclou el codi CPV {c}"
    return ""
