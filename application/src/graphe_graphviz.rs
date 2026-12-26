//! Graphe des relations dessiné par Graphviz (d'après `graphe_relations_graphviz.py`).
//!
//! Le DOT est préparé ici ; le SVG est calculé dans la fenêtre par viz-js, puis revient dans `render_svg_page`.
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fmt::Write;

use indexmap::IndexMap;
use regex::Captures;

use crate::gedcom::{find_implexes, men_first, person_lines, regex, Donnees, Graphe, Individu, Relation, Union, Unions};
use crate::graphe_generations::FAMILY_COLORS;
use crate::implexes::{implexe_attributes, implexe_info, IMPLEXE_COLOR, IMPLEXE_TEXT};
use crate::page_html::{escape, escape_text, Dessin, HOVER_SCRIPT, HOVER_STYLE};

const SVG_SCALE: f64 = 1.5; // agrandissement dans la page web (les textes du DOT font 7,5 pt)
pub const UNION_FILL: &str = "#fecaca";
pub const UNION_BORDER: &str = "#f87171";
pub const UNION_TEXT: &str = "#7f1d1d";

pub fn relation_label(relation: Relation, fratrie: bool) -> &'static str {
    match (relation, fratrie) {
        (Relation::Deux, true) => "Toute la parenté",
        (Relation::Deux, false) => "Ascendants et descendants, sans la fratrie",
        (Relation::Ascendante, true) => "Ascendants, avec oncles, tantes et cousins",
        (Relation::Ascendante, false) => "Ascendants, sans la fratrie",
        (Relation::Descendante, true) => "Descendants, avec frères, sœurs et neveux",
        (Relation::Descendante, false) => "Descendants, sans la fratrie",
    }
}

/// Bordure des fiches ; gris si le sexe est inconnu.
pub fn sex_color(ind: &Individu) -> &'static str {
    match ind.sex.as_str() {
        "M" => "#60a5fa",
        "F" => "#f472b6",
        _ => "#94a3b8",
    }
}

/// Fond des fiches selon la distance à la personne de départ ; blanc au-delà.
pub fn dist_color(distance: u32) -> &'static str {
    ["#d1d5db", "#bfdbfe", "#bbf7d0", "#fef3c7"].get(distance as usize).unwrap_or(&"#ffffff")
}

/// Transforme un identifiant GEDCOM @I1@ en identifiant DOT sûr.
fn safe_id(xref: &str) -> String {
    let id = regex!("[^A-Za-z0-9_]").replace_all(xref, "_");
    let id = id.trim_matches('_');
    if id.is_empty() { "node".to_string() } else { id.to_string() }
}

/// Identifiant DOT du libellé d'une génération ; le préfixe évite toute confusion avec une personne.
fn gen_id(g: i32) -> String {
    format!("GEN_{g:+}").replace('+', "p").replace('-', "m")
}

/// Familles avec l'homme en premier parent ; celles des ancêtres d'abord, la branche de l'homme avant l'autre.
fn men_left_families(root: &str, donnees: &Donnees, unions: &Unions) -> Unions {
    let fams: Unions = unions
        .iter()
        .map(|(f, u)| (f.clone(), Union { parents: men_first(u.parents.clone(), &donnees.individus), ..u.clone() }))
        .collect();
    let mut origin: HashMap<&str, &String> = HashMap::new();
    for (fid, fam) in &fams {
        fam.children.iter().for_each(|c| {
            origin.insert(c, fid);
        });
    }
    let mut ordered = Unions::new();
    let mut todo = vec![root];
    while let Some(pid) = todo.pop() {
        if let Some(fid) = origin.get(pid).filter(|f| !ordered.contains_key(**f)) {
            ordered.insert(fid.to_string(), fams[*fid].clone());
            todo.extend(fams[*fid].parents.iter().rev().map(String::as_str));
        }
    }
    for (fid, fam) in &fams {
        ordered.entry(fid.clone()).or_insert_with(|| fam.clone());
    }
    ordered
}

/// Libellé HTML de Graphviz : prénoms, nom en gras, dates plus petites, « … » si la famille continue.
///
/// count : nombre de lignées, écrit « ×2 » s'il y en a plusieurs. converges : cadre orange dans la fiche, dont la
/// bordure garde ainsi la couleur du sexe.
fn html_label(ind: &Individu, is_cut: bool, count: Option<&u64>, converges: bool) -> String {
    const DATE_COLOR: &str = "#475569";
    let mut out: Vec<String> = person_lines(ind)
        .iter()
        .map(|(txt, role)| {
            let txt = escape_text(txt);
            match *role {
                "nom" => format!("<b>{txt}</b>"),
                "birt" | "deat" => format!(r#"<font point-size="6.5" color="{DATE_COLOR}">{txt}</font>"#),
                _ => txt,
            }
        })
        .collect();
    if is_cut {
        out.push(format!(r#"<font color="{DATE_COLOR}">…</font>"#));
    }
    if let Some(count) = count {
        out.push(format!(r#"<font color="{IMPLEXE_TEXT}"><b>×{count}</b></font>"#));
    }
    let text = out.join("<br/>");
    if converges {
        return format!(
            r#"<<table border="2" color="{IMPLEXE_COLOR}" style="rounded" cellborder="0" cellspacing="0" cellpadding="3"><tr><td>{text}</td></tr></table>>"#
        );
    }
    format!("<{text}>")
}

/// Graphe DOT : une rangée par génération, une pastille d'union sous chaque couple, un groupe invisible par couple.
///
/// men_left : demande l'homme à gauche (en haut de gauche à droite) ; Graphviz ne le respecte pas toujours.
pub fn render_dot(
    root: &str, donnees: &Donnees, graphe: &Graphe, cut: &HashSet<String>, left_to_right: bool, men_left: bool,
) -> String {
    let individus = &donnees.individus;
    let Graphe { distances, generations, .. } = graphe;
    let mut unions = graphe.unions.clone();
    if men_left {
        unions = men_left_families(root, donnees, &unions);
        if left_to_right {
            unions.values_mut().for_each(|fam| fam.parents.reverse()); // Graphviz range alors de bas en haut
        }
    }
    let mut layers: BTreeMap<i32, Vec<&String>> = BTreeMap::new();
    for (pid, g) in generations {
        layers.entry(*g).or_default().push(pid);
    }
    let mut unions_by_gen: IndexMap<i32, Vec<&String>> = IndexMap::new();
    for (fid, fam) in &unions {
        if let Some(g) = fam.parents.iter().map(|p| generations[p]).max() {
            unions_by_gen.entry(g).or_default().push(fid);
        }
    }

    let mut out = String::new();
    let rankdir = if left_to_right { "LR" } else { "TB" };
    writeln!(
        out,
        r##"digraph ArbreGenealogique {{
  graph [
    rankdir={rankdir},
    splines=polyline,
    nodesep=0.16,
    ranksep=0.24,
    pad=0.08,
    newrank=true,
    remincross=true,
    mclimit=100,
    nslimit=100,
    concentrate=true,
    fontname="Helvetica",
    bgcolor="#f8fafc"
  ];
  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=7.5, margin="0.05,0.03", height=0.22];
  edge [arrowsize=0.45, minlen=1];
"##
    ).unwrap();
    if men_left {
        // Liens invisibles, sans effet si leur poids est nul ou s'ils sont déclarés après les fiches
        for pair in unions.values().flat_map(|fam| fam.parents.windows(2)) {
            writeln!(out, "  {} -> {} [style=invis, weight=1];", safe_id(&pair[0]), safe_id(&pair[1])).unwrap();
        }
        out.push('\n');
    }

    let implexes = find_implexes(root, &unions);
    for (g, layer) in &mut layers {
        let label = gen_id(*g);
        writeln!(
            out,
            "  // Génération {g:+}\n  {{ rank=same;\n    {label} [label=\"Gén. {g:+}\", shape=plaintext, style=\"\", \
             fontcolor=\"#475569\", fontsize=8];",
        ).unwrap();
        layer.sort_by_key(|p| (distances[*p], &individus[*p].name));
        for pid in layer {
            let (sid, ind) = (safe_id(pid), &individus[*pid]);
            let text = html_label(
                ind, cut.contains(*pid), implexes.several.get(*pid), implexes.convergences.contains(*pid),
            );
            // Lien invisible : garde le libellé avant toutes les fiches de sa génération
            writeln!(
                out,
                "    {sid} [label={text}, fillcolor=\"{}\", fontcolor=\"#0f172a\", color=\"{}\", penwidth=1.6];\n    \
                 {label} -> {sid} [style=invis, weight=0];",
                dist_color(distances[*pid]), sex_color(ind),
            ).unwrap();
        }
        out.push_str("  }\n");
        // Sous-rang dédié aux pastilles d'union, juste en dessous des parents
        if let Some(fids) = unions_by_gen.get(g) {
            out.push_str("  { rank=same;\n");
            for fid in fids {
                let marr = unions[*fid].marr.replace('\\', "\\\\").replace('"', "\\\"");
                writeln!(
                    out,
                    "    U_{} [label=\"&{marr}\", shape=box, style=\"rounded,filled\", fillcolor=\"{UNION_FILL}\", \
                     fontcolor=\"{UNION_TEXT}\", color=\"{UNION_BORDER}\", fontsize=6.2, margin=\"0.03,0.01\", \
                     height=0.16, width=0.28];",
                    safe_id(fid),
                ).unwrap();
            }
            out.push_str("  }\n");
        }
        out.push('\n');
    }

    // Aligne les libellés de génération entre eux
    let gens: Vec<i32> = layers.keys().copied().collect();
    for pair in gens.windows(2) {
        writeln!(out, "  {} -> {} [style=invis, weight=100];", gen_id(pair[0]), gen_id(pair[1])).unwrap();
    }
    out.push('\n');

    for (idx, (fid, fam)) in unions.iter().enumerate() {
        let sid = safe_id(fid);
        if fam.parents.len() >= 2 {
            let members: Vec<String> = fam.parents.iter().map(|p| format!("{};", safe_id(p))).collect();
            writeln!(
                out, "  subgraph cluster_U_{sid} {{ style=\"invis\"; margin=2; {} U_{sid}; }}", members.join(" "),
            ).unwrap();
        }
        if fam.parents.is_empty() {
            // Frères et sœurs dont les parents ne sont pas affichés
            writeln!(
                out,
                "  U_{sid} [label=\"fratrie\", fillcolor=\"{UNION_FILL}\", fontcolor=\"{UNION_TEXT}\", \
                 color=\"{UNION_BORDER}\", fontsize=6.2, margin=\"0.03,0.01\", height=0.16, width=0.28];",
            ).unwrap();
        }
        for p in &fam.parents {
            writeln!(
                out, "  {} -> U_{sid} [dir=none, color=\"#dc2626\", penwidth=1.2, weight=10, minlen=1];", safe_id(p),
            ).unwrap();
        }
        for c in &fam.children {
            let color = FAMILY_COLORS[idx % FAMILY_COLORS.len()];
            writeln!(out, "  U_{sid} -> {} [color=\"{color}\", penwidth=1.0, weight=2, minlen=1];", safe_id(c)).unwrap();
        }
        out.push('\n');
    }
    out.push('}');
    out
}

/// Remplace les entités d'un titre écrit par Graphviz.
fn unescape(text: &str) -> String {
    regex!(r"&#(\d+);")
        .replace_all(text, |m: &Captures| {
            m[1].parse().ok().and_then(char::from_u32).map(String::from).unwrap_or_default()
        })
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&amp;", "&")
}

/// Intègre le SVG de Graphviz dans une page, avec recherche et surbrillance des liens ; None s'il est illisible.
pub fn render_svg_page(
    svg: &str, root: &str, donnees: &Donnees, graphe: &Graphe, max_dist: u32, kind: &str,
) -> Option<Dessin> {
    let Graphe { distances, unions, .. } = graphe;
    let svg = svg.replace("\r\n", "\n");
    let size = regex!(r#"viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)""#).captures(&svg)?;
    let (width, height): (f64, f64) = (size[1].parse().ok()?, size[2].parse().ok()?);
    let begin = svg.find("<svg")?;
    let begin = begin + svg[begin..].find('>')? + 1;
    let content = svg.get(begin..svg.rfind("</svg>")?)?;

    let people: HashMap<String, &String> = distances.keys().map(|p| (safe_id(p), p)).collect();
    let badges: HashMap<String, &String> = unions.keys().map(|f| (format!("U_{}", safe_id(f)), f)).collect();
    let mut fams_of: HashMap<&str, Vec<&str>> = HashMap::new();
    for (fid, fam) in unions {
        for p in fam.parents.iter().chain(&fam.children) {
            fams_of.entry(p).or_default().push(fid);
        }
    }
    let implexes = find_implexes(root, unions);
    let attributes = implexe_attributes(root, unions, &implexes);

    // Remplace le <title> technique de Graphviz par les attributs qu'attend la page
    let annotate = |m: &Captures| -> String {
        let title = unescape(&m[2]);
        if &m[1] == "edge" {
            let find = |names: &HashMap<String, &String>| {
                title.split("->").find_map(|end| names.get(end)).map(|id| escape(id)).unwrap_or_default()
            };
            return format!(r#"<g class="rel-line" data-fam="{}" data-pids="{}">"#, find(&badges), find(&people));
        }
        if let Some(fid) = badges.get(&title) {
            return format!(r#"<g class="union-badge" data-fam="{}" style="cursor:pointer">"#, escape(fid));
        }
        let Some(pid) = people.get(&title) else { return "<g>".to_string() }; // libellé de génération
        format!(
            r#"<g class="node" data-pid="{}" data-nom="{}" data-fams="{}"{}{} style="cursor:pointer">"#,
            escape(pid), escape(&donnees.individus[*pid].name),
            escape(&fams_of.get(pid.as_str()).map(|f| f.join(",")).unwrap_or_default()),
            if *pid == root { " data-racine" } else { "" }, attributes.get(*pid).map_or("", String::as_str),
        )
    };
    let content = regex!(r#"<g id="[^"]*" class="(node|edge)">\s*<title>(.*?)</title>"#).replace_all(content, annotate);
    let content = regex!(r"(?s)<title>.*?</title>|<!--.*?-->").replace_all(&content, "");
    // En "style", le cadre des implexes reste orange quand la fiche est sur un chemin affiché au clic
    let content = content
        .replace(&format!(r#"stroke="{IMPLEXE_COLOR}""#), &format!(r#"style="stroke:{IMPLEXE_COLOR}""#));

    let name = &donnees.individus[root].name;
    Some(Dessin {
        title: format!("Graphe des relations — {name} (distance {max_dist})"),
        svg: format!(r#"<g transform="scale({SVG_SCALE})">{content}</g>"#),
        width: width * SVG_SCALE, height: height * SVG_SCALE,
        info_html: graph_info(name, kind, max_dist, distances.len(), &implexe_info(&implexes)),
        background: "#f8fafc", extra_style: HOVER_STYLE, extra_script: HOVER_SCRIPT, ..Default::default()
    })
}

/// Résumé de la barre, commun aux graphes Graphviz et ELK.
pub fn graph_info(name: &str, kind: &str, max_dist: u32, people: usize, implexes: &str) -> String {
    format!(
        "<strong>{}</strong> — {kind} | Dist. max : {max_dist} | Individus : {people} | \
         Bordure bleue : homme, rose : femme | … : famille non affichée | {implexes} | \
         <em>Survolez une fiche ou une union pour isoler ses liens, \
         cliquez sur une fiche pour voir son plus court chemin</em>",
        escape(name),
    )
}
