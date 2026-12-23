from collections import deque
from html import escape

from gedcom import collect_subgraph, parse_gedcom, person_lines


def render_family_tree_html(
    root_id: str,
    individuals: dict,
    distances: dict,
    generations: dict,
    active_fams: dict,
    max_dist: int,
) -> str:
    """
    Rendu SVG compact en arbre généalogique avec gestion des croisements :
    - Décalage vertical en escalier (lanes) par famille sur les barres de fratrie
    - Halo de fond sous chaque lien pour détacher proprement les intersections
    - Surbrillance interactive au survol d'un individu ou d'une union
    """
    gen_layers = {}
    for pid, g in generations.items():
        gen_layers.setdefault(g, []).append(pid)
    sorted_gens = sorted(gen_layers.keys())

    line_h = 11.5
    box_gap_x = 12
    couple_gap_x = 10
    union_badge_h = 15
    row_gap_y = 126
    left_label_w = 76
    margin_top = 74
    margin_x = 24
    margin_bottom = 36

    lines_map = {pid: person_lines(individuals[pid]) for pid in distances}
    sizes = {}
    for pid in distances:
        ls = lines_map[pid]
        longest = max(len(txt) for txt, _ in ls)
        w = max(86, min(148, longest * 5.6 + 12))
        h = len(ls) * line_h + 6
        sizes[pid] = (w, h)

    child_to_fam = {}
    for fid, fam in active_fams.items():
        for cid in fam["children"]:
            if cid not in child_to_fam:
                child_to_fam[cid] = fid

    couple_fams = []
    for fid, fam in active_fams.items():
        ps = fam["parents"]
        if len(ps) >= 2 and generations.get(ps[0]) == generations.get(ps[1]):
            p1, p2 = sorted(ps[:2], key=lambda x: (distances[x], individuals[x]["name"]))
            couple_fams.append((fid, p1, p2, generations[p1]))

    fams_by_parent_gen = {}
    for fid, fam in active_fams.items():
        ps = fam["parents"]
        if ps:
            pg = generations[ps[0]]
            fams_by_parent_gen.setdefault(pg, []).append(fid)

    units_by_gen = {}
    unit_of_pid = {}
    for g in sorted_gens:
        used = set()
        units = []
        for _, p1, p2, cg in couple_fams:
            if cg == g and p1 not in used and p2 not in used:
                u = {"members": [p1, p2], "gen": g, "x": 0.0}
                units.append(u)
                used.update([p1, p2])
                unit_of_pid[p1] = u
                unit_of_pid[p2] = u
        for pid in sorted(gen_layers[g], key=lambda x: (distances[x], individuals[x]["name"])):
            if pid not in used:
                u = {"members": [pid], "gen": g, "x": 0.0}
                units.append(u)
                used.add(pid)
                unit_of_pid[pid] = u
        units_by_gen[g] = units

    def unit_width(u):
        if len(u["members"]) >= 2:
            return sizes[u["members"][0]][0] + couple_gap_x + sizes[u["members"][1]][0]
        return sizes[u["members"][0]][0]

    max_box_h_by_gen = {}
    for g in sorted_gens:
        max_h = max((sizes[pid][1] for pid in gen_layers[g]), default=36)
        has_union = any(cg == g for _, _, _, cg in couple_fams)
        max_box_h_by_gen[g] = max_h + (union_badge_h + 10 if has_union else 0)

    row_y = {}
    cur_y = margin_top
    for g in sorted_gens:
        row_y[g] = cur_y + max_box_h_by_gen[g] / 2
        cur_y += max_box_h_by_gen[g] + (row_gap_y - 44)

    # Regroupement des unités en composantes connexes familiales (couples + parents/enfants)
    # afin que deux branches sans relation ne soient pas entrelacées.
    unit_adj = {id(u): set() for g in sorted_gens for u in units_by_gen[g]}
    unit_by_id = {id(u): u for g in sorted_gens for u in units_by_gen[g]}
    for fid, fam in active_fams.items():
        fam_units = []
        for pid in fam["parents"] + fam["children"]:
            u = unit_of_pid.get(pid)
            if u is not None and id(u) not in fam_units:
                fam_units.append(id(u))
        for i in range(len(fam_units)):
            for j in range(i + 1, len(fam_units)):
                unit_adj[fam_units[i]].add(fam_units[j])
                unit_adj[fam_units[j]].add(fam_units[i])

    visited_u = set()
    components = []
    for g in sorted_gens:
        for u in units_by_gen[g]:
            uid = id(u)
            if uid in visited_u:
                continue
            comp_ids = []
            q = deque([uid])
            visited_u.add(uid)
            while q:
                cur_id = q.popleft()
                comp_ids.append(cur_id)
                for nxt_id in sorted(unit_adj.get(cur_id, ()), key=lambda k: (unit_by_id[k]["gen"], k)):
                    if nxt_id not in visited_u:
                        visited_u.add(nxt_id)
                        q.append(nxt_id)
            components.append([unit_by_id[k] for k in comp_ids])

    # Tri des composantes : la composante contenant la racine en premier, puis par taille/nom
    def comp_key(comp):
        has_root = any(root_id in u["members"] for u in comp)
        min_gen = min(u["gen"] for u in comp)
        first_name = individuals[comp[0]["members"][0]]["name"]
        return (0 if has_root else 1, min_gen, first_name)

    components.sort(key=comp_key)

    # 1. Placement par composante (chaque composante a son propre couloir horizontal)
    comp_gap_x = box_gap_x * 3
    cur_comp_left = left_label_w + margin_x

    for comp in components:
        comp_gens = sorted({u["gen"] for u in comp})
        # Largeur de chaque génération dans la composante
        gen_widths = {}
        for g in comp_gens:
            g_units = [u for u in comp if u["gen"] == g]
            gen_widths[g] = sum(unit_width(u) for u in g_units) + box_gap_x * max(0, len(g_units) - 1)
        comp_w = max(gen_widths.values(), default=0)

        # Positionne les unités de la composante centrées dans son couloir
        for g in comp_gens:
            g_units = [u for u in comp if u["gen"] == g]
            # Ordre initial déterministe par distance et nom
            g_units.sort(key=lambda u: (min(distances[p] for p in u["members"]), individuals[u["members"][0]]["name"]))
            start_x = cur_comp_left + (comp_w - gen_widths[g]) / 2
            cur = start_x
            for u in g_units:
                uw = unit_width(u)
                u["x"] = cur + uw / 2
                cur += uw + box_gap_x

        # Passe descendante locale à la composante (centre chaque fratrie sous l'union de ses parents)
        for i in range(len(comp_gens) - 1):
            pg = comp_gens[i]
            cg = comp_gens[i + 1]
            p_units = [u for u in comp if u["gen"] == pg]
            c_units = [u for u in comp if u["gen"] == cg]
            if not c_units:
                continue

            fam_centers = {}
            for fid, fam in active_fams.items():
                ps = [p for p in fam["parents"] if p in unit_of_pid and unit_of_pid[p]["gen"] == pg]
                if not ps:
                    continue
                ps_u = [unit_of_pid[p] for p in ps if unit_of_pid[p] in p_units]
                if len(ps_u) >= 2:
                    fam_centers[fid] = (ps_u[0]["x"] + ps_u[-1]["x"]) / 2
                elif len(ps_u) == 1:
                    fam_centers[fid] = ps_u[0]["x"]

            # Regroupe les enfants par famille d'origine (sans mélanger deux familles)
            ordered_c = []
            used_c = set()
            for fid, center_x in sorted(fam_centers.items(), key=lambda kv: kv[1]):
                kids = [u for u in c_units if id(u) not in used_c and any(child_to_fam.get(p) == fid for p in u["members"])]
                if not kids:
                    continue
                total_w = sum(unit_width(u) for u in kids) + box_gap_x * (len(kids) - 1)
                cur = center_x - total_w / 2
                for u in kids:
                    uw = unit_width(u)
                    u["x"] = cur + uw / 2
                    cur += uw + box_gap_x
                    used_c.add(id(u))
                    ordered_c.append(u)

            for u in c_units:
                if id(u) not in used_c:
                    ordered_c.append(u)

            # Résolution des chevauchements uniquement à l'intérieur de la composante
            for idx_u in range(1, len(ordered_c)):
                prev_u = ordered_c[idx_u - 1]
                cur_u = ordered_c[idx_u]
                min_cx = prev_u["x"] + unit_width(prev_u) / 2 + box_gap_x + unit_width(cur_u) / 2
                if cur_u["x"] < min_cx:
                    cur_u["x"] = min_cx

        # Recalage de la composante pour qu'elle ne déborde pas sur la suivante
        comp_min_left = min(u["x"] - unit_width(u) / 2 for u in comp)
        comp_max_right = max(u["x"] + unit_width(u) / 2 for u in comp)
        shift_c = cur_comp_left - comp_min_left
        for u in comp:
            u["x"] += shift_c
        cur_comp_left = (comp_max_right + shift_c) + comp_gap_x

    pos = {}
    for g in sorted_gens:
        y = row_y[g]
        for u in units_by_gen[g]:
            ms = u["members"]
            if len(ms) >= 2:
                p1, p2 = ms[0], ms[1]
                w1, w2 = sizes[p1][0], sizes[p2][0]
                left_edge = u["x"] - unit_width(u) / 2
                pos[p1] = (left_edge + w1 / 2, y)
                pos[p2] = (left_edge + w1 + couple_gap_x + w2 / 2, y)
            else:
                pos[ms[0]] = (u["x"], y)

    min_left = min(pos[pid][0] - sizes[pid][0] / 2 for pid in pos)
    shift_x = (left_label_w + margin_x) - min_left
    for pid in pos:
        pos[pid] = (pos[pid][0] + shift_x, pos[pid][1])

    max_right = max(pos[pid][0] + sizes[pid][0] / 2 for pid in pos)
    svg_w = max_right + margin_x
    svg_h = max(row_y[g] + max_box_h_by_gen[g] / 2 for g in sorted_gens) + margin_bottom

    # Association individu -> familles pour le survol interactif
    pid_to_fams = {pid: set() for pid in distances}
    for fid, fam in active_fams.items():
        for member in fam["parents"] + fam["children"]:
            if member in pid_to_fams:
                pid_to_fams[member].add(fid)

    svg_items = []

    # Bandes de génération
    for idx, g in enumerate(sorted_gens):
        y = row_y[g]
        bh = max_box_h_by_gen[g]
        band_top = y - bh / 2 - 8
        band_h = bh + (row_gap_y - 44)
        if idx % 2 == 0:
            svg_items.append(
                f'<rect x="0" y="{band_top:.1f}" width="{svg_w:.1f}" height="{band_h:.1f}" fill="#f1f5f9" fill-opacity="0.55"/>'
            )
        svg_items.append(
            f'<line x1="0" y1="{band_top:.1f}" x2="{svg_w:.1f}" y2="{band_top:.1f}" stroke="#cbd5e1" stroke-dasharray="4,4" stroke-width="1"/>'
        )
        svg_items.append(
            f'<text x="12" y="{y:.1f}" font-size="10" font-weight="600" fill="#475569" font-family="system-ui, sans-serif">Gén. {g:+d}</text>'
        )

    def add_halo_line(x1, y1, x2, y2, color, width, fid_esc, dash=""):
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        svg_items.append(
            f'<line class="rel-halo" data-fam="{fid_esc}" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="#f8fafc" stroke-width="{width + 2.8:.1f}" stroke-linecap="round"/>'
        )
        svg_items.append(
            f'<line class="rel-line" data-fam="{fid_esc}" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{color}" stroke-width="{width:.1f}" stroke-linecap="round"{dash_attr}/>'
        )

    # Palette légère pour mieux distinguer les familles qui se croisent
    fam_palette = ["#475569", "#0f766e", "#7c3aed", "#b45309", "#1d4ed8", "#be123c"]

    # Unions (SOUS le couple) + filiations en escalier avec halo
    for fam_idx, (fid, fam) in enumerate(active_fams.items()):
        fid_esc = escape(fid)
        parents = fam["parents"]
        children = fam["children"]
        marr = fam["MARR"]
        link_color = fam_palette[fam_idx % len(fam_palette)]
        lane_offset = ((fam_idx % 5) - 2) * 5.0

        if len(parents) >= 2:
            p1, p2 = parents[0], parents[1]
            x1, y1 = pos[p1]
            x2, y2 = pos[p2]
            if x1 > x2:
                x1, x2 = x2, x1
                y1, y2 = y2, y1
            mid_x = (x1 + x2) / 2
            bottom_y = max(y1 + sizes[p1][1] / 2, y2 + sizes[p2][1] / 2)
            badge_y = bottom_y + 4

            path_d = (
                f"M {x1:.1f} {y1 + sizes[p1][1]/2:.1f} "
                f"L {x1:.1f} {badge_y + union_badge_h/2:.1f} "
                f"L {x2:.1f} {badge_y + union_badge_h/2:.1f} "
                f"L {x2:.1f} {y2 + sizes[p2][1]/2:.1f}"
            )
            svg_items.append(
                f'<path class="rel-halo" data-fam="{fid_esc}" d="{path_d}" fill="none" stroke="#f8fafc" stroke-width="4.4" stroke-linejoin="round"/>'
            )
            svg_items.append(
                f'<path class="rel-line" data-fam="{fid_esc}" d="{path_d}" fill="none" stroke="#dc2626" stroke-width="1.6" stroke-linejoin="round"/>'
            )

            badge_txt = f"&amp;{escape(marr)}" if marr else "&amp;"
            badge_w = max(32, len(badge_txt) * 5.6 + 10)
            svg_items.append(
                f'<g class="union-badge" data-fam="{fid_esc}" style="cursor:pointer">'
                f'<rect x="{mid_x - badge_w/2:.1f}" y="{badge_y:.1f}" width="{badge_w:.1f}" height="{union_badge_h}" rx="4" '
                f'fill="#dc2626" stroke="#991b1b" stroke-width="0.8"/>'
                f'<text x="{mid_x:.1f}" y="{badge_y + 11:.1f}" text-anchor="middle" '
                f'font-size="8" font-weight="700" fill="#ffffff" font-family="system-ui, sans-serif">{badge_txt}</text>'
                f'</g>'
            )
            anchor_x, anchor_y = mid_x, badge_y + union_badge_h
        elif len(parents) == 1:
            px, py = pos[parents[0]]
            anchor_x, anchor_y = px, py + sizes[parents[0]][1] / 2
        else:
            anchor_x, anchor_y = None, None

        if children:
            child_pts = []
            for cid in children:
                cx_c, cy_c = pos[cid]
                top_c = cy_c - sizes[cid][1] / 2
                child_pts.append((cx_c, top_c))
            child_pts.sort(key=lambda t: t[0])

            min_cx, max_cx = child_pts[0][0], child_pts[-1][0]
            min_top = min(t[1] for t in child_pts)

            if anchor_x is not None:
                raw_bus_y = anchor_y + (min_top - anchor_y) * 0.5 + lane_offset
                bus_y = max(anchor_y + 6, min(min_top - 6, raw_bus_y))
                add_halo_line(anchor_x, anchor_y, anchor_x, bus_y, link_color, 1.35, fid_esc)
                bar_left, bar_right = min(min_cx, anchor_x), max(max_cx, anchor_x)
            else:
                bus_y = max(18, min_top - 12 + lane_offset)
                bar_left, bar_right = min_cx, max_cx

            if bar_right - bar_left > 0.5:
                add_halo_line(bar_left, bus_y, bar_right, bus_y, link_color, 1.35, fid_esc)
            for cx_c, top_c in child_pts:
                add_halo_line(cx_c, bus_y, cx_c, top_c, link_color, 1.35, fid_esc)

    # Boîtes individus
    role_style = {
        "prenoms": ("8.4", "400"),
        "nom": ("9.0", "700"),
        "birt": ("7.6", "400"),
        "deat": ("7.6", "400"),
    }
    for pid, d in distances.items():
        x, y = pos[pid]
        w, h = sizes[pid]
        ls = lines_map[pid]
        fams_attr = escape(",".join(sorted(pid_to_fams.get(pid, set()))))
        fill = "#0f172a" if d == 0 else ("#1d4ed8" if d == 1 else "#ffffff")
        stroke = "#0f172a" if d == 0 else "#475569"
        txt_fill = "#ffffff" if d in (0, 1) else "#0f172a"
        sub_fill = "#dbeafe" if d in (0, 1) else "#475569"

        svg_items.append(f'<g class="node" data-pid="{escape(pid)}" data-fams="{fams_attr}" style="cursor:pointer">')
        svg_items.append(
            f'<rect x="{x - w/2:.1f}" y="{y - h/2:.1f}" width="{w:.1f}" height="{h}" rx="4" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{2 if d == 0 else 1}"/>'
        )
        top_txt = y - h / 2 + 10.5
        for i, (txt, role) in enumerate(ls):
            fsize, fweight = role_style[role]
            color = txt_fill if role in ("prenoms", "nom") else sub_fill
            svg_items.append(
                f'<text x="{x:.1f}" y="{top_txt + i * line_h:.1f}" text-anchor="middle" '
                f'font-size="{fsize}" font-weight="{fweight}" fill="{color}" font-family="system-ui, sans-serif">{escape(txt)}</text>'
            )
        svg_items.append("</g>")

    root_name = escape(individuals[root_id]["name"])
    return f"""<!doctype html>
<html lang="fr">
<meta charset="utf-8">
<title>Arbre des relations — {root_name} (distance {max_dist})</title>
<style>
  body {{ margin: 0; font-family: system-ui, sans-serif; background: #f8fafc; }}
  .bar {{ position: fixed; top: 8px; left: 8px; background: rgba(255,255,255,0.96);
          border: 1px solid #cbd5e1; border-radius: 7px; padding: 6px 10px; font-size: 11.5px; z-index: 10; }}
  .badge-demo {{ display: inline-block; background: #dc2626; color: #fff; font-weight: 700;
                  border-radius: 3px; padding: 0 5px; font-size: 10px; margin-right: 4px; }}
  .dimmed {{ opacity: 0.16; transition: opacity 0.15s ease; }}
  .active-line {{ stroke-width: 2.6 !important; opacity: 1 !important; }}
  .node, .union-badge, .rel-line, .rel-halo {{ transition: opacity 0.15s ease; }}
</style>
<div class="bar">
  <strong>{root_name}</strong> — Dist. max : {max_dist} | Gén. : {len(sorted_gens)} | Individus : {len(distances)} |
  <span class="badge-demo">&amp;jj/mm/aaaa</span>Union sous le couple · <em>Survolez une fiche ou une union pour isoler ses liens</em>
</div>
<svg width="{svg_w:.1f}" height="{svg_h:.1f}" xmlns="http://www.w3.org/2000/svg">
  {"".join(svg_items)}
</svg>
<script>
(() => {{
  const lines = Array.from(document.querySelectorAll('.rel-line'));
  const halos = Array.from(document.querySelectorAll('.rel-halo'));
  const badges = Array.from(document.querySelectorAll('.union-badge'));
  const nodes = Array.from(document.querySelectorAll('.node'));

  function highlightFams(famSet) {{
    if (!famSet || famSet.size === 0) {{
      [...lines, ...halos, ...badges, ...nodes].forEach(el => {{
        el.classList.remove('dimmed', 'active-line');
      }});
      return;
    }}
    lines.forEach(el => {{
      const match = famSet.has(el.dataset.fam);
      el.classList.toggle('dimmed', !match);
      el.classList.toggle('active-line', match);
    }});
    halos.forEach(el => el.classList.toggle('dimmed', !famSet.has(el.dataset.fam)));
    badges.forEach(el => el.classList.toggle('dimmed', !famSet.has(el.dataset.fam)));
    nodes.forEach(el => {{
      const nf = (el.dataset.fams || '').split(',').filter(Boolean);
      el.classList.toggle('dimmed', !nf.some(f => famSet.has(f)));
    }});
  }}

  nodes.forEach(n => {{
    n.addEventListener('mouseenter', () => {{
      const fs = new Set((n.dataset.fams || '').split(',').filter(Boolean));
      highlightFams(fs);
      n.classList.remove('dimmed');
    }});
    n.addEventListener('mouseleave', () => highlightFams(null));
  }});

  badges.forEach(b => {{
    b.addEventListener('mouseenter', () => highlightFams(new Set([b.dataset.fam])));
    b.addEventListener('mouseleave', () => highlightFams(null));
  }});
}})();
</script>
</html>"""


if __name__ == "__main__":
    GED_PATH = "arbre.ged"
    ROOT_ID = "@I75@"
    MAX_DIST = 3
    OUT_HTML = "sorties/arbre_relations_generations.html"

    ind, fam = parse_gedcom(GED_PATH)
    distances, generations, active_fams = collect_subgraph(ROOT_ID, ind, fam, max_dist=MAX_DIST)
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(render_family_tree_html(ROOT_ID, ind, distances, generations, active_fams, MAX_DIST))
    print(f"Arbre généré : {OUT_HTML}")
