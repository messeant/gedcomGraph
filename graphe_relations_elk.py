"""Graphe des relations d'une personne : page web dont les positions sont calculées par ELK (elkjs)."""
import json
from html import escape

from arbre_genealogique import text_width
from gedcom import (
    PROJET, SORTIES, ancestors_of, argument_parser, ask, birth_key, collect_subgraph, distance_valide, find_implexes,
    load_from_args, men_first, person_lines,
)
from graphe_relations_graphviz import (
    DIST_COLORS, RELATION_LABELS, RELATIONS, SEX_COLORS, UNION_BORDER, UNION_FILL, UNION_TEXT, cut_people, oui_non,
    relation_valide,
)
from graphe_relations_html import plan_unions
from page_html import HOVER_SCRIPT, HOVER_STYLE, build_page

ELK_JS = PROJET / "elkjs" / "elk.bundled.js"

FONT = {"prenoms": (8.4, 400), "nom": (9.0, 700), "birt": (7.6, 400), "deat": (7.6, 400)}  # taille, graisse
LINE_H = 11.5
COUPLE_GAP = 10  # entre deux conjoints
BADGE_H = 15
LEVEL_H = BADGE_H + 6  # entre deux unions superposées d'une même personne
FAMILY_COLORS = ["#475569", "#0f766e", "#7c3aed", "#b45309", "#1d4ed8", "#be123c"]
IMPLEXE_COLOR = "#ea580c"

ELK_OPTIONS = {
    "elk.algorithm": "layered",
    "elk.direction": "DOWN",
    "elk.edgeRouting": "ORTHOGONAL",
    "elk.partitioning.activate": "true",  # une partition par génération
    "elk.separateConnectedComponents": "false",
    # Les cases gardent l'ordre dans lequel elles sont déclarées
    "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
    "elk.layered.crossingMinimization.forceNodeModelOrder": "true",
    "elk.layered.crossingMinimization.greedySwitch.type": "OFF",  # sinon ELK permute encore des cases voisines
    "elk.layered.thoroughness": "1",  # ordre imposé : chercher longtemps à réduire les croisements serait inutile
    "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
    "elk.spacing.nodeNode": "14",
    "elk.spacing.edgeNode": "10",
    "elk.layered.spacing.nodeNodeBetweenLayers": "34",
    "elk.layered.spacing.edgeNodeBetweenLayers": "12",
    "elk.layered.spacing.edgeEdgeBetweenLayers": "7",
}

# Place les cases préparées par Python selon le calcul d'ELK, puis trace les liens
LAYOUT_SCRIPT = """
const dessin = (async () => {
  const svg = document.getElementById('arbre');
  const donnees = JSON.parse(document.getElementById('donnees').textContent);
  const creer = (nom, attributs, parent) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', nom);
    for (const [k, v] of Object.entries(attributs)) el.setAttribute(k, v);
    parent.appendChild(el);
    return el;
  };
  const etat = document.getElementById('compteur');
  etat.textContent = 'Calcul en cours…';
  await new Promise(suite => setTimeout(suite, 50));  // laisse le message s'afficher
  try {
    const plan = await new ELK().layout(donnees.graphe);
    const gauche = 90, haut = 20;
    const hauteurs = {};
    for (const n of plan.children) {
      document.getElementById(n.id).setAttribute('transform', `translate(${gauche + n.x} ${haut + n.y})`);
      const g = donnees.generations[n.id];
      if (g !== undefined) hauteurs[g] = Math.min(hauteurs[g] ?? Infinity, haut + n.y);
    }
    for (const [g, y] of Object.entries(hauteurs)) {
      const t = creer('text', { x: 14, y: y + 22, 'font-size': 10, fill: '#475569', 'font-family': 'system-ui, sans-serif' }, svg);
      t.textContent = `Gén. ${g > 0 ? '+' : ''}${g}`;
    }
    // Famille par famille : le contour clair détache les liens qui se croisent
    const traces = {}, troncons = [];
    for (const lien of plan.edges) {
      const infos = donnees.liens[lien.id];
      for (const s of lien.sections || []) {
        const points = [s.startPoint, ...(s.bendPoints || []), s.endPoint];
        const d = 'M' + points.map(p => `${gauche + p.x} ${haut + p.y}`).join('L');
        (traces[infos.famille + infos.couleur] ??= { ...infos, d: '' }).d += d;
        troncons.push({ ...infos, d });
      }
    }
    const zone = document.getElementById('liens');
    for (const t of Object.values(traces)) {
      const commun = { d: t.d, fill: 'none', 'stroke-linejoin': 'round', 'data-fam': t.famille };
      creer('path', { ...commun, class: 'rel-halo', stroke: '#f8fafc', 'stroke-width': 4.4 }, zone);
      creer('path', { ...commun, class: 'rel-line', stroke: t.couleur, 'stroke-width': 1.35 }, zone);
    }
    for (const t of troncons) {
      creer('path', { class: 'trace', d: t.d, 'data-fam': t.famille, 'data-pids': t.membre }, zone);
    }
    svg.dataset.largeur = plan.width + gauche + 20;
    svg.dataset.hauteur = plan.height + 2 * haut;
    etat.textContent = '';
  } catch (erreur) {
    etat.textContent = `Le calcul du graphe a échoué : ${erreur.message || erreur}`;
    throw erreur;
  }
})();
"""


def build_units(generations: dict, active_fams: dict, origins: dict) -> list:
    """Regroupe en une seule case les conjoints d'une même génération, remariages compris."""
    partners = {pid: [] for pid in generations}
    for fam in active_fams.values():
        for a in fam["parents"]:
            for b in fam["parents"]:
                if a != b and generations[a] == generations[b] and b not in partners[a]:
                    partners[a].append(b)

    units, used = [], set()
    for pid in generations:
        if pid in used:
            continue
        group, todo = [pid], [pid]
        while todo:
            for q in partners[todo.pop()]:
                if q not in group:
                    group.append(q)
                    todo.append(q)
        used.update(group)
        # La personne qui a le plus de conjoints sert de centre : le premier à sa gauche, les autres à sa droite
        center = max(group, key=lambda p: (len(partners[p]), p in origins))
        placed = {center}

        def branch(p):
            out = [p]
            for q in partners[p]:
                if q not in placed:
                    placed.add(q)
                    out += branch(q)
            return out

        sides = []
        for q in partners[center]:
            if q not in placed:
                placed.add(q)
                sides.append(branch(q))
        before = sides.pop(0)[::-1] if len(sides) > 1 else []
        units.append(before + [center] + [p for side in sides for p in side])
    return units


def order_units(
    root_id: str, individuals: dict, generations: dict, active_fams: dict, ascending: bool = False
) -> list:
    """Cases rangées de gauche à droite ; dans chaque fratrie, de l'aîné au plus jeune.

    Un couple dont les deux fratries sont affichées ne peut être que dans une seule : on choisit celle qui
    laisse le moins de frères et sœurs du mauvais côté.
    L'homme est à gauche dans les couples d'ancêtres, et dans toutes les unions si ascending est vrai.
    """
    origins = {}
    for fid, fam in active_fams.items():
        for c in fam["children"]:
            origins.setdefault(c, fid)
    units = build_units(generations, active_fams, origins)
    ancestors = ancestors_of(root_id, active_fams)
    man_left = {i for i, unit in enumerate(units) if ascending or sum(p in ancestors for p in unit) > 1}
    for i in man_left:
        units[i] = men_first(units[i], individuals)
    unit_of = {p: i for i, unit in enumerate(units) for p in unit}
    unions = {}
    for fid, fam in active_fams.items():
        for p in fam["parents"]:
            unions.setdefault(unit_of[p], []).append(fid)

    siblings = {
        fid: sorted(fam["children"], key=lambda c: birth_key(individuals[c])) for fid, fam in active_fams.items()
    }
    unit_origins = [list(dict.fromkeys(origins[p] for p in unit if p in origins)) for unit in units]
    kin = {fid: list(dict.fromkeys(unit_of[c] for c in siblings[fid])) for fid in active_fams}

    order, placed, started, done, host = [], set(), set(), set(), {}

    def misplaced(u, first, second, chosen):
        """Nombre de frères et sœurs du mauvais côté si first est dessinée à gauche de second."""
        if chosen == first:
            return kin[second].index(u)
        return len(kin[first]) - 1 - kin[first].index(u)

    def choose(u, options):
        first, second, chosen = min(options, key=lambda o: misplaced(u, *o))
        host[u] = chosen
        rank = {first: 0, second: 1}
        sides = [rank[origins[p]] for p in units[u] if origins.get(p) in rank]
        if sides[0] > sides[-1] and u not in man_left:
            units[u].reverse()
        return first, second

    def place(u):
        if u not in placed:
            placed.add(u)
            order.append(u)

    def place_children(fid):
        for u in kin[fid]:
            others = [f for f in unit_origins[u] if f != fid and f not in done]
            if u not in host and u not in placed and others:
                choose(u, [(fid, others[0], fid), (fid, others[0], others[0])])
            if host.get(u, fid) == fid:
                place(u)

    def descend(group):
        fids = list(dict.fromkeys(f for u in group for f in unions.get(u, []) if f not in done))
        ready = [f for f in fids if all(unit_of[p] in placed for p in active_fams[f]["parents"])]
        done.update(ready)
        for f in ready:
            place_children(f)
        children = list(dict.fromkeys(u for f in ready for u in kin[f]))
        if children:
            descend(children)
        for u in group:
            visit_unit(u)
        for f in fids:
            visit_family(f)

    def visit_family(fid):
        if fid in done:
            return
        for p in active_fams[fid]["parents"]:
            visit_unit(unit_of[p])
        # Parents encore en attente de leur place : la famille sera reprise juste après eux
        if fid in done or any(unit_of[p] not in placed for p in active_fams[fid]["parents"]):
            return
        done.add(fid)
        place_children(fid)
        descend(kin[fid])

    def visit_unit(u):
        if u in started:
            return
        started.add(u)
        fids = unit_origins[u]
        if len(fids) == 2 and u not in host and not done.intersection(fids):
            a, b = fids
            options = [(a, b, a), (a, b, b), (b, a, a), (b, a, b)]
            # Homme à gauche : sa famille aussi (unit_origins suit l'ordre des conjoints)
            fids = choose(u, options[:2] if u in man_left else options)
        for fid in fids:
            visit_family(fid)
        place(u)
        descend([u])

    for pid in [root_id, *generations]:
        visit_unit(unit_of[pid])
    return [units[u] for u in order]


def implexe_svg(x: float, size: tuple, count: int, converges: bool) -> str:
    """Pastille « ×2 » au coin d'une fiche, avec un contour épais si les lignées se rejoignent à cette personne.

    Les couleurs sont dans "style" pour rester visibles quand la fiche est sur un plus court chemin.
    """
    w, h = size
    out = ""
    if converges:
        out = (
            f'<rect x="{x - w / 2 - 2.5:.1f}" y="-2.5" width="{w + 5:.1f}" height="{h + 5:.1f}" rx="8" '
            f'style="fill:none;stroke:{IMPLEXE_COLOR};stroke-width:3"/>'
        )
    text = f"×{count}"
    width = 7 + 5 * len(text)
    left = x + w / 2 + 5 - width
    fill, color = (IMPLEXE_COLOR, "#ffffff") if converges else ("#ffffff", "#c2410c")
    return out + (
        f'<g><title>{count} lignées mènent à cette personne</title>'
        f'<rect x="{left:.1f}" y="-8" width="{width}" height="11" rx="5.5" '
        f'style="fill:{fill};stroke:{IMPLEXE_COLOR};stroke-width:1"/>'
        f'<text x="{left + width / 2:.1f}" y="0.6" text-anchor="middle" font-size="8" font-weight="700" '
        f'fill="{color}" font-family="system-ui, sans-serif">{text}</text></g>'
    )


def person_svg(
    pid: str, x: float, size: tuple, ind: dict, dist: int, is_cut: bool, fams: list, implexe: str = "",
    attributes: str = "",
) -> str:
    """Fiche d'une personne ; x est son centre, dans le repère de sa case."""
    w, h = size
    fill = DIST_COLORS.get(dist, "#ffffff")
    border = SEX_COLORS.get(ind.get("SEX"), "#94a3b8")
    out = [
        f'<g class="node" data-pid="{escape(pid)}" data-nom="{escape(ind["name"])}" data-fams="{escape(",".join(fams))}"'
        f'{" data-racine" if dist == 0 else ""}{attributes} style="cursor:pointer">'
        f'<rect x="{x - w / 2:.1f}" y="0" width="{w:.1f}" height="{h:.1f}" rx="6" fill="{fill}" '
        f'stroke="{border}" stroke-width="1.6"/>'
    ]
    lines = person_lines(ind) + ([("…", "birt")] if is_cut else [])
    for i, (txt, role) in enumerate(lines):
        size_pt, weight = FONT[role]
        color = "#0f172a" if role in ("prenoms", "nom") else "#475569"
        out.append(
            f'<text x="{x:.1f}" y="{11 + i * LINE_H:.1f}" text-anchor="middle" font-size="{size_pt}" '
            f'font-weight="{weight}" fill="{color}" font-family="system-ui, sans-serif">{escape(txt)}</text>'
        )
    return "".join(out) + implexe + "</g>"


def trace_svg(fid: str, pids: list, d: str) -> str:
    """Tronçon entre une union et les membres pids, visible seulement sur un plus court chemin."""
    return f'<path class="trace" data-fam="{escape(fid)}" data-pids="{escape(",".join(pids))}" d="{d}"/>'


def badge_svg(fid: str, x: float, y: float, width: float, text: str) -> str:
    return (
        f'<g class="union-badge" data-fam="{escape(fid)}" style="cursor:pointer">'
        f'<rect x="{x - width / 2:.1f}" y="{y:.1f}" width="{width:.1f}" height="{BADGE_H}" rx="4" '
        f'fill="{UNION_FILL}" stroke="{UNION_BORDER}"/>'
        f'<text x="{x:.1f}" y="{y + 10.5:.1f}" text-anchor="middle" font-size="8" font-weight="600" '
        f'fill="{UNION_TEXT}" font-family="system-ui, sans-serif">{text}</text></g>'
    )


def build_graph(
    root_id: str, individuals: dict, distances: dict, generations: dict, active_fams: dict, cut: set,
    ascending: bool = False,
) -> tuple:
    """Prépare le graphe pour ELK ; retourne (données de la page, cases SVG)."""
    units = order_units(root_id, individuals, generations, active_fams, ascending)
    unit_of = {p: i for i, unit in enumerate(units) for p in unit}
    fams_of = {pid: [] for pid in distances}
    for fid, fam in active_fams.items():
        for p in fam["parents"] + fam["children"]:
            fams_of[p].append(fid)

    sizes = {}
    for pid in distances:
        lines = person_lines(individuals[pid])
        width = max(text_width(txt, role, FONT[role][0]) for txt, role in lines) + 12
        sizes[pid] = (max(74, width), (len(lines) + (pid in cut)) * LINE_H + 6)

    # Les cases sont mises bout à bout pour répartir les unions, puis chacune retrouve son propre repère
    pos, left, cursor = {}, [], 0.0
    for unit in units:
        left.append(cursor)
        for p in unit:
            pos[p] = (cursor + sizes[p][0] / 2, 0)
            cursor += sizes[p][0] + COUPLE_GAP
        cursor += 200

    # Si les parents ne sont pas de la même génération, l'union est dessinée sous celui de la plus récente
    hosts = {}
    for fid, fam in active_fams.items():
        level = max((generations[p] for p in fam["parents"]), default=0)
        hosts[fid] = {**fam, "parents": [p for p in fam["parents"] if generations[p] == level]}
    plans = plan_unions(hosts, pos, sizes, generations)

    unit_h = [max(sizes[p][1] for p in unit) for unit in units]
    row_h, bottoms = {}, {}
    for unit, h in zip(units, unit_h):
        g = generations[unit[0]]
        row_h[g] = max(row_h.get(g, 0), h)
    for fid, fam in hosts.items():
        if len(fam["parents"]) > 1:
            u = unit_of[fam["parents"][0]]
            bottoms[u] = max(bottoms.get(u, 0), unit_h[u] + 5 + plans[fid]["level"] * LEVEL_H + BADGE_H)
    for u, bottom in bottoms.items():
        g = generations[units[u][0]]
        row_h[g] = max(row_h[g], bottom)

    first_gen = min(generations.values()) - 1  # une rangée de plus pour les fratries sans parents affichés
    shapes = [[] for _ in units]
    nodes = []
    for u, unit in enumerate(units):
        g = generations[unit[0]]
        width = sum(sizes[p][0] for p in unit) + COUPLE_GAP * (len(unit) - 1)
        nodes.append({
            "id": f"case{u}", "width": round(width, 1), "height": round(row_h[g], 1), "ports": [],
            "layoutOptions": {"elk.portConstraints": "FIXED_POS", "elk.partitioning.partition": str(g - first_gen)},
        })

    edges, links = [], {}

    def port(node, x, y, side):
        pid = f"{node['id']}p{len(node['ports'])}"
        node["ports"].append({
            "id": pid, "x": round(x, 1), "y": round(y, 1), "width": 0, "height": 0,
            "layoutOptions": {"elk.port.side": side},
        })
        return pid

    def link(source, target, fid, color, member):
        eid = f"lien{len(edges)}"
        edges.append({"id": eid, "sources": [source], "targets": [target]})
        links[eid] = {"famille": fid, "couleur": color, "membre": member}

    top_ports = {}

    def top_port(pid):
        if pid not in top_ports:
            u = unit_of[pid]
            top_ports[pid] = port(nodes[u], pos[pid][0] - left[u], 0, "NORTH")
        return top_ports[pid]

    # Du parent le plus à gauche au plus à droite : ELK tient aussi compte de l'ordre des liens
    ranked = sorted(active_fams, key=lambda f: min((unit_of[p] for p in active_fams[f]["parents"]), default=-1))
    colors = {fid: FAMILY_COLORS[i % len(FAMILY_COLORS)] for i, fid in enumerate(active_fams)}
    extra_nodes, extra_shapes = [], []
    for fid in ranked:
        fam, parents = active_fams[fid], hosts[fid]["parents"]
        kids = sorted(fam["children"], key=lambda c: (unit_of[c], pos[c][0]))
        if not parents:
            node = {
                "id": f"fratrie{len(extra_nodes)}", "width": 40, "height": BADGE_H, "ports": [],
                "layoutOptions": {
                    "elk.portConstraints": "FIXED_POS",
                    "elk.partitioning.partition": str(min(generations[c] for c in kids) - 1 - first_gen),
                },
            }
            extra_nodes.append((min(unit_of[c] for c in kids), node))
            extra_shapes.append(f'<g id="{node["id"]}">{badge_svg(fid, 20, 0, 40, "fratrie")}</g>')
            source = port(node, 20, BADGE_H, "SOUTH")
        else:
            u = unit_of[parents[0]]
            h = row_h[generations[parents[0]]]
            plan, fid_attr = plans[fid], escape(fid)
            if len(parents) > 1:
                x = plan["badge_x"] - left[u]
                y = unit_h[u] + 5 + plan["level"] * LEVEL_H
                (a, xa), (b, xb) = plan["legs"].items()
                line_y = y + BADGE_H / 2
                shapes[u].append(
                    f'<path class="rel-line" data-fam="{fid_attr}" d="M{xa - left[u]:.1f} {sizes[a][1]:.1f}V{line_y:.1f}'
                    f'H{xb - left[u]:.1f}V{sizes[b][1]:.1f}" fill="none" stroke="#dc2626" stroke-width="1.4"/>'
                )
                for p, xp in plan["legs"].items():
                    d = f"M{xp - left[u]:.1f} {sizes[p][1]:.1f}V{line_y:.1f}H{x:.1f}"
                    shapes[u].append(trace_svg(fid, [p], d))
                shapes[u].append(badge_svg(fid, x, y, plan["badge_w"], plan["badge_txt"]))
                start = y + BADGE_H
            else:
                x, start = plan["stem_x"] - left[u], sizes[parents[0]][1]
            if kids and start < h:  # rejoint le bas de la case, d'où partent les liens d'ELK
                shapes[u].append(
                    f'<path class="rel-line" data-fam="{fid_attr}" d="M{x:.1f} {start:.1f}V{h:.1f}" fill="none" '
                    f'stroke="{colors[fid]}" stroke-width="1.35"/>'
                )
                shapes[u].append(trace_svg(fid, kids, f"M{x:.1f} {start:.1f}V{h:.1f}"))
            source = port(nodes[u], x, h, "SOUTH") if kids else None
            for p in fam["parents"]:
                if p not in parents:  # conjoint d'une génération plus ancienne
                    v = unit_of[p]
                    bottom = row_h[generations[p]]
                    px = pos[p][0] - left[v]
                    shapes[v].append(
                        f'<path class="rel-line" data-fam="{fid_attr}" d="M{px:.1f} {sizes[p][1]:.1f}V{bottom:.1f}" '
                        f'fill="none" stroke="#dc2626" stroke-width="1.4"/>'
                    )
                    shapes[v].append(trace_svg(fid, [p], f"M{px:.1f} {sizes[p][1]:.1f}V{bottom:.1f}"))
                    link(port(nodes[v], px, bottom, "SOUTH"), top_port(parents[0]), fid, "#dc2626", p)
        for c in kids:
            link(source, top_port(c), fid, colors[fid], c)

    several, convergences = find_implexes(root_id, active_fams)
    marks = {p: implexe_svg(pos[p][0] - left[unit_of[p]], sizes[p], n, p in convergences) for p, n in several.items()}
    attributes = {p: f' data-implexe="{n}"' for p, n in several.items()}
    if several:  # filiations suivies au clic pour montrer toutes les lignées
        parents_of = {}
        for fid, fam in active_fams.items():
            for c in fam["children"]:
                for p in fam["parents"]:
                    parents_of.setdefault(c, {}).setdefault(p, fid)
        for c in ancestors_of(root_id, active_fams) | {root_id}:
            pairs = ",".join(f"{fid}:{p}" for p, fid in parents_of.get(c, {}).items())
            attributes[c] = attributes.get(c, "") + f' data-parents="{escape(pairs)}"'
    drawn = []
    for u, unit in enumerate(units):
        people = "".join(
            person_svg(
                p, pos[p][0] - left[u], sizes[p], individuals[p], distances[p], p in cut, fams_of[p], marks.get(p, ""),
                attributes.get(p, ""),
            )
            for p in unit
        )
        drawn.append(f'<g id="case{u}">{"".join(shapes[u])}{people}</g>')
    extra_nodes.sort(key=lambda item: item[0])
    data = {
        "graphe": {"id": "racine", "layoutOptions": ELK_OPTIONS, "children": [n for _, n in extra_nodes] + nodes, "edges": edges},
        "generations": {f"case{u}": generations[unit[0]] for u, unit in enumerate(units)},
        "liens": links,
    }
    return data, "".join(extra_shapes + drawn)


def render_page(
    root_id: str, individuals: dict, distances: dict, generations: dict, active_fams: dict, cut: set, max_dist: int,
    kind: str, ascending: bool = False,
) -> str:
    data, shapes = build_graph(root_id, individuals, distances, generations, active_fams, cut, ascending)
    name = individuals[root_id]["name"]
    several, convergences = find_implexes(root_id, active_fams)
    implexes = "Implexes : aucun affiché"
    if several:
        implexes = (
            f"Implexes : {len(several)} ancêtres à plusieurs lignées (×2, ×3…), "
            f"dont {len(convergences)} où elles se rejoignent (contour orange) ; "
            "cliquez sur l'un d'eux pour voir toutes ses lignées"
        )
    info = (
        f"<strong>{escape(name)}</strong> — {kind} | Dist. max : {max_dist} | Individus : {len(distances)} | "
        "Bordure bleue : homme, rose : femme | … : famille non affichée | "
        f"{implexes} | "
        "<em>Survolez une fiche ou une union pour isoler ses liens, "
        "cliquez sur une fiche pour voir son plus court chemin</em>"
    )
    # « < » est codé pour qu'aucun texte du GEDCOM ne puisse fermer la balise
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    library = "/* elkjs — https://github.com/kieler/elkjs — licence EPL-2.0 */\n" + ELK_JS.read_text(encoding="utf-8")
    return build_page(
        f"Graphe des relations ELK — {name} (distance {max_dist})",
        f'<g id="liens"></g>{shapes}', 1000, 600, f'{info}<script type="application/json" id="donnees">{payload}</script>',
        background="#f8fafc", extra_style=HOVER_STYLE, extra_script=HOVER_SCRIPT,
        layout_script=f"{library}\n</script>\n<script>{LAYOUT_SCRIPT}",
    )


if __name__ == "__main__":
    # Réglages par défaut, modifiables aussi en ligne de commande (voir --help)
    GED_PATH = "arbre.ged"
    ROOT_ID = "@I75@"
    MAX_DIST = 3

    parser = argument_parser(
        "Graphe des relations d'une personne, disposé par ELK (page web, à imprimer pour obtenir un PDF). "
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
    args = parser.parse_args()
    if not ELK_JS.is_file():
        raise SystemExit(f"Bibliothèque ELK introuvable : {ELK_JS}")
    ind, fam, root_id = load_from_args(args)
    relation = args.relation or ask("Relations : 1 = les deux, 2 = ascendante, 3 = descendante", "1", relation_valide)
    fratrie = (args.fratrie or ask("Avec la fratrie (oncles, cousins, neveux…), oui ou non", "oui", oui_non)) == "oui"
    distance = args.distance
    if distance is None:
        distance = ask("Distance maximale, en nombre de liens", str(args.distance_defaut), distance_valide)
    graph = collect_subgraph(root_id, ind, fam, distance, relation, fratrie)
    further = collect_subgraph(root_id, ind, fam, distance + 1, relation, fratrie)[0]

    out_html = SORTIES / "arbre_relations_elk.html"
    page = render_page(
        root_id, ind, *graph, cut_people(ind, fam, graph[0], further), distance, RELATION_LABELS[relation, fratrie],
        relation == "ascendante",
    )
    out_html.write_text(page, encoding="utf-8")
    print(f"Graphe généré :\n  {out_html}")
