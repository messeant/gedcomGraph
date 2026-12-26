//! Affichage des implexes dans les graphes (d'après `implexes.py`).
use std::collections::HashMap;

use indexmap::IndexMap;

use crate::gedcom::{ancestors_of, Implexes, Unions};
use crate::page_html::escape;

pub const IMPLEXE_COLOR: &str = "#ea580c"; // contour et pastille
pub const IMPLEXE_TEXT: &str = "#c2410c"; // texte orange sur fond clair

/// Pastille « ×2 » au coin d'une fiche, avec un contour épais si les lignées se rejoignent à cette personne.
///
/// x est le centre de la fiche, y son bord haut. Les couleurs sont dans "style" pour rester visibles quand la fiche est
/// sur un chemin affiché au clic.
pub fn implexe_svg(x: f64, y: f64, (w, h): (f64, f64), count: u64, converges: bool) -> String {
    let mut out = String::new();
    if converges {
        out = format!(
            r#"<rect x="{:.1}" y="{:.1}" width="{:.1}" height="{:.1}" rx="8" style="fill:none;stroke:{IMPLEXE_COLOR};stroke-width:3"/>"#,
            x - w / 2.0 - 2.5, y - 2.5, w + 5.0, h + 5.0,
        );
    }
    let text = format!("×{count}");
    let width = (7 + 5 * text.chars().count()) as f64;
    let left = x + w / 2.0 + 5.0 - width;
    let (fill, color) = if converges { (IMPLEXE_COLOR, "#ffffff") } else { ("#ffffff", IMPLEXE_TEXT) };
    out + &format!(
        concat!(
            r#"<g><title>{} lignées mènent à cette personne</title>"#,
            r#"<rect x="{:.1}" y="{:.1}" width="{}" height="11" rx="5.5" style="fill:{};stroke:{};stroke-width:1"/>"#,
            r#"<text x="{:.1}" y="{:.1}" text-anchor="middle" font-size="8" font-weight="700" "#,
            r#"fill="{}" font-family="system-ui, sans-serif">{}</text></g>"#,
        ),
        count, left, y - 8.0, width, fill, IMPLEXE_COLOR, left + width / 2.0, y + 0.6, color, text,
    )
}

/// Attributs HTML à ajouter aux fiches pour que le clic montre toutes les lignées (voir page/graphes.js).
pub fn implexe_attributes(root: &str, unions: &Unions, implexes: &Implexes) -> HashMap<String, String> {
    let mut attributes: HashMap<String, String> = HashMap::new();
    if implexes.several.is_empty() {
        return attributes;
    }
    for (p, n) in &implexes.several {
        attributes.insert(p.clone(), format!(r#" data-implexe="{n}""#));
    }
    let mut parents_of: HashMap<&str, IndexMap<&str, &str>> = HashMap::new();
    for (fid, fam) in unions {
        for c in &fam.children {
            for p in &fam.parents {
                parents_of.entry(c).or_default().entry(p).or_insert(fid);
            }
        }
    }
    let mut line = ancestors_of(root, unions);
    line.insert(root.to_string());
    for c in line {
        let pairs: Vec<String> =
            parents_of.get(c.as_str()).into_iter().flatten().map(|(p, fid)| format!("{fid}:{p}")).collect();
        let text = format!(r#" data-parents="{}""#, escape(&pairs.join(",")));
        attributes.entry(c).or_default().push_str(&text);
    }
    attributes
}

/// Résumé pour la barre de la page.
pub fn implexe_info(implexes: &Implexes) -> String {
    if implexes.several.is_empty() {
        return "Implexes : aucun affiché".to_string();
    }
    format!(
        "Implexes : {} ancêtres à plusieurs lignées (×2, ×3…), dont {} où elles se rejoignent (contour orange) ; \
         cliquez sur l'un d'eux pour voir toutes ses lignées",
        implexes.several.len(), implexes.convergences.len(),
    )
}
