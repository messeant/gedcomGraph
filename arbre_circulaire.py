"""Arbre des ascendants autour de la personne de départ, en deux pages HTML : éventail (180°) et sunburst (360°).

Les angles sont en radians, comptés depuis le haut dans le sens des aiguilles d'une montre.
"""
import re
from html import escape
from math import cos, degrees, hypot, inf, pi, sin, sqrt, tan

from arbre_genealogique import (
    PALETTE, build_ancestor_node, generations_valides, mark_implexes, text_width, tree_page, union_label,
)
from gedcom import SORTIES, argument_parser, ask, load_from_args

FONT_SIZE, LINE_H = 9.5, 12
PAD = 4  # marge entre un texte et le bord de sa case
BAND = 14  # épaisseur de la bande qui porte la date d'union
MARGIN = 14  # marge autour du dessin
MAX_SCALE = 6.0  # agrandissement maximal des textes
MAX_GROWTH = 1.15  # un anneau n'est pas écrit beaucoup plus gros que ceux qu'il entoure
MAX_GENERATIONS = 10  # le nombre de places double à chaque génération : 1024 à la dixième

ROOT_FILL = "#e2e8f0"
PARENT_FILLS = ["#d5f3f6", "#ffe8d2"]  # père, mère
BRANCH_FILLS = ["#dbeafe", "#dcfce7", "#fef3c7", "#fce7f3"]  # une teinte par grand-parent, gardée par ses ancêtres
BORDER = "#94a3b8"
EMPTY_FILL, EMPTY_BORDER = "#f8fafc", "#cbd5e1"  # places des ancêtres absents
NO_PARENTS_COLOR = "#1d4ed8"  # nom d'un ancêtre sans parents connus, comme dans les autres arbres

# Descendance au clic. Chaque case .case[data-place] porte sa place : le rang (0 père, 1 mère) de chaque parent depuis
# la personne de départ, qui a la place vide. Les descendants d'une case sont donc les débuts de sa place, et la bande
# .union[data-place] a la place de l'enfant. Un ancêtre répété a plusieurs cases de même data-pid : une par lignée.
LINEAGE_STYLE = """
  .case[data-pid] { cursor: pointer; }
  .case, .union { transition: opacity 0.15s ease; }
  .estompe { opacity: 0.25; }
  .lignee { fill: none; stroke-width: 3.5; stroke-linejoin: round; vector-effect: non-scaling-stroke;
            pointer-events: none; }
  #chemin { font-weight: 600; color: #15803d; }
"""
LINEAGE_SCRIPT = """
(() => {
  const arbre = document.getElementById('arbre');
  const texte = document.getElementById('chemin');
  const cases = Array.from(arbre.querySelectorAll('.case'));
  const unions = Array.from(arbre.querySelectorAll('.union'));
  // Comme dans les graphes : une couleur par lignée, vert pour les parties communes ou s'il y a trop de lignées
  const COMMUN = '#16a34a', COULEURS = ['#2563eb', '#c026d3', '#a16207', '#0891b2', '#7c3aed', '#be123c'];
  let choisi = null, contours = [];

  function effacer() {
    choisi = null;
    texte.textContent = '';
    contours.forEach(c => c.remove());
    contours = [];
    [...cases, ...unions].forEach(el => el.classList.remove('estompe'));
  }

  function montrer(clic) {
    effacer();
    if (!clic.dataset.place) return;  // la personne de départ n'a pas de descendance dans l'arbre
    choisi = clic.dataset.pid;
    const places = cases.filter(c => c.dataset.pid === choisi).map(c => c.dataset.place);
    places.sort((a, b) => a.length - b.length);
    const couleur = i => places.length > 1 && places.length <= COULEURS.length ? COULEURS[i] : COMMUN;
    const surligner = (el, passe) => {
      const lignees = places.flatMap((p, i) => passe(p) ? [i] : []);
      el.classList.toggle('estompe', !lignees.length);
      if (!lignees.length) return;
      // Contour dessiné par-dessus l'arbre, pour ne pas être recouvert par les cases voisines
      const contour = el.querySelector(':scope > path, :scope > circle').cloneNode();
      contour.removeAttribute('stroke-width');
      contour.setAttribute('class', 'lignee');
      contour.setAttribute('stroke', lignees.length === 1 ? couleur(lignees[0]) : COMMUN);
      contours.push(contour);
    };
    cases.forEach(c => surligner(c, p => p.startsWith(c.dataset.place)));
    unions.forEach(u => surligner(u, p => p !== u.dataset.place && p.startsWith(u.dataset.place)));
    // Les parties communes en dernier, pour que leur contour reste entier
    contours.sort((a, b) => (a.getAttribute('stroke') === COMMUN) - (b.getAttribute('stroke') === COMMUN));
    cases[0].parentNode.append(...contours);

    const nom = clic.querySelector('.node').dataset.nom;
    const generations = p => `${p.length} génération${p.length > 1 ? 's' : ''}`;
    texte.textContent = `${nom} : ${places.length > 1 ? `${places.length} lignées` : generations(places[0])}`;
    if (places.length > 1 && places.length <= COULEURS.length) places.forEach((p, i) => {
      const legende = document.createElement('span');
      legende.style.color = couleur(i);
      legende.textContent = ` ● ${generations(p)}`;
      texte.appendChild(legende);
    });
  }

  // Un clic qui termine un déplacement de l'arbre ne compte pas
  let appui = null;
  arbre.addEventListener('pointerdown', e => { appui = [e.clientX, e.clientY]; });
  arbre.addEventListener('click', e => {
    if (appui && Math.hypot(e.clientX - appui[0], e.clientY - appui[1]) >= 4) return;
    const clic = e.target.closest('.case[data-pid]');
    if (clic && clic.dataset.pid !== choisi) montrer(clic);
    else effacer();
  });
  addEventListener('keydown', e => { if (e.key === 'Escape') effacer(); });
})();
"""


def without_republican(individuals: dict, families: dict) -> None:
    """Retire des dates l'original républicain entre parenthèses ; la date convertie reste."""
    for record in (*individuals.values(), *families.values()):
        for event in ("BIRT", "DEAT", "MARR"):
            if record.get(event):
                record[event] = re.sub(r" \((?:[^()]* )?an \d+\)", "", record[event])


def prepare(node: dict) -> None:
    """Ajoute à chaque case "textes" : sa présentation complète, puis sur deux lignes, puis sur une seule.

    Une présentation est une liste de lignes, chacune faite de morceaux (texte, rôle).
    """
    names = [part for part in node["lines"] if part[1] in ("prenoms", "nom")]
    more = [part for part in node["lines"] if part[1] == "dates" and part[0] == "…"]
    others = [part for part in node["lines"] if part not in names and part not in more]
    node["textes"] = [
        [[part] for part in node["lines"]],
        [line for line in (names, others + more) if line],
        [names + others + more],
    ]
    node["boites"] = [
        (
            max(sum(text_width(f"{txt} ", role, FONT_SIZE) for txt, role in line) for line in lines) + 6,
            len(lines) * LINE_H + 3,
        )
        for lines in node["textes"]
    ]
    for k in node["children"]:
        prepare(k)


def share_angles(root: dict, opening: float) -> list:
    """Donne à chaque case son "secteur" (ses angles) ; retourne les cases par génération.

    Les parents se partagent également la place de leur enfant : dans une génération, toutes les places sont donc
    égales, qu'elles soient occupées ou non.
    """
    root["secteur"] = -opening / 2, opening / 2
    rows = [[root]]
    while kids := [k for node in rows[-1] for k in node["children"]]:
        for node in rows[-1]:
            start, end = node["secteur"]
            for i, k in enumerate(node["children"]):
                step = (end - start) / len(node["children"])
                k["secteur"] = start + i * step, start + (i + 1) * step
        rows.append(kids)
    return rows


def half_slope(node: dict) -> float:
    """Demi-largeur du secteur d'une case à la distance 1 ; infinie s'il est assez ouvert pour ne rien limiter."""
    start, end = node["secteur"]
    return tan((end - start) / 2) if end - start < pi - 1e-9 else inf


def union_ring(children: list, start: float, target: float) -> dict:
    """Bande des dates d'union, à partir du rayon start : le long de l'anneau si elles y tiennent, sinon du rayon."""
    labelled = [
        (text_width(union_label(node), "union", FONT_SIZE), node) for node in children if union_label(node)
    ]
    if not labelled:
        return {"union": start, "union_scale": 1.0, "union_along_radius": False, "inner": start + BAND}
    along_ring = min(
        ((node["secteur"][1] - node["secteur"][0]) * start - 2 * PAD) / width for width, node in labelled
    )
    if along_ring >= min(1.5, target):
        scale = min(target, along_ring)
        return {"union": start, "union_scale": scale, "union_along_radius": False, "inner": start + BAND * scale}
    slope = min(half_slope(node) for _, node in labelled)
    start = max(start, (LINE_H + PAD) / 2 / slope)
    scale = min(target, (2 * start * slope - PAD) / LINE_H)
    longest = max(width for width, _ in labelled)
    return {
        "union": start, "union_scale": scale, "union_along_radius": True, "inner": start + longest * scale + 2 * PAD,
    }


def text_ring(row: list, inner: float, target: float) -> dict:
    """Anneau d'une génération : même présentation, même orientation et même échelle pour toutes ses cases.

    La présentation la plus complète est gardée si elle s'écrit assez gros ; sinon, celle qui donne les textes les
    plus grands par rapport au rayon. L'anneau est éloigné du centre si la place manque pour la taille normale.
    """
    choices = []
    for layout in range(3):
        for along_radius in (False, True):
            boxes = [node["boites"][layout][::-1 if along_radius else 1] for node in row]
            slopes = [half_slope(node) for node in row]
            begin = max(inner, *((across + PAD) / 2 / s - PAD for (across, _), s in zip(boxes, slopes)))
            scale = min(
                target, *((2 * (begin + PAD) * s - PAD) / across for (across, _), s in zip(boxes, slopes))
            )
            outer = max(hypot(begin + PAD + deep * scale, across * scale / 2) for across, deep in boxes) + PAD
            choices.append({
                "inner": begin, "outer": outer, "scale": scale, "layout": layout, "along_radius": along_radius,
            })
        roomy = [c for c in choices if c["inner"] == inner and c["scale"] >= 0.8 * target]
        if roomy:
            return min(roomy, key=lambda c: c["outer"])
    return max(choices, key=lambda c: c["scale"] / c["outer"])


def compute_rings(rows: list, half_disc: bool, target: float) -> list:
    """Anneaux de chaque génération, avec des textes à l'échelle target, ou moins là où la place manque."""
    width, height = rows[0][0]["boites"][0]
    corner = hypot(width / 2, height + PAD) if half_disc else hypot(width / 2, height / 2)
    rings = [{"inner": 0.0, "outer": corner * target + PAD, "scale": target, "layout": 0, "along_radius": False}]
    for children, row in zip(rows, rows[1:]):
        union = union_ring(children, rings[-1]["outer"], target)
        ring = {**union, **text_ring(row, union["inner"], target)}
        # La bande des unions touche toujours son anneau ; une place restée libre agrandit les cases précédentes
        ring["union"] += ring["inner"] - union["inner"]
        rings[-1]["outer"] = ring["union"]
        rings.append(ring)
        target = max(1.0, min(target, ring["scale"] * MAX_GROWTH))
    return rings


def best_rings(rows: list, half_disc: bool) -> list:
    """Anneaux où les textes sont les plus grands par rapport au dessin entier.

    La moyenne harmonique des échelles évite de sacrifier une génération aux autres.
    """
    options = [compute_rings(rows, half_disc, 1 + i / 5) for i in range(int((MAX_SCALE - 1) * 5) + 1)]
    return max(options, key=lambda rings: len(rings) / sum(1 / r["scale"] for r in rings) / rings[-1]["outer"])


def text_distance(node: dict, ring: dict) -> float:
    """Distance du centre au milieu d'un texte : le milieu de l'anneau, ou au plus près si un coin dépassait."""
    across, deep = (side * ring["scale"] for side in node["boites"][ring["layout"]][::-1 if ring["along_radius"] else 1])
    nearest = max(ring["inner"] + PAD, (across + PAD) / 2 / half_slope(node))
    farthest = sqrt((ring["outer"] - PAD) ** 2 - (across / 2) ** 2)
    return max(nearest + deep / 2, min(farthest - deep / 2, (ring["inner"] + ring["outer"]) / 2))


def node_texts(node: dict, layout: int, is_root: bool) -> str:
    """Textes d'une case, centrés sur l'origine, avec le cadre d'un implexe où des lignées se rejoignent."""
    lines = node["textes"][layout]
    width, height = node["boites"][layout]
    out = []
    if node.get("cadre"):
        skipped = LINE_H if lines[0][0][0] == "…" else 0  # « … », sur sa propre ligne, reste hors du cadre
        out.append(
            f'<rect x="{1 - width / 2:.1f}" y="{0.5 - height / 2 + skipped:.1f}" width="{width - 2:.1f}" '
            f'height="{height - 1 - skipped:.1f}" rx="4" fill="{node["cadre"]}" fill-opacity="0.1" '
            f'stroke="{node["cadre"]}" stroke-width="1.6"/>'
        )
    for i, line in enumerate(lines):
        parts = []
        for txt, role in line:
            color, weight = PALETTE[role]
            if role == "implexe":
                color = node.get("cadre", color)
            elif role in ("prenoms", "nom") and not node["children"] and not node["hidden"]:
                color = NO_PARENTS_COLOR
            parts.append(f'<tspan fill="{color}" font-weight="{weight}">{escape(txt)}</tspan>')
        out.append(
            f'<text y="{11 - height / 2 + i * LINE_H:.1f}" text-anchor="middle" font-size="{FONT_SIZE}" '
            f'font-family="system-ui, sans-serif">{" ".join(parts)}</text>'
        )
    if not node["people"]:
        return "".join(out)
    root_attr = " data-racine" if is_root else ""
    return f'<g class="node" data-nom="{escape(node["people"][0][2])}"{root_attr}>{"".join(out)}</g>'


def render_circular(root: dict, opening: float, kind: str, implexes: tuple = (0, 0)) -> str:
    """Page de l'arbre des ascendants sur un secteur d'angle opening (pi : éventail, 2 * pi : cercle complet)."""
    half_disc = opening <= pi
    prepare(root)
    rings = best_rings(share_angles(root, opening), half_disc)
    # À 100 %, les plus petits textes ont leur taille normale
    zoom = 1 / min(ring["scale"] for ring in rings)
    line_width = f"{0.8 / zoom:.2f}"
    radius = rings[-1]["outer"]
    cx = cy = radius + MARGIN / zoom
    width = 2 * cx
    height = cy + MARGIN / zoom if half_disc else 2 * cy
    shapes = []
    labels = 0

    def point(r, angle):
        return f"{cx + r * sin(angle):.2f} {cy - r * cos(angle):.2f}"

    def arc(r, start, end):
        """Suite d'un tracé, de start à end ; en deux morceaux, car un arc SVG ne peut pas faire un tour complet."""
        sweep = int(end > start)
        return "".join(f"A{r:.2f} {r:.2f} 0 0 {sweep} {point(r, a)}" for a in ((start + end) / 2, end))

    def sector(inner, outer, start, end, fill, border=BORDER, places=1):
        """Case, coupée par des traits en plusieurs places égales si demandé."""
        cuts = [start + (end - start) * i / places for i in range(1, places)]
        shapes.append(
            f'<path d="M{point(inner, start)}L{point(outer, start)}{arc(outer, start, end)}'
            f'L{point(inner, end)}{arc(inner, end, start)}Z'
            + "".join(f"M{point(inner, a)}L{point(outer, a)}" for a in cuts)
            + f'" fill="{fill}" stroke="{border}" stroke-width="{line_width}"/>'
        )

    def write(content, scale, along_radius, distance, angle):
        """Écrit un contenu centré à la distance donnée du centre ; le texte n'est jamais à l'envers."""
        if along_radius:
            turn = angle - pi / 2 if angle >= 0 else angle + pi / 2
        else:
            turn = angle if abs(angle) <= pi / 2 else angle + pi
        shapes.append(
            f'<g transform="translate({point(distance, angle)}) rotate({degrees(turn):.2f}) scale({scale:.3f})">'
            f"{content}</g>"
        )

    def write_union(label, ring, angle):
        """Écrit une date d'union dans sa bande."""
        nonlocal labels
        begin, scale = ring["union"], ring["union_scale"]
        color, weight = PALETTE["union"]
        style = f'font-family="system-ui, sans-serif" fill="{color}" font-weight="{weight}" text-anchor="middle"'
        if ring["union_along_radius"]:
            text = f'<text y="3.3" font-size="{FONT_SIZE}" {style}>{escape(label)}</text>'
            write(text, scale, True, (begin + ring["inner"]) / 2, angle)
            return
        labels += 1
        upright = abs(angle) <= pi / 2
        r = begin + (3.8 if upright else BAND - 3.8) * scale
        half = min(pi, (text_width(label, "union", FONT_SIZE) * scale + 2 * PAD) / begin / 2)
        start, end = (angle - half, angle + half) if upright else (angle + half, angle - half)
        shapes.append(
            f'<path id="union{labels}" d="M{point(r, start)}{arc(r, start, end)}" fill="none"/>'
            f'<text font-size="{FONT_SIZE * scale:.2f}" {style}>'
            f'<textPath href="#union{labels}" startOffset="50%">{escape(label)}</textPath></text>'
        )

    def draw(node, level, place):
        """place : rang de chaque parent depuis la personne de départ ; les deux premiers donnent la teinte."""
        ring = rings[level]
        inner, outer = ring["inner"], ring["outer"]
        start, end = node["secteur"]
        middle = (start + end) / 2
        content = node_texts(node, ring["layout"], node is root)
        pid_attr = f' data-pid="{escape(node["pid"])}"' if node["pid"] else ""  # absent d'une case « ? »
        shapes.append(f'<g class="case" data-place="{"".join(map(str, place))}"{pid_attr}>')
        if level:
            fill = PARENT_FILLS[place[0] % 2] if level == 1 else BRANCH_FILLS[(2 * place[0] + place[1]) % 4]
            sector(inner, outer, start, end, fill)
            write(content, ring["scale"], ring["along_radius"], text_distance(node, ring), middle)
        elif half_disc:
            shapes.append(
                f'<path d="M{point(outer, start)}{arc(outer, start, end)}Z" fill="{ROOT_FILL}" stroke="{BORDER}" '
                f'stroke-width="{line_width}"/>'
            )
            write(content, ring["scale"], False, (PAD + node["boites"][0][1] / 2) * ring["scale"], 0)
        else:
            shapes.append(
                f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{outer:.2f}" fill="{ROOT_FILL}" stroke="{BORDER}" '
                f'stroke-width="{line_width}"/>'
            )
            write(content, ring["scale"], False, 0, 0)
        shapes.append("</g>")

        if not node["children"]:  # ancêtres absents : des cases vides, aussi larges que les autres
            for above in range(level + 1, len(rings)):
                empty = rings[above]
                sector(empty["inner"], empty["outer"], start, end, EMPTY_FILL, EMPTY_BORDER, 2 ** (above - level))
            return
        parents = rings[level + 1]
        shapes.append(f'<g class="union" data-place="{"".join(map(str, place))}">')
        sector(parents["union"], parents["inner"], start, end, "#ffffff")
        if union_label(node):
            write_union(union_label(node), parents, middle)
        shapes.append("</g>")
        for rank, k in enumerate(node["children"]):
            draw(k, level + 1, (*place, rank))

    draw(root, 0, ())
    shapes = [f'<g transform="scale({zoom:.4f})">', *shapes, "</g>"]
    return tree_page(
        root, None, kind, shapes, width * zoom, height * zoom, implexes,
        extra_style=LINEAGE_STYLE, extra_script=LINEAGE_SCRIPT,
    )


if __name__ == "__main__":
    # Réglages par défaut, modifiables en ligne de commande (voir --help) ou à l'écran
    GED_PATH = "arbre.ged"
    ROOT_ID = "@I531@"
    MAX_DIST = 3  # nombre de générations, ou "toutes"
    MAX_CHARS = 16  # longueur maximale d'une ligne de nom

    parser = argument_parser(
        "Arbre des ascendants en éventail et en sunburst (HTML). Les choix absents sont demandés à l'écran.",
        GED_PATH, ROOT_ID, demander=True,
    )
    parser.add_argument(
        "--distance", type=generations_valides,
        help=f"nombre de générations : 1 = parents, 2 = grands-parents…, ou « toutes » (par défaut : {MAX_DIST}) ; "
             f"{MAX_GENERATIONS} au plus",
    )
    args = parser.parse_args()

    ind, fam, root_id = load_from_args(args)
    distance = args.distance
    if distance is None:
        distance = ask("Nombre de générations, ou « toutes »", str(MAX_DIST), generations_valides)

    if distance == "toutes" or distance > MAX_GENERATIONS:
        distance = MAX_GENERATIONS
        print(f"Dessins circulaires limités à {MAX_GENERATIONS} générations.")

    without_republican(ind, fam)
    tree = build_ancestor_node(root_id, ind, fam, set(), MAX_CHARS, distance)
    implexes = mark_implexes(tree)

    out_fan = SORTIES / "arbre_eventail.html"
    out_fan.write_text(render_circular(tree, pi, "en éventail", implexes), encoding="utf-8")
    out_sunburst = SORTIES / "arbre_sunburst.html"
    out_sunburst.write_text(render_circular(tree, 2 * pi, "en sunburst", implexes), encoding="utf-8")

    print(f"Arbres générés (ascendants, générations : {distance}) :\n  {out_fan}\n  {out_sunburst}")
