import textwrap
from html import escape

from gedcom import parse_gedcom, person_lines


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


def build_node(pid: str, individuals: dict, families: dict, seen: set, max_chars: int = 16):
    p = individuals.get(pid, {"name": pid, "fams": [], "BIRT": "", "DEAT": ""})
    # (texte, rôle: "prenoms" | "nom" | "dates" | "union" | "spouse_prenoms" | "spouse_nom")
    lines = individual_lines(p, max_chars)

    children_nodes = []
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
                    lines.extend(individual_lines(sp, max_chars, prefix="spouse_"))
            elif marr_date:
                lines.append((marr_tag, "union"))

            for cid in fam.get("CHIL", []):
                children_nodes.append(build_node(cid, individuals, families, next_seen, max_chars))

    node_w = max_chars * 6.5 + 10
    line_h = 13
    node_h = len(lines) * line_h + 6
    return {"lines": lines, "children": children_nodes, "w": node_w, "h": node_h}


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

    placed, centers = [], []
    for k in kids:
        k_zones = layout_tree(k, gap_x, gap_y)
        # Plus petit décalage qui évite tout chevauchement avec les branches déjà placées
        shift = max(
            (px1 + gap_x - x0
             for x0, _, y0, y1 in k_zones
             for _, px1, py0, py1 in placed
             if y0 < py1 and py0 < y1),
            default=0,
        )
        centers.append(shift)
        placed.extend((x0 + shift, x1 + shift, y0, y1) for x0, x1, y0, y1 in k_zones)

    # Parent centré entre son premier et son dernier enfant
    mid = (centers[0] + centers[-1]) / 2
    for k, c in zip(kids, centers):
        k["dx"] = c - mid
    zones.append((centers[0] - mid, centers[-1] - mid, h, h + gap_y))  # traits de liaison
    top = h + gap_y
    zones.extend((x0 - mid, x1 - mid, y0 + top, y1 + top) for x0, x1, y0, y1 in placed)
    return zones


def render_svg(root_node: dict, gap_x: int = 6, gap_y: int = 32) -> str:
    zones = layout_tree(root_node, gap_x, gap_y)
    min_x = min(z[0] for z in zones)
    max_x = max(z[1] for z in zones)
    shapes = []

    palette = {
        "prenoms": ("#111827", "400"),
        "nom": ("#111827", "700"),
        "dates": ("#4b5563", "400"),
        "union": ("#0f766e", "600"),
        "spouse_prenoms": ("#1e3a8a", "400"),
        "spouse_nom": ("#1e3a8a", "700"),
    }

    def draw(node, cx, y):
        top = y
        for i, (txt, role) in enumerate(node["lines"]):
            color, weight = palette.get(role, ("#374151", "400"))
            if role in ("prenoms", "nom") and not node["children"]:
                color = "#1d4ed8"
            ty = top + 11 + i * 13
            shapes.append(
                f'<text x="{cx}" y="{ty}" text-anchor="middle" font-size="9.5" '
                f'font-family="system-ui, sans-serif" fill="{color}" font-weight="{weight}">{escape(txt)}</text>'
            )
        bottom = top + node["h"]
        kids = node["children"]
        if not kids:
            return
        mid_y = bottom + gap_y / 2
        shapes.append(f'<line x1="{cx}" y1="{bottom}" x2="{cx}" y2="{mid_y}" stroke="#64748b" stroke-width="1"/>')

        centers = []
        for k in kids:
            k_cx = cx + k["dx"]
            centers.append(k_cx)
            shapes.append(
                f'<line x1="{k_cx}" y1="{mid_y}" x2="{k_cx}" y2="{mid_y + gap_y/2}" stroke="#64748b" stroke-width="1"/>'
            )
            draw(k, k_cx, mid_y + gap_y / 2)
        if len(centers) > 1:
            shapes.append(
                f'<line x1="{centers[0]}" y1="{mid_y}" x2="{centers[-1]}" y2="{mid_y}" stroke="#64748b" stroke-width="1"/>'
            )

    draw(root_node, 14 - min_x, 14)

    width = max_x - min_x + 28
    height = max(z[3] for z in zones) + 34
    return (
        '<!doctype html><html lang="fr"><meta charset="utf-8">'
        '<title>Arbre de descendants compact</title>'
        '<body style="margin:0;background:#fff;overflow:auto">'
        f'<svg width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">'
        + "".join(shapes)
        + '</svg></body></html>'
    )


# ---------------------------------------------------------------------------
# Rendu 2 : Version verticale compacte (parent centré sur ses descendants)
# ---------------------------------------------------------------------------
def render_svg_vertical(
    root_node: dict,
    col_gap: int = 24,
    gap_y: int = 6,
    line_h: int = 10.5,
    font_size: float = 8.5,
) -> str:
    """Affiche l'arbre de gauche à droite en hauteur très compacte, chaque ascendant centré verticalement."""
    shapes = []
    palette = {
        "prenoms": ("#111827", "400"),
        "nom": ("#111827", "700"),
        "dates": ("#4b5563", "400"),
        "union": ("#0f766e", "600"),
        "spouse_prenoms": ("#1e3a8a", "400"),
        "spouse_nom": ("#1e3a8a", "700"),
    }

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

        for i, (txt, role) in enumerate(node["lines"]):
            color, weight = palette.get(role, ("#374151", "400"))
            if role in ("prenoms", "nom") and not node["children"]:
                color = "#1d4ed8"
            ty = box_y + line_h + i * line_h - 1
            shapes.append(
                f'<text x="{x}" y="{ty}" text-anchor="start" font-size="{font_size}" '
                f'font-family="system-ui, sans-serif" fill="{color}" font-weight="{weight}">{escape(txt)}</text>'
            )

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
    return (
        '<!doctype html><html lang="fr"><meta charset="utf-8">'
        '<title>Arbre de descendants vertical compact</title>'
        '<body style="margin:0;background:#fff;overflow:auto">'
        f'<svg width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">'
        + "".join(shapes)
        + '</svg></body></html>'
    )


if __name__ == "__main__":
    GED_PATH = "arbre.ged"      # Chemin vers votre fichier GEDCOM
    ROOT_ID = "@I531@"            # Identifiant INDI de la personne de départ

    ind, fam = parse_gedcom(GED_PATH)
    root = build_node(ROOT_ID, ind, fam, set(), max_chars=16)

    # Version classique (en largeur)
    with open("sorties/arbre_descendants_compact.html", "w", encoding="utf-8") as f:
        f.write(render_svg(root, gap_x=6, gap_y=32))

    # Version verticale compacte (ascendants centrés)
    with open("sorties/arbre_descendants_vertical.html", "w", encoding="utf-8") as f:
        f.write(render_svg_vertical(root, col_gap=22, gap_y=6, line_h=10.5, font_size=8.5))

    print("Arbres générés : sorties/arbre_descendants_compact.html et sorties/arbre_descendants_vertical.html")
