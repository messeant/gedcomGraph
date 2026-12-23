import re
import shutil
import subprocess
from html import escape, unescape
from pathlib import Path

from gedcom import PROJET, SORTIES, argument_parser, collect_subgraph, load_from_args, person_lines
from page_html import HOVER_SCRIPT, HOVER_STYLE, build_page

GRAPHVIZ_TIMEOUT = 300  # secondes
SVG_SCALE = 1.5  # agrandissement dans la page web (les textes du .dot font 7,5 pt)


def safe_id(xref: str) -> str:
    """Transforme un identifiant GEDCOM @I1@ en identifiant DOT/Mermaid sûr."""
    return re.sub(r"[^A-Za-z0-9_]", "_", xref).strip("_") or "node"


def esc_dot(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def esc_mermaid(text: str) -> str:
    return text.replace('"', "'").replace("<", "&lt;").replace(">", "&gt;")


def render_dot(root_id: str, individuals: dict, distances: dict, generations: dict, active_fams: dict) -> str:
    """Génère un graphe Graphviz DOT compact optimisé pour limiter les croisements :
    - remincross, mclimit, nslimit, splines=polyline, concentrate=true
    - clusters invisibles par couple + pastille d'union juste en dessous des parents
    - poids forts sur les liaisons parents <-> union
    """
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
        "    rankdir=TB,",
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

    # Déclaration des individus regroupés par génération
    for g in sorted_gens:
        out.append(f"  // Génération {g:+d}")
        out.append("  { rank=same;")
        for pid in sorted(gen_layers[g], key=lambda x: (distances[x], individuals[x]["name"])):
            sid = safe_id(pid)
            d = distances[pid]
            label = "\\n".join(esc_dot(line) for line, _ in person_lines(individuals[pid]))
            if d == 0:
                fill, fc, col, pw = "#0f172a", "#ffffff", "#0f172a", "2"
            elif d == 1:
                fill, fc, col, pw = "#1d4ed8", "#ffffff", "#1e3a8a", "1.4"
            else:
                fill, fc, col, pw = "#ffffff", "#0f172a", "#475569", "1"
            out.append(
                f'    {sid} [label="{label}", fillcolor="{fill}", fontcolor="{fc}", color="{col}", penwidth={pw}];'
            )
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
                    f'fillcolor="#dc2626", fontcolor="#ffffff", color="#991b1b", fontsize=6.2, '
                    f'margin="0.03,0.01", height=0.16, width=0.28];'
                )
            out.append("  }")
        out.append("")

    # Clusters invisibles par couple/union pour garder chaque famille groupée
    # et liaisons parents -> union (poids fort) -> enfants
    for idx, (fid, fam) in enumerate(active_fams.items()):
        ufid = f"U_{safe_id(fid)}"
        ps = fam["parents"]
        link_color = fam_palette[idx % len(fam_palette)]

        if len(ps) >= 2:
            out.append(f"  subgraph cluster_U_{safe_id(fid)} {{")
            out.append('    style="invis"; margin=2;')
            for p in ps:
                out.append(f"    {safe_id(p)};")
            out.append(f"    {ufid};")
            out.append("  }")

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


def render_mermaid(root_id: str, individuals: dict, distances: dict, generations: dict, active_fams: dict) -> str:
    """Génère un diagramme Mermaid (flowchart TD) avec pastilles d'union et classes de style."""
    gen_layers = {}
    for pid, g in generations.items():
        gen_layers.setdefault(g, []).append(pid)

    out = [
        "flowchart TD",
        "  classDef root fill:#0f172a,stroke:#0f172a,color:#ffffff,stroke-width:2px;",
        "  classDef near fill:#1d4ed8,stroke:#1e3a8a,color:#ffffff,stroke-width:1.4px;",
        "  classDef other fill:#ffffff,stroke:#475569,color:#0f172a,stroke-width:1px;",
        "  classDef union fill:#dc2626,stroke:#991b1b,color:#ffffff,stroke-width:1px;",
        "",
    ]

    for g in sorted(gen_layers.keys()):
        g_name = f"G{g:+d}".replace("+", "p").replace("-", "m")
        out.append(f'  subgraph {g_name}["Génération {g:+d}"]')
        out.append("    direction LR")
        for pid in sorted(gen_layers[g], key=lambda x: (distances[x], individuals[x]["name"])):
            sid = safe_id(pid)
            d = distances[pid]
            label = "<br/>".join(esc_mermaid(line) for line, _ in person_lines(individuals[pid]))
            cls = "root" if d == 0 else ("near" if d == 1 else "other")
            out.append(f'    {sid}["{label}"]:::{cls}')
        out.append("  end")
        out.append("")

    for fid, fam in active_fams.items():
        ufid = f"U_{safe_id(fid)}"
        marr = fam["MARR"]
        ulabel = f"&amp;{esc_mermaid(marr)}" if marr else "&amp;"
        out.append(f'  {ufid}(["{ulabel}"]):::union')
        for p in fam["parents"]:
            out.append(f"  {safe_id(p)} --- {ufid}")
        for c in fam["children"]:
            out.append(f"  {ufid} --> {safe_id(c)}")
        out.append("")

    return "\n".join(out)


def find_dot():
    """Graphviz du projet en priorité, sinon celui installé sur l'ordinateur."""
    local = sorted(PROJET.glob("Graphviz-*/bin/dot.exe"))
    return str(local[-1]) if local else shutil.which("dot")


def render_graphviz(dot_path: Path, targets: list) -> tuple:
    """Crée les fichiers demandés (.svg, .pdf) en un seul calcul ; retourne (fichiers créés, problèmes).

    Un ancien fichier n'est remplacé que si le nouveau est complet.
    """
    exe = find_dot()
    if not exe:
        return [], ["Graphviz est introuvable."]
    temps = {target: target.with_suffix(".tmp" + target.suffix) for target in targets}
    command = [exe, str(dot_path)]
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


def render_svg_page(svg: str, root_id: str, individuals: dict, distances: dict, active_fams: dict, max_dist: int) -> str:
    """Intègre le SVG de Graphviz dans une page web, avec recherche et surbrillance des liens."""
    people = {safe_id(pid): pid for pid in distances}
    unions = {f"U_{safe_id(fid)}": fid for fid in active_fams}
    fams_of = {pid: [] for pid in distances}
    for fid, fam in active_fams.items():
        for pid in fam["parents"] + fam["children"]:
            fams_of[pid].append(fid)

    def annotate(m):
        """Remplace le <title> technique de Graphviz par les attributs qu'attend la page."""
        kind, title = m.group(1), unescape(m.group(2))
        if kind == "edge":
            fid = next((unions[end] for end in title.split("->") if end in unions), "")
            return f'<g class="rel-line" data-fam="{escape(fid)}">'
        if title in unions:
            return f'<g class="union-badge" data-fam="{escape(unions[title])}" style="cursor:pointer">'
        pid = people[title]
        root_attr = " data-racine" if pid == root_id else ""
        return (
            f'<g class="node" data-nom="{escape(individuals[pid]["name"])}" '
            f'data-fams="{escape(",".join(fams_of[pid]))}"{root_attr} style="cursor:pointer">'
        )

    size = re.search(r'viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)"', svg)
    width, height = (float(v) * SVG_SCALE for v in size.groups())
    content = svg[svg.index(">", size.end()) + 1:svg.rindex("</svg>")]
    content = re.sub(r'<g id="[^"]*" class="(node|edge)">\s*<title>(.*?)</title>', annotate, content)
    content = re.sub(r"<title>.*?</title>|<!--.*?-->", "", content, flags=re.S)

    name = individuals[root_id]["name"]
    info = (
        f"<strong>{escape(name)}</strong> — Dist. max : {max_dist} | Individus : {len(distances)} | "
        "<em>Survolez une fiche ou une union pour isoler ses liens</em>"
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

    parser = argument_parser("Graphe des relations d'une personne (DOT, Mermaid, SVG, page web et PDF).", GED_PATH, ROOT_ID, MAX_DIST)
    parser.add_argument("--sans-pdf", action="store_true", help="ne pas créer le PDF")
    args = parser.parse_args()
    ind, fam, root_id = load_from_args(args)
    graph = collect_subgraph(root_id, ind, fam, max_dist=args.distance)

    out_dot = SORTIES / "arbre_relations.dot"
    out_mmd = SORTIES / "arbre_relations.mmd"
    out_pdf = SORTIES / "arbre_relations.pdf"
    out_dot.write_text(render_dot(root_id, ind, *graph), encoding="utf-8")
    out_mmd.write_text(render_mermaid(root_id, ind, *graph), encoding="utf-8")
    print(f"Fichiers générés :\n  {out_dot}\n  {out_mmd}")

    out_svg = SORTIES / "arbre_relations.svg"
    out_html = SORTIES / "arbre_relations_graphviz.html"
    print("Calcul du graphe par Graphviz…", flush=True)
    created, problems = render_graphviz(out_dot, [out_svg] if args.sans_pdf else [out_svg, out_pdf])
    if out_svg in created:
        page = render_svg_page(out_svg.read_text(encoding="utf-8"), root_id, ind, graph[0], graph[2], args.distance)
        out_html.write_text(page, encoding="utf-8")
        created.append(out_html)
    for path in created:
        print(f"  {path}")
    for problem in problems:
        print(f"Attention : {problem}")
