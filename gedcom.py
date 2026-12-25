"""Fonctions communes : lecture d'un fichier GEDCOM, mise en forme des individus, ligne de commande."""
import argparse
import re
import sys
import unicodedata
from collections import deque
from datetime import date, timedelta
from pathlib import Path

PROJET = Path(__file__).resolve().parent
SORTIES = PROJET / "sorties"

# Noms complets, sans accents ; toute abréviation d'au moins 3 lettres est reconnue.
MONTHS = {
    "JANUARY": "01", "FEBRUARY": "02", "MARCH": "03", "APRIL": "04",
    "MAY": "05", "JUNE": "06", "JULY": "07", "AUGUST": "08",
    "SEPTEMBER": "09", "OCTOBER": "10", "NOVEMBER": "11", "DECEMBER": "12",
    "JANVIER": "01", "FEVRIER": "02", "MARS": "03", "AVRIL": "04",
    "MAI": "05", "JUIN": "06", "JUILLET": "07", "AOUT": "08",
    "SEPTEMBRE": "09", "OCTOBRE": "10", "NOVEMBRE": "11", "DECEMBRE": "12",
}


def sans_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def month_number(word: str) -> str:
    """Numéro du mois ("01" à "12"), ou "" si le mot est inconnu ou ambigu."""
    w = sans_accents(word).upper().rstrip(".")
    found = {num for full, num in MONTHS.items() if len(w) >= 3 and full.startswith(w)}
    return found.pop() if len(found) == 1 else ""


# Calendrier républicain : douze mois de 30 jours, puis les jours complémentaires
REPUBLICAN_MONTHS = {  # code GEDCOM : abréviation affichée
    "VEND": "vend.", "BRUM": "brum.", "FRIM": "frim.", "NIVO": "niv.", "PLUV": "pluv.", "VENT": "vent.",
    "GERM": "germ.", "FLOR": "flor.", "PRAI": "prair.", "MESS": "mess.", "THER": "therm.", "FRUC": "fruct.",
    "COMP": "compl.",
}
REPUBLICAN_LEAP_YEARS = (3, 7, 11)  # années de 366 jours


def fmt_republican(text: str) -> str:
    """Convertit une date républicaine (« 15 MESS 11 ») en « 04/07/1803 (15 mess. an 11) » ; "" si elle est invalide.

    Sans jour ou sans mois, donne l'intervalle correspondant : a..b.
    """
    m = re.match(r"^(?:(?:(\d{1,2})\s+)?([^\W\d_]+)\.?\s+)?(\d{1,2})$", text.strip())
    if not m or not 1 <= int(m.group(3)) <= 14:
        return ""
    year = int(m.group(3))
    leap = year in REPUBLICAN_LEAP_YEARS
    start = date(1792, 9, 22) + timedelta(365 * (year - 1) + sum(y < year for y in REPUBLICAN_LEAP_YEARS))
    if not m.group(2):
        return f"{start.year}..{start.year + 1} (an {year})"
    word = sans_accents(m.group(2)).upper()[:4]
    if word not in REPUBLICAN_MONTHS:
        return ""
    month = list(REPUBLICAN_MONTHS).index(word)
    original = f"{REPUBLICAN_MONTHS[word]} an {year}"
    length = 30 if month < 12 else 5 + leap
    first = start + timedelta(30 * month)
    if m.group(1):
        day = int(m.group(1))
        return f"{first + timedelta(day - 1):%d/%m/%Y} ({day} {original})" if 1 <= day <= length else ""
    last = first + timedelta(length - 1)
    begin, end = f"{first:%m/%Y}", f"{last:%m/%Y}"
    return (begin if begin == end else f"{begin}..{end}") + f" ({original})"


def fmt_date(raw: str) -> str:
    """Convertit une date GEDCOM en format compact : jj/mm/aaaa, mm/aaaa ou aaaa.

    Une date du calendrier républicain est convertie en date grégorienne, l'originale suit entre parenthèses.
    ~ environ, < avant, > après, a..b entre deux dates, a-b période.
    Une date non reconnue est rendue telle quelle.
    """
    s = " ".join((raw or "").split())
    if not s:
        return ""
    m = re.match(r"^\((.*)\)$", s)
    if m:
        return m.group(1).strip()
    m = re.match(r"^INT\s+(.+?)\s*(?:\(.*\))?$", s, re.I)
    if m:
        return "~" + fmt_date(m.group(1))
    m = re.match(r"^BET\s+(.+?)\s+AND\s+(.+)$", s, re.I)
    if m:
        return f"{fmt_date(m.group(1))}..{fmt_date(m.group(2))}"
    m = re.match(r"^FROM\s+(.+?)\s+TO\s+(.+)$", s, re.I)
    if m:
        return f"{fmt_date(m.group(1))}-{fmt_date(m.group(2))}"
    m = re.match(r"^FROM\s+(.+)$", s, re.I)
    if m:
        return fmt_date(m.group(1)) + "-"
    m = re.match(r"^TO\s+(.+)$", s, re.I)
    if m:
        return "-" + fmt_date(m.group(1))
    m = re.match(r"^(ABT|EST|CAL|BEF|AFT)\s+(.+)$", s, re.I)
    if m:
        prefix = {"BEF": "<", "AFT": ">"}.get(m.group(1).upper(), "~")
        return prefix + fmt_date(m.group(2))
    m = re.match(r"^@#D(GREGORIAN|JULIAN)@\s*(.+)$", s, re.I)
    if m:
        return fmt_date(m.group(2)) + (" (jul.)" if m.group(1).upper() == "JULIAN" else "")
    m = re.match(r"^(?:@#DFRENCH R@|FRENCH_R\b)\s*(.+)$", s, re.I)
    if m:
        return fmt_republican(m.group(1)) or m.group(1)
    m = re.match(r"^(?:(?:(\d{1,2})\s+)?([^\W\d_]+\.?)\s+)?(\d{3,4})$", s)
    if m:
        day, month, year = m.groups()
        if not month:
            return year
        num = month_number(month)
        if num:
            return (f"{day.zfill(2)}/" if day else "") + f"{num}/{year}"
    return s


def birth_key(ind: dict) -> tuple:
    """Clé de tri par date de naissance (format de fmt_date) ; les dates inconnues passent en dernier."""
    birt = ind.get("BIRT", "")
    m = re.search(r"(?:(?:(\d{2})/)?(\d{2})/)?(\d{3,4})", birt)
    if not m:
        return (1, 0, 0, 0)
    day, month, year = (int(v or 0) for v in m.groups())
    if not month:  # « avant 1820 » passe avant toutes les dates de 1820, « après 1820 » après
        month = {"<": -1, ">": 13}.get(birt[0], 0)
    return (0, year, month, day)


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
    """Lit un fichier GEDCOM et retourne (individuals, families).

    Si un nom ou un événement est donné plusieurs fois, le premier renseigné est gardé : la norme place le préféré
    en tête.
    """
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
                        "SEX": "",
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
                        if individuals[cur]["nom"] not in ("", "?"):
                            continue
                        prenoms, nom = parse_gedcom_name(val)
                        individuals[cur]["prenoms"] = prenoms
                        individuals[cur]["nom"] = nom
                        individuals[cur]["name"] = f"{prenoms} {nom}".strip() or nom or xref
                    elif tag == "FAMC":
                        individuals[cur]["famc"].append(val)
                    elif tag == "FAMS":
                        individuals[cur]["fams"].append(val)
                    elif tag == "SEX":
                        individuals[cur]["SEX"] = val[:1].upper()
                    elif tag in ("BIRT", "DEAT"):
                        ev = tag
                elif rec == "FAM":
                    if tag in ("HUSB", "WIFE", "CHIL"):
                        families[cur][tag].append(val)
                    elif tag == "MARR":
                        ev = "MARR"
            elif lvl == 2 and cur and tag == "DATE" and ev:
                record = individuals[cur] if rec == "INDI" else families[cur]
                record[ev] = record[ev] or fmt_date(val)
    return individuals, families


def collect_subgraph(
    root_id: str, individuals: dict, families: dict, max_dist: int = 2, relation: str = "deux", fratrie: bool = True,
):
    """Collecte les individus et familles atteignables jusqu'à max_dist via BFS.

    relation : "ascendante" (parents, grands-parents…), "descendante" (enfants, petits-enfants… et leurs
    conjoints) ou "deux".
    fratrie : ajoute les frères et sœurs avec leurs conjoints et descendants. En ascendante, ceux de la personne
    et de ses ancêtres (oncles, cousins…) ; en descendante, ceux de la personne (neveux, petits-neveux…) ;
    avec "deux", toute la parenté est parcourue sans restriction.
    """
    def neighbors(pid, way):
        """Voisins (individu, écart de génération, sens du parcours à partir de lui).

        Sens : "tout", "racine", "haut" (ancêtre), "bas" (descendant) ou "fin" (conjoint, non suivi).
        """
        everything = way == "tout"
        up = everything or way == "haut" or (way == "racine" and relation != "descendante")
        down = everything or way == "bas" or (way == "racine" and relation != "ascendante")
        siblings = everything or (fratrie and way in ("racine", "haut"))
        adj = []
        for fid in individuals[pid]["famc"]:
            fam = families.get(fid, {})
            if up:
                adj += [(p, -1, "tout" if everything else "haut") for p in fam.get("HUSB", []) + fam.get("WIFE", [])]
            if siblings:
                adj += [(p, 0, "tout" if everything else "bas") for p in fam.get("CHIL", [])]
        for fid in individuals[pid]["fams"] if down else []:
            fam = families.get(fid, {})
            adj += [(p, 0, "tout" if everything else "fin") for p in fam.get("HUSB", []) + fam.get("WIFE", [])]
            adj += [(p, 1, "tout" if everything else "bas") for p in fam.get("CHIL", [])]
        return [link for link in adj if link[0] != pid and link[0] in individuals]

    start = "tout" if relation == "deux" and fratrie else "racine"
    distances = {root_id: 0}
    generations = {root_id: 0}
    # Une personne peut être atteinte dans plusieurs sens (mariage entre parents) : chacun est suivi une fois
    seen = {(root_id, start)}
    queue = deque([(root_id, start, 0)])

    while queue:
        cur, way, d = queue.popleft()
        if d >= max_dist:
            continue
        for nxt, delta_g, nxt_way in neighbors(cur, way):
            if nxt not in distances:
                distances[nxt] = d + 1
                generations[nxt] = generations[cur] + delta_g
            if (nxt, nxt_way) not in seen:
                seen.add((nxt, nxt_way))
                queue.append((nxt, nxt_way, d + 1))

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


def men_first(people: list, individuals: dict) -> list:
    """Les hommes d'abord, puis les sexes inconnus, puis les femmes ; garde l'ordre donné à égalité."""
    return sorted(people, key=lambda p: {"M": 0, "F": 2}.get(individuals.get(p, {}).get("SEX"), 1))


def ancestors_of(root_id: str, active_fams: dict) -> set:
    """Ancêtres affichés d'une personne."""
    parents_of = {}
    for fam in active_fams.values():
        for c in fam["children"]:
            parents_of.setdefault(c, []).extend(fam["parents"])
    found, todo = set(), [root_id]
    while todo:
        for p in parents_of.get(todo.pop(), []):
            if p not in found:
                found.add(p)
                todo.append(p)
    return found


def find_implexes(root_id: str, active_fams: dict) -> tuple:
    """Ancêtres affichés auxquels la personne remonte par plusieurs lignées.

    Retourne ({ancêtre: nombre de lignées}, convergences) ; les convergences sont ceux où des lignées se rejoignent,
    par deux enfants différents. Leurs propres ancêtres ont aussi plusieurs lignées, sans être des convergences.
    """
    line = ancestors_of(root_id, active_fams) | {root_id}
    parents_of = {pid: set() for pid in line}
    children_of = {pid: set() for pid in line}
    for fam in active_fams.values():
        for c in line.intersection(fam["children"]):
            for p in fam["parents"]:
                parents_of[c].add(p)
                children_of[p].add(c)

    # Une personne n'est traitée qu'après tous ses enfants ; une boucle dans les données est donc laissée de côté
    counts = {pid: 0 for pid in line}
    counts[root_id] = 1
    waiting = {pid: len(kids) for pid, kids in children_of.items()}
    todo = [root_id] if not waiting[root_id] else []
    done = set()
    while todo:
        cur = todo.pop()
        done.add(cur)
        for p in parents_of[cur]:
            counts[p] += counts[cur]
            waiting[p] -= 1
            if not waiting[p]:
                todo.append(p)
    several = {pid: counts[pid] for pid in done if counts[pid] > 1}
    return several, {pid for pid in several if len(children_of[pid]) > 1}


# ---------------------------------------------------------------------------
# Ligne de commande
# ---------------------------------------------------------------------------
def distance_valide(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = -1
    if value < 0:
        raise argparse.ArgumentTypeError(f"« {text} » n'est pas un nombre entier positif")
    return value


def ask(question: str, default: str, convert=str):
    """Pose une question à l'écran jusqu'à une réponse valable ; Entrée choisit la valeur par défaut.

    convert transforme la réponse et signale une erreur par ArgumentTypeError ou LookupError.
    Sans clavier (script lancé par un autre programme), la valeur par défaut est prise directement.
    """
    if not sys.stdin or not sys.stdin.isatty():
        return convert(default)
    while True:
        try:
            answer = input(f"{question} [{default}] : ").strip()
        except EOFError:  # plus rien à lire : sous Windows, NUL se présente comme un clavier
            print()
            return convert(default)
        except KeyboardInterrupt:
            sys.exit("\nAbandon.")
        try:
            return convert(answer or default)
        except (argparse.ArgumentTypeError, LookupError) as err:
            print(err.args[0])


def argument_parser(description: str, fichier: str, personne: str, distance: int | None = None, demander: bool = False):
    """Options communes ; --distance n'est proposé que si une valeur par défaut est donnée.

    demander : --personne et --distance restent vides (None) s'ils sont absents de la commande. load_from_args
    demande alors la personne à l'écran ; la distance est à demander par le script (défaut : distance_defaut).
    """
    parser = argparse.ArgumentParser(description=description)
    parser.set_defaults(personne_defaut=personne, distance_defaut=distance)
    parser.add_argument("--fichier", default=str(PROJET / fichier), help=f"fichier GEDCOM (par défaut : {fichier})")
    parser.add_argument(
        "--personne", default=None if demander else personne,
        help=f"identifiant (I12) ou nom (\"Jean Dupont\") de la personne de départ (par défaut : {personne.strip('@')})",
    )
    if distance is not None:
        parser.add_argument(
            "--distance", type=distance_valide, default=None if demander else distance,
            help=f"nombre maximal de liens depuis la personne (par défaut : {distance})",
        )
    return parser


def find_person(query: str, individuals: dict) -> str:
    """Retourne l'identifiant de la personne demandée ; LookupError explique pourquoi elle n'est pas trouvée."""
    wanted = query.strip().strip("@").upper()
    for pid in individuals:
        if pid.strip("@").upper() == wanted:
            return pid

    def words(text):
        return re.findall(r"\w+", sans_accents(text).lower())

    searched = words(query)
    names = {pid: words(ind["name"]) for pid, ind in individuals.items()}
    found = [pid for pid, name in names.items() if searched and all(w in name for w in searched)]
    if not found:  # à défaut de mots entiers, accepte des morceaux de mots
        found = [pid for pid, name in names.items() if searched and all(any(w in n for n in name) for w in searched)]
    if not found:
        raise LookupError(f"Personne introuvable : {query}")
    if len(found) > 1:
        lines = [f"Plusieurs personnes correspondent à « {query} ». Indiquez un identifiant :"]
        for pid in found[:30]:
            lines.append(f"  {pid.strip('@'):<8} " + " ".join(txt for txt, _ in person_lines(individuals[pid])))
        if len(found) > 30:
            lines.append(f"  … et {len(found) - 30} autres ; précisez le nom.")
        raise LookupError("\n".join(lines))
    return found[0]


def load_from_args(args):
    """Lit le fichier demandé et retourne (individuals, families, identifiant de la personne)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    path = Path(args.fichier)
    if not path.is_file():
        path = PROJET / args.fichier
    if not path.is_file():
        sys.exit(f"Fichier introuvable : {args.fichier}")
    individuals, families = parse_gedcom(str(path))
    if not individuals:
        sys.exit(f"Aucun individu trouvé dans {path.name} : est-ce bien un fichier GEDCOM ?")
    try:
        if args.personne is None:
            root_id = ask(
                "Personne de départ, nom ou identifiant", args.personne_defaut.strip("@"),
                lambda answer: find_person(answer, individuals),
            )
        else:
            root_id = find_person(args.personne, individuals)
    except LookupError as err:
        sys.exit(err.args[0])
    print(f"Personne de départ : {individuals[root_id]['name']} ({root_id.strip('@')})")
    SORTIES.mkdir(exist_ok=True)
    return individuals, families, root_id
