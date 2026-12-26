//! Conversion d'un SVG et assemblage des pages.
use std::collections::HashMap;
use std::sync::{Arc, LazyLock};

use pdf_writer::types::{ActionType, AnnotationType};
use pdf_writer::{Content, Finish, Name, Pdf, Rect, Ref, TextStr};
use serde::Deserialize;
use svg2pdf::usvg::{self, fontdb, tiny_skia_path::PathSegment, Group, Node, Tree};

pub const MM: f64 = 72.0 / 25.4;
pub const PX: f64 = 0.75; // points par pixel à 100 %
/// Côté maximal d'une page accepté par les lecteurs de PDF, en points.
const COTE_MAX: f64 = 14400.0;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Papier {
    A4,
    A3,
}

impl Papier {
    /// Largeur et hauteur en points, en portrait.
    pub fn portrait(self) -> (f64, f64) {
        match self {
            Papier::A4 => (210.0 * MM, 297.0 * MM),
            Papier::A3 => (297.0 * MM, 420.0 * MM),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Orientation {
    Auto,
    Portrait,
    Paysage,
}

/// Tailles de page possibles, en points ; deux si l'orientation est automatique.
pub fn tailles(papier: Papier, orientation: Orientation) -> Vec<(f64, f64)> {
    let (w, h) = papier.portrait();
    match orientation {
        Orientation::Auto => vec![(w, h), (h, w)],
        Orientation::Portrait => vec![(w, h)],
        Orientation::Paysage => vec![(h, w)],
    }
}

static POLICES: LazyLock<Arc<fontdb::Database>> = LazyLock::new(|| {
    let mut base = fontdb::Database::new();
    // Gardées en mémoire : sinon leurs fichiers seraient rouverts pour chaque texte, ce qui prend plusieurs secondes
    let dossier = std::env::var("SystemRoot").unwrap_or_else(|_| "C:\\Windows".into()) + "\\Fonts\\";
    for nom in ["segoeui", "segoeuib", "seguisb", "arial", "arialbd"] {
        if let Ok(police) = std::fs::read(format!("{dossier}{nom}.ttf")) {
            base.load_font_data(police);
        }
    }
    base.load_system_fonts(); // pour les caractères absents des précédentes
    base.set_sans_serif_family("Segoe UI");
    Arc::new(base)
});

/// Taille d'un titre en gras : `max`, ou moins s'il ne tient pas dans la largeur.
pub fn taille_titre(texte: &str, max: f64, largeur: f64) -> f64 {
    max.min(largeur / (texte.chars().count().max(1) as f64 * 0.6))
}

/// Charge les polices à l'avance.
pub fn preparer_polices() {
    LazyLock::force(&POLICES);
}

/// Lit un SVG, avec les polices que Windows affiche à l'écran.
pub fn lire_svg(svg: &str) -> Result<Tree, String> {
    let svg = svg.replace("system-ui", "Segoe UI").replace("Helvetica", "Arial");
    let options = usvg::Options { fontdb: POLICES.clone(), font_family: "Segoe UI".into(), ..Default::default() };
    Tree::from_str(&svg, &options).map_err(|e| format!("Le dessin n'a pas pu être converti : {e}"))
}

/// Taille du plus petit texte, en pixels du dessin ; None s'il n'y a pas de texte.
pub fn plus_petit_texte(tree: &Tree) -> Option<f64> {
    fn parcourir(groupe: &Group, plus_petit: &mut Option<f64>) {
        for node in groupe.children() {
            match node {
                Node::Group(g) => parcourir(g, plus_petit),
                Node::Text(t) => {
                    let m = t.abs_transform();
                    let echelle = ((m.sx * m.sy - m.kx * m.ky).abs() as f64).sqrt();
                    for span in t.chunks().iter().flat_map(|c| c.spans()) {
                        let taille = span.font_size().get() as f64 * echelle;
                        *plus_petit = Some(plus_petit.map_or(taille, |p| p.min(taille)));
                    }
                }
                _ => {}
            }
        }
    }
    let mut plus_petit = None;
    parcourir(tree.root(), &mut plus_petit);
    plus_petit
}

/// Rectangles (x0, y0, x1, y1) occupés par le dessin, en pixels ; un tracé sans fond donne un rectangle par segment.
pub fn zones_occupees(tree: &Tree) -> Vec<[f64; 4]> {
    fn parcourir(groupe: &Group, zones: &mut Vec<[f64; 4]>) {
        for node in groupe.children() {
            match node {
                Node::Group(g) => parcourir(g, zones),
                Node::Path(p) if p.fill().is_none() => {
                    let m = p.abs_transform();
                    let point = |p: svg2pdf::usvg::tiny_skia_path::Point| {
                        let mut p = p;
                        m.map_point(&mut p);
                        (p.x as f64, p.y as f64)
                    };
                    let (mut debut, mut dernier) = ((0.0, 0.0), (0.0, 0.0));
                    for segment in p.data().segments() {
                        let points = match segment {
                            PathSegment::MoveTo(a) => {
                                debut = point(a);
                                dernier = debut;
                                continue;
                            }
                            PathSegment::LineTo(a) => vec![point(a)],
                            PathSegment::QuadTo(a, b) => vec![point(a), point(b)],
                            PathSegment::CubicTo(a, b, c) => vec![point(a), point(b), point(c)],
                            PathSegment::Close => vec![debut],
                        };
                        let mut zone = [dernier.0, dernier.1, dernier.0, dernier.1];
                        for &(x, y) in &points {
                            zone = [zone[0].min(x), zone[1].min(y), zone[2].max(x), zone[3].max(y)];
                        }
                        zones.push(zone);
                        dernier = points[points.len() - 1];
                    }
                }
                _ => {
                    let b = node.abs_stroke_bounding_box();
                    zones.push([b.left() as f64, b.top() as f64, b.right() as f64, b.bottom() as f64]);
                }
            }
        }
    }
    let mut zones = Vec::new();
    parcourir(tree.root(), &mut zones);
    zones
}

/// Rectangle en points, depuis le coin haut gauche de la page.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Cadre {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

/// Dessin converti, réutilisable sur plusieurs pages.
#[derive(Clone, Copy)]
pub struct Image(Ref);

#[derive(Default)]
pub struct Page {
    pub w: f64,
    pub h: f64,
    /// Dessin, place, et partie visible de la page.
    pub images: Vec<(Image, Cadre, Option<Cadre>)>,
    /// Zone cliquable, numéro de la page visée (à partir de 0).
    pub liens: Vec<(Cadre, usize)>,
}

pub struct Document {
    pdf: Pdf,
    suivant: Ref,
    pages: Vec<Page>,
}

impl Default for Document {
    fn default() -> Self {
        Document { pdf: Pdf::new(), suivant: Ref::new(1), pages: Vec::new() }
    }
}

impl Document {
    pub fn image(&mut self, tree: &Tree) -> Result<Image, String> {
        let (chunk, id) = svg2pdf::to_chunk(tree, svg2pdf::ConversionOptions::default())
            .map_err(|e| format!("Le dessin n'a pas pu être converti en PDF : {e}"))?;
        let mut numeros = HashMap::new();
        let suivant = &mut self.suivant;
        let chunk = chunk.renumber(|ancien| *numeros.entry(ancien).or_insert_with(|| suivant.bump()));
        self.pdf.extend(&chunk);
        Ok(Image(numeros[&id]))
    }

    pub fn page(&mut self, page: Page) {
        self.pages.push(page);
    }

    pub fn terminer(mut self, titre: &str) -> Vec<u8> {
        let (catalogue, arbre, infos) = (self.suivant.bump(), self.suivant.bump(), self.suivant.bump());
        let ids: Vec<Ref> = self.pages.iter().map(|_| self.suivant.bump()).collect();
        for (page, &id) in self.pages.iter().zip(&ids) {
            let contenu_id = self.suivant.bump();
            let liens: Vec<Ref> = page.liens.iter().map(|_| self.suivant.bump()).collect();
            let noms: Vec<String> = (0..page.images.len()).map(|i| format!("D{i}")).collect();
            let mut objet = self.pdf.page(id);
            objet.parent(arbre).contents(contenu_id);
            objet.media_box(Rect::new(0.0, 0.0, page.w as f32, page.h as f32));
            objet.annotations(liens.iter().copied());
            let mut ressources = objet.resources();
            let mut objets = ressources.x_objects();
            for (nom, (image, ..)) in noms.iter().zip(&page.images) {
                objets.pair(Name(nom.as_bytes()), image.0);
            }
            objets.finish();
            ressources.finish();
            objet.finish();

            // Dans un PDF, l'origine est en bas à gauche
            let mut contenu = Content::new();
            for (nom, (_, place, visible)) in noms.iter().zip(&page.images) {
                contenu.save_state();
                if let Some(v) = visible {
                    contenu.rect(v.x as f32, (page.h - v.y - v.h) as f32, v.w as f32, v.h as f32).clip_nonzero().end_path();
                }
                let bas = page.h - place.y - place.h;
                contenu.transform([place.w as f32, 0.0, 0.0, place.h as f32, place.x as f32, bas as f32]);
                contenu.x_object(Name(nom.as_bytes())).restore_state();
            }
            self.pdf.stream(contenu_id, &contenu.finish());

            for ((zone, vers), lien_id) in page.liens.iter().zip(liens) {
                let mut lien = self.pdf.annotation(lien_id);
                lien.subtype(AnnotationType::Link).border(0.0, 0.0, 0.0, None).rect(Rect::new(
                    zone.x as f32, (page.h - zone.y - zone.h) as f32, (zone.x + zone.w) as f32, (page.h - zone.y) as f32,
                ));
                lien.action().action_type(ActionType::GoTo).destination().page(ids[*vers]).fit();
            }
        }
        self.pdf.catalog(catalogue).pages(arbre);
        self.pdf.pages(arbre).count(ids.len() as i32).kids(ids);
        self.pdf.document_info(infos).title(TextStr(titre)).creator(TextStr("gedcomGraph"));
        self.pdf.finish()
    }
}

/// Dessin entier sur une page : A4 ou A3 sans l'agrandir, ou page à la taille du dessin si papier est None.
pub fn une_page(
    svg: &str, papier: Option<Papier>, orientation: Orientation, titre: &str,
) -> Result<Vec<u8>, String> {
    let tree = lire_svg(svg)?;
    let (w, h) = (tree.size().width() as f64, tree.size().height() as f64);
    let marge = 10.0 * MM;
    let ajuster = |(pw, ph): (f64, f64)| (((pw - 2.0 * marge) / w).min((ph - 2.0 * marge) / h).min(PX), pw, ph);
    let (echelle, pw, ph) = match papier {
        Some(papier) => tailles(papier, orientation)
            .into_iter()
            .map(ajuster)
            .reduce(|a, b| if b.0 > a.0 { b } else { a })
            .unwrap(),
        None => {
            let echelle = PX.min(COTE_MAX / w.max(h));
            (echelle, w * echelle, h * echelle)
        }
    };
    let mut document = Document::default();
    let image = document.image(&tree)?;
    let (dw, dh) = (w * echelle, h * echelle);
    let place = Cadre { x: (pw - dw) / 2.0, y: (ph - dh) / 2.0, w: dw, h: dh };
    document.page(Page { w: pw, h: ph, images: vec![(image, place, None)], liens: vec![] });
    Ok(document.terminer(titre))
}
