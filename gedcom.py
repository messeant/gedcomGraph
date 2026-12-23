"""Fonctions communes : lecture d'un fichier GEDCOM et mise en forme des individus."""
import re
from collections import deque

MONTHS = {
    "JAN": "01", "FEB": "02", "MAR": "03", "APR": "04",
    "MAY": "05", "JUN": "06", "JUL": "07", "AUG": "08",
    "SEP": "09", "OCT": "10", "NOV": "11", "DEC": "12",
    "JANV": "01", "FEVR": "02", "MARS": "03", "AVR": "04",
    "MAI": "05", "JUIN": "06", "JUIL": "07", "AOUT": "08",
    "SEPT": "09", "OCTO": "10", "NOV": "11", "DECE": "12",
}


def fmt_date(raw: str) -> str:
    """Convertit une date GEDCOM en format compact jj/mm/aaaa."""
    s = " ".join((raw or "").strip().split())
    if not s:
        return ""
    m = re.match(r"^(BET)\s+(.+?)\s+(AND)\s+(.+)$", s, re.I)
    if m:
        return f"{fmt_date(m.group(2))}..{fmt_date(m.group(4))}"
    m = re.match(r"^(ABT|EST|CAL|BEF|AFT)\s+(.+)$", s, re.I)
    if m:
        prefix = {"ABT": "~", "EST": "~", "CAL": "~", "BEF": "<", "AFT": ">"}[m.group(1).upper()]
        return prefix + fmt_date(m.group(2))
    m = re.match(r"^(\d{1,2})\s+([A-ZÉÛ]+)\s+(\d{4})$", s.upper())
    if m:
        return f"{m.group(1).zfill(2)}/{MONTHS.get(m.group(2)[:4], '??')}/{m.group(3)}"
    m = re.match(r"^([A-ZÉÛ]+)\s+(\d{4})$", s.upper())
    if m:
        return f"??/{MONTHS.get(m.group(1)[:4], '??')}/{m.group(2)}"
    m = re.match(r"^(\d{4})$", s)
    if m:
        return f"../../{m.group(1)}"
    return s


def parse_gedcom_name(raw_name: str):
    """Retourne (prenoms, nom_majuscule) à partir d'une balise NAME GEDCOM."""
    s = (raw_name or "").strip()
    m = re.search(r"/([^/]+)/", s)
    if m:
        nom = m.group(1).strip().upper()
        prenoms = re.sub(r"/[^/]+/", " ", s).strip()
        prenoms = " ".join(prenoms.split())
        return prenoms, nom
    parts = [p for p in s.replace("/", "").split() if p]
    if len(parts) >= 2:
        return " ".join(parts[:-1]), parts[-1].upper()
    if len(parts) == 1:
        return "", parts[0].upper()
    return "", "?"


def person_lines(ind: dict):
    """Construit les lignes (texte, rôle) d'un individu, uniquement si l'information existe.

    Rôles : "prenoms", "nom", "birt", "deat".
    """
    lines = []
    prenoms = ind.get("prenoms", "")
    nom = ind.get("nom", "")
    birt = ind.get("BIRT", "")
    deat = ind.get("DEAT", "")

    if prenoms:
        lines.append((prenoms, "prenoms"))
    if nom:
        lines.append((nom, "nom"))
    if not lines:
        lines.append((ind.get("name", "?"), "nom"))
    if birt:
        lines.append((f"° {birt}", "birt"))
    if deat:
        lines.append((f"† {deat}", "deat"))
    return lines


def parse_gedcom(path: str):
    """Lit un fichier GEDCOM et retourne (individuals, families)."""
    individuals, families = {}, {}
    cur = rec = ev = None
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            m = re.match(r"^(\d+)\s+(?:(@[^@]+@)\s+)?(\S+)(?:\s+(.*))?$", raw.strip())
            if not m:
                continue
            lvl, xref, tag, val = int(m.group(1)), m.group(2), m.group(3), (m.group(4) or "").strip()
            if lvl == 0:
                ev = None
                if tag == "INDI" and xref:
                    cur, rec = xref, "INDI"
                    individuals[cur] = {
                        "name": xref,
                        "prenoms": "",
                        "nom": "",
                        "famc": [],
                        "fams": [],
                        "BIRT": "",
                        "DEAT": "",
                    }
                elif tag == "FAM" and xref:
                    cur, rec = xref, "FAM"
                    families[cur] = {"HUSB": [], "WIFE": [], "CHIL": [], "MARR": ""}
                else:
                    cur = rec = None
            elif lvl == 1 and cur:
                ev = None
                if rec == "INDI":
                    if tag == "NAME":
                        prenoms, nom = parse_gedcom_name(val)
                        individuals[cur]["prenoms"] = prenoms
                        individuals[cur]["nom"] = nom
                        individuals[cur]["name"] = f"{prenoms} {nom}".strip() or nom or xref
                    elif tag == "FAMC":
                        individuals[cur]["famc"].append(val)
                    elif tag == "FAMS":
                        individuals[cur]["fams"].append(val)
                    elif tag in ("BIRT", "DEAT"):
                        ev = tag
                elif rec == "FAM":
                    if tag in ("HUSB", "WIFE", "CHIL"):
                        families[cur][tag].append(val)
                    elif tag == "MARR":
                        ev = "MARR"
            elif lvl == 2 and cur and tag == "DATE" and ev:
                if rec == "INDI":
                    individuals[cur][ev] = fmt_date(val)
                elif rec == "FAM":
                    families[cur][ev] = fmt_date(val)
    return individuals, families


def collect_subgraph(root_id: str, individuals: dict, families: dict, max_dist: int = 2):
    """Collecte les individus et familles atteignables jusqu'à max_dist via BFS."""
    def neighbors(pid):
        p = individuals.get(pid, {})
        adj = []
        for fid in p.get("famc", []):
            fam = families.get(fid, {})
            for par in fam.get("HUSB", []) + fam.get("WIFE", []):
                if par != pid:
                    adj.append((par, -1, fid))
            for sib in fam.get("CHIL", []):
                if sib != pid:
                    adj.append((sib, 0, fid))
        for fid in p.get("fams", []):
            fam = families.get(fid, {})
            for sp in fam.get("HUSB", []) + fam.get("WIFE", []):
                if sp != pid:
                    adj.append((sp, 0, fid))
            for ch in fam.get("CHIL", []):
                if ch != pid:
                    adj.append((ch, 1, fid))
        return adj

    distances = {root_id: 0}
    generations = {root_id: 0}
    queue = deque([root_id])

    while queue:
        cur = queue.popleft()
        d = distances[cur]
        if d >= max_dist:
            continue
        for nxt, delta_g, _ in neighbors(cur):
            if nxt not in individuals:
                continue
            if nxt not in distances:
                distances[nxt] = d + 1
                generations[nxt] = generations[cur] + delta_g
                queue.append(nxt)

    active_fams = {}
    for fid, fam in families.items():
        parents = [p for p in fam.get("HUSB", []) + fam.get("WIFE", []) if p in distances]
        children = [c for c in fam.get("CHIL", []) if c in distances]
        if len(parents) >= 2 or (parents and children) or len(children) >= 2:
            active_fams[fid] = {
                "parents": parents,
                "children": children,
                "MARR": fam.get("MARR", ""),
            }

    return distances, generations, active_fams
