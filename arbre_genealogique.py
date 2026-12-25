"""Arbre des descendants, des ascendants ou des deux, en deux pages HTML : horizontale et verticale."""
import argparse
import textwrap
from html import escape

from gedcom import SORTIES, argument_parser, ask, distance_valide, load_from_args, men_first, person_lines
from page_html import build_page


def individual_lines(ind: dict, max_chars: int = 16, prefix: str = ""):
    """Lignes (texte, rôle) d'un individu ; prénoms et nom sont coupés entre deux mots si trop longs."""
    lines = []
    for txt, role in person_lines(ind):
        if role in ("prenoms", "nom"):
            wrapped = textwrap.wrap(txt, max_chars, break_long_words=False, break_on_hyphens=False)
            lines.extend((part, prefix + role) for part in wrapped)
        else:
            lines.append((txt, "dates"))
    return lines


def build_node(
    pid: str, individuals: dict, families: dict, seen: set, max_chars: int = 16, max_dist: int | None = None
):
    """Construit l'arbre des descendants ; max_dist limite le nombre de générations (None : toutes)."""
    p = individuals.get(pid, {"name": pid, "fams": [], "BIRT": "", "DEAT": ""})
    # (texte, rôle: "prenoms" | "nom" | "dates" | "union" | "spouse_prenoms" | "spouse_nom")
    lines = individual_lines(p, max_chars)
    people = [(0, len(lines), p["name"])]  # (première ligne, fin, nom) de chaque individu de la case

    children_nodes = []
    hidden = False  # vrai si des enfants existent au-delà de la distance demandée
    if pid not in seen:
        next_seen = seen | {pid}
        multi = len(p.get("fams", [])) > 1
        for idx, fid in enumerate(p.get("fams", []), start=1):
            fam = families.get(fid, {})
            spouses = [s for s in fam.get("HUSB", []) + fam.get("WIFE", []) if s != pid]
            prefix = f"{idx}&" if multi else "&"
            marr_date = fam.get("MARR", "")
            marr_tag = f"{prefix}{marr_date}" if marr_date else prefix

            if spouses:
                for sp_idx, sp_id in enumerate(spouses):
                    sp = individuals.get(sp_id, {"name": sp_id, "BIRT": "", "DEAT": ""})
                    tag = marr_tag if sp_idx == 0 else prefix
                    lines.append((tag, "union"))
                    start = len(lines)
                    lines.extend(individual_lines(sp, max_chars, prefix="spouse_"))
                    people.append((start, len(lines), sp["name"]))
            elif marr_date:
                lines.append((marr_tag, "union"))

            if max_dist == 0:
                hidden = hidden or bool(fam.get("CHIL"))
                continue
            next_dist = None if max_dist is None else max_dist - 1
            for cid in fam.get("CHIL", []):
                children_nodes.append(build_node(cid, individuals, families, next_seen, max_chars, next_dist))
    if hidden:
        lines.append(("…", "dates"))

    node_w = max_chars * 6.5 + 10
    line_h = 13
    node_h = len(lines) * line_h + 6
    return {"lines": lines, "people": people, "children": children_nodes, "hidden": hidden, "w": node_w, "h": node_h}


def unknown_parent_node(max_chars: int = 16) -> dict:
    """Case « ? » d'un parent absent du fichier ; sans "people", elle n'est ni comptée ni trouvée par la recherche."""
    return {
        "pid": None, "lines": [("?", "dates")], "people": [], "children": [], "hidden": False, "marriage": None,
        "w": max_chars * 6.5 + 10, "h": 13 + 6,
    }


def build_ancestor_node(
    pid: str, individuals: dict, families: dict, seen: set, max_chars: int = 16, max_dist: int | None = None
):
    """Construit l'arbre des ascendants : les "children" d'une case sont ici le père et la mère, dans cet ordre.

    Si un seul des deux est dans le fichier, une case « ? » tient la place de l'autre.
    "marriage" est la date d'union de ces parents ("" si elle est inconnue, None s'il n'y a pas d'union à montrer).
    """
    p = individuals.get(pid, {"name": pid, "BIRT": "", "DEAT": ""})
    fam = next((families[f] for f in p.get("famc", []) if f in families), {})
    parents = men_first(fam.get("HUSB", []) + fam.get("WIFE", []), individuals) if pid not in seen else []
    hidden = max_dist == 0 and bool(parents)

    lines = [("…", "dates")] if hidden else []
    start = len(lines)
    lines.extend(individual_lines(p, max_chars))
    people = [(start, len(lines), p["name"])]

    parent_nodes = []
    marriage = None
    if not hidden:
        next_dist = None if max_dist is None else max_dist - 1
        for parent in parents:
            parent_nodes.append(build_ancestor_node(parent, individuals, families, seen | {pid}, max_chars, next_dist))
        if len(parents) == 1:
            sex = individuals.get(parents[0], {}).get("SEX")
            is_father = sex == "M" or (sex != "F" and parents[0] in fam.get("HUSB", []))
            parent_nodes.insert(1 if is_father else 0, unknown_parent_node(max_chars))
        if parents:
            marriage = fam.get("MARR", "")
    return {
        "pid": pid, "lines": lines, "people": people, "children": parent_nodes, "hidden": hidden, "marriage": marriage,
        "w": max_chars * 6.5 + 10, "h": len(lines) * 13 + 6,
    }


def mark_implexes(root: dict) -> tuple:
    """Écrit « ×2 », « ×3 »… sous les ancêtres répétés dans l'arbre des ascendants, un par lignée.

    Ceux où des lignées se rejoignent (par des enfants différents) reçoivent aussi "cadre", une couleur commune à
    toutes les répétitions du couple. Retourne (nombre d'ancêtres répétés, nombre de ceux qui ont un cadre).
    """
    places, children_of = {}, {}  # individu : ses cases ; individu : ses enfants dans l'arbre
    todo = [root]
    while todo:
        node = todo.pop()
        places.setdefault(node["pid"], []).append(node)
        for parent in node["children"]:
            children_of.setdefault(parent["pid"], set()).add(node["pid"])
        todo += reversed(node["children"])

    repeated = {pid: nodes for pid, nodes in places.items() if pid and len(nodes) > 1}
    framed = [pid for pid in repeated if len(children_of.get(pid, ())) > 1]
    colors = {}  # un couple a les mêmes enfants, donc la même couleur
    for pid in framed:
        colors.setdefault(frozenset(children_of[pid]), FRAME_COLORS[len(colors) % len(FRAME_COLORS)])
    for pid, nodes in repeated.items():
        for node in nodes:
            start, end, name = node["people"][0]
            node["lines"].insert(end, (f"×{len(nodes)}", "implexe"))
            node["people"][0] = (start, end + 1, name)
            node["h"] += 13
            if pid in framed:
                node["cadre"] = colors[frozenset(children_of[pid])]
    return len(repeated), len(framed)


def with_union_lines(node: dict, union: str | None = None) -> dict:
    """Copie de l'arbre des ascendants avec la date d'union des parents écrite sous le premier des deux."""
    lines = node["lines"] + ([(f"&{union}", "union")] if union is not None else [])
    parents = [with_union_lines(k, node["marriage"] if i == 0 else None) for i, k in enumerate(node["children"])]
    return {**node, "lines": lines, "children": parents}


def without_person(node: dict) -> dict:
    """Racine des ascendants vidée de sa personne, déjà écrite par l'arbre des descendants ; garde « … »."""
    lines = node["lines"][:node["people"][0][0]]
    return {**node, "lines": lines, "people": [], "w": 0, "h": len(lines) * 13 + 6 if lines else 0}


PALETTE = {
    "prenoms": ("#111827", "400"),
    "nom": ("#111827", "700"),
    "dates": ("#4b5563", "400"),
    "union": ("#0f766e", "600"),
    "spouse_prenoms": ("#1e3a8a", "400"),
    "spouse_nom": ("#1e3a8a", "700"),
    "implexe": ("#c2410c", "700"),
}
FRAME_COLORS = ["#ea580c", "#2563eb", "#c026d3", "#0891b2", "#7c3aed", "#65a30d"]  # un couple commun, une couleur


def draw_texts(node: dict, x: float, first_y: float, line_h: float, font_size: float, anchor: str, is_root: bool) -> str:
    """Textes d'une case ; les lignes de chaque individu forment un groupe repérable par la recherche."""
    starts = {start: name for start, _, name in node["people"]}
    ends = {end for _, end, _ in node["people"]}
    out = []
    for i, (txt, role) in enumerate(node["lines"]):
        if i in starts:
            root_attr = " data-racine" if is_root and i == node["people"][0][0] else ""
            out.append(f'<g class="node" data-nom="{escape(starts[i])}"{root_attr}>')
            if node.get("cadre"):
                own = node["lines"][i:node["people"][0][1]]
                w = max(text_width(t, r, font_size) for t, r in own)
                left = x - w * {"start": 0, "middle": 0.5, "end": 1}[anchor]
                out.append(
                    f'<rect x="{left - 2:.1f}" y="{first_y + i * line_h - font_size - 0.5:.1f}" width="{w + 4:.1f}" '
                    f'height="{(len(own) - 1) * line_h + font_size + 3.5:.1f}" rx="4" fill="{node["cadre"]}" '
                    f'fill-opacity="0.1" stroke="{node["cadre"]}" stroke-width="1.6"/>'
                )
        color, weight = PALETTE.get(role, ("#374151", "400"))
        if role == "implexe":
            color = node.get("cadre", color)
        if role in ("prenoms", "nom") and not node["children"] and not node["hidden"]:
            color = "#1d4ed8"
        out.append(
            f'<text x="{x}" y="{first_y + i * line_h}" text-anchor="{anchor}" font-size="{font_size}" '
            f'font-family="system-ui, sans-serif" fill="{color}" font-weight="{weight}">{escape(txt)}</text>'
        )
        if i + 1 in ends:
            out.append("</g>")
    return "".join(out)


def tree_page(
    up: dict | None, down: dict | None, kind: str, shapes: list, width: float, height: float, implexes: tuple = (0, 0)
) -> str:
    def count(node):
        return len(node["people"]) + sum(count(k) for k in node["children"]) if node else 0

    if up and down:
        title, detail = "Arbre d'ascendants et de descendants", "conjoints des descendants compris"
    elif up:
        title, detail = "Arbre d'ascendants", "personne de départ comprise"
    else:
        title, detail = "Arbre de descendants", "conjoints compris"
    name = (down or up)["people"][0][2]
    info = f"<strong>{escape(name)}</strong> — {count(up) + count(down)} individus, {detail}"
    if up:
        repeated, framed = implexes
        info += " | Implexes : " + (
            f"{repeated} ancêtres répétés (×2, ×3… : nombre de lignées), dont {framed} où des lignées se rejoignent "
            "(cadre, de même couleur pour un même couple)" if repeated else "aucun affiché"
        )
    return build_page(f"{title} {kind} — {name}", "".join(shapes), width, height, info)


# ---------------------------------------------------------------------------
# Rendu 1 : Arbre horizontal (déployé en largeur, de haut en bas)
# ---------------------------------------------------------------------------
def text_width(txt: str, role: str, font_size: float = 9.5) -> float:
    """Largeur approximative (en px) d'un texte, légèrement surestimée."""
    total = 0.0
    for c in txt:
        if c in " .,:;'|!ijlI/-()°":
            total += 0.36
        elif c in "mwMW@&":
            total += 0.95
        elif c.isupper():
            total += 0.70
        else:
            total += 0.58
    bold = 1.06 if role.endswith("nom") or role == "union" else 1.0
    return total * font_size * bold


def union_label(node: dict) -> str:
    """Date d'union des parents, à écrire sur le trait qui les relie ("" si elle est inconnue)."""
    return f"&{node['marriage']}" if node.get("marriage") else ""


def align_generations(root: dict) -> None:
    """Donne à chaque case "row_h", la hauteur de la plus haute case de sa génération, pour aligner les traits."""
    row = [root]
    while row:
        row_h = max(node["h"] for node in row)
        for node in row:
            node["row_h"] = row_h
        row = [k for node in row for k in node["children"]]


def layout_tree(node: dict, gap_x: int = 6, gap_y: int = 32):
    """Place les enfants au plus près les uns des autres en emboîtant les branches.

    Chaque enfant reçoit "dx", son décalage horizontal par rapport à son parent. align_generations doit être passé avant.
    Retourne les zones occupées (x0, x1, y0, y1), relatives au centre haut du nœud.
    """
    half = max((text_width(t, r) for t, r in node["lines"]), default=0) / 2
    h = node["row_h"]
    zones = [(-half, half, 0, h)]
    kids = node["children"]
    if not kids:
        return zones

    label = union_label(node)
    label_w = text_width(label, "union")
    placed, centers = [], []
    for i, k in enumerate(kids):
        k_zones = layout_tree(k, gap_x, gap_y)
        # Plus petit décalage qui évite tout chevauchement avec les branches déjà placées
        shift = max(
            (px1 + gap_x - x0
             for x0, _, y0, y1 in k_zones
             for _, px1, py0, py1 in placed
             if y0 < py1 and py0 < y1),
            default=0,
        )
        if label and i == 1:  # la date doit tenir entre les traits des deux parents
            shift = max(shift, centers[0] + label_w + 8)
        centers.append(shift)
        placed.extend((x0 + shift, x1 + shift, y0, y1) for x0, x1, y0, y1 in k_zones)

    # Parent centré entre son premier et son dernier enfant
    mid = (centers[0] + centers[-1]) / 2
    for k, c in zip(kids, centers):
        k["dx"] = c - mid
    zones.append((centers[0] - mid, centers[-1] - mid, h, h + gap_y))  # traits de liaison
    if label and len(kids) == 1:
        zones.append((0, label_w + 4, h, h + gap_y))  # date à droite du trait
    top = h + gap_y
    zones.extend((x0 - mid, x1 - mid, y0 + top, y1 + top) for x0, x1, y0, y1 in placed)
    return zones


def render_svg(
    up: dict | None, down: dict | None, gap_x: int = 6, gap_y: int = 32, implexes: tuple = (0, 0)
) -> str:
    """Arbre déployé en largeur : ascendants (up) au-dessus de la personne de départ, descendants (down) au-dessous.

    Avec les deux, la personne est écrite par down et up doit être passé par without_person.
    """
    for half in (up, down):
        if half:
            align_generations(half)
    up_zones = layout_tree(up, gap_x, gap_y) if up else []
    down_zones = layout_tree(down, gap_x, gap_y) if down else []
    min_x = min(z[0] for z in up_zones + down_zones)
    max_x = max(z[1] for z in up_zones + down_zones)
    width = max_x - min_x + 28
    up_h = max((z[3] for z in up_zones), default=0)
    down_h = max((z[3] for z in down_zones), default=0)
    base = up_h + 20 if up else 14  # bas des ascendants, haut des descendants
    height = base + down_h + (20 if down else 14)
    main_root = down or up
    shapes = []

    def draw_half(root_node, ascending):
        def flip(y):
            return base - y if ascending else base + y

        def draw(node, cx, y):
            top = flip(y + node["h"]) if ascending else flip(y)
            shapes.append(draw_texts(node, cx, top + 11, 13, 9.5, "middle", node is main_root))
            kids = node["children"]
            if not kids:
                return
            bottom = y + node["h"]  # le trait part du texte, jusqu'au niveau commun à la génération
            mid_y = y + node["row_h"] + gap_y / 2
            shapes.append(f'<line x1="{cx}" y1="{flip(bottom)}" x2="{cx}" y2="{flip(mid_y)}" stroke="#64748b" stroke-width="1"/>')

            centers = []
            for k in kids:
                k_cx = cx + k["dx"]
                centers.append(k_cx)
                shapes.append(
                    f'<line x1="{k_cx}" y1="{flip(mid_y)}" x2="{k_cx}" y2="{flip(mid_y + gap_y/2)}" stroke="#64748b" stroke-width="1"/>'
                )
                draw(k, k_cx, mid_y + gap_y / 2)
            if len(centers) > 1:
                shapes.append(
                    f'<line x1="{centers[0]}" y1="{flip(mid_y)}" x2="{centers[-1]}" y2="{flip(mid_y)}" stroke="#64748b" stroke-width="1"/>'
                )
            label = union_label(node)
            if label:  # au milieu, juste au-dessus du trait horizontal ; à droite du trait s'il n'y a qu'un parent
                color, weight = PALETTE["union"]
                x, anchor = (cx + 4, "start") if len(kids) == 1 else ((centers[0] + centers[-1]) / 2, "middle")
                shapes.append(
                    f'<text x="{x}" y="{flip(mid_y) - 3}" text-anchor="{anchor}" font-size="9.5" '
                    f'font-family="system-ui, sans-serif" fill="{color}" font-weight="{weight}">{escape(label)}</text>'
                )

        draw(root_node, 14 - min_x, 0)

    if up:
        draw_half(up, True)
    if down:
        draw_half(down, False)
    return tree_page(up, down, "horizontal", shapes, width, height, implexes)


# ---------------------------------------------------------------------------
# Rendu 2 : Version verticale compacte (parent centré sur ses descendants)
# ---------------------------------------------------------------------------
def render_svg_vertical(
    up: dict | None,
    down: dict | None,
    col_gap: int = 24,
    gap_y: int = 6,
    line_h: float = 10.5,
    font_size: float = 8.5,
    implexes: tuple = (0, 0),
) -> str:
    """Arbre en hauteur très compact, de gauche à droite, chaque case centrée sur les suivantes.

    Avec les deux sens, les ascendants (up, passé par without_person) sont en miroir, à gauche de la personne.
    """
    shapes = []
    main_root = down or up
    if up:
        up = with_union_lines(up)
        main_root = down or up

    def widest(node):
        own = max((text_width(txt, role, font_size) for txt, role in node["lines"]), default=0)
        return max([own, *(widest(k) for k in node["children"])])

    # Colonnes élargies si une ligne (date républicaine, nom sans espace…) dépasse la largeur prévue
    column_w = max(widest(half) for half in (up, down) if half) + 4

    def layout_v(node):
        """Calcule les hauteurs ; retourne la largeur de la branche."""
        node["vh"] = len(node["lines"]) * line_h + 4
        node["sub_h"] = node["vh"]
        if node["w"]:  # 0 : racine des ascendants, écrite par l'autre moitié
            node["w"] = max(node["w"], column_w)
        kids = node["children"]
        if not kids:
            return node["w"]
        kids_w = max([layout_v(k) for k in kids])
        node["sub_h"] = max(node["vh"], sum(k["sub_h"] for k in kids) + gap_y * (len(kids) - 1))
        return node["w"] + col_gap + kids_w

    def draw_half(root_node, origin, y_start, mirror):
        """Dessine une branche à partir de l'abscisse origin, vers la droite, ou vers la gauche en miroir."""
        def px(x):
            return origin - x if mirror else origin + x

        def line(x1, y1, x2, y2):
            shapes.append(f'<line x1="{px(x1)}" y1="{y1}" x2="{px(x2)}" y2="{y2}" stroke="#94a3b8" stroke-width="1"/>')

        def draw_v(node, x, y_top):
            box_y = y_top + (node["sub_h"] - node["vh"]) / 2
            anchor_y = box_y + node["vh"] / 2
            text_anchor = "end" if mirror else "start"
            shapes.append(
                draw_texts(node, px(x), box_y + line_h - 1, line_h, font_size, text_anchor, node is main_root)
            )
            kids = node["children"]
            if not kids:
                return anchor_y

            right_x = x + node["w"]
            next_x = right_x + col_gap
            mid_x = right_x + col_gap / 2
            line(right_x + 2, anchor_y, mid_x, anchor_y)

            total_kids_h = sum(k["sub_h"] for k in kids) + gap_y * (len(kids) - 1)
            cur_y = y_top + (node["sub_h"] - total_kids_h) / 2
            child_anchors = []
            for k in kids:
                c_anchor_y = draw_v(k, next_x, cur_y)
                child_anchors.append(c_anchor_y)
                line(mid_x, c_anchor_y, next_x - 3, c_anchor_y)
                cur_y += k["sub_h"] + gap_y
            if len(child_anchors) > 1:
                line(mid_x, child_anchors[0], mid_x, child_anchors[-1])
            return anchor_y

        draw_v(root_node, 0, y_start)

    if up and down:
        up_w, down_w = layout_v(up), layout_v(down)
        # Les ascendants partent du milieu des lignes de la personne, sans compter celles de ses conjoints
        person_y = (down["sub_h"] - down["vh"]) / 2 + 2 + down["people"][0][1] * line_h / 2
        up_y = person_y - up["sub_h"] / 2
        shift = 12 - min(0, up_y)
        origin = 14 + up_w + 4
        draw_half(up, origin - 4, up_y + shift, True)
        draw_half(down, origin, shift, False)
        width = origin + down_w + 20
        height = max(down["sub_h"], up_y + up["sub_h"]) + shift + 12
    else:
        width = 14 + layout_v(main_root) + 20
        height = main_root["sub_h"] + 24
        draw_half(main_root, 14, 12, False)
    return tree_page(up, down, "vertical", shapes, width, height, implexes)


def generations_valides(text: str) -> int | str:
    """Nombre de générations, ou "toutes"."""
    if text.strip().lower() in ("toutes", "tout", "t"):
        return "toutes"
    try:
        return distance_valide(text)
    except argparse.ArgumentTypeError:
        raise argparse.ArgumentTypeError(f"« {text} » n'est ni un nombre entier positif, ni « toutes »") from None


def sens_valide(text: str) -> str:
    """Accepte le numéro du choix ou le début du mot."""
    answer = text.strip().lower()
    for number, sens in (("1", "descendants"), ("2", "ascendants"), ("3", "deux")):
        if answer == number or (answer and sens.startswith(answer)):
            return sens
    raise argparse.ArgumentTypeError("Répondez 1 (descendants), 2 (ascendants) ou 3 (les deux).")


if __name__ == "__main__":
    # Réglages par défaut, modifiables en ligne de commande (voir --help) ou à l'écran
    GED_PATH = "arbre.ged"
    ROOT_ID = "@I531@"
    MAX_DIST = 3  # nombre de générations, ou "toutes"
    MAX_CHARS = 16  # longueur maximale d'une ligne de nom

    parser = argument_parser(
        "Arbre des descendants, des ascendants ou des deux (HTML). Les choix absents sont demandés à l'écran.",
        GED_PATH, ROOT_ID, demander=True,
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--descendants", dest="sens", action="store_const", const="descendants", help="enfants, petits-enfants…"
    )
    group.add_argument(
        "--ascendants", dest="sens", action="store_const", const="ascendants", help="parents, grands-parents…"
    )
    group.add_argument(
        "--deux", dest="sens", action="store_const", const="deux", help="ascendants et descendants dans le même arbre"
    )
    parser.add_argument(
        "--distance", type=generations_valides,
        help="nombre de générations : 1 = enfants (ou parents), 2 = petits-enfants (ou grands-parents)…, "
             f"ou « toutes » (par défaut : {MAX_DIST})",
    )
    args = parser.parse_args()

    sens = args.sens or ask("Arbre à créer : 1 = descendants, 2 = ascendants, 3 = les deux", "1", sens_valide)
    ind, fam, root_id = load_from_args(args)
    distance = args.distance
    if distance is None:
        distance = ask("Nombre de générations, ou « toutes »", str(MAX_DIST), generations_valides)

    options = {"max_chars": MAX_CHARS, "max_dist": None if distance == "toutes" else distance}
    down = build_node(root_id, ind, fam, set(), **options) if sens != "ascendants" else None
    up = build_ancestor_node(root_id, ind, fam, set(), **options) if sens != "descendants" else None
    implexes = mark_implexes(up) if up else (0, 0)
    if up and down:
        up = without_person(up)

    out_wide = SORTIES / "arbre_horizontal.html"
    out_wide.write_text(render_svg(up, down, gap_x=6, gap_y=32, implexes=implexes), encoding="utf-8")
    out_vertical = SORTIES / "arbre_vertical.html"
    out_vertical.write_text(
        render_svg_vertical(up, down, col_gap=22, gap_y=6, line_h=10.5, font_size=8.5, implexes=implexes),
        encoding="utf-8",
    )

    print(f"Arbres générés ({'ascendants et descendants' if sens == 'deux' else sens}, générations : {distance}) :\n  {out_wide}\n  {out_vertical}")
