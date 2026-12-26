//! Choix de l'utilisateur et production du dessin correspondant.
use std::collections::HashSet;

use serde::Deserialize;

use crate::arbre_circulaire::{render_circular, without_republican, MAX_GENERATIONS};
use crate::arbre_genealogique::{
    build_ancestor_node, build_node, render_svg, render_svg_vertical, without_person, Repetitions,
};
use crate::gedcom::{collect_subgraph, cut_people, Donnees, Graphe, Relation};
use crate::graphe_graphviz::{relation_label, render_dot, render_svg_page};
use crate::page_html::Dessin;
use crate::{graphe_elk, graphe_generations};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Genre {
    Horizontal,
    Vertical,
    Eventail,
    Sunburst,
    Graphviz,
    Generations,
    Elk,
}

impl Genre {
    pub fn est_arbre(self) -> bool {
        matches!(self, Genre::Horizontal | Genre::Vertical | Genre::Eventail | Genre::Sunburst)
    }

    pub fn est_circulaire(self) -> bool {
        matches!(self, Genre::Eventail | Genre::Sunburst)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Sens {
    Descendants,
    Ascendants,
    Deux,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Choix {
    pub genre: Genre,
    pub personne: String,
    /// Arbres horizontal et vertical ; les arbres circulaires ne montrent que les ascendants.
    pub sens: Sens,
    /// Générations d'un arbre (None : toutes) ou liens d'un graphe.
    pub distance: Option<u32>,
    #[serde(with = "RelationTexte")]
    pub relation: Relation,
    pub fratrie: bool,
    pub gauche_droite: bool,
}

#[derive(Deserialize)]
#[serde(remote = "Relation", rename_all = "lowercase")]
enum RelationTexte {
    Deux,
    Ascendante,
    Descendante,
}

impl Choix {
    pub fn ascendants(&self) -> bool {
        self.genre.est_circulaire() || self.sens != Sens::Descendants
    }

    pub fn descendants(&self) -> bool {
        !self.genre.est_circulaire() && self.sens != Sens::Ascendants
    }

    /// Nombre de générations, limité pour les arbres circulaires.
    pub fn generations(&self) -> Option<u32> {
        if self.genre.est_circulaire() {
            Some(self.distance.unwrap_or(MAX_GENERATIONS).min(MAX_GENERATIONS))
        } else {
            self.distance
        }
    }

    fn liens(&self) -> u32 {
        self.distance.unwrap_or(3)
    }
}

pub enum Resultat {
    Dessin(Box<Dessin>),
    /// Graphe à faire calculer par Graphviz, puis à rendre à `dessiner_graphviz`.
    Dot(String),
}

/// Données telles que ce genre de dessin les affiche.
pub fn preparer(donnees: &Donnees, genre: Genre) -> Donnees {
    let mut donnees = donnees.clone();
    if genre.est_circulaire() {
        without_republican(&mut donnees);
    }
    donnees
}

fn graphe(donnees: &Donnees, choix: &Choix) -> (Graphe, HashSet<String>) {
    let collect = |distance| collect_subgraph(&choix.personne, donnees, distance, choix.relation, choix.fratrie);
    let graphe = collect(choix.liens());
    let cut = cut_people(donnees, &graphe.distances, &collect(choix.liens().saturating_add(1)).distances);
    (graphe, cut)
}

/// donnees doit être passé par `preparer`.
pub fn dessiner(donnees: &Donnees, choix: &Choix) -> Resultat {
    let (racine, liens) = (choix.personne.as_str(), choix.liens());
    let ascendante = choix.relation == Relation::Ascendante;
    let dessin = match choix.genre {
        Genre::Graphviz => {
            let (graphe, cut) = graphe(donnees, choix);
            return Resultat::Dot(render_dot(racine, donnees, &graphe, &cut, choix.gauche_droite, ascendante));
        }
        Genre::Elk => {
            let (graphe, cut) = graphe(donnees, choix);
            let kind = relation_label(choix.relation, choix.fratrie);
            graphe_elk::render_page(racine, donnees, &graphe, &cut, liens, kind, ascendante)
        }
        Genre::Generations => {
            let graphe = collect_subgraph(racine, donnees, liens, Relation::Deux, true);
            graphe_generations::render_family_tree(racine, donnees, &graphe, liens)
        }
        _ => {
            let distance = choix.generations();
            let mut up = choix.ascendants().then(|| build_ancestor_node(racine, donnees, &mut vec![], distance));
            let mut repetitions = Repetitions::default();
            if let Some(root) = &mut up {
                repetitions = Repetitions::chercher(root);
                repetitions.marquer(root);
            }
            let apart = choix.genre == Genre::Vertical;
            let down = choix.descendants().then(|| build_node(racine, donnees, &mut vec![], distance, apart));
            if down.is_some() {
                up = up.map(without_person);
            }
            match (choix.genre, &up) {
                (Genre::Horizontal, _) => render_svg(up, down, repetitions.totaux()),
                (Genre::Vertical, _) => render_svg_vertical(up, down, repetitions.totaux()),
                (genre, Some(root)) => render_circular(root, genre == Genre::Eventail, repetitions.totaux()),
                _ => unreachable!("un arbre circulaire montre toujours les ascendants"),
            }
        }
    };
    Resultat::Dessin(Box::new(dessin))
}

/// Termine le dessin d'un graphe à partir du SVG calculé par Graphviz ; None s'il est illisible.
pub fn dessiner_graphviz(donnees: &Donnees, choix: &Choix, svg: &str) -> Option<Dessin> {
    let (graphe, _) = graphe(donnees, choix);
    let kind = relation_label(choix.relation, choix.fratrie);
    render_svg_page(svg, &choix.personne, donnees, &graphe, choix.liens(), kind)
}
