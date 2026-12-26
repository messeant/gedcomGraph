//! Arbre des ascendants autour de la personne de départ : éventail et sunburst (d'après `arbre_circulaire.py`).
//!
//! Les angles sont en radians, comptés depuis le haut dans le sens des aiguilles d'une montre.
use std::f64::consts::PI;
use std::fmt::Write;

use crate::arbre_genealogique::{palette, text_width, tree_page, union_label, Case, Ligne};
use crate::gedcom::{first_max, max_f64, min_f64, regex, Donnees};
use crate::page_html::{escape, Dessin, LINEAGE_SCRIPT, LINEAGE_STYLE};

const FONT_SIZE: f64 = 9.5;
const LINE_H: f64 = 12.0;
const PAD: f64 = 4.0; // marge entre un texte et le bord de sa case
const BAND: f64 = 14.0; // épaisseur de la bande qui porte la date d'union
const MARGIN: f64 = 14.0; // marge autour du dessin
const MAX_SCALE: f64 = 6.0; // agrandissement maximal des textes
const MAX_GROWTH: f64 = 1.15; // un anneau n'est pas écrit beaucoup plus gros que ceux qu'il entoure
/// Le nombre de places double à chaque génération : 1024 à la dixième.
pub const MAX_GENERATIONS: u32 = 10;

const ROOT_FILL: &str = "#e2e8f0";
const PARENT_FILLS: [&str; 2] = ["#d5f3f6", "#ffe8d2"]; // père, mère
const BRANCH_FILLS: [&str; 4] = ["#dbeafe", "#dcfce7", "#fef3c7", "#fce7f3"]; // une teinte par grand-parent
const BORDER: &str = "#94a3b8";
const EMPTY_FILL: &str = "#f8fafc"; // places des ancêtres absents
const EMPTY_BORDER: &str = "#cbd5e1";
const NO_PARENTS_COLOR: &str = "#1d4ed8"; // nom d'un ancêtre sans parents connus

/// Retire des dates l'original républicain entre parenthèses ; la date convertie reste.
pub fn without_republican(donnees: &mut Donnees) {
    let strip = |date: &mut String| {
        *date = regex!(r" \((?:[^()]* )?an \d+\)").replace_all(date, "").into_owned();
    };
    for ind in donnees.individus.values_mut() {
        strip(&mut ind.birt);
        strip(&mut ind.deat);
    }
    donnees.familles.values_mut().for_each(|fam| strip(&mut fam.marr));
}

/// Case de l'arbre, avec ses présentations possibles et sa place.
struct Place<'a> {
    node: &'a Case,
    /// Présentation complète, puis sur deux lignes, puis sur une seule : des lignes faites de morceaux.
    textes: [Vec<Vec<&'a Ligne>>; 3],
    boites: [(f64, f64); 3],
    secteur: (f64, f64),
    children: Vec<Place<'a>>,
}

fn is_more(part: &Ligne) -> bool {
    part.1 == "renvoi" || (part.1 == "dates" && part.0 == "…")
}

impl<'a> Place<'a> {
    /// Les parents se partagent également la place de leur enfant : dans une génération, toutes les places sont donc
    /// égales, qu'elles soient occupées ou non.
    fn new(node: &'a Case, (start, end): (f64, f64)) -> Self {
        let names: Vec<&Ligne> = node.lines.iter().filter(|p| matches!(p.1, "prenoms" | "nom")).collect();
        let others = node.lines.iter().filter(|p| !matches!(p.1, "prenoms" | "nom") && !is_more(p));
        let details: Vec<&Ligne> = others.chain(node.lines.iter().filter(|p| is_more(p))).collect();
        let textes = [
            node.lines.iter().map(|p| vec![p]).collect(),
            [names.clone(), details.clone()].into_iter().filter(|l| !l.is_empty()).collect(),
            vec![[names, details].concat()],
        ];
        let boites = [0, 1, 2].map(|i: usize| {
            let lines: &Vec<Vec<&Ligne>> = &textes[i];
            let width = |l: &Vec<&Ligne>| -> f64 {
                l.iter().map(|(txt, role)| text_width(&format!("{txt} "), role, FONT_SIZE)).sum()
            };
            (max_f64(lines.iter().map(width), 0.0) + 6.0, lines.len() as f64 * LINE_H + 3.0)
        });
        let step = (end - start) / node.children.len() as f64;
        let children = node.children.iter().enumerate();
        let children =
            children.map(|(i, k)| Place::new(k, (start + i as f64 * step, start + (i as f64 + 1.0) * step))).collect();
        Place { node, textes, boites, secteur: (start, end), children }
    }

    /// Demi-largeur du secteur à la distance 1 ; infinie s'il est assez ouvert pour ne rien limiter.
    fn half_slope(&self) -> f64 {
        let opening = self.secteur.1 - self.secteur.0;
        if opening < PI - 1e-9 { (opening / 2.0).tan() } else { f64::INFINITY }
    }

    /// (largeur en travers du rayon, profondeur) d'une présentation.
    fn boite(&self, layout: usize, along_radius: bool) -> (f64, f64) {
        let (w, h) = self.boites[layout];
        if along_radius { (h, w) } else { (w, h) }
    }
}

/// Anneau d'une génération ; "union" est le début de la bande des dates d'union qui le précède.
#[derive(Clone, Copy, Default)]
struct Anneau {
    union: f64,
    union_scale: f64,
    union_along_radius: bool,
    inner: f64,
    outer: f64,
    scale: f64,
    layout: usize,
    along_radius: bool,
}

/// Bande des dates d'union, à partir du rayon start : le long de l'anneau si elles y tiennent, sinon du rayon.
fn union_ring(children: &[&Place], start: f64, target: f64) -> Anneau {
    let labelled: Vec<(f64, &Place)> = children
        .iter()
        .filter(|p| !union_label(p.node).is_empty())
        .map(|p| (text_width(&union_label(p.node), "union", FONT_SIZE), *p))
        .collect();
    if labelled.is_empty() {
        return Anneau { union: start, union_scale: 1.0, inner: start + BAND, ..Default::default() };
    }
    let along_ring = min_f64(
        labelled.iter().map(|(width, p)| ((p.secteur.1 - p.secteur.0) * start - 2.0 * PAD) / width),
        f64::INFINITY,
    );
    if along_ring >= target.min(1.5) {
        let scale = target.min(along_ring);
        return Anneau { union: start, union_scale: scale, inner: start + BAND * scale, ..Default::default() };
    }
    let slope = min_f64(labelled.iter().map(|(_, p)| p.half_slope()), f64::INFINITY);
    let start = start.max((LINE_H + PAD) / 2.0 / slope);
    let scale = target.min((2.0 * start * slope - PAD) / LINE_H);
    let longest = max_f64(labelled.iter().map(|(width, _)| *width), 0.0);
    Anneau {
        union: start, union_scale: scale, union_along_radius: true, inner: start + longest * scale + 2.0 * PAD,
        ..Default::default()
    }
}

/// Anneau d'une génération : même présentation, même orientation et même échelle pour toutes ses cases.
///
/// La présentation la plus complète est gardée si elle s'écrit assez gros ; sinon, celle qui donne les textes les plus
/// grands par rapport au rayon. L'anneau est éloigné du centre si la place manque pour la taille normale.
fn text_ring(row: &[&Place], band: Anneau, target: f64) -> Anneau {
    let inner = band.inner;
    let mut choices: Vec<Anneau> = Vec::new();
    for layout in 0..3 {
        for along_radius in [false, true] {
            let boxes = || row.iter().map(|p| (p.boite(layout, along_radius), p.half_slope()));
            let begin = boxes().map(|((across, _), s)| (across + PAD) / 2.0 / s - PAD).fold(inner, f64::max);
            let scale =
                boxes().map(|((across, _), s)| (2.0 * (begin + PAD) * s - PAD) / across).fold(target, f64::min);
            let corner = |((across, deep), _): ((f64, f64), f64)| (begin + PAD + deep * scale).hypot(across * scale / 2.0);
            let outer = max_f64(boxes().map(corner), 0.0) + PAD;
            choices.push(Anneau { inner: begin, outer, scale, layout, along_radius, ..band });
        }
        let roomy = choices.iter().filter(|c| c.inner == inner && c.scale >= 0.8 * target);
        if let Some(best) = first_max(roomy, |c| -c.outer) {
            return *best;
        }
    }
    first_max(choices, |c| c.scale / c.outer).unwrap()
}

/// Anneaux de chaque génération, avec des textes à l'échelle target, ou moins là où la place manque.
fn compute_rings(rows: &[Vec<&Place>], half_disc: bool, mut target: f64) -> Vec<Anneau> {
    let (width, height) = rows[0][0].boites[0];
    let corner = if half_disc { (width / 2.0).hypot(height + PAD) } else { (width / 2.0).hypot(height / 2.0) };
    let mut rings = vec![Anneau { outer: corner * target + PAD, scale: target, ..Default::default() }];
    for pair in rows.windows(2) {
        let previous = rings.last_mut().unwrap();
        let band = union_ring(&pair[0], previous.outer, target);
        let mut ring = text_ring(&pair[1], band, target);
        // La bande des unions touche toujours son anneau ; une place restée libre agrandit les cases précédentes
        ring.union += ring.inner - band.inner;
        previous.outer = ring.union;
        rings.push(ring);
        target = target.min(ring.scale * MAX_GROWTH).max(1.0);
    }
    rings
}

/// Anneaux où les textes sont les plus grands par rapport au dessin entier.
///
/// La moyenne harmonique des échelles évite de sacrifier une génération aux autres.
fn best_rings(rows: &[Vec<&Place>], half_disc: bool) -> Vec<Anneau> {
    let steps = ((MAX_SCALE - 1.0) * 5.0) as usize;
    let options = (0..=steps).map(|i| compute_rings(rows, half_disc, 1.0 + i as f64 / 5.0));
    first_max(options, |rings| {
        rings.len() as f64 / rings.iter().map(|r| 1.0 / r.scale).sum::<f64>() / rings[rings.len() - 1].outer
    })
    .unwrap()
}

/// Distance du centre au milieu d'un texte : le milieu de l'anneau, ou au plus près si un coin dépassait.
fn text_distance(place: &Place, ring: &Anneau) -> f64 {
    let (across, deep) = place.boite(ring.layout, ring.along_radius);
    let (across, deep) = (across * ring.scale, deep * ring.scale);
    let nearest = (ring.inner + PAD).max((across + PAD) / 2.0 / place.half_slope());
    let farthest = ((ring.outer - PAD).powi(2) - (across / 2.0).powi(2)).sqrt();
    (nearest + deep / 2.0).max((farthest - deep / 2.0).min((ring.inner + ring.outer) / 2.0))
}

/// Textes d'une case, centrés sur l'origine, avec le cadre d'un implexe où des lignées se rejoignent.
fn node_texts(place: &Place, layout: usize, is_root: bool) -> String {
    let node = place.node;
    let lines = &place.textes[layout];
    let (width, height) = place.boites[layout];
    let mut out = String::new();
    if let Some(cadre) = node.cadre {
        let skipped = if is_more(lines[0][0]) { LINE_H } else { 0.0 }; // « … », sur sa ligne, reste hors du cadre
        write!(
            out,
            r#"<rect x="{:.1}" y="{:.1}" width="{:.1}" height="{:.1}" rx="4" fill="{cadre}" fill-opacity="0.1" stroke="{cadre}" stroke-width="1.6"/>"#,
            1.0 - width / 2.0, 0.5 - height / 2.0 + skipped, width - 2.0, height - 1.0 - skipped,
        ).unwrap();
    }
    for (i, line) in lines.iter().enumerate() {
        let mut id = String::new();
        let parts: Vec<String> = line
            .iter()
            .map(|(txt, role)| {
                let (mut color, weight) = palette(role);
                match *role {
                    "implexe" => color = node.cadre.unwrap_or(color),
                    "prenoms" | "nom" if node.children.is_empty() && !node.hidden => color = NO_PARENTS_COLOR,
                    "renvoi" => id = format!(r#" id="{}""#, node.renvoi.as_deref().unwrap_or_default()),
                    _ => {}
                }
                format!(r#"<tspan fill="{color}" font-weight="{weight}">{}</tspan>"#, escape(txt))
            })
            .collect();
        write!(
            out,
            r#"<text{id} y="{:.1}" text-anchor="middle" font-size="{FONT_SIZE}" font-family="system-ui, sans-serif">{}</text>"#,
            11.0 - height / 2.0 + i as f64 * LINE_H, parts.join(" "),
        ).unwrap();
    }
    let Some((_, _, name)) = node.people.first() else { return out };
    let root_attr = if is_root { " data-racine" } else { "" };
    format!(r#"<g class="node" data-nom="{}"{root_attr}>{out}</g>"#, escape(name))
}

struct Traceur {
    out: String,
    cx: f64,
    cy: f64,
    rings: Vec<Anneau>,
    half_disc: bool,
    line_width: String,
    labels: usize,
}

impl Traceur {
    fn point(&self, r: f64, angle: f64) -> String {
        format!("{:.2} {:.2}", self.cx + r * angle.sin(), self.cy - r * angle.cos())
    }

    /// Suite d'un tracé, de start à end ; en deux morceaux, car un arc SVG ne peut pas faire un tour complet.
    fn arc(&self, r: f64, start: f64, end: f64) -> String {
        let sweep = (end > start) as u8;
        [(start + end) / 2.0, end].map(|a| format!("A{r:.2} {r:.2} 0 0 {sweep} {}", self.point(r, a))).concat()
    }

    /// Case, coupée par des traits en plusieurs places égales si demandé.
    fn sector(&mut self, inner: f64, outer: f64, (start, end): (f64, f64), fill: &str, border: &str, places: usize) {
        let mut d = format!(
            "M{}L{}{}L{}{}Z",
            self.point(inner, start), self.point(outer, start), self.arc(outer, start, end),
            self.point(inner, end), self.arc(inner, end, start),
        );
        for i in 1..places {
            let a = start + (end - start) * i as f64 / places as f64;
            write!(d, "M{}L{}", self.point(inner, a), self.point(outer, a)).unwrap();
        }
        let width = &self.line_width;
        write!(self.out, r#"<path d="{d}" fill="{fill}" stroke="{border}" stroke-width="{width}"/>"#).unwrap();
    }

    /// Écrit un contenu centré à la distance donnée du centre ; le texte n'est jamais à l'envers.
    fn write(&mut self, content: &str, scale: f64, along_radius: bool, distance: f64, angle: f64) {
        let turn = if along_radius {
            if angle >= 0.0 { angle - PI / 2.0 } else { angle + PI / 2.0 }
        } else if angle.abs() <= PI / 2.0 {
            angle
        } else {
            angle + PI
        };
        let at = self.point(distance, angle);
        write!(
            self.out, r#"<g transform="translate({at}) rotate({:.2}) scale({scale:.3})">{content}</g>"#,
            turn.to_degrees(),
        ).unwrap();
    }

    /// Écrit une date d'union dans sa bande.
    fn write_union(&mut self, label: &str, ring: Anneau, angle: f64) {
        let (begin, scale) = (ring.union, ring.union_scale);
        let (color, weight) = palette("union");
        let style = format!(
            r#"font-family="system-ui, sans-serif" fill="{color}" font-weight="{weight}" text-anchor="middle""#
        );
        if ring.union_along_radius {
            let text = format!(r#"<text y="3.3" font-size="{FONT_SIZE}" {style}>{}</text>"#, escape(label));
            self.write(&text, scale, true, (begin + ring.inner) / 2.0, angle);
            return;
        }
        self.labels += 1;
        let upright = angle.abs() <= PI / 2.0;
        let r = begin + if upright { 3.8 } else { BAND - 3.8 } * scale;
        let half = PI.min((text_width(label, "union", FONT_SIZE) * scale + 2.0 * PAD) / begin / 2.0);
        let (start, end) = if upright { (angle - half, angle + half) } else { (angle + half, angle - half) };
        let (d, n) = (format!("M{}{}", self.point(r, start), self.arc(r, start, end)), self.labels);
        write!(
            self.out,
            r##"<path id="union{n}" d="{d}" fill="none"/><text font-size="{:.2}" {style}><textPath href="#union{n}" startOffset="50%">{}</textPath></text>"##,
            FONT_SIZE * scale, escape(label),
        ).unwrap();
    }

    /// chemin : rang de chaque parent depuis la personne de départ ; les deux premiers donnent la teinte.
    fn draw(&mut self, place: &Place, chemin: &mut Vec<usize>) {
        let level = chemin.len();
        let ring = self.rings[level];
        let (start, end) = place.secteur;
        let middle = (start + end) / 2.0;
        let content = node_texts(place, ring.layout, level == 0);
        // Absent d'une case « ? »
        let pid = place.node.pid.as_ref().map(|p| format!(r#" data-pid="{}""#, escape(p))).unwrap_or_default();
        let code: String = chemin.iter().map(usize::to_string).collect();
        write!(self.out, r#"<g class="case" data-place="{code}"{pid}>"#).unwrap();
        if level > 0 {
            let fill =
                if level == 1 { PARENT_FILLS[chemin[0] % 2] } else { BRANCH_FILLS[(2 * chemin[0] + chemin[1]) % 4] };
            self.sector(ring.inner, ring.outer, place.secteur, fill, BORDER, 1);
            self.write(&content, ring.scale, ring.along_radius, text_distance(place, &ring), middle);
        } else if self.half_disc {
            let d = format!("M{}{}Z", self.point(ring.outer, start), self.arc(ring.outer, start, end));
            let width = &self.line_width;
            write!(self.out, r#"<path d="{d}" fill="{ROOT_FILL}" stroke="{BORDER}" stroke-width="{width}"/>"#).unwrap();
            self.write(&content, ring.scale, false, (PAD + place.boites[0].1 / 2.0) * ring.scale, 0.0);
        } else {
            write!(
                self.out,
                r#"<circle cx="{:.2}" cy="{:.2}" r="{:.2}" fill="{ROOT_FILL}" stroke="{BORDER}" stroke-width="{}"/>"#,
                self.cx, self.cy, ring.outer, self.line_width,
            ).unwrap();
            self.write(&content, ring.scale, false, 0.0, 0.0);
        }
        self.out.push_str("</g>");

        if place.children.is_empty() {
            // Ancêtres absents : des cases vides, aussi larges que les autres
            for above in level + 1..self.rings.len() {
                let empty = self.rings[above];
                let places = 1 << (above - level);
                self.sector(empty.inner, empty.outer, place.secteur, EMPTY_FILL, EMPTY_BORDER, places);
            }
            return;
        }
        let parents = self.rings[level + 1];
        write!(self.out, r#"<g class="union" data-place="{code}">"#).unwrap();
        self.sector(parents.union, parents.inner, place.secteur, "#ffffff", BORDER, 1);
        let label = union_label(place.node);
        if !label.is_empty() {
            self.write_union(&label, parents, middle);
        }
        self.out.push_str("</g>");
        for (rank, k) in place.children.iter().enumerate() {
            chemin.push(rank);
            self.draw(k, chemin);
            chemin.pop();
        }
    }
}

/// Arbre des ascendants sur un demi-cercle (éventail) ou un cercle complet (sunburst).
pub fn render_circular(root: &Case, half_disc: bool, implexes: (usize, usize)) -> Dessin {
    let opening = if half_disc { PI } else { 2.0 * PI };
    let places = Place::new(root, (-opening / 2.0, opening / 2.0));
    let mut rows = vec![vec![&places]];
    loop {
        let kids: Vec<&Place> = rows[rows.len() - 1].iter().flat_map(|p| &p.children).collect();
        if kids.is_empty() {
            break;
        }
        rows.push(kids);
    }
    let rings = best_rings(&rows, half_disc);
    // À 100 %, les plus petits textes ont leur taille normale
    let zoom = 1.0 / min_f64(rings.iter().map(|r| r.scale), f64::INFINITY);
    let center = rings[rings.len() - 1].outer + MARGIN / zoom;
    let width = 2.0 * center;
    let height = if half_disc { center + MARGIN / zoom } else { 2.0 * center };
    let mut traceur = Traceur {
        out: String::new(), cx: center, cy: center, rings, half_disc, line_width: format!("{:.2}", 0.8 / zoom),
        labels: 0,
    };
    traceur.draw(&places, &mut Vec::new());
    let svg = format!(r#"<g transform="scale({zoom:.4})">{}</g>"#, traceur.out);
    let kind = if half_disc { "en éventail" } else { "en sunburst" };
    Dessin {
        extra_style: LINEAGE_STYLE, extra_script: LINEAGE_SCRIPT,
        ..tree_page(Some(root), None, kind, svg, width * zoom, height * zoom, implexes)
    }
}
