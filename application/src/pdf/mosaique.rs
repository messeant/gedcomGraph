//! Mosaïque : le dessin est découpé en pages à coller, avec recouvrement, repères et plan d'assemblage.
use std::fmt::Write;

use serde::{Deserialize, Serialize};
use svg2pdf::usvg::Tree;

use super::document::{
    lire_svg, plus_petit_texte, taille_titre, tailles, zones_occupees, Cadre, Document, Orientation, Page, Papier, MM, PX,
};
use crate::page_html::escape;

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Reglages {
    pub papier: Papier,
    pub orientation: Orientation,
    /// Échelle en pour cent ; sans effet si pages_de_large est donné.
    pub echelle: f64,
    pub pages_de_large: Option<u32>,
    pub marge_mm: f64,
    pub recouvrement_mm: f64,
    pub reperes: bool,
    pub plan: bool,
    /// Centre le dessin dans l'ensemble des pages, au lieu de partir en haut à gauche.
    pub centrer_largeur: bool,
    pub centrer_hauteur: bool,
}

/// Découpage calculé ; les longueurs sont en points sur le papier.
#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Decoupage {
    pub page_w: f64,
    pub page_h: f64,
    pub marge: f64,
    /// Partie imprimée d'une page.
    pub utile_w: f64,
    pub utile_h: f64,
    /// Écart entre deux pages voisines : la partie imprimée moins le recouvrement.
    pub pas_w: f64,
    pub pas_h: f64,
    /// Points par pixel du dessin.
    pub echelle: f64,
    pub dessin_w: f64,
    pub dessin_h: f64,
    /// Place du dessin par rapport au coin imprimé de la première page.
    pub decalage_x: f64,
    pub decalage_y: f64,
    pub colonnes: usize,
    pub lignes: usize,
    /// Ligne par ligne ; les pages vides ne sont pas imprimées.
    pub pleines: Vec<bool>,
    /// Plan d'assemblage imprimé : inutile pour une seule page.
    pub plan: bool,
    /// Nombre de feuilles, plan compris.
    pub feuilles: usize,
    pub texte_min: Option<f64>,
}

impl Decoupage {
    /// Dimensions des pages assemblées, sans leurs marges.
    fn total_w(&self) -> f64 {
        (self.colonnes - 1) as f64 * self.pas_w + self.utile_w
    }

    fn total_h(&self) -> f64 {
        (self.lignes - 1) as f64 * self.pas_h + self.utile_h
    }
}

/// Repère d'une page : le numéro de sa ligne et la lettre de sa colonne.
/// Pas l'inverse : « A3 » ou « A4 » se liraient comme un format de papier.
pub fn nom_de_page(ligne: usize, colonne: usize) -> String {
    let mut lettres = String::new();
    let mut n = colonne + 1;
    while n > 0 {
        n -= 1;
        lettres.insert(0, (b'A' + (n % 26) as u8) as char);
        n /= 26;
    }
    format!("{}{lettres}", ligne + 1)
}

pub fn decouper(tree: &Tree, reglages: &Reglages) -> Result<Decoupage, String> {
    let (w, h) = (tree.size().width() as f64, tree.size().height() as f64);
    let (marge, recouvrement) = (reglages.marge_mm.clamp(0.0, 40.0) * MM, reglages.recouvrement_mm.clamp(0.0, 40.0) * MM);
    if reglages.pages_de_large.is_none() && !(5.0..=1000.0).contains(&reglages.echelle) {
        return Err("L'échelle doit être comprise entre 5 et 1000 %.".into());
    }
    let calculer = |(page_w, page_h): (f64, f64)| {
        let (utile_w, utile_h) = (page_w - 2.0 * marge, page_h - 2.0 * marge);
        let (pas_w, pas_h) = (utile_w - recouvrement, utile_h - recouvrement);
        let echelle = match reglages.pages_de_large {
            Some(n) => (n.max(1) as f64 * pas_w + recouvrement) / w,
            None => reglages.echelle / 100.0 * PX,
        };
        let nombre = |total: f64, pas: f64| ((total - recouvrement) / pas - 1e-6).ceil().max(1.0) as usize;
        let (dessin_w, dessin_h) = (w * echelle, h * echelle);
        Decoupage {
            page_w, page_h, marge, utile_w, utile_h, pas_w, pas_h, echelle, dessin_w, dessin_h,
            colonnes: nombre(dessin_w, pas_w), lignes: nombre(dessin_h, pas_h), pleines: vec![], plan: false, feuilles: 0,
            texte_min: None, decalage_x: 0.0, decalage_y: 0.0,
        }
    };
    let mut d = tailles(reglages.papier, reglages.orientation)
        .into_iter()
        .map(calculer)
        .reduce(|a, b| {
            // Le moins de pages ; à égalité, le dessin le plus grand
            let (pages_a, pages_b) = (a.colonnes * a.lignes, b.colonnes * b.lignes);
            if pages_b < pages_a || (pages_b == pages_a && b.echelle > a.echelle) { b } else { a }
        })
        .unwrap();
    if d.colonnes * d.lignes > 5000 {
        return Err(format!("Ce découpage demanderait {} pages : réduisez l'échelle.", d.colonnes * d.lignes));
    }
    if reglages.centrer_largeur {
        d.decalage_x = ((d.total_w() - d.dessin_w) / 2.0).max(0.0);
    }
    if reglages.centrer_hauteur {
        d.decalage_y = ((d.total_h() - d.dessin_h) / 2.0).max(0.0);
    }
    d.pleines = vec![false; d.colonnes * d.lignes];
    for zone in zones_occupees(tree) {
        let [x0, y0, x1, y1] = zone.map(|v| v * d.echelle);
        let (x0, y0, x1, y1) = (x0 + d.decalage_x, y0 + d.decalage_y, x1 + d.decalage_x, y1 + d.decalage_y);
        let premier = |v: f64, utile: f64, pas: f64| (((v - utile) / pas).ceil().max(0.0)) as usize;
        let dernier = |v: f64, pas: f64, n: usize| ((v / pas).floor().max(0.0) as usize).min(n - 1);
        for ligne in premier(y0, d.utile_h, d.pas_h)..=dernier(y1, d.pas_h, d.lignes) {
            for colonne in premier(x0, d.utile_w, d.pas_w)..=dernier(x1, d.pas_w, d.colonnes) {
                d.pleines[ligne * d.colonnes + colonne] = true;
            }
        }
    }
    let pages = d.pleines.iter().filter(|p| **p).count();
    d.plan = reglages.plan && pages > 1;
    d.feuilles = pages + d.plan as usize;
    d.texte_min = plus_petit_texte(tree).map(|t| t * d.echelle);
    Ok(d)
}

fn feuille_svg(w: f64, h: f64, contenu: &str) -> String {
    format!(r#"<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3}" height="{h:.3}" viewBox="0 0 {w:.3} {h:.3}">{contenu}</svg>"#)
}

/// Repères de coupe et de collage, et nom de la page dans la marge du bas.
fn habillage(d: &Decoupage, ligne: usize, colonne: usize, titre: &str, reperes: bool) -> String {
    let mut out = String::new();
    let (m, long) = (d.marge, d.marge * 0.55);
    if reperes {
        let mut trait_ = |x1: f64, y1: f64, x2: f64, y2: f64, tirets: &str| {
            write!(
                out,
                r##"<line x1="{x1:.2}" y1="{y1:.2}" x2="{x2:.2}" y2="{y2:.2}" stroke="#64748b" stroke-width="0.5"{tirets}/>"##
            ).unwrap();
        };
        let (droite, bas) = (m + d.utile_w, m + d.utile_h);
        // Où couper : bords gauche et haut ; où poser la page suivante : à un pas plus loin
        let pose = r#" stroke-dasharray="2,1.5""#;
        for (x, tirets) in [(m, ""), (m + d.pas_w, pose)] {
            if tirets.is_empty() || colonne + 1 < d.colonnes {
                trait_(x, m - long, x, m - 1.0, tirets);
                trait_(x, bas + 1.0, x, bas + long, tirets);
            }
        }
        for (y, tirets) in [(m, ""), (m + d.pas_h, pose)] {
            if tirets.is_empty() || ligne + 1 < d.lignes {
                trait_(m - long, y, m - 1.0, y, tirets);
                trait_(droite + 1.0, y, droite + long, y, tirets);
            }
        }
    }
    if m >= 8.0 {
        write!(
            out,
            r##"<text x="{:.2}" y="{:.2}" text-anchor="middle" font-size="7" font-family="Segoe UI" fill="#475569"><tspan font-weight="700">{}</tspan> — {}</text>"##,
            d.page_w / 2.0, d.page_h - m * 0.35, nom_de_page(ligne, colonne), escape(titre),
        ).unwrap();
    }
    feuille_svg(d.page_w, d.page_h, &out)
}

fn pluriel(n: usize, mot: &str) -> String {
    format!("{n} {mot}{}", if n > 1 { "s" } else { "" })
}

/// Plan d'assemblage : le dessin réduit, quadrillé, avec le nom de chaque page.
fn plan_svg(d: &Decoupage, place: &Cadre, titre: &str, papier: Papier) -> String {
    let entete = format!("Plan d'assemblage — {titre}");
    let mut out = format!(
        r##"<g font-family="Segoe UI" fill="#0f172a"><text x="30" y="40" font-size="{:.2}" font-weight="700">{}</text><text x="30" y="56" font-size="8">Papier {papier:?}, {} × {}, dessin de {:.0} × {:.0} cm. Coupez chaque page le long des traits pleins, à gauche et en haut,</text><text x="30" y="67" font-size="8">puis collez-la sur sa voisine, au niveau des tirets. Les pages grisées sont vides et ne sont pas imprimées.</text></g>"##,
        taille_titre(&entete, 13.0, d.page_w - 60.0), escape(&entete), pluriel(d.lignes, "ligne"), pluriel(d.colonnes, "colonne"), d.dessin_w / MM / 10.0, d.dessin_h / MM / 10.0,
    );
    let r = place.w / d.dessin_w;
    for ligne in 0..d.lignes {
        for colonne in 0..d.colonnes {
            let (x, y) = (30.0 + colonne as f64 * d.pas_w * r, 80.0 + ligne as f64 * d.pas_h * r);
            // La dernière page va jusqu'au bout de sa partie imprimée
            let w = if colonne + 1 < d.colonnes { d.pas_w } else { d.utile_w } * r;
            let h = if ligne + 1 < d.lignes { d.pas_h } else { d.utile_h } * r;
            let pleine = d.pleines[ligne * d.colonnes + colonne];
            let fond = if pleine { r##"fill="none""## } else { r##"fill="#cbd5e1" fill-opacity="0.6""## };
            let taille = (h * 0.45).min(w * 0.35).clamp(3.0, 40.0);
            write!(
                out,
                r##"<rect x="{x:.2}" y="{y:.2}" width="{w:.2}" height="{h:.2}" {fond} stroke="#dc2626" stroke-width="0.8"/><text x="{:.2}" y="{:.2}" text-anchor="middle" font-size="{taille:.1}" font-weight="700" font-family="Segoe UI" fill="#dc2626" fill-opacity="0.55">{}</text>"##,
                x + w / 2.0, y + h / 2.0 + taille * 0.35, if pleine { nom_de_page(ligne, colonne) } else { String::new() },
            ).unwrap();
        }
    }
    feuille_svg(d.page_w, d.page_h, &out)
}

pub fn exporter(svg: &str, reglages: &Reglages, titre: &str) -> Result<(Vec<u8>, Decoupage), String> {
    let tree = lire_svg(svg)?;
    let d = decouper(&tree, reglages)?;
    let mut document = Document::default();
    let image = document.image(&tree)?;
    let entiere = |document: &mut Document, svg: String| -> Result<_, String> {
        Ok((document.image(&lire_svg(&svg)?)?, Cadre { x: 0.0, y: 0.0, w: d.page_w, h: d.page_h }, None))
    };
    if d.plan {
        let r = ((d.page_w - 60.0) / d.total_w()).min((d.page_h - 110.0) / d.total_h()).min(1.0);
        let place = Cadre { x: 30.0 + d.decalage_x * r, y: 80.0 + d.decalage_y * r, w: d.dessin_w * r, h: d.dessin_h * r };
        let quadrillage = entiere(&mut document, plan_svg(&d, &place, titre, reglages.papier))?;
        document.page(Page { w: d.page_w, h: d.page_h, images: vec![(image, place, None), quadrillage], liens: vec![] });
    }
    for ligne in 0..d.lignes {
        for colonne in (0..d.colonnes).filter(|c| d.pleines[ligne * d.colonnes + c]) {
            let place = Cadre {
                x: d.marge + d.decalage_x - colonne as f64 * d.pas_w, y: d.marge + d.decalage_y - ligne as f64 * d.pas_h,
                w: d.dessin_w, h: d.dessin_h,
            };
            let visible = Cadre { x: d.marge, y: d.marge, w: d.utile_w, h: d.utile_h };
            let reperes = entiere(&mut document, habillage(&d, ligne, colonne, titre, reglages.reperes))?;
            document.page(Page {
                w: d.page_w, h: d.page_h, images: vec![(image, place, Some(visible)), reperes], liens: vec![],
            });
        }
    }
    Ok((document.terminer(titre), d))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn reglages() -> Reglages {
        Reglages {
            papier: Papier::A4, orientation: Orientation::Auto, echelle: 100.0, pages_de_large: None, marge_mm: 10.0,
            recouvrement_mm: 10.0, reperes: true, plan: true, centrer_largeur: false, centrer_hauteur: false,
        }
    }

    fn dessin(w: u32, h: u32, contenu: &str) -> Tree {
        let svg = format!(r#"<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">{contenu}</svg>"#);
        lire_svg(&svg).unwrap()
    }

    #[test]
    fn noms_des_pages() {
        assert_eq!([nom_de_page(0, 0), nom_de_page(1, 2), nom_de_page(0, 26)], ["1A", "2C", "1AA"]);
    }

    /// Les pages, avec leur recouvrement, couvrent tout le dessin et pas une de plus.
    #[test]
    fn couverture_complete() {
        for (w, h) in [(100, 100), (3000, 700), (8207, 737), (5000, 5000)] {
            let tree = dessin(w, h, &format!(r#"<rect width="{w}" height="{h}"/>"#));
            for pages_de_large in [None, Some(1), Some(3)] {
                for papier in [Papier::A4, Papier::A3] {
                    let d = decouper(&tree, &Reglages { pages_de_large, papier, ..reglages() }).unwrap();
                    let couvert = |n: usize, pas: f64, utile: f64| (n - 1) as f64 * pas + utile;
                    assert!(couvert(d.colonnes, d.pas_w, d.utile_w) >= d.dessin_w - 0.01);
                    assert!(couvert(d.lignes, d.pas_h, d.utile_h) >= d.dessin_h - 0.01);
                    assert!(d.colonnes == 1 || couvert(d.colonnes - 1, d.pas_w, d.utile_w) < d.dessin_w);
                    assert!((d.utile_w - d.pas_w - 10.0 * MM).abs() < 1e-9);
                    assert!(d.pleines.iter().all(|p| *p));
                    if let Some(n) = pages_de_large {
                        assert_eq!(d.colonnes, n as usize);
                    }
                }
            }
        }
    }

    /// Centré, le dessin a la même place libre de chaque côté et tient toujours dans les pages.
    #[test]
    fn dessin_centre() {
        for (w, h) in [(100, 100), (3000, 700), (8207, 737)] {
            let tree = dessin(w, h, &format!(r#"<rect width="{w}" height="{h}"/>"#));
            let d = decouper(&tree, &Reglages { centrer_largeur: true, ..reglages() }).unwrap();
            assert!(d.decalage_x >= 0.0 && d.decalage_y == 0.0);
            assert!((d.total_w() - d.dessin_w - 2.0 * d.decalage_x).abs() < 1e-6);
            let d = decouper(&tree, &Reglages { centrer_hauteur: true, ..reglages() }).unwrap();
            assert!(d.decalage_x == 0.0 && (d.total_h() - d.dessin_h - 2.0 * d.decalage_y).abs() < 1e-6);
            assert!(d.pleines.iter().all(|p| *p));
        }
    }

    /// Une page sans dessin est omise, même sous le rectangle qui englobe un tracé coudé.
    #[test]
    fn pages_vides_omises() {
        let tree = dessin(4000, 4000, r#"<path d="M10 10V3990H3990" fill="none" stroke="black"/>"#);
        let d = decouper(&tree, &reglages()).unwrap();
        assert!(d.pleines[0] && d.pleines[d.pleines.len() - 1] && !d.pleines[d.colonnes - 1]);
        let svg = r#"<svg xmlns="http://www.w3.org/2000/svg" width="4000" height="4000"><path d="M10 10V3990H3990" fill="none" stroke="black"/></svg>"#;
        let (pdf, d) = exporter(svg, &reglages(), "Essai").unwrap();
        let texte = String::from_utf8_lossy(&pdf);
        assert_eq!(texte.matches("/Type /Page\n").count(), d.feuilles);
    }
}
