//! Livret : une page par morceau d'arbre, avec des renvois « suite page N ».
use std::collections::{HashMap, VecDeque};
use std::fmt::Write;

use serde::Deserialize;

use super::document::{lire_svg, taille_titre, tailles, Cadre, Document, Orientation, Page, Papier, MM};
use crate::arbre_circulaire::render_circular;
use crate::arbre_genealogique::{
    build_ancestor_node, build_node, render_svg, render_svg_vertical, without_person, Case, Repetitions,
};
use crate::dessins::{Choix, Genre};
use crate::gedcom::Donnees;
use crate::page_html::{escape, Dessin};

const TEXTE_MIN: f64 = 6.0; // points
const ECHELLE_MAX: f64 = 1.2; // points par pixel : un petit morceau n'est pas agrandi à toute la page
const MARGE: f64 = 10.0 * MM;
const ENTETE: f64 = 30.0;

#[derive(Clone, Debug, Deserialize)]
pub struct Reglages {
    pub papier: Papier,
    pub orientation: Orientation,
    /// Générations par page, au plus.
    pub generations: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
enum Sens {
    Ascendants,
    Descendants,
}

/// Générations qui restent à montrer au-delà de chaque personne, depuis sa place la plus proche du départ.
type Restes = HashMap<String, Option<u32>>;

fn restes(depart: &str, donnees: &Donnees, distance: Option<u32>, sens: Sens) -> Restes {
    let mut restes = Restes::from([(depart.to_string(), distance)]);
    let mut a_voir = VecDeque::from([depart.to_string()]);
    while let Some(pid) = a_voir.pop_front() {
        let reste = restes[&pid];
        let Some(ind) = donnees.individus.get(&pid).filter(|_| reste != Some(0)) else { continue };
        let proches: Vec<&String> = match sens {
            Sens::Ascendants => {
                ind.famc.iter().find_map(|f| donnees.familles.get(f)).into_iter().flat_map(|f| f.conjoints()).collect()
            }
            Sens::Descendants => ind.fams.iter().filter_map(|f| donnees.familles.get(f)).flat_map(|f| &f.chil).collect(),
        };
        for proche in proches {
            if !restes.contains_key(proche) {
                restes.insert(proche.clone(), reste.map(|r| r - 1));
                a_voir.push_back(proche.clone());
            }
        }
    }
    restes
}

/// Une page du livret, avant son dessin sur le papier.
pub struct Morceau {
    pub pid: String,
    /// Page de la personne de départ : elle peut avoir les deux sens.
    ascendants: bool,
    descendants: bool,
    dessin: Dessin,
    taille: (f64, f64),
    echelle: f64,
    /// Identifiant du texte cliquable, personne, page visée (à partir de 0).
    pub renvois: Vec<(String, String, usize)>,
    /// Pages qui renvoient à celle-ci.
    pub origines: Vec<usize>,
    /// Noms écrits sur la page.
    pub noms: Vec<String>,
}

pub struct Livret {
    pub morceaux: Vec<Morceau>,
    /// Pages dont le texte fait moins de 6 points, même avec une seule génération.
    pub trop_petites: Vec<usize>,
    pub texte_min: f64,
}

struct Atelier<'a> {
    donnees: &'a Donnees,
    choix: &'a Choix,
    reglages: &'a Reglages,
    repetitions: Repetitions,
    haut: Restes,
    bas: Restes,
}

impl Atelier<'_> {
    /// Remplace « … » par un renvoi aux endroits où l'arbre continue sur une autre page.
    fn renvoyer(
        &self, node: &mut Case, sens: Sens, numero: &mut dyn FnMut(&str, Sens) -> usize,
        renvois: &mut Vec<(String, String, usize)>,
    ) {
        let restes = if sens == Sens::Ascendants { &self.haut } else { &self.bas };
        if let Some(pid) = node.pid.clone().filter(|p| node.hidden && restes.get(p).is_some_and(|r| *r != Some(0))) {
            if let Some(ligne) = node.lines.iter_mut().find(|l| l.1 == "dates" && l.0 == "…") {
                let page = numero(&pid, sens);
                *ligne = (format!("suite page {}", page + 1), "renvoi");
                let id = format!("renvoi{}", renvois.len());
                node.renvoi = Some(id.clone());
                renvois.push((id, pid, page));
            }
        }
        for k in &mut node.children {
            self.renvoyer(k, sens, numero, renvois);
        }
    }

    fn dessiner(
        &self, pid: &str, ascendants: bool, descendants: bool, generations: u32,
        numero: &mut dyn FnMut(&str, Sens) -> usize,
    ) -> Morceau {
        let genre = self.choix.genre;
        let limite = |restes: &Restes| Some(restes[pid].map_or(generations, |r| r.min(generations)));
        let mut renvois = Vec::new();
        let mut up = ascendants.then(|| build_ancestor_node(pid, self.donnees, &mut vec![], limite(&self.haut)));
        let apart = genre == Genre::Vertical;
        let mut down = descendants.then(|| build_node(pid, self.donnees, &mut vec![], limite(&self.bas), apart));
        if let Some(root) = &mut up {
            self.repetitions.marquer(root);
            self.renvoyer(root, Sens::Ascendants, numero, &mut renvois);
        }
        if let Some(root) = &mut down {
            self.renvoyer(root, Sens::Descendants, numero, &mut renvois);
        }
        let mut noms = Vec::new();
        up.iter().chain(&down).for_each(|root| relever(root, &mut noms));
        if down.is_some() {
            up = up.map(without_person);
        }
        let dessin = match (genre, &up) {
            (Genre::Vertical, _) => render_svg_vertical(up, down, (0, 0)),
            (Genre::Eventail | Genre::Sunburst, Some(root)) => {
                render_circular(root, genre == Genre::Eventail, (0, 0))
            }
            _ => render_svg(up, down, (0, 0)),
        };
        let ajuster = |(w, h): (f64, f64)| {
            let echelle = ((w - 2.0 * MARGE) / dessin.width).min((h - 2.0 * MARGE - ENTETE) / dessin.height);
            (echelle.min(ECHELLE_MAX), (w, h))
        };
        let (echelle, taille) = tailles(self.reglages.papier, self.reglages.orientation)
            .into_iter()
            .map(ajuster)
            .reduce(|a, b| if b.0 > a.0 { b } else { a })
            .unwrap();
        Morceau {
            pid: pid.to_string(), ascendants, descendants, dessin, taille, echelle, renvois, origines: vec![], noms,
        }
    }

    /// Taille du plus petit texte d'une page, en points.
    fn texte(&self, morceau: &Morceau) -> f64 {
        morceau.echelle * if self.choix.genre == Genre::Vertical { 8.5 } else { 9.5 }
    }
}

fn relever(node: &Case, noms: &mut Vec<String>) {
    noms.extend(node.people.iter().map(|p| p.2.clone()));
    node.children.iter().for_each(|k| relever(k, noms));
}

/// Répartit l'arbre en pages. donnees doit être passé par `dessins::preparer`.
///
/// Une personne n'a qu'une page de suite par sens, à laquelle tous les renvois mènent : les ancêtres répétés n'y sont
/// développés qu'une fois, et une boucle dans les données s'arrête.
pub fn composer(donnees: &Donnees, choix: &Choix, reglages: &Reglages) -> Result<Livret, String> {
    if !choix.genre.est_arbre() {
        return Err("Le livret n'est proposé que pour les arbres ; utilisez la mosaïque pour ce graphe.".into());
    }
    let distance = choix.generations();
    let depart = choix.personne.as_str();
    let repetitions = if choix.ascendants() {
        Repetitions::chercher(&build_ancestor_node(depart, donnees, &mut vec![], distance)) // celles de l'arbre complet
    } else {
        Repetitions::default()
    };
    let atelier = Atelier {
        donnees, choix, reglages, repetitions, haut: restes(depart, donnees, distance, Sens::Ascendants),
        bas: restes(depart, donnees, distance, Sens::Descendants),
    };

    let mut pages: Vec<(String, bool, bool)> = vec![(depart.to_string(), choix.ascendants(), choix.descendants())];
    let mut numeros: HashMap<(String, Sens), usize> = HashMap::new();
    let mut livret = Livret { morceaux: vec![], trop_petites: vec![], texte_min: f64::INFINITY };
    while let Some((pid, haut, bas)) = pages.get(livret.morceaux.len()).cloned() {
        let ici = livret.morceaux.len();
        // Moins de générations tant que le texte serait trop petit
        let mut generations = reglages.generations.max(1);
        while generations > 1 {
            let essai = atelier.dessiner(&pid, haut, bas, generations, &mut |_, _| 998);
            if atelier.texte(&essai) >= TEXTE_MIN {
                break;
            }
            generations -= 1;
        }
        let mut numero = |pid: &str, sens: Sens| {
            *numeros.entry((pid.to_string(), sens)).or_insert_with(|| {
                pages.push((pid.to_string(), sens == Sens::Ascendants, sens == Sens::Descendants));
                pages.len() - 1
            })
        };
        let morceau = atelier.dessiner(&pid, haut, bas, generations, &mut numero);
        let texte = atelier.texte(&morceau);
        if texte < TEXTE_MIN {
            livret.trop_petites.push(ici);
        }
        livret.texte_min = livret.texte_min.min(texte);
        livret.morceaux.push(morceau);
    }
    for ici in 0..livret.morceaux.len() {
        let vers: Vec<usize> = livret.morceaux[ici].renvois.iter().map(|r| r.2).collect();
        for page in vers {
            let origines = &mut livret.morceaux[page].origines;
            if !origines.contains(&ici) {
                origines.push(ici);
            }
        }
    }
    Ok(livret)
}

fn page_svg(morceau: &Morceau, numero: usize, total: usize, donnees: &Donnees) -> String {
    let (w, h) = morceau.taille;
    let nom = donnees.individus.get(&morceau.pid).map_or(morceau.pid.as_str(), |i| i.name.as_str());
    let sujet = match (morceau.ascendants, morceau.descendants) {
        (true, true) => "Ascendants et descendants",
        (true, false) => "Ascendants",
        _ => "Descendants",
    };
    let mut svg = format!(
        concat!(
            r#"<svg xmlns="http://www.w3.org/2000/svg" width="{0:.3}" height="{1:.3}" viewBox="0 0 {0:.3} {1:.3}">"#,
            r##"<g font-family="Segoe UI" fill="#0f172a"><text x="{2:.2}" y="{3:.2}" font-size="{9:.2}" font-weight="700">{4} de {5}</text>"##,
            r#"<text x="{6:.2}" y="{3:.2}" font-size="9" text-anchor="end">page {7} / {8}</text>"#,
        ),
        w, h, MARGE, MARGE + 10.0, sujet, escape(nom), w - MARGE, numero + 1, total,
        taille_titre(&format!("{sujet} de {nom}"), 12.0, w - 2.0 * MARGE - 60.0),
    );
    let mut x = MARGE;
    for (i, origine) in morceau.origines.iter().enumerate() {
        let texte = format!("{}page {}", if i == 0 { "vient de la " } else { ", " }, origine + 1);
        write!(svg, r##"<text id="origine{i}" x="{x:.2}" y="{:.2}" font-size="8" fill="#b91c1c">{texte}</text>"##, MARGE + 21.0)
            .unwrap();
        x += texte.chars().count() as f64 * 4.3 + if i == 0 { 2.0 } else { 0.0 };
    }
    let dessin = &morceau.dessin;
    let (dw, dh) = (dessin.width * morceau.echelle, dessin.height * morceau.echelle);
    let place = Cadre {
        x: (w - dw) / 2.0, y: MARGE + ENTETE + ((h - 2.0 * MARGE - ENTETE - dh) / 2.0).max(0.0), w: dw, h: dh,
    };
    write!(
        svg, r#"</g><g transform="translate({:.3} {:.3}) scale({:.5})">{}</g></svg>"#,
        place.x, place.y, morceau.echelle,
        dessin.svg.replace("\" data-racine>", "\" data-racine=\"\">"), // un attribut sans valeur n'est pas permis en SVG
    ).unwrap();
    svg
}

pub fn exporter(donnees: &Donnees, choix: &Choix, reglages: &Reglages, titre: &str) -> Result<Vec<u8>, String> {
    let livret = composer(donnees, choix, reglages)?;
    let total = livret.morceaux.len();
    let mut document = Document::default();
    for (numero, morceau) in livret.morceaux.iter().enumerate() {
        let tree = lire_svg(&page_svg(morceau, numero, total, donnees))?;
        let zone = |id: &str| {
            tree.node_by_id(id).map(|node| {
                let b = node.abs_bounding_box();
                let (x, y) = (b.left() as f64 - 2.0, b.top() as f64 - 2.0);
                Cadre { x, y, w: b.width() as f64 + 4.0, h: b.height() as f64 + 4.0 }
            })
        };
        let suites = morceau.renvois.iter().filter_map(|(id, _, page)| Some((zone(id)?, *page)));
        let retours = morceau.origines.iter().enumerate().filter_map(|(i, p)| Some((zone(&format!("origine{i}"))?, *p)));
        let liens = suites.chain(retours).collect();
        let (w, h) = morceau.taille;
        let image = document.image(&tree)?;
        document.page(Page { w, h, images: vec![(image, Cadre { x: 0.0, y: 0.0, w, h }, None)], liens });
    }
    Ok(document.terminer(titre))
}

#[cfg(test)]
mod tests {
    use std::collections::HashSet;

    use super::*;
    use crate::dessins::{preparer, Sens as SensArbre};
    use crate::gedcom::{parse_gedcom, Relation};

    /// Chaque renvoi mène à la bonne personne, et aucun nom de l'arbre complet ne manque.
    #[test]
    fn rien_ne_se_perd() {
        let fichier = concat!(env!("CARGO_MANIFEST_DIR"), "/../arbre.ged.exemple");
        let brut = parse_gedcom(&std::fs::read(fichier).unwrap());
        for genre in [Genre::Horizontal, Genre::Vertical, Genre::Eventail, Genre::Sunburst] {
            for personne in ["@I1@", "@I75@", "@I900@", "@I905@", "@I912@"] {
                for sens in [SensArbre::Ascendants, SensArbre::Descendants, SensArbre::Deux] {
                    for (distance, generations) in [(Some(4), 1), (None, 3), (Some(7), 2)] {
                        if !brut.individus.contains_key(personne) || (genre.est_circulaire() && sens != SensArbre::Deux) {
                            continue;
                        }
                        let choix = Choix {
                            genre, personne: personne.into(), sens, distance, relation: Relation::Deux, fratrie: true,
                            gauche_droite: false,
                        };
                        let donnees = preparer(&brut, genre);
                        let reglages = Reglages { papier: Papier::A4, orientation: Orientation::Auto, generations };
                        let livret = composer(&donnees, &choix, &reglages).unwrap();
                        let mut attendus = Vec::new();
                        if choix.ascendants() {
                            let arbre = build_ancestor_node(personne, &donnees, &mut vec![], choix.generations());
                            relever(&arbre, &mut attendus);
                        }
                        if choix.descendants() {
                            relever(&build_node(personne, &donnees, &mut vec![], distance, false), &mut attendus);
                        }
                        let ecrits: HashSet<&String> = livret.morceaux.iter().flat_map(|m| &m.noms).collect();
                        let manquants: Vec<_> = attendus.iter().filter(|n| !ecrits.contains(n)).collect();
                        assert!(manquants.is_empty(), "{genre:?} {personne} {sens:?} {distance:?} : {manquants:?}");
                        for morceau in &livret.morceaux {
                            for (id, pid, page) in &morceau.renvois {
                                assert_eq!(&livret.morceaux[*page].pid, pid);
                                assert!(morceau.dessin.svg.contains(&format!(r#"id="{id}""#)));
                            }
                        }
                        // Les pages sont lisibles et leurs renvois ont une place ; les premières suffisent
                        for (i, morceau) in livret.morceaux.iter().enumerate().take(2) {
                            let tree = lire_svg(&page_svg(morceau, i, livret.morceaux.len(), &donnees)).unwrap();
                            assert!(morceau.renvois.iter().all(|(id, ..)| tree.node_by_id(id).is_some()));
                        }
                        assert!(livret.morceaux.iter().skip(1).all(|m| !m.origines.is_empty()));
                    }
                }
            }
        }
    }
}
