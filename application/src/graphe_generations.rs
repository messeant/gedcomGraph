//! Graphe des relations par génération (d'après `graphe_relations_html.py`).
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet, VecDeque};
use std::fmt::Write;

use indexmap::IndexMap;

use crate::gedcom::{
    ancestors_of, birth_key, cmp_f64, find_implexes, max_f64, men_first, min_f64, person_lines, Donnees, Graphe,
    Unions,
};
use crate::implexes::{implexe_attributes, implexe_info, implexe_svg};
use crate::page_html::{escape, Dessin, HOVER_SCRIPT, HOVER_STYLE};

pub const FAMILY_COLORS: [&str; 6] = ["#475569", "#0f766e", "#7c3aed", "#b45309", "#1d4ed8", "#be123c"];

/// Place d'une union : celle d'un couple, ou le trait sous un parent seul.
#[derive(Clone, Debug)]
pub enum Plan {
    Couple(PlanCouple),
    Seul(f64),
}

#[derive(Clone, Debug)]
pub struct PlanCouple {
    pub gen: i32,
    pub couple: (String, String),
    /// Abscisse du trait de chaque conjoint, écartée s'il a plusieurs unions.
    pub legs: IndexMap<String, f64>,
    order: (f64, usize),
    pub badge_txt: String,
    pub badge_w: f64,
    /// 0 juste sous le couple, puis de plus en plus bas pour les unions qui se chevauchent.
    pub level: usize,
    /// Centre de la pastille, décalé si un trait d'une autre union passerait dessus.
    pub badge_x: f64,
}

impl PlanCouple {
    fn span(&self) -> (f64, f64) {
        (min_f64(self.legs.values().copied(), 0.0), max_f64(self.legs.values().copied(), 0.0))
    }
}

impl Plan {
    pub fn x(&self) -> f64 {
        match self {
            Plan::Couple(plan) => plan.badge_x,
            Plan::Seul(x) => *x,
        }
    }

    pub fn couple(&self) -> Option<&PlanCouple> {
        match self {
            Plan::Couple(plan) => Some(plan),
            Plan::Seul(_) => None,
        }
    }
}

/// Répartit les unions d'une même génération pour que les remariages ne se recouvrent pas.
pub fn plan_unions(
    unions: &Unions, x_of: &HashMap<String, f64>, sizes: &HashMap<String, (f64, f64)>,
    generations: &IndexMap<String, i32>,
) -> IndexMap<String, Plan> {
    const GAP: f64 = 4.0;
    let mut plans: IndexMap<String, PlanCouple> = IndexMap::new();
    let mut slots: IndexMap<&str, Vec<((u8, f64, i64), &str)>> = IndexMap::new(); // de gauche à droite
    for (idx, (fid, fam)) in unions.iter().enumerate() {
        match fam.parents.as_slice() {
            [p, q, ..] => {
                let (a, b) = if x_of[q] < x_of[p] { (q, p) } else { (p, q) };
                let span = x_of[b] - x_of[a];
                let i = idx as i64;
                slots.entry(a).or_default().push(((2, -span, -i), fid)); // vers la droite : la plus large d'abord
                slots.entry(b).or_default().push(((0, span, i), fid)); // vers la gauche : la plus étroite d'abord
                let badge_txt = format!("&amp;{}", escape(&fam.marr));
                let n = badge_txt.chars().count();
                let badge_w = f64::max(32.0, n.min(16) as f64 * 5.6 + n.saturating_sub(16) as f64 * 4.2 + 10.0);
                plans.insert(fid.clone(), PlanCouple {
                    gen: generations[a].max(generations[b]), couple: (a.clone(), b.clone()), legs: IndexMap::new(),
                    order: (span, idx), badge_txt, badge_w, level: 0, badge_x: 0.0,
                });
            }
            [p] => slots.entry(p).or_default().push(((1, 0.0, idx as i64), fid)),
            [] => {}
        }
    }

    let mut solo_stems: IndexMap<i32, IndexMap<String, f64>> = IndexMap::new(); // descendance d'un parent seul
    for (pid, items) in &mut slots {
        items.sort_by(|(a, _), (b, _)| a.0.cmp(&b.0).then(cmp_f64(a.1, b.1)).then(a.2.cmp(&b.2)));
        let step = f64::min(10.0, sizes[*pid].0 / (items.len() as f64 + 1.0));
        for (k, (_, fid)) in items.iter().enumerate() {
            let x = x_of[*pid] + (k as f64 - (items.len() as f64 - 1.0) / 2.0) * step;
            match plans.get_mut(*fid) {
                Some(plan) => {
                    plan.legs.insert(pid.to_string(), x);
                }
                None => {
                    solo_stems.entry(generations[*pid]).or_default().insert(fid.to_string(), x);
                }
            }
        }
    }

    let mut by_gen: IndexMap<i32, Vec<String>> = IndexMap::new();
    for (fid, plan) in &plans {
        by_gen.entry(plan.gen).or_default().push(fid.clone());
    }
    for (g, mut fids) in by_gen {
        // Les unions les plus étroites restent en haut, les plus larges passent dessous
        fids.sort_by(|a, b| {
            let (a, b) = (plans[a].order, plans[b].order);
            cmp_f64(a.0, b.0).then(a.1.cmp(&b.1))
        });
        let mut placed: Vec<(f64, f64, usize)> = Vec::new();
        for fid in &fids {
            let plan = &mut plans[fid];
            let (left, right) = plan.span();
            let (mid, half) = ((left + right) / 2.0, plan.badge_w / 2.0);
            let (x0, x1) = (left.min(mid - half), right.max(mid + half));
            let over = placed.iter().filter(|(a, b, _)| *a < x1 + GAP && x0 < b + GAP);
            plan.level = over.map(|(.., level)| level + 1).max().unwrap_or(0);
            placed.push((x0, x1, plan.level));
        }
        let mut by_level = fids.clone();
        by_level.sort_by_key(|f| plans[f].level);
        for fid in &by_level {
            let plan = &plans[fid];
            let half = plan.badge_w / 2.0;
            let mut obstacles: Vec<f64> = solo_stems.get(&g).map(|s| s.values().copied().collect()).unwrap_or_default();
            for other in &fids {
                if plans[other].level > plan.level {
                    obstacles.extend(plans[other].legs.values());
                } else if plans[other].level < plan.level && !unions[other].children.is_empty() {
                    obstacles.push(plans[other].badge_x);
                }
            }
            let (left, right) = plan.span();
            let mid = (left + right) / 2.0;
            let room = f64::max(0.0, (right - left) / 2.0 - half) as i64;
            let shifts = std::iter::once(0).chain((4..=room).step_by(4).flat_map(|d| [d, -d]));
            let free = |x: &f64| obstacles.iter().all(|o| (x - o).abs() >= half + GAP);
            let badge_x = shifts.map(|d| mid + d as f64).find(free).unwrap_or(mid);
            plans[fid].badge_x = badge_x;
        }
    }

    let mut all: IndexMap<String, Plan> = plans.into_iter().map(|(f, p)| (f, Plan::Couple(p))).collect();
    all.extend(solo_stems.into_values().flatten().map(|(f, x)| (f, Plan::Seul(x))));
    all
}

/// Case : une personne ou un couple.
struct Unite {
    members: Vec<String>,
    gen: i32,
    x: f64,
    w: f64,
}

const LINE_H: f64 = 11.5;
const BOX_GAP: f64 = 12.0;
const COUPLE_GAP: f64 = 10.0;
const BADGE_H: f64 = 15.0;
const ROW_GAP: f64 = 126.0 - 44.0;
const LEFT: f64 = 76.0 + 24.0; // libellés des générations et marge
const MARGIN_X: f64 = 24.0;

fn halo_line(out: &mut String, (x1, y1): (f64, f64), (x2, y2): (f64, f64), color: &str, fid: &str) {
    let at = format!(r#"data-fam="{fid}" x1="{x1:.1}" y1="{y1:.1}" x2="{x2:.1}" y2="{y2:.1}""#);
    write!(
        out,
        concat!(
            r##"<line class="rel-halo" {} stroke="#f8fafc" stroke-width="{:.1}" stroke-linecap="round"/>"##,
            r#"<line class="rel-line" {} stroke="{}" stroke-width="{:.1}" stroke-linecap="round"/>"#,
        ),
        at, 1.35 + 2.8, at, color, 1.35,
    ).unwrap();
}

/// Rendu compact par génération :
/// - barres de fratrie à des hauteurs différentes pour les familles voisines ;
/// - contour clair sous chaque lien pour détacher les croisements ;
/// - surbrillance au survol d'un individu ou d'une union.
pub fn render_family_tree(root: &str, donnees: &Donnees, graphe: &Graphe, max_dist: u32) -> Dessin {
    let individus = &donnees.individus;
    let Graphe { distances, generations, unions } = graphe;
    let by_rank = |p: &String| (distances[p], individus[p].name.clone());

    let mut layers: BTreeMap<i32, Vec<String>> = BTreeMap::new();
    for (pid, g) in generations {
        layers.entry(*g).or_default().push(pid.clone());
    }
    let gens: Vec<i32> = layers.keys().copied().collect();
    let mut sizes: HashMap<String, (f64, f64)> = HashMap::new();
    for pid in distances.keys() {
        let lines = person_lines(&individus[pid]);
        let longest = lines.iter().map(|(t, _)| t.chars().count()).max().unwrap_or(0) as f64;
        sizes.insert(pid.clone(), ((longest * 5.6 + 12.0).clamp(86.0, 148.0), lines.len() as f64 * LINE_H + 6.0));
    }
    let mut child_to_fam: HashMap<&str, &str> = HashMap::new();
    for (fid, fam) in unions {
        for c in &fam.children {
            child_to_fam.entry(c).or_insert(fid);
        }
    }
    let from = |p: &str, fid: &str| child_to_fam.get(p) == Some(&fid);
    // Rang d'une case dans la fratrie : date de naissance, puis ordre du fichier
    let sibling_key = |u: &Unite, fid: &str| {
        let kids = &unions[fid].children;
        let rank = |p: &String| (birth_key(&individus[p]), kids.iter().position(|k| k == p));
        u.members.iter().filter(|p| from(p, fid)).map(rank).min()
    };

    // Cases : couples d'abord, puis personnes seules
    let ancestors = ancestors_of(root, unions);
    let mut couples: Vec<(String, String, i32)> = Vec::new();
    for fam in unions.values() {
        let [p, q, ..] = fam.parents.as_slice() else { continue };
        if generations[p] != generations[q] {
            continue;
        }
        let mut pair = vec![p.clone(), q.clone()];
        pair.sort_by_key(by_rank);
        if pair.iter().all(|p| ancestors.contains(p)) {
            pair = men_first(vec![p.clone(), q.clone()], individus); // couple d'ancêtres : l'homme à gauche
        }
        let g = generations[&pair[0]];
        couples.push((pair.remove(0), pair.remove(0), g));
    }
    let mut units: Vec<Unite> = Vec::new();
    let mut unit_of: HashMap<String, usize> = HashMap::new();
    for g in &gens {
        let mut add = |members: Vec<String>| {
            for p in &members {
                unit_of.insert(p.clone(), units.len());
            }
            let w = members.iter().map(|p| sizes[p].0).sum::<f64>() + COUPLE_GAP * (members.len() as f64 - 1.0);
            units.push(Unite { members, gen: *g, x: 0.0, w });
        };
        let mut used: HashSet<&String> = HashSet::new();
        for (p, q, cg) in &couples {
            if cg == g && !used.contains(p) && !used.contains(q) {
                used.extend([p, q]);
                add(vec![p.clone(), q.clone()]);
            }
        }
        let mut alone: Vec<&String> = layers[g].iter().filter(|p| !used.contains(p)).collect();
        alone.sort_by_key(|p| by_rank(p));
        alone.into_iter().for_each(|p| add(vec![p.clone()]));
    }

    let mut box_h: BTreeMap<i32, f64> = BTreeMap::new();
    for g in &gens {
        let tallest = max_f64(layers[g].iter().map(|p| sizes[p].1), 36.0);
        let has_union = couples.iter().any(|c| c.2 == *g);
        box_h.insert(*g, tallest + if has_union { BADGE_H + 10.0 } else { 0.0 });
    }
    let mut row_y: BTreeMap<i32, f64> = BTreeMap::new();
    let mut cur_y = 74.0;
    for g in &gens {
        row_y.insert(*g, cur_y + box_h[g] / 2.0);
        cur_y += box_h[g] + ROW_GAP;
    }

    // Composantes reliées par les familles, pour ne pas entrelacer deux branches sans relation
    let mut adjacent: Vec<BTreeSet<(i32, usize)>> = vec![BTreeSet::new(); units.len()];
    for fam in unions.values() {
        let members: BTreeSet<usize> = fam.parents.iter().chain(&fam.children).map(|p| unit_of[p]).collect();
        for &u in &members {
            adjacent[u].extend(members.iter().filter(|v| **v != u).map(|&v| (units[v].gen, v)));
        }
    }
    let mut visited = vec![false; units.len()];
    let mut components: Vec<Vec<usize>> = Vec::new();
    for start in 0..units.len() {
        if std::mem::replace(&mut visited[start], true) {
            continue;
        }
        let (mut comp, mut queue) = (Vec::new(), VecDeque::from([start]));
        while let Some(cur) = queue.pop_front() {
            comp.push(cur);
            for &(_, next) in &adjacent[cur] {
                if !std::mem::replace(&mut visited[next], true) {
                    queue.push_back(next);
                }
            }
        }
        components.push(comp);
    }
    // Celle de la personne de départ en premier
    components.sort_by_key(|comp| {
        let has_root = comp.iter().any(|&u| units[u].members.iter().any(|p| p == root));
        (Reverse(has_root), comp.iter().map(|&u| units[u].gen).min(), individus[&units[comp[0]].members[0]].name.clone())
    });

    let mut comp_left = LEFT;
    for comp in &components {
        let comp_gens: Vec<i32> = comp.iter().map(|&u| units[u].gen).collect::<BTreeSet<_>>().into_iter().collect();
        let of_gen = |g: i32| -> Vec<usize> { comp.iter().copied().filter(|&u| units[u].gen == g).collect() };
        let rows: Vec<Vec<usize>> = comp_gens.iter().map(|&g| of_gen(g)).collect();
        let row_w = |row: &[usize], units: &[Unite]| {
            row.iter().map(|&u| units[u].w).sum::<f64>() + BOX_GAP * (row.len() as f64 - 1.0)
        };
        let comp_w = max_f64(rows.iter().map(|r| row_w(r, &units)), 0.0);
        for row in &rows {
            let mut ordered = row.clone();
            ordered.sort_by_key(|&u| {
                let members = &units[u].members;
                (members.iter().map(|p| distances[p]).min(), individus[&members[0]].name.clone())
            });
            // Frères et sœurs sans parents affichés : triés par naissance entre les places qu'ils occupent
            for (fid, _) in unions.iter().filter(|(_, fam)| fam.parents.is_empty()) {
                let is_kid = |u: usize| units[u].members.iter().any(|p| from(p, fid));
                let slots: Vec<usize> = (0..ordered.len()).filter(|&i| is_kid(ordered[i])).collect();
                let mut kids: Vec<usize> = slots.iter().map(|&i| ordered[i]).collect();
                kids.sort_by_key(|&u| sibling_key(&units[u], fid));
                for (i, u) in slots.into_iter().zip(kids) {
                    ordered[i] = u;
                }
            }
            let mut cur = comp_left + (comp_w - row_w(row, &units)) / 2.0;
            for u in ordered {
                units[u].x = cur + units[u].w / 2.0;
                cur += units[u].w + BOX_GAP;
            }
        }

        // Centre chaque fratrie sous l'union de ses parents, de haut en bas
        for pair in rows.windows(2) {
            let (parents_row, kids_row) = (&pair[0], &pair[1]);
            let mut centers: Vec<(&String, f64)> = Vec::new();
            for (fid, fam) in unions {
                let xs: Vec<f64> =
                    fam.parents.iter().map(|p| unit_of[p]).filter(|u| parents_row.contains(u)).map(|u| units[u].x).collect();
                match xs.as_slice() {
                    [] => {}
                    [x] => centers.push((fid, *x)),
                    [first, .., last] => centers.push((fid, (first + last) / 2.0)),
                }
            }
            centers.sort_by(|a, b| cmp_f64(a.1, b.1));
            let mut ordered: Vec<usize> = Vec::new();
            for (fid, center) in centers {
                let is_kid = |u: usize| units[u].members.iter().any(|p| from(p, fid));
                let mut kids: Vec<usize> =
                    kids_row.iter().copied().filter(|&u| !ordered.contains(&u) && is_kid(u)).collect();
                kids.sort_by_key(|&u| sibling_key(&units[u], fid));
                let mut cur = center - row_w(&kids, &units) / 2.0;
                for u in kids {
                    units[u].x = cur + units[u].w / 2.0;
                    cur += units[u].w + BOX_GAP;
                    ordered.push(u);
                }
            }
            let others: Vec<usize> = kids_row.iter().copied().filter(|u| !ordered.contains(u)).collect();
            ordered.extend(others);
            for pair in ordered.windows(2) {
                let (prev, cur) = (&units[pair[0]], &units[pair[1]]);
                let nearest = prev.x + prev.w / 2.0 + BOX_GAP + cur.w / 2.0;
                units[pair[1]].x = units[pair[1]].x.max(nearest);
            }
        }

        // Recalage pour ne pas déborder sur la composante suivante
        let left = min_f64(comp.iter().map(|&u| units[u].x - units[u].w / 2.0), 0.0);
        let right = max_f64(comp.iter().map(|&u| units[u].x + units[u].w / 2.0), 0.0);
        let shift = comp_left - left;
        comp.iter().for_each(|&u| units[u].x += shift);
        comp_left = right + shift + BOX_GAP * 3.0;
    }

    let mut x_of: HashMap<String, f64> = HashMap::new();
    for u in &units {
        match u.members.as_slice() {
            [p, q] => {
                let left = u.x - u.w / 2.0;
                x_of.insert(p.clone(), left + sizes[p].0 / 2.0);
                x_of.insert(q.clone(), left + sizes[p].0 + COUPLE_GAP + sizes[q].0 / 2.0);
            }
            members => {
                x_of.insert(members[0].clone(), u.x);
            }
        }
    }

    // Unions : une ligne supplémentaire par niveau quand des remariages se chevauchent
    const LEVEL_H: f64 = BADGE_H + 6.0;
    let mut plans = plan_unions(unions, &x_of, &sizes, generations);
    let mut extra_h: BTreeMap<i32, f64> = gens.iter().map(|g| (*g, 0.0)).collect();
    for plan in plans.values().filter_map(Plan::couple) {
        let extra = extra_h.get_mut(&plan.gen).unwrap();
        *extra = extra.max(plan.level as f64 * LEVEL_H);
    }
    let mut offset = 0.0;
    for g in &gens {
        *row_y.get_mut(g).unwrap() += offset;
        offset += extra_h[g];
    }
    let shift = LEFT - min_f64(x_of.iter().map(|(p, x)| x - sizes[p].0 / 2.0), 0.0);
    x_of.values_mut().for_each(|x| *x += shift);
    for plan in plans.values_mut() {
        match plan {
            Plan::Seul(x) => *x += shift,
            Plan::Couple(plan) => {
                plan.badge_x += shift;
                plan.legs.values_mut().for_each(|x| *x += shift);
            }
        }
    }
    let y_of = |p: &str| row_y[&generations[p]];
    let bottom_of = |p: &str| y_of(p) + sizes[p].1 / 2.0;

    // Hauteur des pastilles : juste sous le couple, ou sous toute la rangée si le trait passe sous d'autres fiches ou
    // partage sa place avec un autre niveau
    let mut badge_y: HashMap<&str, f64> = HashMap::new();
    let mut union_bottom: HashMap<i32, f64> = gens.iter().map(|g| (*g, 0.0)).collect();
    for (fid, plan) in plans.iter().filter_map(|(f, p)| Some((f, p.couple()?))) {
        let (g, (a, b)) = (plan.gen, (&plan.couple.0, &plan.couple.1));
        let crosses = extra_h[&g] > 0.0 || layers[&g].iter().any(|p| x_of[a] < x_of[p] && x_of[p] < x_of[b]);
        let bottom = if crosses {
            row_y[&g] + max_f64(layers[&g].iter().map(|p| sizes[p].1), 0.0) / 2.0
        } else {
            bottom_of(a).max(bottom_of(b))
        };
        let y = bottom + 4.0 + plan.level as f64 * LEVEL_H;
        badge_y.insert(fid, y);
        let lowest = union_bottom.get_mut(&g).unwrap();
        *lowest = lowest.max(y + BADGE_H);
    }
    let svg_w = max_f64(x_of.iter().map(|(p, x)| x + sizes[p].0 / 2.0), 0.0) + MARGIN_X;
    let svg_h = max_f64(gens.iter().map(|g| row_y[g] + box_h[g] / 2.0 + extra_h[g]), 0.0) + 36.0;

    let mut svg = String::new();
    // Bandes de génération
    for (idx, g) in gens.iter().enumerate() {
        let top = row_y[g] - box_h[g] / 2.0 - 8.0;
        if idx % 2 == 0 {
            write!(
                svg,
                r##"<rect x="0" y="{top:.1}" width="{svg_w:.1}" height="{:.1}" fill="#f1f5f9" fill-opacity="0.55"/>"##,
                box_h[g] + ROW_GAP + extra_h[g],
            ).unwrap();
        }
        write!(
            svg,
            concat!(
                r##"<line x1="0" y1="{0:.1}" x2="{1:.1}" y2="{0:.1}" stroke="#cbd5e1" stroke-dasharray="4,4" stroke-width="1"/>"##,
                r##"<text x="12" y="{2:.1}" font-size="10" font-weight="600" fill="#475569" font-family="system-ui, sans-serif">Gén. {3:+}</text>"##,
            ),
            top, svg_w, row_y[g], g,
        ).unwrap();
    }

    // Barres de fratrie : hauteurs différentes pour les familles voisines d'une même génération
    let mut by_parent_gen: BTreeMap<i32, Vec<&String>> = BTreeMap::new();
    for (fid, fam) in unions {
        if let Some(p) = fam.parents.first() {
            by_parent_gen.entry(generations[p]).or_default().push(fid);
        }
    }
    let mut lanes: HashMap<&str, usize> = HashMap::new();
    for fids in by_parent_gen.values_mut() {
        fids.sort_by(|a, b| cmp_f64(plans[*a].x(), plans[*b].x()));
        lanes.extend(fids.iter().enumerate().map(|(k, f)| (f.as_str(), k % 5)));
    }

    let (mut badges, mut traces) = (String::new(), String::new()); // dessinés après tous les traits
    // Tronçon entre une union et un ou plusieurs de ses membres, visible seulement sur un plus court chemin
    let trace = |out: &mut String, fid: &str, pids: &str, d: String| {
        write!(out, r#"<path class="trace" data-fam="{fid}" data-pids="{}" d="{d}"/>"#, escape(pids)).unwrap();
    };
    for (idx, (fid, fam)) in unions.iter().enumerate() {
        let fid_attr = escape(fid);
        let color = FAMILY_COLORS[idx % FAMILY_COLORS.len()];
        let lane = (lanes.get(fid.as_str()).copied().unwrap_or(idx % 5) as f64 - 2.0) * 5.0;
        let anchor = match plans.get(fid) {
            Some(Plan::Couple(plan)) => {
                let (p, q) = (&plan.couple.0, &plan.couple.1);
                let (x, y, w) = (plan.badge_x, badge_y[fid.as_str()], plan.badge_w);
                let line_y = y + BADGE_H / 2.0;
                let (x1, x2) = (plan.legs[p], plan.legs[q]);
                let d = format!(
                    "M {x1:.1} {:.1} L {x1:.1} {line_y:.1} L {x2:.1} {line_y:.1} L {x2:.1} {:.1}",
                    bottom_of(p), bottom_of(q),
                );
                write!(
                    svg,
                    concat!(
                        r##"<path class="rel-halo" data-fam="{0}" d="{1}" fill="none" stroke="#f8fafc" stroke-width="4.4" stroke-linejoin="round"/>"##,
                        r##"<path class="rel-line" data-fam="{0}" d="{1}" fill="none" stroke="#dc2626" stroke-width="1.6" stroke-linejoin="round"/>"##,
                    ),
                    fid_attr, d,
                ).unwrap();
                for p in [p, q] {
                    let d = format!("M{:.1} {:.1}V{line_y:.1}H{x:.1}", plan.legs[p], bottom_of(p));
                    trace(&mut traces, &fid_attr, p, d);
                }
                write!(
                    badges,
                    concat!(
                        r#"<g class="union-badge" data-fam="{}" style="cursor:pointer">"#,
                        r##"<rect x="{:.1}" y="{:.1}" width="{:.1}" height="{}" rx="4" fill="#dc2626" stroke="#991b1b" stroke-width="0.8"/>"##,
                        r##"<text x="{:.1}" y="{:.1}" text-anchor="middle" font-size="8" font-weight="700" fill="#ffffff" "##,
                        r#"font-family="system-ui, sans-serif">{}</text></g>"#,
                    ),
                    fid_attr, x - w / 2.0, y, w, BADGE_H, x, y + 11.0, plan.badge_txt,
                ).unwrap();
                Some((x, y + BADGE_H))
            }
            Some(Plan::Seul(x)) => Some((*x, bottom_of(&fam.parents[0]))),
            None => None,
        };
        if fam.children.is_empty() {
            continue;
        }
        let mut points: Vec<(f64, f64, &String)> =
            fam.children.iter().map(|c| (x_of[c], y_of(c) - sizes[c].1 / 2.0, c)).collect();
        points.sort_by(|a, b| cmp_f64(a.0, b.0));
        let (min_x, max_x) = (points[0].0, points[points.len() - 1].0);
        let min_top = min_f64(points.iter().map(|p| p.1), 0.0);
        let (bus_y, bar, start_x);
        if let Some((x, y)) = anchor {
            let g = fam.parents.iter().map(|p| generations[p]).max().unwrap();
            let bus_top = y.max(union_bottom[&g]) + 6.0;
            bus_y = bus_top.max((min_top - 6.0).min(y + (min_top - y) * 0.5 + lane));
            halo_line(&mut svg, (x, y), (x, bus_y), color, &fid_attr);
            bar = (min_x.min(x), max_x.max(x));
            start_x = x;
            trace(&mut traces, &fid_attr, &fam.children.join(","), format!("M{x:.1} {y:.1}V{bus_y:.1}"));
        } else {
            bus_y = f64::max(18.0, min_top - 12.0 + lane);
            bar = (min_x, max_x);
            start_x = (min_x + max_x) / 2.0; // sans parents affichés, les tronçons se rejoignent au milieu
        }
        if bar.1 - bar.0 > 0.5 {
            halo_line(&mut svg, (bar.0, bus_y), (bar.1, bus_y), color, &fid_attr);
        }
        for (x, top, cid) in points {
            halo_line(&mut svg, (x, bus_y), (x, top), color, &fid_attr);
            trace(&mut traces, &fid_attr, cid, format!("M{start_x:.1} {bus_y:.1}H{x:.1}V{top:.1}"));
        }
    }
    svg += &traces;
    svg += &badges;

    // Fiches des individus
    let mut fams_of: HashMap<&str, BTreeSet<&str>> = HashMap::new();
    for (fid, fam) in unions {
        for p in fam.parents.iter().chain(&fam.children) {
            fams_of.entry(p).or_default().insert(fid);
        }
    }
    let implexes = find_implexes(root, unions);
    let attributes = implexe_attributes(root, unions, &implexes);
    for (pid, &d) in distances {
        let (x, y, (w, h)) = (x_of[pid], y_of(pid), sizes[pid]);
        let fams: Vec<&str> = fams_of.get(pid.as_str()).into_iter().flatten().copied().collect();
        let fill = match d { 0 => "#0f172a", 1 => "#1d4ed8", _ => "#ffffff" };
        let (stroke, stroke_w) = if d == 0 { ("#0f172a", 2) } else { ("#475569", 1) };
        let (text_fill, sub_fill) = if d <= 1 { ("#ffffff", "#dbeafe") } else { ("#0f172a", "#475569") };
        write!(
            svg,
            concat!(
                r#"<g class="node" data-pid="{}" data-nom="{}" data-fams="{}"{}{} style="cursor:pointer">"#,
                r#"<rect x="{:.1}" y="{:.1}" width="{:.1}" height="{}" rx="4" fill="{}" stroke="{}" stroke-width="{}"/>"#,
            ),
            escape(pid), escape(&individus[pid].name), escape(&fams.join(",")),
            if pid == root { " data-racine" } else { "" }, attributes.get(pid).map_or("", String::as_str),
            x - w / 2.0, y - h / 2.0, w, h, fill, stroke, stroke_w,
        ).unwrap();
        for (i, (txt, role)) in person_lines(&individus[pid]).iter().enumerate() {
            let (size, weight, color) = match *role {
                "prenoms" => ("8.4", "400", text_fill),
                "nom" => ("9.0", "700", text_fill),
                _ => ("7.6", "400", sub_fill),
            };
            write!(
                svg,
                r#"<text x="{x:.1}" y="{:.1}" text-anchor="middle" font-size="{size}" font-weight="{weight}" fill="{color}" font-family="system-ui, sans-serif">{}</text>"#,
                y - h / 2.0 + 10.5 + i as f64 * LINE_H, escape(txt),
            ).unwrap();
        }
        if let Some(n) = implexes.several.get(pid) {
            svg += &implexe_svg(x, y - h / 2.0, (w, h), *n, implexes.convergences.contains(pid));
        }
        svg += "</g>";
    }

    let name = &individus[root].name;
    let info_html = format!(
        "<strong>{}</strong> — Dist. max : {max_dist} | Gén. : {} | Individus : {} | \
         <span class=\"badge-demo\">&amp;jj/mm/aaaa</span>Union sous le couple · {} · \
         <em>Survolez une fiche ou une union pour isoler ses liens, \
         cliquez sur une fiche pour voir son plus court chemin</em>",
        escape(name), gens.len(), distances.len(), implexe_info(&implexes),
    );
    Dessin {
        title: format!("Arbre des relations — {name} (distance {max_dist})"), svg, width: svg_w, height: svg_h,
        info_html, background: "#f8fafc", extra_style: HOVER_STYLE, extra_script: HOVER_SCRIPT,
        ..Default::default()
    }
}
