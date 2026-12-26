//! Arbre des descendants, des ascendants ou des deux, horizontal ou vertical (d'après `arbre_genealogique.py`).
use std::collections::{BTreeSet, HashMap, HashSet};
use std::fmt::Write;

use indexmap::IndexMap;

use crate::gedcom::{max_f64, men_first, min_f64, person_lines, Donnees, Famille, Individu};
use crate::page_html::{escape, Dessin};

pub const MAX_CHARS: usize = 16; // longueur maximale d'une ligne de nom

pub type Ligne = (String, &'static str);

/// Individu écrit dans une case : première ligne, fin, nom.
pub type Personne = (usize, usize, String);

/// Case d'un arbre, de ses descendants ou de ses ascendants.
#[derive(Clone, Default)]
pub struct Case {
    pub pid: Option<String>,
    pub lines: Vec<Ligne>,
    pub people: Vec<Personne>,
    pub children: Vec<Case>,
    /// Des enfants (ou parents) existent au-delà de la distance demandée.
    pub hidden: bool,
    /// Ascendants : date d'union des parents ("" si elle est inconnue, None s'il n'y a pas d'union à montrer).
    pub marriage: Option<String>,
    pub w: f64,
    pub h: f64,
    /// Descendants : les "children" sont les cases des unions, chacune avec son conjoint et ses enfants.
    pub unions: bool,
    childless: Option<bool>,
    /// Couleur du cadre d'un implexe où des lignées se rejoignent.
    pub cadre: Option<&'static str>,
    /// Livret : identifiant du texte « suite page N ».
    pub renvoi: Option<String>,
    // Mise en page
    row: f64, // hauteur (ou largeur) commune à la génération
    dx: f64,
    vh: f64,
    sub_h: f64,
}

/// Coupe un texte entre deux mots, comme `textwrap.wrap` sans couper les mots trop longs.
fn wrap(text: &str, width: usize) -> Vec<String> {
    let is_space = |c: char| matches!(c, '\t' | '\n' | '\x0b' | '\x0c' | '\r' | ' ');
    let mut chunks: Vec<String> = Vec::new();
    let mut last = None;
    for c in text.chars() {
        let space = is_space(c);
        if last != Some(space) {
            chunks.push(String::new());
            last = Some(space);
        }
        chunks.last_mut().unwrap().push(if space { ' ' } else { c });
    }
    let len = |s: &str| s.chars().count();
    let mut lines: Vec<String> = Vec::new();
    let mut i = 0;
    while i < chunks.len() {
        if !lines.is_empty() && chunks[i].trim().is_empty() {
            i += 1;
        }
        let (start, mut size) = (i, 0);
        while i < chunks.len() && size + len(&chunks[i]) <= width {
            size += len(&chunks[i]);
            i += 1;
        }
        if i == start && i < chunks.len() {
            i += 1; // mot plus long que la ligne : seul sur la sienne
        }
        let mut end = i;
        if end > start && chunks[end - 1].trim().is_empty() {
            end -= 1;
        }
        if end > start {
            lines.push(chunks[start..end].concat());
        }
    }
    lines
}

/// Lignes d'un individu ; prénoms et nom sont coupés entre deux mots si trop longs.
fn individual_lines(ind: &Individu, spouse: bool) -> Vec<Ligne> {
    let mut lines = Vec::new();
    for (txt, role) in person_lines(ind) {
        let role = match (role, spouse) {
            ("prenoms", true) => "spouse_prenoms",
            ("nom", true) => "spouse_nom",
            ("prenoms" | "nom", false) => role,
            _ => {
                lines.push((txt, "dates"));
                continue;
            }
        };
        lines.extend(wrap(&txt, MAX_CHARS).into_iter().map(|part| (part, role)));
    }
    lines
}

const CASE_W: f64 = MAX_CHARS as f64 * 6.5 + 10.0;

fn descendant_box(pid: &str, lines: Vec<Ligne>, people: Vec<Personne>, children: Vec<Case>, hidden: bool) -> Case {
    let h = lines.len() as f64 * 13.0 + 6.0;
    Case { pid: Some(pid.to_string()), lines, people, children, hidden, w: CASE_W, h, ..Default::default() }
}

/// Construit l'arbre des descendants ; max_dist limite le nombre de générations (None : toutes).
///
/// Un conjoint unique est écrit dans la case de la personne, sauf avec spouse_apart. Avec spouse_apart, ou s'il y a
/// plusieurs unions, les "children" de la case sont les cases des unions, dans l'ordre du fichier.
pub fn build_node(
    pid: &str, donnees: &Donnees, seen: &mut Vec<String>, max_dist: Option<u32>, spouse_apart: bool,
) -> Case {
    let absent = Individu::absent(pid);
    let p = donnees.individus.get(pid).unwrap_or(&absent);
    let mut lines = individual_lines(p, false);
    let mut people = vec![(0, lines.len(), p.name.clone())];

    // Familles et conjoints, sans les familles vides ou absentes du fichier
    let mut unions: Vec<(&Famille, Vec<&String>)> = Vec::new();
    if !seen.iter().any(|s| s == pid) {
        for fam in p.fams.iter().filter_map(|f| donnees.familles.get(f)) {
            let spouses: Vec<_> = fam.conjoints().filter(|s| *s != pid).collect();
            if !spouses.is_empty() || !fam.marr.is_empty() || !fam.chil.is_empty() {
                unions.push((fam, spouses));
            }
        }
    }
    let multi = unions.len() > 1;
    // Une union unique sans conjoint ni date n'a rien à montrer : les enfants partent directement de la personne
    let apart = multi || (spouse_apart && unions.iter().any(|(fam, sp)| !sp.is_empty() || !fam.marr.is_empty()));

    let mut union_nodes = Vec::new();
    let mut children = Vec::new();
    let mut hidden = false;
    for (idx, (fam, spouses)) in unions.iter().enumerate() {
        if apart {
            lines.clear();
            people.clear();
        }
        let prefix = if multi { format!("{}&", idx + 1) } else { "&".to_string() };
        for (i, sp_id) in spouses.iter().enumerate() {
            let absent = Individu::absent(sp_id);
            let sp = donnees.individus.get(*sp_id).unwrap_or(&absent);
            lines.push((if i == 0 { format!("{prefix}{}", fam.marr) } else { prefix.clone() }, "union"));
            let start = lines.len();
            lines.extend(individual_lines(sp, true));
            people.push((start, lines.len(), sp.name.clone()));
        }
        if spouses.is_empty() && (apart || !fam.marr.is_empty()) {
            lines.push((format!("{prefix}{}", fam.marr), "union"));
            if apart {
                lines.push(("?".to_string(), "dates"));
            }
        }
        hidden = max_dist == Some(0) && !fam.chil.is_empty();
        if hidden {
            lines.push(("…".to_string(), "dates"));
        } else if max_dist != Some(0) {
            seen.push(pid.to_string());
            for cid in &fam.chil {
                children.push(build_node(cid, donnees, seen, max_dist.map(|d| d - 1), spouse_apart));
            }
            seen.pop();
        }
        if apart {
            let (lines, people) = (std::mem::take(&mut lines), std::mem::take(&mut people));
            union_nodes.push(descendant_box(pid, lines, people, std::mem::take(&mut children), hidden));
        }
    }
    if apart {
        let own = individual_lines(p, false);
        let people = vec![(0, own.len(), p.name.clone())];
        let hidden = union_nodes.iter().any(|u| u.hidden);
        let childless = !union_nodes.iter().any(|u| !u.children.is_empty());
        let node = descendant_box(pid, own, people, union_nodes, hidden);
        return Case { unions: true, childless: Some(childless), ..node };
    }
    descendant_box(pid, lines, people, children, hidden)
}

/// Case « ? » d'un parent absent du fichier ; sans "people", elle n'est ni comptée ni trouvée par la recherche.
fn unknown_parent_node() -> Case {
    Case { lines: vec![("?".to_string(), "dates")], w: CASE_W, h: 19.0, ..Default::default() }
}

/// Construit l'arbre des ascendants : les "children" d'une case sont ici le père et la mère, dans cet ordre.
///
/// Si un seul des deux est dans le fichier, une case « ? » tient la place de l'autre.
pub fn build_ancestor_node(pid: &str, donnees: &Donnees, seen: &mut Vec<String>, max_dist: Option<u32>) -> Case {
    let absent = Individu::absent(pid);
    let p = donnees.individus.get(pid).unwrap_or(&absent);
    let no_family = Famille::default();
    let fam = p.famc.iter().find_map(|f| donnees.familles.get(f)).unwrap_or(&no_family);
    let parents = if seen.iter().any(|s| s == pid) {
        Vec::new()
    } else {
        men_first(fam.conjoints().cloned().collect(), &donnees.individus)
    };
    let hidden = max_dist == Some(0) && !parents.is_empty();

    let mut lines: Vec<Ligne> = if hidden { vec![("…".to_string(), "dates")] } else { vec![] };
    let start = lines.len();
    lines.extend(individual_lines(p, false));
    let people = vec![(start, lines.len(), p.name.clone())];

    let mut children = Vec::new();
    let mut marriage = None;
    if !hidden && !parents.is_empty() {
        seen.push(pid.to_string());
        for parent in &parents {
            children.push(build_ancestor_node(parent, donnees, seen, max_dist.map(|d| d - 1)));
        }
        seen.pop();
        if let [only] = parents.as_slice() {
            let sex = donnees.individus.get(only).map_or("", |i| i.sex.as_str());
            let is_father = sex == "M" || (sex != "F" && fam.husb.contains(only));
            children.insert(is_father as usize, unknown_parent_node());
        }
        marriage = Some(fam.marr.clone());
    }
    let h = lines.len() as f64 * 13.0 + 6.0;
    Case { pid: Some(pid.to_string()), lines, people, children, hidden, marriage, w: CASE_W, h, ..Default::default() }
}

/// Ancêtres répétés dans un arbre d'ascendants, un par lignée.
#[derive(Clone, Default)]
pub struct Repetitions {
    /// Ancêtre : nombre de lignées, couleur du cadre si des lignées s'y rejoignent.
    par_pid: IndexMap<String, (usize, Option<&'static str>)>,
}

impl Repetitions {
    /// Les répétitions d'un même couple ont la même couleur de cadre.
    pub fn chercher(root: &Case) -> Self {
        let mut places: IndexMap<Option<&str>, usize> = IndexMap::new();
        let mut children_of: HashMap<Option<&str>, BTreeSet<Option<&str>>> = HashMap::new();
        let mut todo = vec![root];
        while let Some(node) = todo.pop() {
            *places.entry(node.pid.as_deref()).or_default() += 1;
            for parent in &node.children {
                children_of.entry(parent.pid.as_deref()).or_default().insert(node.pid.as_deref());
            }
            todo.extend(node.children.iter().rev());
        }
        let mut colors: HashMap<&BTreeSet<Option<&str>>, &'static str> = HashMap::new();
        let mut par_pid = IndexMap::new();
        for (pid, count) in places {
            let Some(name) = pid.filter(|p| !p.is_empty() && count > 1) else { continue };
            let color = children_of.get(&pid).filter(|kids| kids.len() > 1).map(|kids| {
                let next = FRAME_COLORS[colors.len() % FRAME_COLORS.len()]; // un couple a les mêmes enfants
                *colors.entry(kids).or_insert(next)
            });
            par_pid.insert(name.to_string(), (count, color));
        }
        Repetitions { par_pid }
    }

    /// Écrit « ×2 », « ×3 »… sous les ancêtres répétés.
    pub fn marquer(&self, node: &mut Case) {
        if let Some((count, color)) = node.pid.as_ref().and_then(|p| self.par_pid.get(p)) {
            let end = node.people[0].1;
            node.lines.insert(end, (format!("×{count}"), "implexe"));
            node.people[0].1 += 1;
            node.h += 13.0;
            node.cadre = *color;
        }
        for parent in &mut node.children {
            self.marquer(parent);
        }
    }

    /// Nombre d'ancêtres répétés, et de ceux qui ont un cadre.
    pub fn totaux(&self) -> (usize, usize) {
        (self.par_pid.len(), self.par_pid.values().filter(|(_, color)| color.is_some()).count())
    }
}

/// Écrit la date d'union des parents sous le premier des deux.
fn add_union_lines(node: &mut Case, union: Option<String>) {
    if let Some(union) = union {
        node.lines.push((format!("&{union}"), "union"));
    }
    let mut marriage = node.marriage.clone();
    for parent in &mut node.children {
        add_union_lines(parent, marriage.take());
    }
}

/// Racine des ascendants vidée de sa personne, déjà écrite par l'arbre des descendants ; garde « … ».
pub fn without_person(mut node: Case) -> Case {
    node.lines.truncate(node.people[0].0);
    node.people.clear();
    node.w = 0.0;
    node.h = if node.lines.is_empty() { 0.0 } else { node.lines.len() as f64 * 13.0 + 6.0 };
    node
}

/// Couleur et graisse d'un texte selon son rôle.
pub fn palette(role: &str) -> (&'static str, &'static str) {
    match role {
        "prenoms" => ("#111827", "400"),
        "nom" => ("#111827", "700"),
        "dates" => ("#4b5563", "400"),
        "union" => ("#0f766e", "600"),
        "spouse_prenoms" => ("#1e3a8a", "400"),
        "spouse_nom" => ("#1e3a8a", "700"),
        "implexe" => ("#c2410c", "700"),
        "renvoi" => ("#b91c1c", "700"),
        _ => ("#374151", "400"),
    }
}
const UNION_LINK: &str = "#0f766e";
const UNION_GAP: f64 = 18.0; // arbre horizontal : hauteur des traits entre une personne et ses conjoints
const UNION_GAP_V: f64 = 14.0; // arbre vertical : largeur de ces mêmes traits
const FRAME_COLORS: [&str; 6] = ["#ea580c", "#2563eb", "#c026d3", "#0891b2", "#7c3aed", "#65a30d"];
const FONT: &str = r#"font-family="system-ui, sans-serif""#;

/// Largeur approximative (en px) d'un texte, légèrement surestimée.
pub fn text_width(txt: &str, role: &str, font_size: f64) -> f64 {
    let mut total = 0.0;
    for c in txt.chars() {
        total += if " .,:;'|!ijlI/-()°".contains(c) {
            0.36
        } else if "mwMW@&".contains(c) {
            0.95
        } else if c.is_uppercase() {
            0.70
        } else {
            0.58
        };
    }
    let bold = if role.ends_with("nom") || role == "union" || role == "renvoi" { 1.06 } else { 1.0 };
    total * font_size * bold
}

fn widest_line(node: &Case, font_size: f64) -> f64 {
    max_f64(node.lines.iter().map(|(t, r)| text_width(t, r, font_size)), 0.0)
}

/// Textes d'une case ; les lignes de chaque individu forment un groupe repérable par la recherche.
fn draw_texts(out: &mut String, node: &Case, x: f64, first_y: f64, line_h: f64, size: f64, anchor: &str, root: bool) {
    let ends: HashSet<usize> = node.people.iter().map(|p| p.1).collect();
    for (i, (txt, role)) in node.lines.iter().enumerate() {
        if let Some((_, _, name)) = node.people.iter().rev().find(|p| p.0 == i) {
            let root_attr = if root && i == node.people[0].0 { " data-racine" } else { "" };
            write!(out, r#"<g class="node" data-nom="{}"{root_attr}>"#, escape(name)).unwrap();
            if let Some(cadre) = node.cadre {
                let own = &node.lines[i..node.people[0].1];
                let w = max_f64(own.iter().map(|(t, r)| text_width(t, r, size)), 0.0);
                let left = x - w * match anchor { "start" => 0.0, "middle" => 0.5, _ => 1.0 };
                write!(
                    out,
                    r#"<rect x="{:.1}" y="{:.1}" width="{:.1}" height="{:.1}" rx="4" fill="{cadre}" fill-opacity="0.1" stroke="{cadre}" stroke-width="1.6"/>"#,
                    left - 2.0, first_y + i as f64 * line_h - size - 0.5, w + 4.0,
                    (own.len() as f64 - 1.0) * line_h + size + 3.5,
                ).unwrap();
            }
        }
        let (mut color, weight) = palette(role);
        if *role == "implexe" {
            color = node.cadre.unwrap_or(color);
        }
        if matches!(*role, "prenoms" | "nom") && node.childless.unwrap_or(node.children.is_empty()) && !node.hidden {
            color = "#1d4ed8";
        }
        let id = match &node.renvoi {
            Some(id) if *role == "renvoi" => format!(r#" id="{id}""#),
            _ => String::new(),
        };
        write!(
            out,
            r#"<text{id} x="{x}" y="{}" text-anchor="{anchor}" font-size="{size}" {FONT} fill="{color}" font-weight="{weight}">{}</text>"#,
            first_y + i as f64 * line_h, escape(txt),
        ).unwrap();
        if ends.contains(&(i + 1)) {
            out.push_str("</g>");
        }
    }
}

fn count(node: &Case) -> usize {
    node.people.len() + node.children.iter().map(count).sum::<usize>()
}

/// Dessin d'un arbre, avec son titre et son résumé.
pub fn tree_page(
    up: Option<&Case>, down: Option<&Case>, kind: &str, svg: String, width: f64, height: f64, implexes: (usize, usize),
) -> Dessin {
    let (title, detail) = match (up, down) {
        (Some(_), Some(_)) => ("Arbre d'ascendants et de descendants", "conjoints des descendants compris"),
        (Some(_), None) => ("Arbre d'ascendants", "personne de départ comprise"),
        _ => ("Arbre de descendants", "conjoints compris"),
    };
    let name = &down.or(up).expect("un arbre a au moins un sens").people[0].2;
    let total = up.map_or(0, count) + down.map_or(0, count);
    let mut info_html = format!("<strong>{}</strong> — {total} individus, {detail}", escape(name));
    if up.is_some() {
        info_html += " | Implexes : ";
        info_html += &match implexes {
            (0, _) => "aucun affiché".to_string(),
            (repeated, framed) => format!(
                "{repeated} ancêtres répétés (×2, ×3… : nombre de lignées), dont {framed} où des lignées se rejoignent \
                 (cadre, de même couleur pour un même couple)"
            ),
        };
    }
    Dessin {
        title: format!("{title} {kind} — {name}"), svg, width, height, info_html, background: "#fff",
        ..Default::default()
    }
}

/// Date d'union des parents, à écrire sur le trait qui les relie ("" si elle est inconnue).
pub fn union_label(node: &Case) -> String {
    match node.marriage.as_deref() {
        None | Some("") => String::new(),
        Some(date) => format!("&{date}"),
    }
}

/// Donne à chaque case la taille de sa génération, pour aligner les traits.
///
/// Une personne et les cases de ses unions occupent ensemble une seule génération.
fn align_generations(root: &mut Case, size: fn(&Case) -> f64, union_gap: f64) {
    let mut row = vec![root];
    while !row.is_empty() {
        let row_size = max_f64(
            row.iter().map(|node| {
                let unions = max_f64(node.children.iter().map(size), 0.0);
                size(node) + if node.unions { union_gap + unions } else { 0.0 }
            }),
            0.0,
        );
        let mut next_row: Vec<&mut Case> = Vec::new();
        for node in row {
            node.row = row_size;
            if node.unions {
                let own = size(node);
                node.row = own;
                for u in &mut node.children {
                    u.row = row_size - own - union_gap;
                    next_row.extend(&mut u.children);
                }
            } else {
                next_row.extend(&mut node.children);
            }
        }
        row = next_row;
    }
}

// ---------------------------------------------------------------------------
// Rendu 1 : arbre horizontal (déployé en largeur, de haut en bas)
// ---------------------------------------------------------------------------
const GAP_X: f64 = 6.0;
const GAP_Y: f64 = 32.0;

type Zone = (f64, f64, f64, f64); // x0, x1, y0, y1, relatifs au centre haut de la case

/// Place les enfants au plus près les uns des autres en emboîtant les branches ; retourne les zones occupées.
fn layout_tree(node: &mut Case) -> Vec<Zone> {
    let half = widest_line(node, 9.5) / 2.0;
    let h = node.row;
    let mut zones = vec![(-half, half, 0.0, h)];
    if node.children.is_empty() {
        return zones;
    }
    let link_h = if node.unions { UNION_GAP } else { GAP_Y };
    let label = union_label(node);
    let label_w = text_width(&label, "union", 9.5);
    let mut placed: Vec<Zone> = Vec::new();
    let mut centers: Vec<f64> = Vec::new();
    for (i, k) in node.children.iter_mut().enumerate() {
        let k_zones = layout_tree(k);
        // Plus petit décalage qui évite tout chevauchement avec les branches déjà placées
        let mut shift: Option<f64> = None;
        for &(x0, _, y0, y1) in &k_zones {
            for &(_, px1, py0, py1) in &placed {
                if y0 < py1 && py0 < y1 {
                    let needed = px1 + GAP_X - x0;
                    shift = Some(shift.map_or(needed, |s| s.max(needed)));
                }
            }
        }
        let mut shift = shift.unwrap_or(0.0);
        if !label.is_empty() && i == 1 {
            shift = shift.max(centers[0] + label_w + 8.0); // la date doit tenir entre les traits des deux parents
        }
        centers.push(shift);
        placed.extend(k_zones.iter().map(|&(x0, x1, y0, y1)| (x0 + shift, x1 + shift, y0, y1)));
    }
    // Parent centré entre son premier et son dernier enfant
    let (first, last) = (centers[0], centers[centers.len() - 1]);
    let mid = (first + last) / 2.0;
    for (k, c) in node.children.iter_mut().zip(&centers) {
        k.dx = c - mid;
    }
    zones.push((first - mid, last - mid, h, h + link_h)); // traits de liaison
    if !label.is_empty() && centers.len() == 1 {
        zones.push((0.0, label_w + 4.0, h, h + link_h)); // date à droite du trait
    }
    let top = h + link_h;
    zones.extend(placed.iter().map(|&(x0, x1, y0, y1)| (x0 - mid, x1 - mid, y0 + top, y1 + top)));
    zones
}

fn draw_horizontal(out: &mut String, node: &Case, cx: f64, y: f64, base: f64, ascending: bool, is_root: bool) {
    let flip = |y: f64| if ascending { base - y } else { base + y };
    let top = if ascending { flip(y + node.h) } else { flip(y) };
    draw_texts(out, node, cx, top + 11.0, 13.0, 9.5, "middle", is_root);
    if node.children.is_empty() {
        return;
    }
    let line = |out: &mut String, x1: f64, y1: f64, x2: f64, y2: f64| {
        let color = if node.unions { UNION_LINK } else { "#64748b" };
        write!(out, r#"<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1"/>"#).unwrap();
    };
    let bottom = y + node.h; // le trait part du texte, jusqu'au niveau commun à la génération
    let link_h = if node.unions { UNION_GAP } else { GAP_Y };
    let mid_y = y + node.row + link_h / 2.0;
    line(out, cx, flip(bottom), cx, flip(mid_y));
    let centers: Vec<f64> = node.children.iter().map(|k| cx + k.dx).collect();
    for (k, &k_cx) in node.children.iter().zip(&centers) {
        line(out, k_cx, flip(mid_y), k_cx, flip(mid_y + link_h / 2.0));
        draw_horizontal(out, k, k_cx, mid_y + link_h / 2.0, base, ascending, false);
    }
    let (first, last) = (centers[0], centers[centers.len() - 1]);
    if centers.len() > 1 {
        line(out, first, flip(mid_y), last, flip(mid_y));
    }
    let label = union_label(node);
    if !label.is_empty() {
        // Au milieu, juste au-dessus du trait horizontal ; à droite du trait s'il n'y a qu'un parent
        let (color, weight) = palette("union");
        let (x, anchor) = if centers.len() == 1 { (cx + 4.0, "start") } else { ((first + last) / 2.0, "middle") };
        write!(
            out,
            r#"<text x="{x}" y="{}" text-anchor="{anchor}" font-size="9.5" {FONT} fill="{color}" font-weight="{weight}">{}</text>"#,
            flip(mid_y) - 3.0, escape(&label),
        ).unwrap();
    }
}

/// Arbre déployé en largeur : ascendants (up) au-dessus de la personne de départ, descendants (down) au-dessous.
///
/// Avec les deux, la personne est écrite par down et up doit être passé par without_person.
pub fn render_svg(mut up: Option<Case>, mut down: Option<Case>, implexes: (usize, usize)) -> Dessin {
    let layout = |half: &mut Option<Case>| match half {
        Some(root) => {
            align_generations(root, |n| n.h, UNION_GAP);
            layout_tree(root)
        }
        None => Vec::new(),
    };
    let (up_zones, down_zones) = (layout(&mut up), layout(&mut down));
    let all = || up_zones.iter().chain(&down_zones);
    let min_x = min_f64(all().map(|z| z.0), 0.0);
    let max_x = max_f64(all().map(|z| z.1), 0.0);
    let width = max_x - min_x + 28.0;
    let up_h = max_f64(up_zones.iter().map(|z| z.3), 0.0);
    let down_h = max_f64(down_zones.iter().map(|z| z.3), 0.0);
    let base = if up.is_some() { up_h + 20.0 } else { 14.0 }; // bas des ascendants, haut des descendants
    let height = base + down_h + if down.is_some() { 20.0 } else { 14.0 };
    let mut svg = String::new();
    if let Some(root) = &up {
        draw_horizontal(&mut svg, root, 14.0 - min_x, 0.0, base, true, down.is_none());
    }
    if let Some(root) = &down {
        draw_horizontal(&mut svg, root, 14.0 - min_x, 0.0, base, false, true);
    }
    tree_page(up.as_ref(), down.as_ref(), "horizontal", svg, width, height, implexes)
}

// ---------------------------------------------------------------------------
// Rendu 2 : version verticale compacte (parent centré sur ses descendants)
// ---------------------------------------------------------------------------
const COL_GAP: f64 = 22.0;
const V_GAP: f64 = 6.0;
const V_LINE: f64 = 10.5;
const V_FONT: f64 = 8.5;

fn widest(node: &Case) -> f64 {
    node.children.iter().map(widest).fold(widest_line(node, V_FONT), f64::max)
}

/// Colonnes élargies si une ligne (date républicaine, nom sans espace…) dépasse la largeur prévue.
fn widen(node: &mut Case, column_w: f64) {
    if node.w != 0.0 {
        // 0 : racine des ascendants, écrite par l'autre moitié
        node.w = node.w.max(column_w);
    }
    for k in &mut node.children {
        widen(k, column_w);
    }
    if node.unions {
        // La personne et ses conjoints sont serrés : largeur de leur texte seulement
        node.w = widest_line(node, V_FONT) + 2.0;
        for u in &mut node.children {
            u.w = widest_line(u, V_FONT) + 2.0;
        }
    }
}

fn kids_height(node: &Case) -> f64 {
    node.children.iter().map(|k| k.sub_h).sum::<f64>() + V_GAP * (node.children.len() as f64 - 1.0)
}

fn link_width(node: &Case) -> f64 {
    if node.unions { UNION_GAP_V } else { COL_GAP }
}

/// Calcule les hauteurs ; retourne la largeur de la branche.
fn layout_v(node: &mut Case) -> f64 {
    node.vh = node.lines.len() as f64 * V_LINE + 4.0;
    node.sub_h = node.vh;
    if node.children.is_empty() {
        return node.w;
    }
    let kids_w = max_f64(node.children.iter_mut().map(layout_v), 0.0);
    node.sub_h = node.vh.max(kids_height(node));
    node.row + link_width(node) + kids_w
}

/// Dessine une branche à partir de l'abscisse origin, vers la droite, ou vers la gauche en miroir ; retourne la hauteur
/// du trait qui la relie.
fn draw_vertical(out: &mut String, node: &Case, x: f64, y_top: f64, origin: f64, mirror: bool, is_root: bool) -> f64 {
    let px = |x: f64| if mirror { origin - x } else { origin + x };
    let box_y = y_top + (node.sub_h - node.vh) / 2.0;
    let anchor_y = box_y + node.vh / 2.0;
    let text_anchor = if mirror { "end" } else { "start" };
    draw_texts(out, node, px(x), box_y + V_LINE - 1.0, V_LINE, V_FONT, text_anchor, is_root);
    if node.children.is_empty() {
        return anchor_y;
    }
    let color = if node.unions { UNION_LINK } else { "#94a3b8" };
    let line = |out: &mut String, x1: f64, y1: f64, x2: f64, y2: f64| {
        write!(out, r#"<line x1="{}" y1="{y1}" x2="{}" y2="{y2}" stroke="{color}" stroke-width="1"/>"#, px(x1), px(x2))
            .unwrap();
    };
    let link_w = link_width(node);
    let next_x = x + node.row + link_w;
    let mid_x = next_x - link_w / 2.0;
    line(out, x + node.w + 2.0, anchor_y, mid_x, anchor_y);
    let mut cur_y = y_top + (node.sub_h - kids_height(node)) / 2.0;
    let mut anchors = Vec::new();
    for k in &node.children {
        let y = draw_vertical(out, k, next_x, cur_y, origin, mirror, false);
        anchors.push(y);
        line(out, mid_x, y, next_x - 3.0, y);
        cur_y += k.sub_h + V_GAP;
    }
    if anchors.len() > 1 {
        line(out, mid_x, anchors[0], mid_x, anchors[anchors.len() - 1]);
    }
    anchor_y
}

/// Arbre en hauteur très compact, de gauche à droite, chaque case centrée sur les suivantes.
///
/// L'arbre des descendants (down) est construit avec spouse_apart, pour écrire les conjoints à droite. Avec les deux
/// sens, les ascendants (up, passé par without_person) sont en miroir, à gauche de la personne.
pub fn render_svg_vertical(mut up: Option<Case>, mut down: Option<Case>, implexes: (usize, usize)) -> Dessin {
    if let Some(root) = &mut up {
        add_union_lines(root, None);
    }
    let column_w = max_f64([&up, &down].into_iter().flatten().map(widest), 0.0) + 4.0;
    for half in [&mut up, &mut down].into_iter().flatten() {
        widen(half, column_w);
        align_generations(half, |n| n.w, UNION_GAP_V);
    }
    let mut svg = String::new();
    let (width, height);
    match (&mut up, &mut down) {
        (Some(up), Some(down)) => {
            let (up_w, down_w) = (layout_v(up), layout_v(down));
            // Les ascendants partent du milieu des lignes de la personne, sans compter celles de ses conjoints
            let person_y = (down.sub_h - down.vh) / 2.0 + 2.0 + down.people[0].1 as f64 * V_LINE / 2.0;
            let up_y = person_y - up.sub_h / 2.0;
            let shift = 12.0 - up_y.min(0.0);
            let origin = 14.0 + up_w + 4.0;
            draw_vertical(&mut svg, up, 0.0, up_y + shift, origin - 4.0, true, false);
            draw_vertical(&mut svg, down, 0.0, shift, origin, false, true);
            width = origin + down_w + 20.0;
            height = down.sub_h.max(up_y + up.sub_h) + shift + 12.0;
        }
        (Some(root), None) | (None, Some(root)) => {
            width = 14.0 + layout_v(root) + 20.0;
            height = root.sub_h + 24.0;
            draw_vertical(&mut svg, root, 0.0, 12.0, 14.0, false, true);
        }
        (None, None) => unreachable!("un arbre a au moins un sens"),
    }
    tree_page(up.as_ref(), down.as_ref(), "vertical", svg, width, height, implexes)
}

#[cfg(test)]
mod tests {
    use super::wrap;

    #[test]
    fn coupe_entre_deux_mots() {
        assert_eq!(wrap("Marie Joséphine Adélaïde", 16), ["Marie Joséphine", "Adélaïde"]);
        assert_eq!(wrap("DE-LA-TRÈS-LONGUE-ROCHE X", 16), ["DE-LA-TRÈS-LONGUE-ROCHE", "X"]);
        assert_eq!(wrap("A  B", 16), ["A  B"]);
        assert!(wrap("", 16).is_empty());
    }
}
