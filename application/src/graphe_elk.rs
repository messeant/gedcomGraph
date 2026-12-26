//! Graphe des relations dont les positions sont calculées par ELK dans la page (d'après `graphe_relations_elk.py`).
use std::collections::{HashMap, HashSet};
use std::fmt::Write;

use indexmap::{IndexMap, IndexSet};
use serde_json::{json, Map, Value};

use crate::arbre_genealogique::text_width;
use crate::gedcom::{
    ancestors_of, birth_key, cmp_f64, find_implexes, first_max, max_f64, men_first, person_lines, Donnees, Graphe,
    Union, Unions,
};
use crate::graphe_generations::{plan_unions, Plan, FAMILY_COLORS};
use crate::graphe_graphviz::{dist_color, graph_info, sex_color, UNION_BORDER, UNION_FILL, UNION_TEXT};
use crate::implexes::{implexe_attributes, implexe_info, implexe_svg};
use crate::page_html::{escape, Dessin, ELK_JS, ELK_SCRIPT, HOVER_SCRIPT, HOVER_STYLE};

const LINE_H: f64 = 11.5;
const COUPLE_GAP: f64 = 10.0; // entre deux conjoints
const BADGE_H: f64 = 15.0;
const LEVEL_H: f64 = BADGE_H + 6.0; // entre deux unions superposées d'une même personne

/// Taille et graisse d'un texte de fiche.
fn font(role: &str) -> (f64, u32) {
    match role {
        "prenoms" => (8.4, 400),
        "nom" => (9.0, 700),
        _ => (7.6, 400),
    }
}

fn elk_options() -> Value {
    json!({
        "elk.algorithm": "layered",
        "elk.direction": "DOWN",
        "elk.edgeRouting": "ORTHOGONAL",
        "elk.partitioning.activate": "true", // une partition par génération
        "elk.separateConnectedComponents": "false",
        // Les cases gardent l'ordre dans lequel elles sont déclarées
        "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
        "elk.layered.crossingMinimization.forceNodeModelOrder": "true",
        "elk.layered.crossingMinimization.greedySwitch.type": "OFF", // sinon ELK permute encore des cases voisines
        "elk.layered.thoroughness": "1", // ordre imposé : chercher à réduire les croisements serait inutile
        "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
        "elk.spacing.nodeNode": "14",
        "elk.spacing.edgeNode": "10",
        "elk.layered.spacing.nodeNodeBetweenLayers": "34",
        "elk.layered.spacing.edgeNodeBetweenLayers": "12",
        "elk.layered.spacing.edgeEdgeBetweenLayers": "7",
    })
}

/// Regroupe en une seule case les conjoints d'une même génération, remariages compris.
fn build_units(
    generations: &IndexMap<String, i32>, unions: &Unions, origins: &HashMap<String, String>,
) -> Vec<Vec<String>> {
    type Conjoints = HashMap<String, Vec<String>>;
    let mut partners: Conjoints = generations.keys().map(|p| (p.clone(), vec![])).collect();
    for fam in unions.values() {
        for a in &fam.parents {
            for b in &fam.parents {
                if a != b && generations[a] == generations[b] && !partners[a].contains(b) {
                    partners.get_mut(a).unwrap().push(b.clone());
                }
            }
        }
    }
    fn branch(p: &str, partners: &Conjoints, placed: &mut HashSet<String>) -> Vec<String> {
        let mut out = vec![p.to_string()];
        for q in &partners[p] {
            if placed.insert(q.clone()) {
                out.extend(branch(q, partners, placed));
            }
        }
        out
    }
    let mut units = Vec::new();
    let mut used: HashSet<String> = HashSet::new();
    for pid in generations.keys() {
        if used.contains(pid) {
            continue;
        }
        let (mut group, mut todo) = (vec![pid.clone()], vec![pid.clone()]);
        while let Some(p) = todo.pop() {
            for q in &partners[&p] {
                if !group.contains(q) {
                    group.push(q.clone());
                    todo.push(q.clone());
                }
            }
        }
        used.extend(group.iter().cloned());
        // La personne qui a le plus de conjoints sert de centre : le premier à sa gauche, les autres à sa droite
        let center = first_max(group, |p| (partners[p].len(), origins.contains_key(p))).unwrap();
        let mut placed = HashSet::from([center.clone()]);
        let mut sides: Vec<Vec<String>> = Vec::new();
        for q in &partners[&center] {
            if placed.insert(q.clone()) {
                sides.push(branch(q, &partners, &mut placed));
            }
        }
        let mut unit = if sides.len() > 1 { sides.remove(0) } else { vec![] };
        unit.reverse();
        unit.push(center);
        unit.extend(sides.into_iter().flatten());
        units.push(unit);
    }
    units
}

/// Range les cases de gauche à droite ; dans chaque fratrie, de l'aîné au plus jeune.
struct Rangement<'a> {
    unions: &'a Unions,
    units: Vec<Vec<String>>,
    man_left: HashSet<usize>,
    unit_of: HashMap<String, usize>,
    origins: HashMap<String, String>,
    unit_origins: Vec<Vec<String>>,
    unions_of: HashMap<usize, Vec<String>>,
    /// Cases d'une fratrie, de l'aîné au plus jeune.
    kin: HashMap<String, Vec<usize>>,
    order: Vec<usize>,
    placed: HashSet<usize>,
    started: HashSet<usize>,
    done: HashSet<String>,
    host: HashMap<usize, String>,
}

impl Rangement<'_> {
    /// Nombre de frères et sœurs du mauvais côté si first est dessinée à gauche de second.
    fn misplaced(&self, u: usize, first: &str, second: &str, chosen: &str) -> usize {
        let rank = |fid: &str| self.kin[fid].iter().position(|v| *v == u).unwrap_or(0);
        if chosen == first { rank(second) } else { self.kin[first].len() - 1 - rank(first) }
    }

    /// options : (famille à gauche, famille à droite, famille où placer la case).
    fn choose(&mut self, u: usize, options: &[(&str, &str, &str)]) -> (String, String) {
        let (first, second, chosen) = *options.iter().min_by_key(|o| self.misplaced(u, o.0, o.1, o.2)).unwrap();
        self.host.insert(u, chosen.to_string());
        let sides: Vec<bool> = self.units[u]
            .iter()
            .filter_map(|p| self.origins.get(p))
            .filter(|f| *f == first || *f == second)
            .map(|f| f == second)
            .collect();
        if sides.first() > sides.last() && !self.man_left.contains(&u) {
            self.units[u].reverse();
        }
        (first.to_string(), second.to_string())
    }

    fn place(&mut self, u: usize) {
        if self.placed.insert(u) {
            self.order.push(u);
        }
    }

    fn place_children(&mut self, fid: &str) {
        for u in self.kin[fid].clone() {
            let other = self.unit_origins[u].iter().find(|f| *f != fid && !self.done.contains(*f)).cloned();
            if let Some(other) = other.filter(|_| !self.host.contains_key(&u) && !self.placed.contains(&u)) {
                self.choose(u, &[(fid, &other, fid), (fid, &other, &other)]);
            }
            if self.host.get(&u).is_none_or(|h| h == fid) {
                self.place(u);
            }
        }
    }

    fn parents_placed(&self, fid: &str) -> bool {
        self.unions[fid].parents.iter().all(|p| self.placed.contains(&self.unit_of[p]))
    }

    fn descend(&mut self, group: &[usize]) {
        let fids: IndexSet<String> = group
            .iter()
            .flat_map(|u| self.unions_of.get(u).into_iter().flatten())
            .filter(|f| !self.done.contains(*f))
            .cloned()
            .collect();
        let ready: Vec<&String> = fids.iter().filter(|f| self.parents_placed(f)).collect();
        self.done.extend(ready.iter().map(|f| f.to_string()));
        for f in &ready {
            self.place_children(f);
        }
        let children: IndexSet<usize> = ready.iter().flat_map(|f| self.kin[*f].iter().copied()).collect();
        if !children.is_empty() {
            self.descend(&children.into_iter().collect::<Vec<_>>());
        }
        for &u in group {
            self.visit_unit(u);
        }
        for f in &fids {
            self.visit_family(f);
        }
    }

    fn visit_family(&mut self, fid: &str) {
        if self.done.contains(fid) {
            return;
        }
        for p in &self.unions[fid].parents {
            self.visit_unit(self.unit_of[p]);
        }
        // Parents encore en attente de leur place : la famille sera reprise juste après eux
        if self.done.contains(fid) || !self.parents_placed(fid) {
            return;
        }
        self.done.insert(fid.to_string());
        self.place_children(fid);
        self.descend(&self.kin[fid].clone());
    }

    fn visit_unit(&mut self, u: usize) {
        if !self.started.insert(u) {
            return;
        }
        let mut fids = self.unit_origins[u].clone();
        if let [a, b] = self.unit_origins[u].clone().as_slice() {
            if !self.host.contains_key(&u) && !self.done.contains(a) && !self.done.contains(b) {
                let options: [(&str, &str, &str); 4] = [(a, b, a), (a, b, b), (b, a, a), (b, a, b)];
                // Homme à gauche : sa famille aussi (unit_origins suit l'ordre des conjoints)
                let allowed = if self.man_left.contains(&u) { 2 } else { 4 };
                let (first, second) = self.choose(u, &options[..allowed]);
                fids = vec![first, second];
            }
        }
        for fid in &fids {
            self.visit_family(fid);
        }
        self.place(u);
        self.descend(&[u]);
    }
}

/// Cases rangées de gauche à droite.
///
/// Un couple dont les deux fratries sont affichées ne peut être que dans une seule : on choisit celle qui laisse le
/// moins de frères et sœurs du mauvais côté. L'homme est à gauche dans les couples d'ancêtres, et dans toutes les unions
/// si ascending est vrai.
fn order_units(root: &str, donnees: &Donnees, graphe: &Graphe, ascending: bool) -> Vec<Vec<String>> {
    let Graphe { generations, unions, .. } = graphe;
    let mut origins: HashMap<String, String> = HashMap::new();
    for (fid, fam) in unions {
        for c in &fam.children {
            origins.entry(c.clone()).or_insert_with(|| fid.clone());
        }
    }
    let mut units = build_units(generations, unions, &origins);
    let ancestors = ancestors_of(root, unions);
    let mut man_left = HashSet::new();
    for (i, unit) in units.iter_mut().enumerate() {
        if ascending || unit.iter().filter(|p| ancestors.contains(*p)).count() > 1 {
            man_left.insert(i);
            *unit = men_first(std::mem::take(unit), &donnees.individus);
        }
    }
    let unit_of: HashMap<String, usize> =
        units.iter().enumerate().flat_map(|(i, unit)| unit.iter().map(move |p| (p.clone(), i))).collect();
    let mut unions_of: HashMap<usize, Vec<String>> = HashMap::new();
    let mut kin = HashMap::new();
    for (fid, fam) in unions {
        for p in &fam.parents {
            unions_of.entry(unit_of[p]).or_default().push(fid.clone());
        }
        let mut siblings: Vec<&String> = fam.children.iter().collect();
        siblings.sort_by_key(|c| birth_key(&donnees.individus[*c]));
        let siblings: IndexSet<usize> = siblings.into_iter().map(|c| unit_of[c]).collect();
        kin.insert(fid.clone(), siblings.into_iter().collect());
    }
    let unit_origins = units
        .iter()
        .map(|unit| unit.iter().filter_map(|p| origins.get(p).cloned()).collect::<IndexSet<_>>().into_iter().collect())
        .collect();
    let mut rangement = Rangement {
        unions, units, man_left, unit_of, origins, unit_origins, unions_of, kin, order: vec![],
        placed: HashSet::new(), started: HashSet::new(), done: HashSet::new(), host: HashMap::new(),
    };
    for pid in std::iter::once(root).chain(generations.keys().map(String::as_str)) {
        rangement.visit_unit(rangement.unit_of[pid]);
    }
    let Rangement { mut units, order, .. } = rangement;
    order.into_iter().map(|u| std::mem::take(&mut units[u])).collect()
}

/// Tronçon entre une union et les membres pids, visible seulement sur un plus court chemin.
fn trace_svg(fid: &str, pids: &str, d: &str) -> String {
    format!(r#"<path class="trace" data-fam="{}" data-pids="{}" d="{d}"/>"#, escape(fid), escape(pids))
}

fn line_svg(fid: &str, d: &str, color: &str, width: f64) -> String {
    format!(
        r#"<path class="rel-line" data-fam="{}" d="{d}" fill="none" stroke="{color}" stroke-width="{width}"/>"#,
        escape(fid)
    )
}

fn badge_svg(fid: &str, x: f64, y: f64, width: f64, text: &str) -> String {
    format!(
        concat!(
            r#"<g class="union-badge" data-fam="{}" style="cursor:pointer">"#,
            r#"<rect x="{:.1}" y="{:.1}" width="{:.1}" height="{}" rx="4" fill="{}" stroke="{}"/>"#,
            r#"<text x="{:.1}" y="{:.1}" text-anchor="middle" font-size="8" font-weight="600" fill="{}" "#,
            r#"font-family="system-ui, sans-serif">{}</text></g>"#,
        ),
        escape(fid), x - width / 2.0, y, width, BADGE_H, UNION_FILL, UNION_BORDER, x, y + 10.5, UNION_TEXT, text,
    )
}

fn round1(value: f64) -> f64 {
    format!("{value:.1}").parse().unwrap_or(value)
}

/// Case ou pastille « fratrie » du graphe d'ELK.
struct Noeud {
    id: String,
    width: f64,
    height: f64,
    partition: i32,
    ports: Vec<Value>,
}

impl Noeud {
    fn port(&mut self, x: f64, y: f64, side: &str) -> String {
        let id = format!("{}p{}", self.id, self.ports.len());
        self.ports.push(json!({
            "id": id, "x": round1(x), "y": round1(y), "width": 0, "height": 0,
            "layoutOptions": { "elk.port.side": side },
        }));
        id
    }

    fn json(self) -> Value {
        json!({
            "id": self.id, "width": self.width, "height": self.height, "ports": self.ports,
            "layoutOptions": {
                "elk.portConstraints": "FIXED_POS", "elk.partitioning.partition": self.partition.to_string(),
            },
        })
    }
}

/// Prépare le graphe pour ELK ; retourne (données de la page, cases SVG).
fn build_graph(
    root: &str, donnees: &Donnees, graphe: &Graphe, cut: &HashSet<String>, ascending: bool,
) -> (Value, String) {
    let individus = &donnees.individus;
    let Graphe { distances, generations, unions } = graphe;
    let units = order_units(root, donnees, graphe, ascending);
    let unit_of: HashMap<&str, usize> =
        units.iter().enumerate().flat_map(|(i, unit)| unit.iter().map(move |p| (p.as_str(), i))).collect();
    let mut fams_of: HashMap<&str, Vec<&str>> = HashMap::new();
    for (fid, fam) in unions {
        for p in fam.parents.iter().chain(&fam.children) {
            fams_of.entry(p).or_default().push(fid);
        }
    }
    let mut sizes: HashMap<String, (f64, f64)> = HashMap::new();
    for pid in distances.keys() {
        let lines = person_lines(&individus[pid]);
        let width = max_f64(lines.iter().map(|(t, r)| text_width(t, r, font(r).0)), 0.0) + 12.0;
        let count = lines.len() + cut.contains(pid) as usize;
        sizes.insert(pid.clone(), (width.max(74.0), count as f64 * LINE_H + 6.0));
    }

    // Les cases sont mises bout à bout pour répartir les unions, puis chacune retrouve son propre repère
    let mut x_of: HashMap<String, f64> = HashMap::new();
    let mut left = Vec::new();
    let mut cursor = 0.0;
    for unit in &units {
        left.push(cursor);
        for p in unit {
            x_of.insert(p.clone(), cursor + sizes[p].0 / 2.0);
            cursor += sizes[p].0 + COUPLE_GAP;
        }
        cursor += 200.0;
    }
    // Si les parents ne sont pas de la même génération, l'union est dessinée sous celui de la plus récente
    let hosts: Unions = unions
        .iter()
        .map(|(fid, fam)| {
            let level = fam.parents.iter().map(|p| generations[p]).max();
            let parents = fam.parents.iter().filter(|p| Some(generations[*p]) == level).cloned().collect();
            (fid.clone(), Union { parents, ..fam.clone() })
        })
        .collect();
    let plans = plan_unions(&hosts, &x_of, &sizes, generations);

    let unit_h: Vec<f64> = units.iter().map(|unit| max_f64(unit.iter().map(|p| sizes[p].1), 0.0)).collect();
    let gen_of = |u: usize| generations[&units[u][0]];
    let mut row_h: HashMap<i32, f64> = HashMap::new();
    for (u, &h) in unit_h.iter().enumerate() {
        let row = row_h.entry(gen_of(u)).or_insert(0.0);
        *row = row.max(h);
    }
    for (fid, fam) in &hosts {
        if let Some(Plan::Couple(plan)) = plans.get(fid) {
            let u = unit_of[fam.parents[0].as_str()];
            let row = row_h.get_mut(&gen_of(u)).unwrap();
            *row = row.max(unit_h[u] + 5.0 + plan.level as f64 * LEVEL_H + BADGE_H);
        }
    }

    // Une rangée de plus pour les fratries sans parents affichés
    let first_gen = generations.values().min().unwrap() - 1;
    let mut shapes: Vec<String> = vec![String::new(); units.len()];
    let mut nodes: Vec<Noeud> = units
        .iter()
        .enumerate()
        .map(|(u, unit)| Noeud {
            id: format!("case{u}"),
            width: round1(unit.iter().map(|p| sizes[p].0).sum::<f64>() + COUPLE_GAP * (unit.len() as f64 - 1.0)),
            height: round1(row_h[&gen_of(u)]), partition: gen_of(u) - first_gen, ports: vec![],
        })
        .collect();

    let mut edges: Vec<Value> = Vec::new();
    let mut links = Map::new();
    let mut link = |source: &str, target: &str, fid: &str, color: &str, member: &str| {
        let id = format!("lien{}", edges.len());
        edges.push(json!({ "id": id, "sources": [source], "targets": [target] }));
        links.insert(id, json!({ "famille": fid, "couleur": color, "membre": member }));
    };
    let mut top_ports: HashMap<String, String> = HashMap::new();
    let mut top_port = |pid: &str, nodes: &mut Vec<Noeud>| -> String {
        let u = unit_of[pid];
        let make = || nodes[u].port(x_of[pid] - left[u], 0.0, "NORTH");
        top_ports.entry(pid.to_string()).or_insert_with(make).clone()
    };

    // Du parent le plus à gauche au plus à droite : ELK tient aussi compte de l'ordre des liens
    let mut ranked: Vec<(usize, &String)> = unions.keys().enumerate().collect();
    ranked.sort_by_key(|(_, f)| unions[*f].parents.iter().map(|p| unit_of[p.as_str()]).min());
    let mut extra: Vec<(usize, Noeud)> = Vec::new();
    let mut extra_shapes = String::new();
    for (idx, fid) in ranked {
        let (fam, parents) = (&unions[fid], &hosts[fid].parents);
        let color = FAMILY_COLORS[idx % FAMILY_COLORS.len()];
        let mut kids: Vec<&String> = fam.children.iter().collect();
        kids.sort_by(|a, b| unit_of[a.as_str()].cmp(&unit_of[b.as_str()]).then(cmp_f64(x_of[*a], x_of[*b])));
        let source;
        if parents.is_empty() {
            let mut node = Noeud {
                id: format!("fratrie{}", extra.len()), width: 40.0, height: BADGE_H, ports: vec![],
                partition: kids.iter().map(|c| generations[*c]).min().unwrap() - 1 - first_gen,
            };
            write!(extra_shapes, r#"<g id="{}">{}</g>"#, node.id, badge_svg(fid, 20.0, 0.0, 40.0, "fratrie")).unwrap();
            source = node.port(20.0, BADGE_H, "SOUTH");
            extra.push((unit_of[kids[0].as_str()], node));
        } else {
            let u = unit_of[parents[0].as_str()];
            let h = row_h[&generations[&parents[0]]];
            let (x, start) = match &plans[fid] {
                Plan::Couple(plan) => {
                    let x = plan.badge_x - left[u];
                    let y = unit_h[u] + 5.0 + plan.level as f64 * LEVEL_H;
                    let line_y = y + BADGE_H / 2.0;
                    let legs: Vec<(&String, f64)> = plan.legs.iter().map(|(p, xp)| (p, xp - left[u])).collect();
                    let ((a, xa), (b, xb)) = (legs[0], legs[legs.len() - 1]);
                    let d = format!("M{xa:.1} {:.1}V{line_y:.1}H{xb:.1}V{:.1}", sizes[a].1, sizes[b].1);
                    shapes[u] += &line_svg(fid, &d, "#dc2626", 1.4);
                    for (p, xp) in legs {
                        shapes[u] += &trace_svg(fid, p, &format!("M{xp:.1} {:.1}V{line_y:.1}H{x:.1}", sizes[p].1));
                    }
                    shapes[u] += &badge_svg(fid, x, y, plan.badge_w, &plan.badge_txt);
                    (x, y + BADGE_H)
                }
                Plan::Seul(x) => (x - left[u], sizes[&parents[0]].1),
            };
            if !kids.is_empty() && start < h {
                // Rejoint le bas de la case, d'où partent les liens d'ELK
                let d = format!("M{x:.1} {start:.1}V{h:.1}");
                shapes[u] += &line_svg(fid, &d, color, 1.35);
                let pids: Vec<&str> = kids.iter().map(|k| k.as_str()).collect();
                shapes[u] += &trace_svg(fid, &pids.join(","), &d);
            }
            source = if kids.is_empty() { String::new() } else { nodes[u].port(x, h, "SOUTH") };
            for p in fam.parents.iter().filter(|p| !parents.contains(p)) {
                // Conjoint d'une génération plus ancienne
                let v = unit_of[p.as_str()];
                let (bottom, px) = (row_h[&generations[p]], x_of[p] - left[v]);
                let d = format!("M{px:.1} {:.1}V{bottom:.1}", sizes[p].1);
                shapes[v] += &line_svg(fid, &d, "#dc2626", 1.4);
                shapes[v] += &trace_svg(fid, p, &d);
                let from = nodes[v].port(px, bottom, "SOUTH");
                link(&from, &top_port(&parents[0], &mut nodes), fid, "#dc2626", p);
            }
        }
        for c in kids {
            link(&source, &top_port(c, &mut nodes), fid, color, c);
        }
    }

    let implexes = find_implexes(root, unions);
    let attributes = implexe_attributes(root, unions, &implexes);
    let mut svg = extra_shapes;
    for (u, unit) in units.iter().enumerate() {
        write!(svg, r#"<g id="case{u}">{}"#, shapes[u]).unwrap();
        for pid in unit {
            let (x, (w, h), ind) = (x_of[pid] - left[u], sizes[pid], &individus[pid]);
            write!(
                svg,
                concat!(
                    r#"<g class="node" data-pid="{}" data-nom="{}" data-fams="{}"{}{} style="cursor:pointer">"#,
                    r#"<rect x="{:.1}" y="0" width="{:.1}" height="{:.1}" rx="6" fill="{}" stroke="{}" stroke-width="1.6"/>"#,
                ),
                escape(pid), escape(&ind.name),
                escape(&fams_of.get(pid.as_str()).map(|f| f.join(",")).unwrap_or_default()),
                if distances[pid] == 0 { " data-racine" } else { "" }, attributes.get(pid).map_or("", String::as_str),
                x - w / 2.0, w, h, dist_color(distances[pid]), sex_color(ind),
            ).unwrap();
            let mut lines = person_lines(ind);
            if cut.contains(pid) {
                lines.push(("…".to_string(), "birt"));
            }
            for (i, (txt, role)) in lines.iter().enumerate() {
                let (size, weight) = font(role);
                let color = if matches!(*role, "prenoms" | "nom") { "#0f172a" } else { "#475569" };
                write!(
                    svg,
                    r#"<text x="{x:.1}" y="{:.1}" text-anchor="middle" font-size="{size}" font-weight="{weight}" fill="{color}" font-family="system-ui, sans-serif">{}</text>"#,
                    11.0 + i as f64 * LINE_H, escape(txt),
                ).unwrap();
            }
            if let Some(n) = implexes.several.get(pid) {
                svg += &implexe_svg(x, 0.0, (w, h), *n, implexes.convergences.contains(pid));
            }
            svg += "</g>";
        }
        svg += "</g>";
    }

    extra.sort_by_key(|(u, _)| *u);
    let children: Vec<Value> = extra.into_iter().map(|(_, n)| n).chain(nodes).map(Noeud::json).collect();
    let by_case: Map<String, Value> = (0..units.len()).map(|u| (format!("case{u}"), gen_of(u).into())).collect();
    let data = json!({
        "graphe": { "id": "racine", "layoutOptions": elk_options(), "children": children, "edges": edges },
        "generations": by_case,
        "liens": links,
    });
    (data, svg)
}

pub fn render_page(
    root: &str, donnees: &Donnees, graphe: &Graphe, cut: &HashSet<String>, max_dist: u32, kind: &str, ascending: bool,
) -> Dessin {
    let (data, shapes) = build_graph(root, donnees, graphe, cut, ascending);
    let name = &donnees.individus[root].name;
    let implexes = implexe_info(&find_implexes(root, &graphe.unions));
    let info = graph_info(name, kind, max_dist, graphe.distances.len(), &implexes);
    // « < » est codé pour qu'aucun texte du GEDCOM ne puisse fermer la balise
    let payload = data.to_string().replace('<', "\\u003c");
    Dessin {
        title: format!("Graphe des relations ELK — {name} (distance {max_dist})"),
        svg: format!(r#"<g id="liens"></g>{shapes}"#), width: 1000.0, height: 600.0,
        info_html: format!(r#"{info}<script type="application/json" id="donnees">{payload}</script>"#),
        background: "#f8fafc", extra_style: HOVER_STYLE, extra_script: HOVER_SCRIPT,
        layout_script: format!(
            "/* elkjs — https://github.com/kieler/elkjs — licence EPL-2.0 */\n{ELK_JS}\n</script>\n<script>{ELK_SCRIPT}"
        ),
    }
}
