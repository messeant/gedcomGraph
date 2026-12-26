//! Lecture d'un fichier GEDCOM, mise en forme des individus et parcours de la parenté (d'après `gedcom.py`).
use std::cmp::Ordering;
use std::collections::{HashMap, HashSet, VecDeque};

use chrono::{Datelike, Duration, NaiveDate};
use indexmap::IndexMap;
use unicode_normalization::{char::canonical_combining_class, UnicodeNormalization};

macro_rules! regex {
    ($motif:expr) => {{
        static MOTIF: std::sync::LazyLock<regex::Regex> =
            std::sync::LazyLock::new(|| regex::Regex::new($motif).unwrap());
        &*MOTIF
    }};
}
pub(crate) use regex;

#[derive(Clone, Debug, Default)]
pub struct Individu {
    pub name: String,
    pub prenoms: String,
    pub nom: String,
    pub famc: Vec<String>,
    pub fams: Vec<String>,
    pub birt: String,
    pub deat: String,
    pub sex: String,
}

impl Individu {
    /// Individu cité dans une famille mais absent du fichier : son identifiant tient lieu de nom.
    pub fn absent(pid: &str) -> Self {
        Individu { name: pid.to_string(), ..Default::default() }
    }
}

#[derive(Clone, Debug, Default)]
pub struct Famille {
    pub husb: Vec<String>,
    pub wife: Vec<String>,
    pub chil: Vec<String>,
    pub marr: String,
}

impl Famille {
    /// Conjoints, dans l'ordre HUSB puis WIFE.
    pub fn conjoints(&self) -> impl Iterator<Item = &String> {
        self.husb.iter().chain(&self.wife)
    }
}

pub type Individus = IndexMap<String, Individu>;
pub type Familles = IndexMap<String, Famille>;

#[derive(Clone, Debug)]
pub struct Donnees {
    pub individus: Individus,
    pub familles: Familles,
}

// Noms complets, sans accents ; toute abréviation d'au moins 3 lettres est reconnue
const MONTHS: [(&str, &str); 24] = [
    ("JANUARY", "01"), ("FEBRUARY", "02"), ("MARCH", "03"), ("APRIL", "04"), ("MAY", "05"), ("JUNE", "06"),
    ("JULY", "07"), ("AUGUST", "08"), ("SEPTEMBER", "09"), ("OCTOBER", "10"), ("NOVEMBER", "11"), ("DECEMBER", "12"),
    ("JANVIER", "01"), ("FEVRIER", "02"), ("MARS", "03"), ("AVRIL", "04"), ("MAI", "05"), ("JUIN", "06"),
    ("JUILLET", "07"), ("AOUT", "08"), ("SEPTEMBRE", "09"), ("OCTOBRE", "10"), ("NOVEMBRE", "11"), ("DECEMBRE", "12"),
];

// Calendrier républicain : douze mois de 30 jours, puis les jours complémentaires
const REPUBLICAN_MONTHS: [(&str, &str); 13] = [
    ("VEND", "vend."), ("BRUM", "brum."), ("FRIM", "frim."), ("NIVO", "niv."), ("PLUV", "pluv."), ("VENT", "vent."),
    ("GERM", "germ."), ("FLOR", "flor."), ("PRAI", "prair."), ("MESS", "mess."), ("THER", "therm."),
    ("FRUC", "fruct."), ("COMP", "compl."),
];
const REPUBLICAN_LEAP_YEARS: [i64; 3] = [3, 7, 11]; // années de 366 jours

pub fn sans_accents(text: &str) -> String {
    text.nfd().filter(|c| canonical_combining_class(*c) == 0).collect()
}

/// Numéro du mois ("01" à "12"), ou None si le mot est inconnu ou ambigu.
fn month_number(word: &str) -> Option<&'static str> {
    let w = sans_accents(word).to_uppercase();
    let w = w.trim_end_matches('.');
    if w.chars().count() < 3 {
        return None;
    }
    let found: HashSet<_> = MONTHS.iter().filter(|(full, _)| full.starts_with(w)).map(|(_, num)| *num).collect();
    if found.len() == 1 { found.into_iter().next() } else { None }
}

/// Convertit une date républicaine (« 15 MESS 11 ») en « 04/07/1803 (15 mess. an 11) » ; None si elle est invalide.
///
/// Sans jour ou sans mois, donne l'intervalle correspondant : a..b.
fn fmt_republican(text: &str) -> Option<String> {
    let m = regex!(r"^(?:(?:(\d{1,2})\s+)?([^\W\d_]+)\.?\s+)?(\d{1,2})$").captures(text.trim())?;
    let year: i64 = m[3].parse().ok().filter(|y| (1..=14).contains(y))?;
    let leap = REPUBLICAN_LEAP_YEARS.contains(&year) as i64;
    let before = REPUBLICAN_LEAP_YEARS.iter().filter(|y| **y < year).count() as i64;
    let start = NaiveDate::from_ymd_opt(1792, 9, 22)? + Duration::days(365 * (year - 1) + before);
    let Some(word) = m.get(2) else {
        return Some(format!("{}..{} (an {year})", start.year(), start.year() + 1));
    };
    let word: String = sans_accents(word.as_str()).to_uppercase().chars().take(4).collect();
    let month = REPUBLICAN_MONTHS.iter().position(|(code, _)| *code == word)?;
    let original = format!("{} an {year}", REPUBLICAN_MONTHS[month].1);
    let length = if month < 12 { 30 } else { 5 + leap };
    let first = start + Duration::days(30 * month as i64);
    if let Some(day) = m.get(1) {
        let day: i64 = day.as_str().parse().ok().filter(|d| (1..=length).contains(d))?;
        let date = first + Duration::days(day - 1);
        return Some(format!("{} ({day} {original})", date.format("%d/%m/%Y")));
    }
    let last = first + Duration::days(length - 1);
    let (begin, end) = (first.format("%m/%Y").to_string(), last.format("%m/%Y").to_string());
    Some(if begin == end { format!("{begin} ({original})") } else { format!("{begin}..{end} ({original})") })
}

/// Convertit une date GEDCOM en format compact : jj/mm/aaaa, mm/aaaa ou aaaa.
///
/// ~ environ, < avant, > après, a..b entre deux dates, a-b période. Une date du calendrier républicain est convertie,
/// l'originale suit entre parenthèses. Une date non reconnue est rendue telle quelle.
pub fn fmt_date(raw: &str) -> String {
    let s = raw.split_whitespace().collect::<Vec<_>>().join(" ");
    if s.is_empty() {
        return s;
    }
    if let Some(m) = regex!(r"^\((.*)\)$").captures(&s) {
        return m[1].trim().to_string();
    }
    if let Some(m) = regex!(r"(?i)^INT\s+(.+?)\s*(?:\(.*\))?$").captures(&s) {
        return format!("~{}", fmt_date(&m[1]));
    }
    if let Some(m) = regex!(r"(?i)^BET\s+(.+?)\s+AND\s+(.+)$").captures(&s) {
        return format!("{}..{}", fmt_date(&m[1]), fmt_date(&m[2]));
    }
    if let Some(m) = regex!(r"(?i)^FROM\s+(.+?)\s+TO\s+(.+)$").captures(&s) {
        return format!("{}-{}", fmt_date(&m[1]), fmt_date(&m[2]));
    }
    if let Some(m) = regex!(r"(?i)^FROM\s+(.+)$").captures(&s) {
        return format!("{}-", fmt_date(&m[1]));
    }
    if let Some(m) = regex!(r"(?i)^TO\s+(.+)$").captures(&s) {
        return format!("-{}", fmt_date(&m[1]));
    }
    if let Some(m) = regex!(r"(?i)^(ABT|EST|CAL|BEF|AFT)\s+(.+)$").captures(&s) {
        let prefix = match m[1].to_uppercase().as_str() {
            "BEF" => "<",
            "AFT" => ">",
            _ => "~",
        };
        return format!("{prefix}{}", fmt_date(&m[2]));
    }
    if let Some(m) = regex!(r"(?i)^@#D(GREGORIAN|JULIAN)@\s*(.+)$").captures(&s) {
        return fmt_date(&m[2]) + if m[1].eq_ignore_ascii_case("JULIAN") { " (jul.)" } else { "" };
    }
    if let Some(m) = regex!(r"(?i)^(?:@#DFRENCH R@|FRENCH_R\b)\s*(.+)$").captures(&s) {
        return fmt_republican(&m[1]).unwrap_or_else(|| m[1].to_string());
    }
    if let Some(m) = regex!(r"^(?:(?:(\d{1,2})\s+)?([^\W\d_]+\.?)\s+)?(\d{3,4})$").captures(&s) {
        let Some(month) = m.get(2) else {
            return m[3].to_string();
        };
        if let Some(num) = month_number(month.as_str()) {
            let day = m.get(1).map(|d| format!("{:0>2}/", d.as_str())).unwrap_or_default();
            return format!("{day}{num}/{}", &m[3]);
        }
    }
    s
}

/// Clé de tri par date de naissance (format de fmt_date) ; les dates inconnues passent en dernier.
pub fn birth_key(ind: &Individu) -> (i32, i32, i32, i32) {
    let Some(m) = regex!(r"(?:(?:(\d{2})/)?(\d{2})/)?(\d{3,4})").captures(&ind.birt) else {
        return (1, 0, 0, 0);
    };
    let value = |i: usize| m.get(i).and_then(|v| v.as_str().parse().ok()).unwrap_or(0);
    let (day, mut month, year) = (value(1), value(2), value(3));
    if month == 0 {
        // « avant 1820 » passe avant toutes les dates de 1820, « après 1820 » après
        month = match ind.birt.chars().next() {
            Some('<') => -1,
            Some('>') => 13,
            _ => 0,
        };
    }
    (0, year, month, day)
}

/// Retourne (prénoms, nom en majuscules) à partir d'une balise NAME.
fn parse_gedcom_name(raw_name: &str) -> (String, String) {
    let s = raw_name.trim();
    if let Some(m) = regex!(r"/([^/]+)/").captures(s) {
        let nom = m[1].trim().to_uppercase();
        let prenoms = regex!(r"/[^/]+/").replace_all(s, " ");
        return (prenoms.split_whitespace().collect::<Vec<_>>().join(" "), nom);
    }
    let cleaned = s.replace('/', "");
    let parts: Vec<&str> = cleaned.split_whitespace().collect();
    match parts.split_last() {
        Some((last, first)) => (first.join(" "), last.to_uppercase()),
        None => (String::new(), "?".to_string()),
    }
}

/// Lignes (texte, rôle) d'un individu, uniquement si l'information existe : "prenoms", "nom", "birt", "deat".
pub fn person_lines(ind: &Individu) -> Vec<(String, &'static str)> {
    let mut lines = Vec::new();
    if !ind.prenoms.is_empty() {
        lines.push((ind.prenoms.clone(), "prenoms"));
    }
    if !ind.nom.is_empty() {
        lines.push((ind.nom.clone(), "nom"));
    }
    if lines.is_empty() {
        lines.push((ind.name.clone(), "nom"));
    }
    if !ind.birt.is_empty() {
        lines.push((format!("° {}", ind.birt), "birt"));
    }
    if !ind.deat.is_empty() {
        lines.push((format!("† {}", ind.deat), "deat"));
    }
    lines
}

/// Lit le contenu d'un fichier GEDCOM en UTF-8.
///
/// Si un nom ou un événement est donné plusieurs fois, le premier renseigné est gardé : la norme place le préféré en
/// tête.
pub fn parse_gedcom(octets: &[u8]) -> Donnees {
    enum Fiche {
        Aucune,
        Indi(String),
        Fam(String),
    }
    let text = String::from_utf8_lossy(octets);
    let text = text.strip_prefix('\u{feff}').unwrap_or(&text);
    let (mut individus, mut familles) = (Individus::new(), Familles::new());
    let mut cur = Fiche::Aucune;
    let mut ev = String::new();
    for raw in text.split(['\n', '\r']) {
        let line = regex!(r"^(\d+)\s+(?:(@[^@]+@)\s+)?(\S+)(?:\s+(.*))?$");
        let Some(m) = line.captures(raw.trim()) else { continue };
        let level: u32 = m[1].parse().unwrap_or(u32::MAX);
        let (xref, tag) = (m.get(2).map(|x| x.as_str()), &m[3]);
        let val = m.get(4).map_or("", |v| v.as_str()).trim();
        match (level, &cur) {
            (0, _) => {
                ev.clear();
                cur = match (tag, xref) {
                    ("INDI", Some(x)) => {
                        individus.insert(x.to_string(), Individu::absent(x));
                        Fiche::Indi(x.to_string())
                    }
                    ("FAM", Some(x)) => {
                        familles.insert(x.to_string(), Famille::default());
                        Fiche::Fam(x.to_string())
                    }
                    _ => Fiche::Aucune,
                };
            }
            (1, Fiche::Indi(pid)) => {
                ev.clear();
                let ind = &mut individus[pid];
                match tag {
                    "NAME" if ind.nom.is_empty() || ind.nom == "?" => {
                        (ind.prenoms, ind.nom) = parse_gedcom_name(val);
                        ind.name = format!("{} {}", ind.prenoms, ind.nom).trim().to_string();
                    }
                    "FAMC" => ind.famc.push(val.to_string()),
                    "FAMS" => ind.fams.push(val.to_string()),
                    "SEX" => ind.sex = val.chars().take(1).collect::<String>().to_uppercase(),
                    "BIRT" | "DEAT" => ev = tag.to_string(),
                    _ => {}
                }
            }
            (1, Fiche::Fam(fid)) => {
                ev.clear();
                let fam = &mut familles[fid];
                match tag {
                    "HUSB" => fam.husb.push(val.to_string()),
                    "WIFE" => fam.wife.push(val.to_string()),
                    "CHIL" => fam.chil.push(val.to_string()),
                    "MARR" => ev = tag.to_string(),
                    _ => {}
                }
            }
            (2, fiche) if tag == "DATE" => {
                let date = match (fiche, ev.as_str()) {
                    (Fiche::Indi(pid), "BIRT") => &mut individus[pid].birt,
                    (Fiche::Indi(pid), "DEAT") => &mut individus[pid].deat,
                    (Fiche::Fam(fid), "MARR") => &mut familles[fid].marr,
                    _ => continue,
                };
                if date.is_empty() {
                    *date = fmt_date(val);
                }
            }
            _ => {}
        }
    }
    Donnees { individus, familles }
}

/// Famille affichée : ses parents et enfants présents dans le graphe.
#[derive(Clone, Debug)]
pub struct Union {
    pub parents: Vec<String>,
    pub children: Vec<String>,
    pub marr: String,
}
pub type Unions = IndexMap<String, Union>;

/// Graphe de parenté autour d'une personne.
#[derive(Clone, Debug)]
pub struct Graphe {
    pub distances: IndexMap<String, u32>,
    pub generations: IndexMap<String, i32>,
    pub unions: Unions,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Relation {
    Deux,
    Ascendante,
    Descendante,
}

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
enum Sens {
    Tout,
    Racine,
    Haut, // ancêtre
    Bas,  // descendant
    Fin,  // conjoint, non suivi
}

/// Collecte les individus et familles atteignables jusqu'à max_dist liens.
///
/// fratrie : ajoute les frères et sœurs avec leurs conjoints et descendants. En ascendante, ceux de la personne et de
/// ses ancêtres (oncles, cousins…) ; en descendante, ceux de la personne (neveux…) ; avec Deux, toute la parenté.
pub fn collect_subgraph(root: &str, donnees: &Donnees, max_dist: u32, relation: Relation, fratrie: bool) -> Graphe {
    let Donnees { individus, familles } = donnees;
    let neighbors = |pid: &str, way: Sens| -> Vec<(String, i32, Sens)> {
        let everything = way == Sens::Tout;
        let up = everything || way == Sens::Haut || (way == Sens::Racine && relation != Relation::Descendante);
        let down = everything || way == Sens::Bas || (way == Sens::Racine && relation != Relation::Ascendante);
        let siblings = everything || (fratrie && matches!(way, Sens::Racine | Sens::Haut));
        let or_all = |s: Sens| if everything { Sens::Tout } else { s };
        let mut adj = Vec::new();
        for fam in individus[pid].famc.iter().filter_map(|f| familles.get(f)) {
            if up {
                adj.extend(fam.conjoints().map(|p| (p.clone(), -1, or_all(Sens::Haut))));
            }
            if siblings {
                adj.extend(fam.chil.iter().map(|p| (p.clone(), 0, or_all(Sens::Bas))));
            }
        }
        if down {
            for fam in individus[pid].fams.iter().filter_map(|f| familles.get(f)) {
                adj.extend(fam.conjoints().map(|p| (p.clone(), 0, or_all(Sens::Fin))));
                adj.extend(fam.chil.iter().map(|p| (p.clone(), 1, or_all(Sens::Bas))));
            }
        }
        adj.retain(|(p, ..)| p != pid && individus.contains_key(p));
        adj
    };

    let start = if relation == Relation::Deux && fratrie { Sens::Tout } else { Sens::Racine };
    let mut distances = IndexMap::from([(root.to_string(), 0)]);
    let mut generations = IndexMap::from([(root.to_string(), 0)]);
    // Une personne peut être atteinte dans plusieurs sens (mariage entre parents) : chacun est suivi une fois
    let mut seen = HashSet::from([(root.to_string(), start)]);
    let mut queue = VecDeque::from([(root.to_string(), start, 0)]);
    while let Some((cur, way, d)) = queue.pop_front() {
        if d >= max_dist {
            continue;
        }
        for (next, delta, next_way) in neighbors(&cur, way) {
            if !distances.contains_key(&next) {
                distances.insert(next.clone(), d + 1);
                let g = generations[&cur] + delta;
                generations.insert(next.clone(), g);
            }
            if seen.insert((next.clone(), next_way)) {
                queue.push_back((next, next_way, d + 1));
            }
        }
    }

    let mut unions = Unions::new();
    for (fid, fam) in familles {
        let parents: Vec<_> = fam.conjoints().filter(|p| distances.contains_key(*p)).cloned().collect();
        let children: Vec<_> = fam.chil.iter().filter(|c| distances.contains_key(*c)).cloned().collect();
        if parents.len() >= 2 || (!parents.is_empty() && !children.is_empty()) || children.len() >= 2 {
            unions.insert(fid.clone(), Union { parents, children, marr: fam.marr.clone() });
        }
    }
    Graphe { distances, generations, unions }
}

/// Les hommes d'abord, puis les sexes inconnus, puis les femmes ; garde l'ordre donné à égalité.
pub fn men_first(mut people: Vec<String>, individus: &Individus) -> Vec<String> {
    people.sort_by_key(|p| match individus.get(p).map_or("", |i| i.sex.as_str()) {
        "M" => 0,
        "F" => 2,
        _ => 1,
    });
    people
}

/// Ancêtres affichés d'une personne.
pub fn ancestors_of(root: &str, unions: &Unions) -> HashSet<String> {
    let mut parents_of: HashMap<&str, Vec<&String>> = HashMap::new();
    for fam in unions.values() {
        for c in &fam.children {
            parents_of.entry(c).or_default().extend(&fam.parents);
        }
    }
    let mut found = HashSet::new();
    let mut todo = vec![root];
    while let Some(cur) = todo.pop() {
        for p in parents_of.get(cur).into_iter().flatten() {
            if found.insert((*p).clone()) {
                todo.push(p);
            }
        }
    }
    found
}

/// Ancêtres affichés auxquels la personne remonte par plusieurs lignées.
#[derive(Default)]
pub struct Implexes {
    /// Ancêtre : nombre de lignées.
    pub several: HashMap<String, u64>,
    /// Ceux où des lignées se rejoignent, par deux enfants différents.
    pub convergences: HashSet<String>,
}

pub fn find_implexes(root: &str, unions: &Unions) -> Implexes {
    let mut line = ancestors_of(root, unions);
    line.insert(root.to_string());
    let empty = || line.iter().map(|p| (p.as_str(), HashSet::new())).collect::<HashMap<&str, HashSet<&str>>>();
    let (mut parents_of, mut children_of) = (empty(), empty());
    for fam in unions.values() {
        for c in fam.children.iter().filter(|c| line.contains(*c)) {
            for p in &fam.parents {
                parents_of.get_mut(c.as_str()).unwrap().insert(p);
                children_of.get_mut(p.as_str()).unwrap().insert(c);
            }
        }
    }
    // Une personne n'est traitée qu'après tous ses enfants ; une boucle dans les données est donc laissée de côté
    let mut counts: HashMap<&str, u64> = line.iter().map(|p| (p.as_str(), 0)).collect();
    counts.insert(root, 1);
    let mut waiting: HashMap<&str, usize> = children_of.iter().map(|(p, kids)| (*p, kids.len())).collect();
    let mut todo = if waiting[root] == 0 { vec![root] } else { vec![] };
    let mut done = Vec::new();
    while let Some(cur) = todo.pop() {
        done.push(cur);
        for p in &parents_of[cur] {
            let n = counts[cur];
            let count = counts.get_mut(p).unwrap();
            *count = count.saturating_add(n);
            let left = waiting.get_mut(p).unwrap();
            *left -= 1;
            if *left == 0 {
                todo.push(p);
            }
        }
    }
    let several: HashMap<_, _> =
        done.iter().filter(|p| counts[*p] > 1).map(|p| (p.to_string(), counts[p])).collect();
    let convergences = several.keys().filter(|p| children_of[p.as_str()].len() > 1).cloned().collect();
    Implexes { several, convergences }
}

/// Personnes affichées dont un proche n'apparaîtrait qu'avec un lien de plus.
///
/// further : distances obtenues avec une distance maximale augmentée de 1.
pub fn cut_people(
    donnees: &Donnees, distances: &IndexMap<String, u32>, further: &IndexMap<String, u32>,
) -> HashSet<String> {
    let mut cut = HashSet::new();
    for pid in distances.keys() {
        let ind = &donnees.individus[pid];
        let families = ind.famc.iter().chain(&ind.fams).filter_map(|f| donnees.familles.get(f));
        if families
            .flat_map(|fam| fam.conjoints().chain(&fam.chil))
            .any(|m| further.contains_key(m) && !distances.contains_key(m))
        {
            cut.insert(pid.clone());
        }
    }
    cut
}

/// Personnes dont l'identifiant ou le nom correspond à la recherche, mots entiers d'abord.
pub fn search_people<'a>(query: &str, individus: &'a Individus) -> Vec<&'a String> {
    let wanted = query.trim().trim_matches('@').to_uppercase();
    if let Some(pid) = individus.keys().find(|pid| pid.trim_matches('@').to_uppercase() == wanted) {
        return vec![pid];
    }
    let words = |text: &str| -> Vec<String> {
        let text = sans_accents(text).to_lowercase();
        regex!(r"\w+").find_iter(&text).map(|m| m.as_str().to_string()).collect()
    };
    let searched = words(query);
    if searched.is_empty() {
        return Vec::new();
    }
    let mut found: Vec<(bool, &String)> = Vec::new();
    for (pid, ind) in individus {
        let name = words(&ind.name);
        if searched.iter().all(|w| name.iter().any(|n| n.contains(w.as_str()))) {
            found.push((!searched.iter().all(|w| name.contains(w)), pid));
        }
    }
    found.sort_by_key(|(partial, _)| *partial);
    found.into_iter().map(|(_, pid)| pid).collect()
}

/// Premier élément de plus grande valeur, comme `max` en Python (`max_by` donnerait le dernier).
pub fn first_max<T, K: PartialOrd>(items: impl IntoIterator<Item = T>, key: impl Fn(&T) -> K) -> Option<T> {
    let mut best: Option<(K, T)> = None;
    for item in items {
        let k = key(&item);
        if best.as_ref().is_none_or(|(b, _)| k > *b) {
            best = Some((k, item));
        }
    }
    best.map(|(_, item)| item)
}

/// Ordre des nombres à virgule ; aucun calcul du projet ne produit de NaN.
pub fn cmp_f64(a: f64, b: f64) -> Ordering {
    a.partial_cmp(&b).unwrap_or(Ordering::Equal)
}

pub fn max_f64(values: impl IntoIterator<Item = f64>, default: f64) -> f64 {
    values.into_iter().reduce(f64::max).unwrap_or(default)
}

pub fn min_f64(values: impl IntoIterator<Item = f64>, default: f64) -> f64 {
    values.into_iter().reduce(f64::min).unwrap_or(default)
}
