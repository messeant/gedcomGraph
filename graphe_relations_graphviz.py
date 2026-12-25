import argparse
import re
import shutil
import subprocess
from html import escape, unescape
from pathlib import Path

from gedcom import (
    PROJET, SORTIES, argument_parser, ask, collect_subgraph, distance_valide, find_implexes, load_from_args, men_first,
    person_lines,
)
from implexes import IMPLEXE_COLOR, IMPLEXE_TEXT, implexe_attributes, implexe_info
from page_html import HOVER_SCRIPT, HOVER_STYLE, build_page

GRAPHVIZ_TIMEOUT = 300  # secondes
SVG_SCALE = 1.5  # agrandissement dans la page web (les textes du .dot font 7,5 pt)

PAGE_SIZES = {"a4": (595.28, 841.89), "a3": (841.89, 1190.55)}  # largeur et hauteur en points
PAGE_MARGIN = 28  # points, environ 1 cm
RANKDIR = {"haut-bas": "TB", "gauche-droite": "LR"}
RELATIONS = {"1": "deux", "2": "ascendante", "3": "descendante"}  # réponses à la question posée à l'écran
RELATION_LABELS = {  # (relation, avec la fratrie) : texte affiché dans la page web
    ("deux", True): "Toute la parenté",
    ("deux", False): "Ascendants et descendants, sans la fratrie",
    ("ascendante", True): "Ascendants, avec oncles, tantes et cousins",
    ("ascendante", False): "Ascendants, sans la fratrie",
    ("descendante", True): "Descendants, avec frères, sœurs et neveux",
    ("descendante", False): "Descendants, sans la fratrie",
}
SEX_COLORS = {"M": "#60a5fa", "F": "#f472b6"}  # bordure des fiches ; gris si le sexe est inconnu

# Fond des fiches selon la distance à la personne de départ ; blanc au-delà
DIST_COLORS = {0: "#d1d5db", 1: "#bfdbfe", 2: "#bbf7d0", 3: "#fef3c7"}  # gris clair, bleu pastel, vert pastel, crème
UNION_FILL, UNION_BORDER, UNION_TEXT = "#fecaca", "#f87171", "#7f1d1d"  # rouge pastel


def safe_id(xref: str) -> str:
    """Transforme un identifiant GEDCOM @I1@ en identifiant DOT sûr."""
    return re.sub(r"[^A-Za-z0-9_]", "_", xref).strip("_") or "node"


def gen_id(g: int) -> str:
    """Identifiant DOT du libellé d'une génération ; le préfixe évite toute confusion avec une personne."""
    return f"GEN_{g:+d}".replace("+", "p").replace("-", "m")


def esc_dot(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def relation_valide(text: str) -> str:
    """Accepte le numéro ou le nom d'une relation, même abrégé (« asc », « desc »)."""
    answer = text.strip().lower()
    for number, name in RELATIONS.items():
        if answer and (answer == number or name.startswith(answer)):
            return name
    raise argparse.ArgumentTypeError(f"« {text} » : répondez 1, 2 ou 3")


def oui_non(text: str) -> str:
    answer = text.strip().lower()
    for name in ("oui", "non"):
        if answer and name.startswith(answer):
            return name
    raise argparse.ArgumentTypeError(f"« {text} » : répondez oui ou non")


def cut_people(individuals: dict, families: dict, distances: dict, further: dict) -> set:
    """Personnes affichées dont un proche n'apparaîtrait qu'avec un lien de plus.

    further : distances obtenues avec une distance maximale augmentée de 1.
    """
    cut = set()
    for pid in distances:
        for fid in individuals[pid]["famc"] + individuals[pid]["fams"]:
            fam = families.get(fid, {})
            members = fam.get("HUSB", []) + fam.get("WIFE", []) + fam.get("CHIL", [])
            if any(m in further and m not in distances for m in members):
                cut.add(pid)
    return cut


def men_left_families(root_id: str, individuals: dict, active_fams: dict) -> dict:
    """Familles avec l'homme en premier parent ; celles des ancêtres d'abord, la branche de l'homme avant l'autre."""
    fams = {fid: {**fam, "parents": men_first(fam["parents"], individuals)} for fid, fam in active_fams.items()}
    origin = {c: fid for fid, fam in fams.items() for c in fam["children"]}
    ordered, todo = {}, [root_id]
    while todo:
        fid = origin.get(todo.pop())
        if fid is not None and fid not in ordered:
            ordered[fid] = fams[fid]
            todo += reversed(fams[fid]["parents"])
    return {**ordered, **fams}


def couple_cluster(fid: str, fam: dict) -> list:
    """Groupe invisible qui garde un couple et son union côte à côte ; vide s'il n'y a qu'un parent."""
    if len(fam["parents"]) < 2:
        return []
    members = " ".join(f"{safe_id(p)};" for p in fam["parents"])
    return [f'  subgraph cluster_U_{safe_id(fid)} {{ style="invis"; margin=2; {members} U_{safe_id(fid)}; }}']


def html_label(ind: dict, date_color: str, is_cut: bool, count: int = 1, converges: bool = False) -> str:
    """Libellé HTML de Graphviz : prénoms, nom en gras, dates plus petites, « … » si la famille continue.

    count : nombre de lignées, écrit « ×2 » s'il y en a plusieurs. converges : cadre orange dans la fiche, dont la
    bordure garde ainsi la couleur du sexe.
    """
    out = []
    for txt, role in person_lines(ind):
        txt = escape(txt, quote=False)
        if role == "nom":
            txt = f"<b>{txt}</b>"
        elif role in ("birt", "deat"):
            txt = f'<font point-size="6.5" color="{date_color}">{txt}</font>'
        out.append(txt)
    if is_cut:
        out.append(f'<font color="{date_color}">…</font>')
    if count > 1:
        out.append(f'<font color="{IMPLEXE_TEXT}"><b>×{count}</b></font>')
    text = "<br/>".join(out)
    if converges:
        text = (
            f'<table border="2" color="{IMPLEXE_COLOR}" style="rounded" cellborder="0" cellspacing="0" '
            f'cellpadding="3"><tr><td>{text}</td></tr></table>'
        )
    return f"<{text}>"


def render_dot(
    root_id: str, individuals: dict, distances: dict, generations: dict, active_fams: dict,
    cut: set = frozenset(), rankdir: str = "TB", men_left: bool = False,
) -> str:
    """Génère un graphe Graphviz DOT compact optimisé pour limiter les croisements :
    - remincross, mclimit, nslimit, splines=polyline, concentrate=true
    - clusters invisibles par couple + pastille d'union juste en dessous des parents
    - poids forts sur les liaisons parents <-> union

    men_left : demande l'homme à gauche (en haut si rankdir vaut LR) ; Graphviz ne le respecte pas toujours.
    """
    if men_left:
        active_fams = men_left_families(root_id, individuals, active_fams)
        if rankdir == "LR":  # Graphviz range alors de bas en haut
            active_fams = {fid: {**fam, "parents": fam["parents"][::-1]} for fid, fam in active_fams.items()}
    gen_layers = {}
    for pid, g in generations.items():
        gen_layers.setdefault(g, []).append(pid)

    sorted_gens = sorted(gen_layers.keys())

    # Associe chaque union au niveau de génération de ses parents (max des parents)
    unions_by_gen = {}
    for fid, fam in active_fams.items():
        ps = fam["parents"]
        if ps:
            ug = max(generations[p] for p in ps if p in generations)
            unions_by_gen.setdefault(ug, []).append(fid)

    out = [
        "digraph ArbreGenealogique {",
        "  graph [",
        f"    rankdir={rankdir},",
        "    splines=polyline,",
        "    nodesep=0.16,",
        "    ranksep=0.24,",
        "    pad=0.08,",
        "    newrank=true,",
        "    remincross=true,",
        "    mclimit=100,",
        "    nslimit=100,",
        "    concentrate=true,",
        '    fontname="Helvetica",',
        '    bgcolor="#f8fafc"',
        "  ];",
        '  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=7.5, margin="0.05,0.03", height=0.22];',
        "  edge [arrowsize=0.45, minlen=1];",
        "",
    ]

    fam_palette = ["#475569", "#0f766e", "#7c3aed", "#b45309", "#1d4ed8", "#be123c"]

    if men_left:  # liens invisibles, sans effet si leur poids est nul ou s'ils sont déclarés après les fiches
        for fam in active_fams.values():
            for left, right in zip(fam["parents"], fam["parents"][1:]):
                out.append(f"  {safe_id(left)} -> {safe_id(right)} [style=invis, weight=1];")
        out.append("")

    several, convergences = find_implexes(root_id, active_fams)

    # Déclaration des individus regroupés par génération
    for g in sorted_gens:
        out.append(f"  // Génération {g:+d}")
        out.append("  { rank=same;")
        out.append(
            f'    {gen_id(g)} [label="Gén. {g:+d}", shape=plaintext, style="", fontcolor="#475569", fontsize=8];'
        )
        for pid in sorted(gen_layers[g], key=lambda x: (distances[x], individuals[x]["name"])):
            sid = safe_id(pid)
            d = distances[pid]
            fill = DIST_COLORS.get(d, "#ffffff")
            label = html_label(individuals[pid], "#475569", pid in cut, several.get(pid, 1), pid in convergences)
            border = SEX_COLORS.get(individuals[pid].get("SEX"), "#94a3b8")
            out.append(f'    {sid} [label={label}, fillcolor="{fill}", fontcolor="#0f172a", color="{border}", penwidth=1.6];')
            # Lien invisible : garde le libellé avant toutes les fiches de sa génération
            out.append(f"    {gen_id(g)} -> {sid} [style=invis, weight=0];")
        out.append("  }")

        # Sous-rang dédié aux pastilles d'union juste en dessous des parents
        u_list = unions_by_gen.get(g, [])
        if u_list:
            out.append("  { rank=same;")
            for fid in u_list:
                ufid = f"U_{safe_id(fid)}"
                marr = active_fams[fid]["MARR"]
                ulabel = f"&{marr}" if marr else "&"
                out.append(
                    f'    {ufid} [label="{esc_dot(ulabel)}", shape=box, style="rounded,filled", '
                    f'fillcolor="{UNION_FILL}", fontcolor="{UNION_TEXT}", color="{UNION_BORDER}", fontsize=6.2, '
                    f'margin="0.03,0.01", height=0.16, width=0.28];'
                )
            out.append("  }")
        out.append("")

    # Aligne les libellés de génération entre eux
    for g, following in zip(sorted_gens, sorted_gens[1:]):
        out.append(f"  {gen_id(g)} -> {gen_id(following)} [style=invis, weight=100];")
    out.append("")

    # Clusters invisibles par couple/union pour garder chaque famille groupée
    # et liaisons parents -> union (poids fort) -> enfants
    for idx, (fid, fam) in enumerate(active_fams.items()):
        ufid = f"U_{safe_id(fid)}"
        ps = fam["parents"]
        link_color = fam_palette[idx % len(fam_palette)]

        out += couple_cluster(fid, fam)
        if not ps:  # frères et sœurs dont les parents ne sont pas affichés
            out.append(
                f'  {ufid} [label="fratrie", fillcolor="{UNION_FILL}", fontcolor="{UNION_TEXT}", '
                f'color="{UNION_BORDER}", fontsize=6.2, margin="0.03,0.01", height=0.16, width=0.28];'
            )

        for p in ps:
            out.append(
                f'  {safe_id(p)} -> {ufid} [dir=none, color="#dc2626", penwidth=1.2, weight=10, minlen=1];'
            )
        for c in fam["children"]:
            out.append(
                f'  {ufid} -> {safe_id(c)} [color="{link_color}", penwidth=1.0, weight=2, minlen=1];'
            )
        out.append("")

    out.append("}")
    return "\n".join(out)


def find_dot():
    """Graphviz du projet en priorité, sinon celui installé sur l'ordinateur."""
    local = sorted(PROJET.glob("Graphviz-*/bin/dot.exe"))
    return str(local[-1]) if local else shutil.which("dot")


def svg_size(svg: str) -> tuple:
    """Largeur et hauteur, en points, d'un SVG de Graphviz."""
    size = re.search(r'viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)"', svg)
    return float(size.group(1)), float(size.group(2))


def page_options(paper: str, width: float, height: float) -> tuple:
    """Options Graphviz qui centrent le dessin sur une page, en portrait ou en paysage selon sa forme."""
    page_w, page_h = sorted(PAGE_SIZES[paper], reverse=width > height)
    zoom = min(1, (page_w - 2 * PAGE_MARGIN) / width, (page_h - 2 * PAGE_MARGIN) / height)
    # margin=0 : sinon Graphviz ajoute sa propre marge et la page dépasse le format
    return "-Gmargin=0", f"-Gviewport={page_w:.2f},{page_h:.2f},{zoom:.4f}"


def render_graphviz(dot_path: Path, targets: list, options: tuple = ()) -> tuple:
    """Crée les fichiers demandés (.svg, .pdf) en un seul calcul ; retourne (fichiers créés, problèmes).

    Un ancien fichier n'est remplacé que si le nouveau est complet.
    """
    exe = find_dot()
    if not exe:
        return [], ["Graphviz est introuvable."]
    temps = {target: target.with_suffix(".tmp" + target.suffix) for target in targets}
    command = [exe, *options, str(dot_path)]
    for target, tmp in temps.items():
        command += ["-T" + target.suffix[1:], "-o", str(tmp)]
    created, problems = [], []
    try:
        res = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=GRAPHVIZ_TIMEOUT
        )
        if res.returncode != 0:
            return [], [f"Graphviz a échoué : {res.stderr.strip()[:500] or f'code {res.returncode}'}"]
        for target, tmp in temps.items():
            if not tmp.is_file() or tmp.stat().st_size == 0:
                problems.append(f"{target.name} n'a pas été produit par Graphviz.")
                continue
            try:
                tmp.replace(target)
                created.append(target)
            except PermissionError:
                problems.append(f"{target.name} est inaccessible ; fermez-le s'il est ouvert, puis relancez.")
    except subprocess.TimeoutExpired:
        problems.append(f"Graphviz a dépassé {GRAPHVIZ_TIMEOUT} secondes ; essayez une --distance plus petite.")
    except OSError as err:
        problems.append(f"Erreur : {err}")
    finally:
        for tmp in temps.values():
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return created, problems


def render_svg_page(
    svg: str, root_id: str, individuals: dict, distances: dict, active_fams: dict, max_dist: int,
    kind: str,
) -> str:
    """Intègre le SVG de Graphviz dans une page web, avec recherche et surbrillance des liens."""
    people = {safe_id(pid): pid for pid in distances}
    unions = {f"U_{safe_id(fid)}": fid for fid in active_fams}
    fams_of = {pid: [] for pid in distances}
    for fid, fam in active_fams.items():
        for pid in fam["parents"] + fam["children"]:
            fams_of[pid].append(fid)

    attributes = implexe_attributes(root_id, active_fams)

    def annotate(m):
        """Remplace le <title> technique de Graphviz par les attributs qu'attend la page."""
        kind, title = m.group(1), unescape(m.group(2))
        if kind == "edge":
            ends = title.split("->")
            fid = next((unions[end] for end in ends if end in unions), "")
            pid = next((people[end] for end in ends if end in people), "")
            return f'<g class="rel-line" data-fam="{escape(fid)}" data-pids="{escape(pid)}">'
        if title in unions:
            return f'<g class="union-badge" data-fam="{escape(unions[title])}" style="cursor:pointer">'
        if title not in people:  # libellé de génération
            return "<g>"
        pid = people[title]
        root_attr = " data-racine" if pid == root_id else ""
        return (
            f'<g class="node" data-pid="{escape(pid)}" data-nom="{escape(individuals[pid]["name"])}" '
            f'data-fams="{escape(",".join(fams_of[pid]))}"{root_attr}{attributes.get(pid, "")} style="cursor:pointer">'
        )

    width, height = (v * SVG_SCALE for v in svg_size(svg))
    content = svg[svg.index(">", svg.index("<svg")) + 1:svg.rindex("</svg>")]
    content = re.sub(r'<g id="[^"]*" class="(node|edge)">\s*<title>(.*?)</title>', annotate, content)
    content = re.sub(r"<title>.*?</title>|<!--.*?-->", "", content, flags=re.S)
    # En "style", le cadre des implexes reste orange quand la fiche est sur un chemin affiché au clic
    content = content.replace(f'stroke="{IMPLEXE_COLOR}"', f'style="stroke:{IMPLEXE_COLOR}"')

    name = individuals[root_id]["name"]
    info = (
        f"<strong>{escape(name)}</strong> — {kind} | Dist. max : {max_dist} | Individus : {len(distances)} | "
        "Bordure bleue : homme, rose : femme | … : famille non affichée | "
        f"{implexe_info(root_id, active_fams)} | "
        "<em>Survolez une fiche ou une union pour isoler ses liens, "
        "cliquez sur une fiche pour voir son plus court chemin</em>"
    )
    return build_page(
        f"Graphe des relations — {name} (distance {max_dist})",
        f'<g transform="scale({SVG_SCALE})">{content}</g>', width, height, info,
        background="#f8fafc", extra_style=HOVER_STYLE, extra_script=HOVER_SCRIPT,
    )


if __name__ == "__main__":
    # Réglages par défaut, modifiables aussi en ligne de commande (voir --help)
    GED_PATH = "arbre.ged"
    ROOT_ID = "@I75@"
    MAX_DIST = 3

    parser = argument_parser(
        "Graphe des relations d'une personne (DOT, SVG, page web et PDF). "
        "La personne, la relation, la fratrie et la distance sont demandées à l'écran si elles sont absentes.",
        GED_PATH, ROOT_ID, MAX_DIST, demander=True,
    )
    parser.add_argument(
        "--relation", choices=list(RELATIONS.values()),
        help="ascendante : parents, grands-parents… ; descendante : enfants, petits-enfants… et leurs conjoints ; "
        "deux : les deux à la fois (par défaut : deux)",
    )
    parser.add_argument(
        "--fratrie", choices=["oui", "non"],
        help="ajouter les frères et sœurs avec leur descendance : oncles, tantes et cousins en ascendante, "
        "neveux et nièces en descendante, toute la parenté avec deux (par défaut : oui)",
    )
    parser.add_argument(
        "--orientation", choices=list(RANKDIR), default="haut-bas",
        help="sens des générations ; gauche-droite est plus facile à imprimer pour un grand graphe (par défaut : haut-bas)",
    )
    parser.add_argument(
        "--format", choices=list(PAGE_SIZES), help="ajuster le PDF à une page de ce format (par défaut : taille libre)"
    )
    parser.add_argument("--sans-pdf", action="store_true", help="ne pas créer le PDF")
    args = parser.parse_args()
    ind, fam, root_id = load_from_args(args)
    relation = args.relation or ask("Relations : 1 = les deux, 2 = ascendante, 3 = descendante", "1", relation_valide)
    fratrie = (args.fratrie or ask("Avec la fratrie (oncles, cousins, neveux…), oui ou non", "oui", oui_non)) == "oui"
    distance = args.distance
    if distance is None:
        distance = ask("Distance maximale, en nombre de liens", str(args.distance_defaut), distance_valide)
    graph = collect_subgraph(root_id, ind, fam, distance, relation, fratrie)
    further = collect_subgraph(root_id, ind, fam, distance + 1, relation, fratrie)[0]
    view = {"cut": cut_people(ind, fam, graph[0], further), "rankdir": RANKDIR[args.orientation]}
    view["men_left"] = relation == "ascendante"

    out_dot = SORTIES / "arbre_relations.dot"
    out_pdf = SORTIES / "arbre_relations.pdf"
    out_svg = SORTIES / "arbre_relations.svg"
    out_html = SORTIES / "arbre_relations_graphviz.html"
    out_dot.write_text(render_dot(root_id, ind, *graph, **view), encoding="utf-8")
    print(f"Fichiers générés :\n  {out_dot}")

    print("Calcul du graphe par Graphviz…", flush=True)
    # Un PDF à la taille d'une page demande un second calcul, pour ne pas réduire le SVG
    paged_pdf = args.format and not args.sans_pdf
    created, problems = render_graphviz(out_dot, [out_svg] if args.sans_pdf or paged_pdf else [out_svg, out_pdf])
    if out_svg in created:
        svg = out_svg.read_text(encoding="utf-8")
        page = render_svg_page(svg, root_id, ind, graph[0], graph[2], distance, RELATION_LABELS[relation, fratrie])
        out_html.write_text(page, encoding="utf-8")
        created.append(out_html)
        if paged_pdf:
            more, issues = render_graphviz(out_dot, [out_pdf], page_options(args.format, *svg_size(svg)))
            created += more
            problems += issues
    for path in created:
        print(f"  {path}")
    for problem in problems:
        print(f"Attention : {problem}")
