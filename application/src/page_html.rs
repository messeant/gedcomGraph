//! Page HTML autonome autour d'un SVG : zoom, déplacement, recherche et impression (d'après `page_html.py`).
//!
//! Les fichiers de `page/` sont les mêmes textes que dans les scripts Python ; `tests/comparaison.rs` le vérifie.

const STYLE: &str = include_str!("page/base.css");
const SCRIPT: &str = include_str!("page/base.js");
pub const HOVER_STYLE: &str = include_str!("page/graphes.css");
pub const HOVER_SCRIPT: &str = include_str!("page/graphes.js");
pub const LINEAGE_STYLE: &str = include_str!("page/lignees.css");
pub const LINEAGE_SCRIPT: &str = include_str!("page/lignees.js");
pub const ELK_SCRIPT: &str = include_str!("page/elk.js");
pub const ELK_JS: &str = include_str!("../../elkjs/elk.bundled.js");

/// Comme `html.escape` en Python.
pub fn escape(text: &str) -> String {
    escape_text(text).replace('"', "&quot;").replace('\'', "&#x27;")
}

/// Comme `html.escape(quote=False)`.
pub fn escape_text(text: &str) -> String {
    text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

/// Un dessin terminé : le contenu du SVG et ce qu'il faut pour en faire une page.
#[derive(Clone, Default)]
pub struct Dessin {
    pub title: String,
    pub svg: String,
    pub width: f64,
    pub height: f64,
    pub info_html: String,
    pub background: &'static str,
    pub extra_style: &'static str,
    pub extra_script: &'static str,
    /// Script facultatif qui dessine l'arbre dans la page. Il définit la promesse "dessin" ; la navigation et la
    /// recherche ne démarrent qu'une fois celle-ci tenue.
    pub layout_script: String,
}

impl Dessin {
    pub fn page(&self) -> String {
        let scripts = if self.layout_script.is_empty() {
            format!("<script>{SCRIPT}</script>\n<script>{}</script>", self.extra_script)
        } else {
            format!(
                "<script>{}</script>\n<script>dessin.then(() => {{{SCRIPT}{}}});</script>",
                self.layout_script, self.extra_script,
            )
        };
        let page = format!(
            r##"<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{STYLE}  body {{ background: {background}; }}
{extra_style}</style>
</head>
<body>
<div class="bar">
  <input id="recherche" type="search" placeholder="Rechercher une personne" aria-label="Rechercher une personne">
  <button id="precedent" type="button" title="Résultat précédent (Maj + Entrée)" aria-label="Résultat précédent" disabled>‹</button>
  <button id="suivant" type="button" title="Résultat suivant (Entrée)" aria-label="Résultat suivant" disabled>›</button>
  <span id="compteur" aria-live="polite"></span>
  <span id="chemin" aria-live="polite"></span>
  <button id="moins" type="button" title="Zoom arrière" aria-label="Zoom arrière">−</button>
  <button id="plus" type="button" title="Zoom avant" aria-label="Zoom avant">+</button>
  <button id="ajuster" type="button">Ajuster</button>
  <button id="cent" type="button">100 %</button>
  <button id="imprimer" type="button">Imprimer</button>
  <span>{info}</span>
</div>
<svg id="arbre" viewBox="0 0 {w:.1} {h:.1}" data-largeur="{w:.1}" data-hauteur="{h:.1}" xmlns="http://www.w3.org/2000/svg">
{svg}
</svg>
{scripts}
</body>
</html>"##,
            title = escape(&self.title), background = self.background, extra_style = self.extra_style,
            info = self.info_html, w = self.width, h = self.height, svg = self.svg,
        );
        // Les fichiers inclus peuvent avoir des fins de ligne Windows selon les réglages de Git
        page.replace("\r\n", "\n")
    }
}
