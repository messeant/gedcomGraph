//! Commandes appelées par la fenêtre (voir ui/app.js).
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use gedcomgraph::dessins::{self, Choix, Resultat};
use gedcomgraph::gedcom::{parse_gedcom, search_people, Donnees};
use gedcomgraph::page_html::Dessin;
use gedcomgraph::pdf::document::{une_page, Orientation, Papier};
use gedcomgraph::pdf::{livret, mosaique};
use serde::Serialize;
use tauri::{AppHandle, State};
use tauri_plugin_dialog::DialogExt;

const VIZ_JS: &str = include_str!("../../viz-js/viz-global.js");
const RESULTATS_MAX: usize = 60;
const REGLAGES: &str = "gedcomgraph-reglages.json";

#[derive(Default)]
pub struct Etat(Mutex<Option<Arc<Donnees>>>);

impl Etat {
    fn donnees(&self) -> Result<Arc<Donnees>, String> {
        self.0.lock().unwrap().clone().ok_or_else(|| "Ouvrez d'abord un fichier GEDCOM.".to_string())
    }
}

/// Fait un calcul hors du fil de la fenêtre, avec assez de pile pour les longues lignées. Une erreur interne devient un
/// message au lieu de fermer l'application.
async fn calculer<T: Send + 'static>(f: impl FnOnce() -> Result<T, String> + Send + 'static) -> Result<T, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let fil = std::thread::Builder::new()
            .stack_size(256 << 20)
            .spawn(move || catch_unwind(AssertUnwindSafe(f)).unwrap_or_else(|_| Err(ERREUR_INTERNE.into())));
        fil.map_err(|e| e.to_string())?.join().unwrap_or_else(|_| Err(ERREUR_INTERNE.into()))
    })
    .await
    .map_err(|e| e.to_string())?
}
const ERREUR_INTERNE: &str = "Le calcul a échoué. Le fichier contient peut-être une erreur à cet endroit de l'arbre.";

#[derive(Serialize)]
pub struct Personne {
    id: String,
    nom: String,
    dates: String,
}

fn personne(donnees: &Donnees, pid: &str) -> Personne {
    let ind = &donnees.individus[pid];
    let date = |signe: &str, date: &str| (!date.is_empty()).then(|| format!("{signe} {date}"));
    let dates: Vec<String> = [date("°", &ind.birt), date("†", &ind.deat)].into_iter().flatten().collect();
    Personne { id: pid.to_string(), nom: ind.name.clone(), dates: dates.join("  ") }
}

#[derive(Serialize)]
pub struct Ouverture {
    nom: String,
    individus: usize,
    familles: usize,
    personne: Personne,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Affichage {
    titre: String,
    /// Page complète, ou None si Graphviz doit d'abord calculer le DOT.
    page: Option<String>,
    dot: Option<String>,
}

impl From<Dessin> for Affichage {
    fn from(dessin: Dessin) -> Self {
        Affichage { page: Some(dessin.page()), titre: dessin.title, dot: None }
    }
}

/// Dossier du projet, s'il contient l'application ou si elle y est lancée.
fn projet() -> Option<PathBuf> {
    let departs = [std::env::current_exe().ok(), std::env::current_dir().ok()];
    departs
        .iter()
        .flatten()
        .flat_map(|d| d.ancestors())
        .find(|d| d.join("gedcom.py").is_file())
        .map(Path::to_path_buf)
}

#[tauri::command]
pub async fn choisir_fichier(app: AppHandle) -> Option<String> {
    let mut dialogue = app.dialog().file().set_title("Ouvrir un fichier GEDCOM").add_filter("GEDCOM", &["ged", "exemple"]);
    if let Some(dossier) = projet() {
        dialogue = dialogue.set_directory(dossier);
    }
    let fichier = dialogue.blocking_pick_file()?;
    fichier.into_path().ok().map(|p| p.to_string_lossy().into_owned())
}

/// Lit un fichier et retourne la personne demandée, ou la première si elle n'est pas dans le fichier.
#[tauri::command]
pub async fn ouvrir(
    chemin: String, personne: Option<String>, etat: State<'_, Etat>,
) -> Result<Ouverture, String> {
    let nom = Path::new(&chemin).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let message = format!("Aucun individu trouvé dans {nom} : est-ce bien un fichier GEDCOM ?");
    let donnees = calculer(move || {
        let octets = std::fs::read(&chemin).map_err(|e| format!("Le fichier n'a pas pu être lu : {e}"))?;
        Ok(parse_gedcom(&octets))
    })
    .await?;
    let premiere = donnees.individus.keys().next().ok_or(message)?;
    let depart = personne.as_ref().filter(|p| donnees.individus.contains_key(*p)).unwrap_or(premiere);
    let ouverture = Ouverture {
        nom, individus: donnees.individus.len(), familles: donnees.familles.len(),
        personne: self::personne(&donnees, depart),
    };
    *etat.0.lock().unwrap() = Some(Arc::new(donnees));
    Ok(ouverture)
}

#[derive(Serialize)]
pub struct Resultats {
    personnes: Vec<Personne>,
    total: usize,
}

#[tauri::command]
pub async fn rechercher(texte: String, etat: State<'_, Etat>) -> Result<Resultats, String> {
    let donnees = etat.donnees()?;
    let trouves = if texte.trim().is_empty() {
        donnees.individus.keys().collect()
    } else {
        search_people(&texte, &donnees.individus)
    };
    let personnes = trouves.iter().take(RESULTATS_MAX).map(|p| personne(&donnees, p)).collect();
    Ok(Resultats { personnes, total: trouves.len() })
}

fn verifier(donnees: &Donnees, choix: &Choix) -> Result<(), String> {
    if donnees.individus.contains_key(&choix.personne) {
        Ok(())
    } else {
        Err("Choisissez une personne de départ.".into())
    }
}

#[tauri::command]
pub async fn dessiner(choix: Choix, etat: State<'_, Etat>) -> Result<Affichage, String> {
    let donnees = etat.donnees()?;
    calculer(move || {
        verifier(&donnees, &choix)?;
        Ok(match dessins::dessiner(&dessins::preparer(&donnees, choix.genre), &choix) {
            Resultat::Dessin(dessin) => (*dessin).into(),
            Resultat::Dot(dot) => Affichage { titre: String::new(), page: None, dot: Some(dot) },
        })
    })
    .await
}

#[tauri::command]
pub async fn terminer_graphviz(choix: Choix, svg: String, etat: State<'_, Etat>) -> Result<Affichage, String> {
    let donnees = etat.donnees()?;
    calculer(move || {
        verifier(&donnees, &choix)?;
        let dessin = dessins::dessiner_graphviz(&donnees, &choix, &svg);
        dessin.map(Affichage::from).ok_or_else(|| "Le dessin de Graphviz est illisible.".to_string())
    })
    .await
}

#[tauri::command]
pub async fn bibliotheque_viz() -> &'static str {
    VIZ_JS
}

/// Demande où enregistrer ; le dossier proposé est sorties/ si l'application est lancée depuis le projet.
#[tauri::command]
pub async fn choisir_destination(app: AppHandle, nom: String, extension: String) -> Option<String> {
    let mut dialogue = app
        .dialog()
        .file()
        .set_title("Exporter")
        .set_file_name(format!("{nom}.{extension}"))
        .add_filter(extension.to_uppercase(), &[extension.as_str()]);
    if let Some(sorties) = projet().map(|p| p.join("sorties")) {
        if std::fs::create_dir_all(&sorties).is_ok() {
            dialogue = dialogue.set_directory(sorties);
        }
    }
    let chemin = dialogue.blocking_save_file()?.into_path().ok()?;
    Some(chemin.to_string_lossy().into_owned())
}

/// Écrit d'abord à côté : un ancien fichier n'est remplacé que si le nouveau est complet.
fn ecrire(chemin: &str, contenu: &[u8]) -> Result<(), String> {
    let mut provisoire = PathBuf::from(chemin).into_os_string();
    provisoire.push(".tmp");
    let resultat = std::fs::write(&provisoire, contenu).and_then(|_| std::fs::rename(&provisoire, chemin));
    resultat.map_err(|e| {
        let _ = std::fs::remove_file(&provisoire);
        if e.kind() == std::io::ErrorKind::PermissionDenied {
            "Le fichier est inaccessible ; fermez-le s'il est ouvert, puis recommencez.".to_string()
        } else {
            format!("Le fichier n'a pas pu être écrit : {e}")
        }
    })
}

/// Fichier des derniers réglages, à côté de l'exécutable.
fn fichier_reglages() -> Result<PathBuf, String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    Ok(exe.with_file_name(REGLAGES))
}

/// Derniers réglages, en JSON ; None au premier lancement.
#[tauri::command]
pub fn lire_reglages() -> Option<String> {
    std::fs::read_to_string(fichier_reglages().ok()?).ok()
}

/// Commande synchrone : les écritures se font dans l'ordre des changements.
#[tauri::command]
pub fn enregistrer_reglages(texte: String) -> Result<(), String> {
    ecrire(&fichier_reglages()?.to_string_lossy(), texte.as_bytes())
}

#[tauri::command]
pub async fn enregistrer_texte(chemin: String, texte: String) -> Result<(), String> {
    calculer(move || ecrire(&chemin, texte.as_bytes())).await
}

#[tauri::command]
pub async fn exporter_page(
    chemin: String, svg: String, titre: String, papier: Option<Papier>, orientation: Orientation,
) -> Result<(), String> {
    calculer(move || ecrire(&chemin, &une_page(&svg, papier, orientation, &titre)?)).await
}

#[tauri::command]
pub async fn apercu_mosaique(svg: String, reglages: mosaique::Reglages) -> Result<mosaique::Decoupage, String> {
    calculer(move || mosaique::decouper(&gedcomgraph::pdf::document::lire_svg(&svg)?, &reglages)).await
}

#[tauri::command]
pub async fn exporter_mosaique(
    chemin: String, svg: String, titre: String, reglages: mosaique::Reglages,
) -> Result<(), String> {
    calculer(move || ecrire(&chemin, &mosaique::exporter(&svg, &reglages, &titre)?.0)).await
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ApercuLivret {
    pages: usize,
    texte_min: f64,
    /// Numéros des pages écrites trop petit.
    trop_petites: Vec<usize>,
}

#[tauri::command]
pub async fn apercu_livret(
    choix: Choix, reglages: livret::Reglages, etat: State<'_, Etat>,
) -> Result<ApercuLivret, String> {
    let donnees = etat.donnees()?;
    calculer(move || {
        verifier(&donnees, &choix)?;
        let livret = livret::composer(&dessins::preparer(&donnees, choix.genre), &choix, &reglages)?;
        Ok(ApercuLivret {
            pages: livret.morceaux.len(), texte_min: livret.texte_min,
            trop_petites: livret.trop_petites.iter().map(|p| p + 1).collect(),
        })
    })
    .await
}

#[tauri::command]
pub async fn exporter_livret(
    chemin: String, choix: Choix, titre: String, reglages: livret::Reglages, etat: State<'_, Etat>,
) -> Result<(), String> {
    let donnees = etat.donnees()?;
    calculer(move || {
        verifier(&donnees, &choix)?;
        let pdf = livret::exporter(&dessins::preparer(&donnees, choix.genre), &choix, &reglages, &titre)?;
        ecrire(&chemin, &pdf)
    })
    .await
}
