//! Compare les dessins de Rust à ceux des scripts Python, sur le fichier d'exemple entièrement fictif.
//!
//! Il faut Python dans le PATH. Les textes doivent être identiques, et les nombres égaux par leur valeur.
use std::fs;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use gedcomgraph::dessins::{dessiner, dessiner_graphviz, preparer, Choix, Genre, Resultat, Sens};
use gedcomgraph::gedcom::{parse_gedcom, Donnees, Relation};
use gedcomgraph::page_html::ELK_JS;
use serde_json::json;

struct Cas {
    script: &'static str,
    args: Vec<String>,
    /// Fichiers attendus et choix correspondants.
    fichiers: Vec<(&'static str, Choix)>,
}

fn projet() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf()
}

fn exemple() -> Donnees {
    parse_gedcom(&fs::read(projet().join("arbre.ged.exemple")).unwrap())
}

/// Copie les scripts dans un dossier temporaire : le vrai dossier sorties/ n'est jamais touché.
fn copier(nom: &str) -> PathBuf {
    let dossier = std::env::temp_dir().join(format!("gedcomgraph-{nom}-{}", std::process::id()));
    fs::create_dir_all(dossier.join("elkjs")).unwrap();
    for entree in fs::read_dir(projet()).unwrap().flatten() {
        let chemin = entree.path();
        if chemin.extension().is_some_and(|e| e == "py") {
            fs::copy(&chemin, dossier.join(entree.file_name())).unwrap();
        }
    }
    fs::copy(projet().join("arbre.ged.exemple"), dossier.join("arbre.ged.exemple")).unwrap();
    fs::copy(projet().join("elkjs/elk.bundled.js"), dossier.join("elkjs/elk.bundled.js")).unwrap();
    dossier
}

/// Position du premier écart entre deux textes, ou None s'ils sont équivalents.
fn ecart(a: &str, b: &str) -> Option<(usize, usize)> {
    let (x, y) = (a.as_bytes(), b.as_bytes());
    let (mut i, mut j) = (0, 0);
    let nombre = |t: &[u8], mut k: usize| {
        let debut = k;
        k += (t[k] == b'-') as usize;
        while k < t.len() && t[k].is_ascii_digit() {
            k += 1;
        }
        if k + 1 < t.len() && t[k] == b'.' && t[k + 1].is_ascii_digit() {
            k += 1;
            while k < t.len() && t[k].is_ascii_digit() {
                k += 1;
            }
        }
        // Python écrit les très petits nombres avec un exposant
        if k + 2 < t.len() && t[k] == b'e' && t[k + 1] == b'-' && t[k + 2].is_ascii_digit() {
            k += 2;
            while k < t.len() && t[k].is_ascii_digit() {
                k += 1;
            }
        }
        (std::str::from_utf8(&t[debut..k]).unwrap().parse::<f64>().ok(), k)
    };
    let debut_nombre =
        |t: &[u8], k: usize| t[k].is_ascii_digit() || (t[k] == b'-' && t.get(k + 1).is_some_and(u8::is_ascii_digit));
    while i < x.len() && j < y.len() {
        if debut_nombre(x, i) && debut_nombre(y, j) {
            let ((v, i2), (w, j2)) = (nombre(x, i), nombre(y, j));
            match (v, w) {
                (Some(v), Some(w)) if (v - w).abs() <= 1e-6 * v.abs().max(1.0) => (i, j) = (i2, j2),
                _ => return Some((i, j)),
            }
        } else if x[i] == y[j] {
            (i, j) = (i + 1, j + 1);
        } else {
            return Some((i, j));
        }
    }
    (i < x.len() || j < y.len()).then_some((i, j))
}

fn extrait(texte: &str, position: usize) -> String {
    let octets = &texte.as_bytes()[position.saturating_sub(90)..(position + 60).min(texte.len())];
    String::from_utf8_lossy(octets).into_owned()
}

fn comparer(nom: &str, cas: Vec<Cas>) {
    let dossier = copier(nom);
    let liste: Vec<_> = cas
        .iter()
        .enumerate()
        .map(|(i, c)| {
            let mut args = vec!["--fichier".to_string(), "arbre.ged.exemple".to_string()];
            args.extend(c.args.iter().cloned());
            json!({ "script": c.script, "args": args, "vers": format!("cas{i}") })
        })
        .collect();
    fs::write(dossier.join("cas.json"), serde_json::to_string(&liste).unwrap()).unwrap();
    let statut = Command::new("python")
        .arg(projet().join("application/tests/reference.py"))
        .arg(&dossier)
        .current_dir(&dossier)
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .status()
        .expect("Python est nécessaire pour comparer les dessins");
    assert!(statut.success());

    let donnees = exemple();
    let (mut compares, mut erreurs_python, mut ecarts) = (0, 0, Vec::new());
    for (i, c) in cas.iter().enumerate() {
        let vers = dossier.join(format!("cas{i}"));
        for (fichier, choix) in &c.fichiers {
            let rust = catch_unwind(AssertUnwindSafe(|| {
                let donnees = preparer(&donnees, choix.genre);
                match dessiner(&donnees, choix) {
                    Resultat::Dessin(dessin) => dessin.page(),
                    Resultat::Dot(dot) if fichier.ends_with(".dot") => dot,
                    Resultat::Dot(_) => {
                        let svg = fs::read_to_string(vers.join("arbre_relations.svg")).unwrap();
                        dessiner_graphviz(&donnees, choix, &svg).expect("SVG illisible").page()
                    }
                }
            }));
            if vers.join("erreur.txt").exists() {
                let erreur = fs::read_to_string(vers.join("erreur.txt")).unwrap();
                eprintln!("Python échoue pour {:?} : {}", c.args, erreur.lines().last().unwrap_or(""));
                erreurs_python += 1;
                continue;
            }
            let Ok(rust) = rust else {
                ecarts.push(format!("{} {:?} : Rust a échoué", c.script, c.args));
                continue;
            };
            let rust = rust.replace(&ELK_JS.replace("\r\n", "\n"), "ELKJS");
            let python = fs::read_to_string(vers.join(fichier)).unwrap().replace("\r\n", "\n");
            compares += 1;
            if let Some((a, b)) = ecart(&python, &rust) {
                ecarts.push(format!(
                    "{fichier} {:?}\n  Python : {}\n  Rust   : {}", c.args, extrait(&python, a), extrait(&rust, b)
                ));
            }
        }
    }
    fs::remove_dir_all(&dossier).unwrap();
    eprintln!("{nom} : {compares} dessins comparés, {} écarts, {erreurs_python} erreurs de Python", ecarts.len());
    let debut: Vec<_> = ecarts.iter().take(6).cloned().collect();
    assert!(ecarts.is_empty(), "{} écarts :\n{}", ecarts.len(), debut.join("\n"));
    assert!(compares > 0);
}

/// La personne conseillée, les fiches erronées et d'autres réparties dans le fichier (une sur pas).
fn personnes(pas: usize) -> Vec<String> {
    let donnees = exemple();
    let garder = |(i, pid): (usize, &String)| {
        let nom = pid.trim_matches('@');
        (i % pas == 0 || nom == "I1" || (nom.len() == 4 && nom.starts_with("I9"))).then(|| nom.to_string())
    };
    donnees.individus.keys().enumerate().filter_map(garder).collect()
}

fn choix(genre: Genre, personne: &str, distance: Option<u32>) -> Choix {
    Choix {
        genre, personne: format!("@{personne}@"), sens: Sens::Ascendants, distance, relation: Relation::Deux,
        fratrie: true, gauche_droite: false,
    }
}

fn texte(distance: Option<u32>) -> String {
    distance.map_or("toutes".to_string(), |d| d.to_string())
}

fn args(liste: &[&str]) -> Vec<String> {
    liste.iter().map(|a| a.to_string()).collect()
}

const GENERATIONS: [Option<u32>; 5] = [Some(0), Some(1), Some(3), Some(6), None];

#[test]
fn arbres() {
    let mut cas = Vec::new();
    for personne in personnes(29) {
        for distance in GENERATIONS {
            for (option, sens) in
                [("--descendants", Sens::Descendants), ("--ascendants", Sens::Ascendants), ("--deux", Sens::Deux)]
            {
                let c = |genre| Choix { sens, ..choix(genre, &personne, distance) };
                cas.push(Cas {
                    script: "arbre_genealogique.py",
                    args: args(&["--personne", &personne, option, "--distance", &texte(distance)]),
                    fichiers: vec![
                        ("arbre_horizontal.html", c(Genre::Horizontal)), ("arbre_vertical.html", c(Genre::Vertical)),
                    ],
                });
            }
        }
    }
    comparer("arbres", cas);
}

#[test]
fn circulaires() {
    let mut cas = Vec::new();
    for personne in personnes(23) {
        for distance in GENERATIONS {
            cas.push(Cas {
                script: "arbre_circulaire.py",
                args: args(&["--personne", &personne, "--distance", &texte(distance)]),
                fichiers: vec![
                    ("arbre_eventail.html", choix(Genre::Eventail, &personne, distance)),
                    ("arbre_sunburst.html", choix(Genre::Sunburst, &personne, distance)),
                ],
            });
        }
    }
    comparer("circulaires", cas);
}

#[test]
fn generations() {
    let mut cas = Vec::new();
    for personne in personnes(17) {
        for distance in [0, 1, 3, 6] {
            cas.push(Cas {
                script: "graphe_relations_html.py",
                args: args(&["--personne", &personne, "--distance", &distance.to_string()]),
                fichiers: vec![(
                    "arbre_relations_generations.html", choix(Genre::Generations, &personne, Some(distance)),
                )],
            });
        }
    }
    comparer("generations", cas);
}

/// Toutes les relations et fratries, pour un graphe ELK ou Graphviz.
fn relations(personnes: &[String], distances: &[u32], mut ajouter: impl FnMut(Vec<String>, Choix)) {
    for personne in personnes {
        for &distance in distances {
            for (nom, relation) in [
                ("deux", Relation::Deux), ("ascendante", Relation::Ascendante), ("descendante", Relation::Descendante),
            ] {
                for (oui, fratrie) in [("oui", true), ("non", false)] {
                    let d = distance.to_string();
                    ajouter(
                        args(&["--personne", personne, "--distance", &d, "--relation", nom, "--fratrie", oui]),
                        Choix { relation, fratrie, ..choix(Genre::Elk, personne, Some(distance)) },
                    );
                }
            }
        }
    }
}

#[test]
fn elk() {
    let mut cas = Vec::new();
    relations(&personnes(41), &[0, 1, 3, 6], |args, c| {
        cas.push(Cas { script: "graphe_relations_elk.py", args, fichiers: vec![("arbre_relations_elk.html", c)] });
    });
    comparer("elk", cas);
}

#[test]
fn graphviz_dot() {
    let mut cas = Vec::new();
    // Graphviz n'est pas dans la copie : seul le DOT est écrit, sauf si « dot » est dans le PATH
    relations(&personnes(41), &[0, 1, 3], |mut args, c| {
        let gauche_droite = cas.len() % 2 == 1;
        args.extend(["--sans-pdf".into(), "--orientation".into()]);
        args.push(if gauche_droite { "gauche-droite" } else { "haut-bas" }.into());
        let c = Choix { genre: Genre::Graphviz, gauche_droite, ..c };
        cas.push(Cas { script: "graphe_relations_graphviz.py", args, fichiers: vec![("arbre_relations.dot", c)] });
    });
    comparer("graphviz_dot", cas);
}

/// Page web construite à partir d'un même SVG de Graphviz ; ignoré si « dot » n'est pas dans le PATH.
#[test]
fn graphviz_page() {
    if Command::new("dot").arg("-V").output().is_err() {
        eprintln!("Graphviz absent du PATH : page web non comparée");
        return;
    }
    let mut cas = Vec::new();
    relations(&args(&["I1", "I2", "I905"]), &[1, 3], |mut args, c| {
        args.push("--sans-pdf".into());
        let c = Choix { genre: Genre::Graphviz, ..c };
        cas.push(Cas {
            script: "graphe_relations_graphviz.py", args, fichiers: vec![("arbre_relations_graphviz.html", c)],
        });
    });
    comparer("graphviz_page", cas);
}
