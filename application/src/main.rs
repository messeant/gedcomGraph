#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod commandes;

fn main() {
    std::thread::spawn(gedcomgraph::pdf::document::preparer_polices);
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(commandes::Etat::default())
        .invoke_handler(tauri::generate_handler![
            commandes::lire_reglages,
            commandes::enregistrer_reglages,
            commandes::choisir_fichier,
            commandes::ouvrir,
            commandes::rechercher,
            commandes::dessiner,
            commandes::terminer_graphviz,
            commandes::bibliotheque_viz,
            commandes::choisir_destination,
            commandes::enregistrer_texte,
            commandes::exporter_page,
            commandes::apercu_mosaique,
            commandes::exporter_mosaique,
            commandes::apercu_livret,
            commandes::exporter_livret,
        ])
        .run(tauri::generate_context!())
        .expect("la fenêtre n'a pas pu s'ouvrir");
}
