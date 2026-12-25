from collections import deque
from html import escape

from gedcom import (
    SORTIES, ancestors_of, argument_parser, birth_key, collect_subgraph, find_implexes, load_from_args, men_first,
    person_lines,
)
from implexes import implexe_attributes, implexe_info, implexe_svg
from page_html import HOVER_SCRIPT, HOVER_STYLE, build_page


def plan_unions(active_fams: dict, pos: dict, sizes: dict, generations: dict) -> dict:
    """Répartit les unions d'une même génération pour que les remariages ne se recouvrent pas.

    Retourne {famille: {"gen", "legs", "level", "badge_x", "badge_w", "badge_txt"}} :
    - legs : abscisse du trait de chaque conjoint, écartée s'il a plusieurs unions ;
    - level : 0 juste sous le couple, puis de plus en plus bas pour les unions qui se chevauchent ;
    - badge_x : centre de la pastille, décalé si un trait d'une autre union passerait dessus.
    """
    gap = 4
    plans = {}
    slots = {}  # individu -> [(ordre de gauche à droite, famille)]
    for idx, (fid, fam) in enumerate(active_fams.items()):
        ps = fam["parents"]
        if len(ps) >= 2:
            a, b = sorted(ps[:2], key=lambda pid: pos[pid][0])
            span = pos[b][0] - pos[a][0]
            slots.setdefault(a, []).append(((2, -span, -idx), fid))  # vers la droite : la plus large d'abord
            slots.setdefault(b, []).append(((0, span, idx), fid))  # vers la gauche : la plus étroite d'abord
            txt = f"&amp;{escape(fam['MARR'])}" if fam["MARR"] else "&amp;"
            plans[fid] = {
                "gen": max(generations[a], generations[b]), "couple": (a, b), "legs": {}, "order": (span, idx),
                "badge_txt": txt, "badge_w": max(32, min(len(txt), 16) * 5.6 + max(0, len(txt) - 16) * 4.2 + 10),
            }
        elif ps:
            slots.setdefault(ps[0], []).append(((1, 0, idx), fid))

    solo_stems = {}  # descendance d'un parent seul : trait vertical à éviter
    for pid, items in slots.items():
        items.sort()
        step = min(10, sizes[pid][0] / (len(items) + 1))
        for k, (_, fid) in enumerate(items):
            x = pos[pid][0] + (k - (len(items) - 1) / 2) * step
            if fid in plans:
                plans[fid]["legs"][pid] = x
            else:
                solo_stems.setdefault(generations[pid], {})[fid] = x

    by_gen = {}
    for fid, plan in plans.items():
        by_gen.setdefault(plan["gen"], []).append(fid)

    for g, fids in by_gen.items():
        # Les unions les plus étroites restent en haut, les plus larges passent dessous
        fids.sort(key=lambda f: plans[f]["order"])
        placed = []
        for fid in fids:
            plan = plans[fid]
            xs = sorted(plan["legs"].values())
            mid, half = (xs[0] + xs[1]) / 2, plan["badge_w"] / 2
            x0, x1 = min(xs[0], mid - half), max(xs[1], mid + half)
            plan["level"] = max((lv + 1 for a, b, lv in placed if a < x1 + gap and x0 < b + gap), default=0)
            placed.append((x0, x1, plan["level"]))

        for fid in sorted(fids, key=lambda f: plans[f]["level"]):
            plan = plans[fid]
            lv, half = plan["level"], plan["badge_w"] / 2
            obstacles = list(solo_stems.get(g, {}).values())
            for other in fids:
                if plans[other]["level"] > lv:
                    obstacles.extend(plans[other]["legs"].values())
                elif plans[other]["level"] < lv and active_fams[other]["children"]:
                    obstacles.append(plans[other]["badge_x"])
            xs = sorted(plan["legs"].values())
            mid = (xs[0] + xs[1]) / 2
            room = max(0, (xs[1] - xs[0]) / 2 - half)
            shifts = [0] + [sign * d for d in range(4, int(room) + 1, 4) for sign in (1, -1)]
            plan["badge_x"] = next(
                (mid + d for d in shifts if all(abs(mid + d - o) >= half + gap for o in obstacles)), mid
            )

    for stems in solo_stems.values():
        for fid, x in stems.items():
            plans[fid] = {"stem_x": x}
    return plans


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

    def sibling_key(u, fid):
        """Rang d'une case dans la fratrie fid : date de naissance, puis ordre du fichier."""
        kids = active_fams[fid]["children"]
        return min((birth_key(individuals[p]), kids.index(p)) for p in u["members"] if child_to_fam.get(p) == fid)

    ancestors = ancestors_of(root_id, active_fams)
    couple_fams = []
    for fid, fam in active_fams.items():
        ps = fam["parents"]
        if len(ps) >= 2 and generations.get(ps[0]) == generations.get(ps[1]):
            p1, p2 = sorted(ps[:2], key=lambda x: (distances[x], individuals[x]["name"]))
            if p1 in ancestors and p2 in ancestors:  # couple d'ancêtres : l'homme à gauche
                p1, p2 = men_first(ps[:2], individuals)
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
            # Frères et sœurs sans parents affichés : triés par naissance entre les places qu'ils occupent
            for fid, fam in active_fams.items():
                if not fam["parents"]:
                    slots = [i for i, u in enumerate(g_units) if any(child_to_fam.get(p) == fid for p in u["members"])]
                    for i, u in zip(slots, sorted((g_units[i] for i in slots), key=lambda u: sibling_key(u, fid))):
                        g_units[i] = u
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

            # Regroupe les enfants par famille d'origine (sans mélanger deux familles), de l'aîné au plus jeune
            ordered_c = []
            used_c = set()
            for fid, center_x in sorted(fam_centers.items(), key=lambda kv: kv[1]):
                kids = [u for u in c_units if id(u) not in used_c and any(child_to_fam.get(p) == fid for p in u["members"])]
                if not kids:
                    continue
                kids.sort(key=lambda u: sibling_key(u, fid))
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

    # Unions : une ligne supplémentaire par niveau quand des remariages se chevauchent
    level_h = union_badge_h + 6
    unions = plan_unions(active_fams, pos, sizes, generations)
    extra_h = {g: 0 for g in sorted_gens}
    for plan in unions.values():
        if "level" in plan:
            extra_h[plan["gen"]] = max(extra_h[plan["gen"]], plan["level"] * level_h)
    offset = 0
    for g in sorted_gens:
        row_y[g] += offset
        offset += extra_h[g]
    pos = {pid: (x, row_y[generations[pid]]) for pid, (x, _) in pos.items()}

    min_left = min(pos[pid][0] - sizes[pid][0] / 2 for pid in pos)
    shift_x = (left_label_w + margin_x) - min_left
    for pid in pos:
        pos[pid] = (pos[pid][0] + shift_x, pos[pid][1])
    for plan in unions.values():
        if "stem_x" in plan:
            plan["stem_x"] += shift_x
        else:
            plan["badge_x"] += shift_x
            plan["legs"] = {pid: x + shift_x for pid, x in plan["legs"].items()}

    # Hauteur des pastilles : juste sous le couple, ou sous toute la rangée si le trait
    # passe sous d'autres fiches ou partage sa place avec un autre niveau
    union_bottom = {}
    for g in sorted_gens:
        plans = [plan for plan in unions.values() if plan.get("gen") == g]
        row_bottom = row_y[g] + max(sizes[pid][1] for pid in gen_layers[g]) / 2
        for plan in plans:
            a, b = plan["couple"]
            crosses = extra_h[g] > 0 or any(pos[a][0] < pos[pid][0] < pos[b][0] for pid in gen_layers[g])
            bottom = row_bottom if crosses else max(pos[pid][1] + sizes[pid][1] / 2 for pid in (a, b))
            plan["badge_y"] = bottom + 4 + plan["level"] * level_h
        union_bottom[g] = max((plan["badge_y"] + union_badge_h for plan in plans), default=0)

    max_right = max(pos[pid][0] + sizes[pid][0] / 2 for pid in pos)
    svg_w = max_right + margin_x
    svg_h = max(row_y[g] + max_box_h_by_gen[g] / 2 + extra_h[g] for g in sorted_gens) + margin_bottom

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
        band_h = bh + (row_gap_y - 44) + extra_h[g]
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

    def add_trace(fid_esc, pid, path_d):
        """Tronçon entre une union et un de ses membres (ou plusieurs, séparés par des virgules), visible seulement sur un plus court chemin."""
        traces.append(f'<path class="trace" data-fam="{fid_esc}" data-pids="{escape(pid)}" d="{path_d}"/>')

    # Palette légère pour mieux distinguer les familles qui se croisent
    fam_palette = ["#475569", "#0f766e", "#7c3aed", "#b45309", "#1d4ed8", "#be123c"]

    # Unions (SOUS le couple) + filiations en escalier avec halo
    # Barres de fratrie : hauteurs différentes pour les familles voisines d'une même génération
    lanes = {}
    for fids in fams_by_parent_gen.values():
        fids.sort(key=lambda f: unions[f].get("badge_x", unions[f].get("stem_x")))
        lanes.update({fid: k % 5 for k, fid in enumerate(fids)})

    badges, traces = [], []  # dessinés après tous les traits
    for fam_idx, (fid, fam) in enumerate(active_fams.items()):
        fid_esc = escape(fid)
        parents = fam["parents"]
        children = fam["children"]
        link_color = fam_palette[fam_idx % len(fam_palette)]
        lane_offset = (lanes.get(fid, fam_idx % 5) - 2) * 5.0

        if len(parents) >= 2:
            plan = unions[fid]
            p1, p2 = plan["couple"]
            x1, x2 = plan["legs"][p1], plan["legs"][p2]
            badge_x, badge_y, badge_w = plan["badge_x"], plan["badge_y"], plan["badge_w"]
            line_y = badge_y + union_badge_h / 2

            path_d = (
                f"M {x1:.1f} {pos[p1][1] + sizes[p1][1]/2:.1f} L {x1:.1f} {line_y:.1f} "
                f"L {x2:.1f} {line_y:.1f} L {x2:.1f} {pos[p2][1] + sizes[p2][1]/2:.1f}"
            )
            svg_items.append(
                f'<path class="rel-halo" data-fam="{fid_esc}" d="{path_d}" fill="none" stroke="#f8fafc" stroke-width="4.4" stroke-linejoin="round"/>'
            )
            svg_items.append(
                f'<path class="rel-line" data-fam="{fid_esc}" d="{path_d}" fill="none" stroke="#dc2626" stroke-width="1.6" stroke-linejoin="round"/>'
            )

            for p in (p1, p2):
                add_trace(
                    fid_esc, p, f"M{plan['legs'][p]:.1f} {pos[p][1] + sizes[p][1] / 2:.1f}V{line_y:.1f}H{badge_x:.1f}"
                )

            badges.append(
                f'<g class="union-badge" data-fam="{fid_esc}" style="cursor:pointer">'
                f'<rect x="{badge_x - badge_w/2:.1f}" y="{badge_y:.1f}" width="{badge_w:.1f}" height="{union_badge_h}" rx="4" '
                f'fill="#dc2626" stroke="#991b1b" stroke-width="0.8"/>'
                f'<text x="{badge_x:.1f}" y="{badge_y + 11:.1f}" text-anchor="middle" '
                f'font-size="8" font-weight="700" fill="#ffffff" font-family="system-ui, sans-serif">{plan["badge_txt"]}</text>'
                f'</g>'
            )
            anchor_x, anchor_y = badge_x, badge_y + union_badge_h
        elif len(parents) == 1:
            anchor_x, anchor_y = unions[fid]["stem_x"], pos[parents[0]][1] + sizes[parents[0]][1] / 2
        else:
            anchor_x, anchor_y = None, None

        if children:
            child_pts = []
            for cid in children:
                cx_c, cy_c = pos[cid]
                top_c = cy_c - sizes[cid][1] / 2
                child_pts.append((cx_c, top_c, cid))
            child_pts.sort(key=lambda t: t[0])

            min_cx, max_cx = child_pts[0][0], child_pts[-1][0]
            min_top = min(t[1] for t in child_pts)

            if anchor_x is not None:
                raw_bus_y = anchor_y + (min_top - anchor_y) * 0.5 + lane_offset
                bus_top = max(anchor_y, union_bottom[max(generations[p] for p in parents)]) + 6
                bus_y = max(bus_top, min(min_top - 6, raw_bus_y))
                add_halo_line(anchor_x, anchor_y, anchor_x, bus_y, link_color, 1.35, fid_esc)
                bar_left, bar_right = min(min_cx, anchor_x), max(max_cx, anchor_x)
            else:
                bus_y = max(18, min_top - 12 + lane_offset)
                bar_left, bar_right = min_cx, max_cx

            if bar_right - bar_left > 0.5:
                add_halo_line(bar_left, bus_y, bar_right, bus_y, link_color, 1.35, fid_esc)
            # Sans parents affichés, les tronçons se rejoignent au milieu de la barre
            start_x = anchor_x if anchor_x is not None else (min_cx + max_cx) / 2
            if anchor_x is not None:  # partie commune à tous les enfants
                add_trace(fid_esc, ",".join(children), f"M{anchor_x:.1f} {anchor_y:.1f}V{bus_y:.1f}")
            for cx_c, top_c, cid in child_pts:
                add_halo_line(cx_c, bus_y, cx_c, top_c, link_color, 1.35, fid_esc)
                add_trace(fid_esc, cid, f"M{start_x:.1f} {bus_y:.1f}H{cx_c:.1f}V{top_c:.1f}")

    svg_items.extend(traces + badges)

    # Boîtes individus
    role_style = {
        "prenoms": ("8.4", "400"),
        "nom": ("9.0", "700"),
        "birt": ("7.6", "400"),
        "deat": ("7.6", "400"),
    }
    several, convergences = find_implexes(root_id, active_fams)
    attributes = implexe_attributes(root_id, active_fams)
    for pid, d in distances.items():
        x, y = pos[pid]
        w, h = sizes[pid]
        ls = lines_map[pid]
        fams_attr = escape(",".join(sorted(pid_to_fams.get(pid, set()))))
        fill = "#0f172a" if d == 0 else ("#1d4ed8" if d == 1 else "#ffffff")
        stroke = "#0f172a" if d == 0 else "#475569"
        txt_fill = "#ffffff" if d in (0, 1) else "#0f172a"
        sub_fill = "#dbeafe" if d in (0, 1) else "#475569"

        root_attr = " data-racine" if pid == root_id else ""
        svg_items.append(
            f'<g class="node" data-pid="{escape(pid)}" data-nom="{escape(individuals[pid]["name"])}" '
            f'data-fams="{fams_attr}"{root_attr}{attributes.get(pid, "")} style="cursor:pointer">'
        )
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
        if pid in several:
            svg_items.append(implexe_svg(x, y - h / 2, (w, h), several[pid], pid in convergences))
        svg_items.append("</g>")

    name = individuals[root_id]["name"]
    info = (
        f"<strong>{escape(name)}</strong> — Dist. max : {max_dist} | Gén. : {len(sorted_gens)} | "
        f'Individus : {len(distances)} | <span class="badge-demo">&amp;jj/mm/aaaa</span>Union sous le couple · '
        f"{implexe_info(root_id, active_fams)} · "
        "<em>Survolez une fiche ou une union pour isoler ses liens, "
        "cliquez sur une fiche pour voir son plus court chemin</em>"
    )
    return build_page(
        f"Arbre des relations — {name} (distance {max_dist})",
        "".join(svg_items), svg_w, svg_h, info,
        background="#f8fafc", extra_style=HOVER_STYLE, extra_script=HOVER_SCRIPT,
    )


if __name__ == "__main__":
    # Réglages par défaut, modifiables aussi en ligne de commande (voir --help)
    GED_PATH = "arbre.ged"
    ROOT_ID = "@I75@"
    MAX_DIST = 3

    args = argument_parser("Graphe des relations d'une personne (HTML).", GED_PATH, ROOT_ID, MAX_DIST).parse_args()
    ind, fam, root_id = load_from_args(args)
    distances, generations, active_fams = collect_subgraph(root_id, ind, fam, max_dist=args.distance)

    out_html = SORTIES / "arbre_relations_generations.html"
    out_html.write_text(
        render_family_tree_html(root_id, ind, distances, generations, active_fams, args.distance), encoding="utf-8"
    )
    print(f"Graphe généré :\n  {out_html}")
