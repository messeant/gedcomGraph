"""Arbres des descendants ou des ascendants d'une personne, en deux pages HTML."""
import argparse
import textwrap
from html import escape

from gedcom import SORTIES, argument_parser, ask, distance_valide, load_from_args, person_lines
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


def build_ancestor_node(
    pid: str, individuals: dict, families: dict, seen: set, max_chars: int = 16, max_dist: int | None = None
):
    """Construit l'arbre des ascendants : les "children" d'une case sont ici le père et la mère.

    "marriage" est la date d'union de ces parents ("" si elle est inconnue, None s'il n'y a pas d'union à montrer).
    """
    p = individuals.get(pid, {"name": pid, "BIRT": "", "DEAT": ""})
    fam = next((families[f] for f in p.get("famc", []) if f in families), {})
    parents = fam.get("HUSB", []) + fam.get("WIFE", []) if pid not in seen else []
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
        if len(parents) > 1 or (parents and fam.get("MARR")):
            marriage = fam.get("MARR", "")
    return {
        "lines": lines, "people": people, "children": parent_nodes, "hidden": hidden, "marriage": marriage,
        "w": max_chars * 6.5 + 10, "h": len(lines) * 13 + 6,
    }


def with_union_lines(node: dict, union: str | None = None) -> dict:
    """Copie de l'arbre des ascendants avec la date d'union des parents écrite sous le premier des deux."""
    lines = node["lines"] + ([(f"&{union}", "union")] if union is not None else [])
    parents = [with_union_lines(k, node["marriage"] if i == 0 else None) for i, k in enumerate(node["children"])]
    return {**node, "lines": lines, "children": parents}


PALETTE = {
    "prenoms": ("#111827", "400"),
    "nom": ("#111827", "700"),
    "dates": ("#4b5563", "400"),
    "union": ("#0f766e", "600"),
    "spouse_prenoms": ("#1e3a8a", "400"),
    "spouse_nom": ("#1e3a8a", "700"),
}


def draw_texts(node: dict, x: float, first_y: float, line_h: float, font_size: float, anchor: str, is_root: bool) -> str:
    """Textes d'une case ; les lignes de chaque individu forment un groupe repérable par la recherche."""
    starts = {start: name for start, _, name in node["people"]}
    ends = {end for _, end, _ in node["people"]}
    out = []
    for i, (txt, role) in enumerate(node["lines"]):
        if i in starts:
            root_attr = " data-racine" if is_root and i == node["people"][0][0] else ""
            out.append(f'<g class="node" data-nom="{escape(starts[i])}"{root_attr}>')
        color, weight = PALETTE.get(role, ("#374151", "400"))
        if role in ("prenoms", "nom") and not node["children"] and not node["hidden"]:
            color = "#1d4ed8"
        out.append(
            f'<text x="{x}" y="{first_y + i * line_h}" text-anchor="{anchor}" font-size="{font_size}" '
            f'font-family="system-ui, sans-serif" fill="{color}" font-weight="{weight}">{escape(txt)}</text>'
        )
        if i + 1 in ends:
            out.append("</g>")
    return "".join(out)


def tree_page(root_node: dict, title: str, shapes: list, width: float, height: float, detail: str) -> str:
    def count(node):
        return len(node["people"]) + sum(count(k) for k in node["children"])

    name = root_node["people"][0][2]
    info = f"<strong>{escape(name)}</strong> — {count(root_node)} individus, {detail}"
    return build_page(f"{title} — {name}", "".join(shapes), width, height, info)


def page_labels(ascending: bool) -> tuple:
    """(début du titre, précision affichée après le nombre d'individus)."""
    return ("Arbre d'ascendants", "personne de départ comprise") if ascending else ("Arbre de descendants", "conjoints compris")


# ---------------------------------------------------------------------------
# Rendu 1 : Arbre classique (déployé en largeur, de haut en bas)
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


def layout_tree(node: dict, gap_x: int = 6, gap_y: int = 32):
    """Place les enfants au plus près les uns des autres en emboîtant les branches.

    Chaque enfant reçoit "dx", son décalage horizontal par rapport à son parent.
    Retourne les zones occupées (x0, x1, y0, y1), relatives au centre haut du nœud.
    """
    half = max((text_width(t, r) for t, r in node["lines"]), default=0) / 2
    h = node["h"]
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


def render_svg(root_node: dict, gap_x: int = 6, gap_y: int = 32, ascending: bool = False) -> str:
    """Arbre déployé en largeur ; ascending place la personne de départ en bas et ses ascendants au-dessus."""
    zones = layout_tree(root_node, gap_x, gap_y)
    min_x = min(z[0] for z in zones)
    max_x = max(z[1] for z in zones)
    width = max_x - min_x + 28
    height = max(z[3] for z in zones) + 34
    shapes = []

    def flip(y):
        return height - y if ascending else y

    def draw(node, cx, y):
        top = flip(y + node["h"]) if ascending else y
        shapes.append(draw_texts(node, cx, top + 11, 13, 9.5, "middle", node is root_node))
        bottom = y + node["h"]
        kids = node["children"]
        if not kids:
            return
        mid_y = bottom + gap_y / 2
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

    draw(root_node, 14 - min_x, 14)
    title, detail = page_labels(ascending)
    return tree_page(root_node, f"{title} compact", shapes, width, height, detail)


# ---------------------------------------------------------------------------
# Rendu 2 : Version verticale compacte (parent centré sur ses descendants)
# ---------------------------------------------------------------------------
def render_svg_vertical(
    root_node: dict,
    col_gap: int = 24,
    gap_y: int = 6,
    line_h: int = 10.5,
    font_size: float = 8.5,
    ascending: bool = False,
) -> str:
    """Affiche l'arbre de gauche à droite en hauteur très compacte, chaque case centrée sur les suivantes."""
    shapes = []
    if ascending:
        root_node = with_union_lines(root_node)

    def calc_box_h(node):
        return len(node["lines"]) * line_h + 4

    def layout_v(node):
        node["vh"] = calc_box_h(node)
        if not node["children"]:
            node["sub_h"] = node["vh"]
            return
        for ch in node["children"]:
            layout_v(ch)
        total_kids_h = sum(ch["sub_h"] for ch in node["children"]) + gap_y * (len(node["children"]) - 1)
        node["sub_h"] = max(node["vh"], total_kids_h)

    layout_v(root_node)

    max_x = 0

    def draw_v(node, x, y_top):
        nonlocal max_x
        box_y = y_top + (node["sub_h"] - node["vh"]) / 2
        anchor_y = box_y + node["vh"] / 2

        shapes.append(draw_texts(node, x, box_y + line_h - 1, line_h, font_size, "start", node is root_node))

        right_x = x + node["w"]
        max_x = max(max_x, right_x)
        kids = node["children"]
        if not kids:
            return anchor_y

        next_x = right_x + col_gap
        mid_x = right_x + col_gap / 2

        shapes.append(
            f'<line x1="{right_x + 2}" y1="{anchor_y}" x2="{mid_x}" y2="{anchor_y}" stroke="#94a3b8" stroke-width="1"/>'
        )

        total_kids_h = sum(k["sub_h"] for k in kids) + gap_y * (len(kids) - 1)
        cur_y = y_top + (node["sub_h"] - total_kids_h) / 2
        child_anchors = []
        for k in kids:
            c_anchor_y = draw_v(k, next_x, cur_y)
            child_anchors.append(c_anchor_y)
            shapes.append(
                f'<line x1="{mid_x}" y1="{c_anchor_y}" x2="{next_x - 3}" y2="{c_anchor_y}" stroke="#94a3b8" stroke-width="1"/>'
            )
            cur_y += k["sub_h"] + gap_y

        if len(child_anchors) > 1:
            shapes.append(
                f'<line x1="{mid_x}" y1="{child_anchors[0]}" x2="{mid_x}" y2="{child_anchors[-1]}" stroke="#94a3b8" stroke-width="1"/>'
            )
        return anchor_y

    draw_v(root_node, 14, 12)
    width = max_x + 20
    height = root_node["sub_h"] + 24
    title, detail = page_labels(ascending)
    return tree_page(root_node, f"{title} vertical compact", shapes, width, height, detail)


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
    for number, sens in (("1", "descendants"), ("2", "ascendants")):
        if answer == number or (answer and sens.startswith(answer)):
            return sens
    raise argparse.ArgumentTypeError("Répondez 1 (descendants) ou 2 (ascendants).")


if __name__ == "__main__":
    # Réglages par défaut, modifiables en ligne de commande (voir --help) ou à l'écran
    GED_PATH = "arbre.ged"
    ROOT_ID = "@I531@"
    MAX_DIST = 3  # nombre de générations, ou "toutes"
    MAX_CHARS = 16  # longueur maximale d'une ligne de nom

    parser = argument_parser(
        "Arbres des descendants ou des ascendants d'une personne (HTML). Les choix absents sont demandés à l'écran.",
        GED_PATH, ROOT_ID, demander=True,
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--descendants", dest="sens", action="store_const", const="descendants", help="enfants, petits-enfants…"
    )
    group.add_argument(
        "--ascendants", dest="sens", action="store_const", const="ascendants", help="parents, grands-parents…"
    )
    parser.add_argument(
        "--distance", type=generations_valides,
        help="nombre de générations : 1 = enfants (ou parents), 2 = petits-enfants (ou grands-parents)…, "
             f"ou « toutes » (par défaut : {MAX_DIST})",
    )
    args = parser.parse_args()

    sens = args.sens or ask("Arbre à créer : 1 = descendants, 2 = ascendants", "1", sens_valide)
    ind, fam, root_id = load_from_args(args)
    distance = args.distance
    if distance is None:
        distance = ask("Nombre de générations, ou « toutes »", str(MAX_DIST), generations_valides)

    ascending = sens == "ascendants"
    build = build_ancestor_node if ascending else build_node
    root = build(root_id, ind, fam, set(), max_chars=MAX_CHARS, max_dist=None if distance == "toutes" else distance)

    # Version classique (en largeur)
    out_wide = SORTIES / f"arbre_{sens}_compact.html"
    out_wide.write_text(render_svg(root, gap_x=6, gap_y=32, ascending=ascending), encoding="utf-8")

    # Version verticale compacte (de gauche à droite)
    out_vertical = SORTIES / f"arbre_{sens}_vertical.html"
    out_vertical.write_text(
        render_svg_vertical(root, col_gap=22, gap_y=6, line_h=10.5, font_size=8.5, ascending=ascending),
        encoding="utf-8",
    )

    print(f"Arbres générés ({sens}, générations : {distance}) :\n  {out_wide}\n  {out_vertical}")
