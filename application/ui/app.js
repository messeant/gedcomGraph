'use strict';

const { invoke } = window.__TAURI__.core;
const $ = id => document.getElementById(id);
const cadre = $('dessin');
const ARBRES = ['horizontal', 'vertical', 'eventail', 'sunburst'];
const DELAI_GRAPHVIZ = 300;  // secondes
const PAGES_A_CONFIRMER = 100;

let personne = null;  // { id, nom, dates }
let affiche = null;  // dernier dessin : { choix, titre, page, dot, svgGraphviz }
let demande = 0;  // numéro du dernier calcul lancé ; les résultats plus anciens sont ignorés
let graphviz = null;  // calcul de Graphviz en cours

let alerteReglages = '';  // affichée à la place d'un message vide si les réglages ne peuvent pas être enregistrés

function message(texte = alerteReglages, erreur = false) {
  $('message').textContent = texte;
  $('message').classList.toggle('erreur', erreur);
  if (erreur) reduirePanneau(false);  // le message s'affiche dans le panneau
}

// ---------------------------------------------------------------- réglages gardés d'un lancement à l'autre

let memoire = {};  // { fichier, personne, dessin, pdf, mode }, enregistré à côté de l'exécutable
const CHAMPS_DESSIN = ['genre', 'sens', 'toutes', 'distance', 'relation', 'fratrie', 'orientation-graphe'];
const CHAMPS_PDF = [
  'papier', 'orientation', 'taille', 'echelle', 'pages', 'marge', 'recouvrement', 'reperes', 'plan',
  'centrer-largeur', 'centrer-hauteur', 'par-page',
];

async function lireMemoire() {
  try {
    return JSON.parse(await invoke('lire_reglages')) ?? {};
  } catch {
    return {};  // fichier illisible : valeurs par défaut
  }
}

async function memoriser(partie) {
  memoire = { ...memoire, ...partie };
  try {
    await invoke('enregistrer_reglages', { texte: JSON.stringify(memoire, null, 2) });
    alerteReglages = '';
  } catch (e) {
    alerteReglages = `Les réglages n'ont pas pu être enregistrés à côté de l'application. ${e}`;
  }
}

const lireChamps = ids => Object.fromEntries(ids.map(id => [id, $(id).type === 'checkbox' ? $(id).checked : $(id).value]));

function remettreChamps(ids, valeurs = {}) {
  for (const id of ids) {
    const champ = $(id), valeur = valeurs[id];
    if (valeur === undefined) continue;
    if (champ.type === 'checkbox') champ.checked = valeur;
    else if (champ.tagName !== 'SELECT' || [...champ.options].some(o => o.value === valeur)) champ.value = valeur;
  }
}

// ---------------------------------------------------------------- panneau des options

const panneau = document.querySelector('aside');
const reduire = document.createElement('button');
reduire.id = 'reduire';
reduire.type = 'button';
panneau.prepend(reduire);

function reduirePanneau(oui) {
  const texte = oui ? 'Afficher les options' : 'Réduire les options';
  panneau.classList.toggle('reduit', oui);
  reduire.textContent = oui ? '»' : '«';
  reduire.title = texte;
  reduire.setAttribute('aria-label', texte);
  reduire.setAttribute('aria-expanded', String(!oui));
}

reduire.onclick = () => reduirePanneau(!panneau.classList.contains('reduit'));
reduirePanneau(false);

// ---------------------------------------------------------------- fichier et personne

async function ouvrir(chemin, depart = null) {
  try {
    const f = await invoke('ouvrir', { chemin, personne: depart });
    memoriser({ fichier: chemin });
    $('fichier').textContent = `${f.nom} : ${f.individus} personnes, ${f.familles} familles`;
    $('reglages').hidden = false;
    message();
    choisirPersonne(f.personne);
  } catch (e) {
    message(String(e), true);
  }
}

$('ouvrir').onclick = async () => {
  const chemin = await invoke('choisir_fichier');
  if (chemin) ouvrir(chemin);
};

function choisirPersonne(p) {
  personne = p;
  $('personne').value = p.nom;
  $('dates').textContent = [p.id.replaceAll('@', ''), p.dates].filter(Boolean).join(' — ');
  fermerListe();
  dessiner();
}

const liste = $('personnes');
let recherche = 0;

function fermerListe() {
  recherche++;  // une réponse en retard ne rouvre pas la liste
  liste.hidden = true;
  $('personne').setAttribute('aria-expanded', 'false');
  $('personne').removeAttribute('aria-activedescendant');
}

async function chercher(texte) {
  const numero = ++recherche;
  const { personnes, total } = await invoke('rechercher', { texte });
  if (numero !== recherche) return;
  liste.replaceChildren(...personnes.map((p, i) => {
    const li = document.createElement('li'), details = document.createElement('small');
    li.id = `personne-${i}`;
    li.role = 'option';
    li.ariaSelected = String(i === 0);
    li.textContent = p.nom;
    details.textContent = [p.id.replaceAll('@', ''), p.dates].filter(Boolean).join(' — ');
    li.append(details);
    li.onmousedown = e => { e.preventDefault(); choisirPersonne(p); };
    li.choix = p;
    return li;
  }));
  if (total !== personnes.length || !total) {
    const li = document.createElement('li');
    li.className = 'suite';
    li.textContent = total ? `… et ${total - personnes.length} autres ; précisez le nom.` : 'Personne introuvable';
    liste.append(li);
  }
  liste.hidden = false;
  $('personne').setAttribute('aria-expanded', 'true');
  if (total) $('personne').setAttribute('aria-activedescendant', 'personne-0');
}

$('personne').onfocus = () => { $('personne').select(); chercher(''); };
$('personne').oninput = () => chercher($('personne').value);
$('personne').onblur = () => { fermerListe(); if (personne) $('personne').value = personne.nom; };
$('personne').onkeydown = e => {
  const options = [...liste.querySelectorAll('[role="option"]')];
  const courant = options.findIndex(o => o.ariaSelected === 'true');
  if (e.key === 'Escape') { $('personne').blur(); return; }
  if (e.key === 'Enter') {
    e.preventDefault();
    if (!liste.hidden && options[courant]) { choisirPersonne(options[courant].choix); $('personne').blur(); }
    return;
  }
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' || !options.length) return;
  e.preventDefault();
  const suivant = Math.max(0, Math.min(options.length - 1, courant + (e.key === 'ArrowDown' ? 1 : -1)));
  options.forEach((o, i) => { o.ariaSelected = String(i === suivant); });
  options[suivant].scrollIntoView({ block: 'nearest' });
  $('personne').setAttribute('aria-activedescendant', options[suivant].id);
};

// ---------------------------------------------------------------- dessin

function lireChoix() {
  const genre = $('genre').value, arbre = ARBRES.includes(genre);
  const distance = arbre && $('toutes').checked ? null : Math.max(0, Math.trunc($('distance').valueAsNumber));
  if (Number.isNaN(distance)) return null;
  return {
    genre, personne: personne.id, sens: $('sens').value, distance, relation: $('relation').value,
    fratrie: $('fratrie').checked, gaucheDroite: Boolean($('orientation-graphe').value),
  };
}

function montrerOptions() {
  const genre = $('genre').value;
  document.querySelectorAll('[data-pour]').forEach(el => { el.hidden = !el.dataset.pour.split(' ').includes(genre); });
  const arbre = ARBRES.includes(genre);
  $('libelle-distance').textContent = arbre ? 'Générations' : 'Distance, en nombre de liens';
  $('distance').disabled = arbre && $('toutes').checked;
}

// Graphviz s'exécute dans un worker, que l'on peut arrêter
async function calculerGraphviz(dot) {
  const bibliotheque = await invoke('bibliotheque_viz');
  const code = `${bibliotheque}
    onmessage = async e => {
      try {
        const viz = await Viz.instance();
        const r = viz.render(e.data, { format: 'svg' });
        const erreurs = r.errors.filter(x => x.level !== 'warning').map(x => x.message).join(' ; ');
        postMessage(r.status === 'success' ? { svg: r.output } : { erreur: erreurs || 'erreur inconnue' });
      } catch (x) { postMessage({ erreur: String(x) }); }
    };`;
  const url = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
  const worker = new Worker(url);
  let minuteur;
  try {
    return await new Promise((ok, echec) => {
      graphviz = { arreter: () => echec('Calcul arrêté.') };
      minuteur = setTimeout(
        () => echec(`Graphviz a dépassé ${DELAI_GRAPHVIZ} secondes ; essayez une distance plus petite.`),
        DELAI_GRAPHVIZ * 1000,
      );
      worker.onmessage = e => e.data.svg ? ok(e.data.svg) : echec(`Graphviz a échoué : ${e.data.erreur}`);
      worker.onerror = e => echec(`Graphviz a échoué : ${e.message}`);
      worker.postMessage(dot);
      $('arreter').hidden = false;
    });
  } finally {
    clearTimeout(minuteur);
    worker.terminate();
    URL.revokeObjectURL(url);
    $('arreter').hidden = true;
    graphviz = null;
  }
}
$('arreter').onclick = () => graphviz?.arreter();

// Dans la fenêtre, la place manque : le résumé tient sur une ligne et se déplie au survol de la barre.
// La page exportée n'est pas modifiée.
const STYLE_CADRE = `<style>
  .bar > span:last-child { flex: 1 1 140px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bar:hover > span:last-child { flex-basis: 100%; white-space: normal; }
</style>`;

async function dessiner() {
  if (!personne) return;
  montrerOptions();
  const choix = lireChoix();
  if (!choix) return;
  memoriser({ personne: personne.id, dessin: lireChamps(CHAMPS_DESSIN) });
  const numero = ++demande;
  graphviz?.arreter();
  $('accueil').hidden = true;
  const attente = setTimeout(() => { if (numero === demande) $('attente').hidden = false; }, 150);
  try {
    let resultat = await invoke('dessiner', { choix });
    if (numero !== demande) return;
    if (resultat.dot) {
      const { dot } = resultat;
      const svgGraphviz = await calculerGraphviz(dot);
      if (numero !== demande) return;
      resultat = { ...await invoke('terminer_graphviz', { choix, svg: svgGraphviz }), dot, svgGraphviz };
      if (numero !== demande) return;
    }
    affiche = { ...resultat, choix };
    cadre.srcdoc = resultat.page.replace('</head>', `${STYLE_CADRE}</head>`);
    cadre.hidden = false;
    $('exports').hidden = false;
    message();
  } catch (e) {
    if (numero === demande) {
      affiche = null;
      cadre.hidden = $('exports').hidden = true;
      message(String(e), true);
    }
  } finally {
    clearTimeout(attente);
    if (numero === demande) $('attente').hidden = true;
  }
}

let differe;
$('reglages').onsubmit = e => e.preventDefault();
$('reglages').addEventListener('change', e => { if (e.target.id !== 'personne' && e.target.id !== 'distance') dessiner(); });
$('distance').addEventListener('input', () => { clearTimeout(differe); differe = setTimeout(dessiner, 350); });

// ---------------------------------------------------------------- copie du dessin affiché

// SVG seul, avec les positions calculées par ELK. Les styles de la page n'y sont plus : la surbrillance, si elle est
// gardée, est donc écrite sur chaque élément.
function copierDessin(surbrillance) {
  const page = cadre.contentDocument, original = page.getElementById('arbre');
  const { largeur, hauteur } = original.dataset;
  const copie = original.cloneNode(true);
  if (surbrillance) {
    const sources = original.querySelectorAll('*'), copies = copie.querySelectorAll('*');
    const classes = '.dimmed, .estompe, .chemin, .chemin *, .lignee';
    sources.forEach((el, i) => {
      if (!el.matches(classes)) return;
      const style = cadre.contentWindow.getComputedStyle(el), c = copies[i];
      c.removeAttribute('style');
      for (const p of ['opacity', 'fill', 'stroke', 'stroke-width', 'stroke-linejoin', 'stroke-linecap']) {
        c.setAttribute(p, style.getPropertyValue(p).replace(/px$/, ''));
      }
      if (style.vectorEffect === 'non-scaling-stroke') {  // épaisseur à l'écran : à ramener à l'échelle du groupe
        const echelle = Math.abs(el.parentNode.transform.baseVal.consolidate()?.matrix.a ?? 1);
        c.setAttribute('stroke-width', parseFloat(style.strokeWidth) / echelle);
      }
    });
  } else {
    copie.querySelectorAll('.lignee').forEach(el => el.remove());
  }
  copie.querySelectorAll('.trouve, .trace:not(.chemin), title').forEach(el => el.remove());
  copie.setAttribute('viewBox', `0 0 ${largeur} ${hauteur}`);
  copie.setAttribute('width', largeur);
  copie.setAttribute('height', hauteur);
  return new XMLSerializer().serializeToString(copie);
}

const surbrillanceEnCours = () => Boolean(cadre.contentDocument?.querySelector('.chemin, .lignee'));

// ---------------------------------------------------------------- exports

const NOMS = {
  horizontal: 'arbre_horizontal', vertical: 'arbre_vertical', eventail: 'arbre_eventail', sunburst: 'arbre_sunburst',
  graphviz: 'arbre_relations_graphviz', generations: 'arbre_relations_generations', elk: 'arbre_relations_elk',
};

async function enregistrer(extension, suffixe, ecrire) {
  const chemin = await invoke('choisir_destination', { nom: NOMS[affiche.choix.genre] + suffixe, extension });
  if (!chemin) return false;
  await ecrire(chemin);
  message(`Fichier créé :\n${chemin}`);
  return true;
}

function exporterTexte(extension, texte) {
  return enregistrer(extension, '', chemin => invoke('enregistrer_texte', { chemin, texte: texte() }))
    .catch(e => message(String(e), true));
}
$('export-html').onclick = () => exporterTexte('html', () => affiche.page);
$('export-svg').onclick = () => exporterTexte('svg', () => affiche.svgGraphviz);
$('export-dot').onclick = () => exporterTexte('dot', () => affiche.dot);

// ---------------------------------------------------------------- PDF

const boite = $('pdf');
const mode = () => boite.querySelector('[name="mode"]:checked').value;

// Cases « Centrer », sur le modèle de celle du plan d'assemblage
for (const [id, texte] of [['centrer-hauteur', 'Centrer en hauteur'], ['centrer-largeur', 'Centrer en largeur']]) {
  const modele = $('plan').closest('label'), ligne = modele.cloneNode(false), coche = document.createElement('input');
  ligne.removeAttribute('id');
  ligne.removeAttribute('for');
  coche.type = 'checkbox';
  coche.id = id;
  ligne.append(coche, ` ${texte}`);
  modele.after(ligne);
}

let apercu = 0, feuilles = 0, attenteApercu;

function reglagesPdf() {
  const commun = { papier: $('papier').value || null, orientation: $('orientation').value };
  if (mode() === 'livret') return { ...commun, generations: Math.max(1, $('par-page').valueAsNumber || 1) };
  return {
    ...commun, echelle: $('echelle').valueAsNumber || 0, margeMm: $('marge').valueAsNumber || 0,
    pagesDeLarge: $('taille').value === 'pages' ? Math.max(1, $('pages').valueAsNumber || 1) : null,
    recouvrementMm: $('recouvrement').valueAsNumber || 0, reperes: $('reperes').checked, plan: $('plan').checked,
    centrerLargeur: $('centrer-largeur').checked, centrerHauteur: $('centrer-hauteur').checked,
  };
}

function bilan(texte, erreur = false) {
  $('bilan').textContent = texte;
  $('bilan').classList.toggle('erreur', erreur);
  $('lancer-pdf').disabled = erreur;
}

const points = v => `${v.toLocaleString('fr-FR', { maximumFractionDigits: 1 })} points`;
const petit = v => v < 5 ? '\nCe texte sera difficile à lire.' : '';

function dessinerVignette(svg, d) {
  const l = d.dessinW / d.echelle, h = d.dessinH / d.echelle, e = d.echelle;
  const W = Math.max(l, ((d.colonnes - 1) * d.pasW + d.utileW) / e), H = Math.max(h, ((d.lignes - 1) * d.pasH + d.utileH) / e);
  let grille = '';
  d.pleines.forEach((pleine, i) => {
    const c = i % d.colonnes, r = Math.floor(i / d.colonnes);
    const w = c + 1 < d.colonnes ? d.pasW : d.utileW, hh = r + 1 < d.lignes ? d.pasH : d.utileH;
    grille += `<rect x="${c * d.pasW / e}" y="${r * d.pasH / e}" width="${w / e}" height="${hh / e}" `
      + `fill="${pleine ? '#fff' : '#cbd5e1'}" fill-opacity="${pleine ? 0 : 0.7}" stroke="#dc2626" vector-effect="non-scaling-stroke"/>`;
  });
  $('vignette').innerHTML = `<svg viewBox="0 0 ${W} ${H}"><rect width="${W}" height="${H}" fill="#fff"/><g transform="translate(${d.decalageX / e} ${d.decalageY / e})">${svg}</g>${grille}</svg>`;
}

async function actualiserPdf() {
  const m = mode();
  boite.querySelectorAll('[data-mode]').forEach(el => { el.hidden = !el.dataset.mode.split(' ').includes(m); });
  if (m !== 'page' && !$('papier').value) $('papier').value = 'a4';
  $('orientation').disabled = !$('papier').value;
  $('champ-echelle').hidden = $('taille').value !== 'echelle';
  $('champ-pages').hidden = $('taille').value !== 'pages';
  if (m !== 'livret') $('champ-surbrillance').hidden = !surbrillanceEnCours();
  const numero = ++apercu;
  feuilles = 1;
  if (m === 'page') {
    bilan($('papier').value ? 'Le dessin entier est réduit pour tenir sur la page.' : 'La page a la taille du dessin.');
    return;
  }
  bilan('Calcul du découpage…');
  $('lancer-pdf').disabled = true;
  try {
    const reglages = reglagesPdf();
    if (m === 'livret') {
      const l = await invoke('apercu_livret', { choix: affiche.choix, reglages });
      if (numero !== apercu) return;
      feuilles = l.pages;
      const n = l.tropPetites.length;
      bilan(`Papier ${reglages.papier.toUpperCase()} : ${l.pages} page${l.pages > 1 ? 's' : ''}\nPlus petit texte : ${points(l.texteMin)}`
        + (n ? `\nMoins de 6 points, même avec une génération : page${n > 1 ? 's' : ''} ${l.tropPetites.slice(0, 12).join(', ')}${n > 12 ? '…' : ''}` : ''));
    } else {
      const svg = copierDessin($('surbrillance').checked);
      const d = await invoke('apercu_mosaique', { svg, reglages });
      if (numero !== apercu) return;
      feuilles = d.feuilles;
      const vides = d.pleines.filter(p => !p).length;
      dessinerVignette(svg, d);
      bilan(`Papier ${reglages.papier.toUpperCase()}, ${d.lignes} ligne${d.lignes > 1 ? 's' : ''} × ${d.colonnes} colonne${d.colonnes > 1 ? 's' : ''} : `
        + `${d.feuilles} page${d.feuilles > 1 ? 's' : ''}${d.plan ? ', plan compris' : ''}`
        + (vides ? ` (${vides} vide${vides > 1 ? 's' : ''} non imprimée${vides > 1 ? 's' : ''})` : '')
        + (d.texteMin ? `\nPlus petit texte : ${points(d.texteMin)}${petit(d.texteMin)}` : ''));
    }
  } catch (e) {
    if (numero === apercu) bilan(String(e), true);
  }
}

$('export-pdf').onclick = () => {
  const arbre = ARBRES.includes(affiche.choix.genre);
  const livret = boite.querySelector('[value="livret"]');
  livret.disabled = !arbre;
  $('livret-impossible').hidden = arbre;
  if (!arbre && livret.checked) boite.querySelector('[value="mosaique"]').checked = true;
  $('surbrillance').checked = surbrillanceEnCours();
  boite.showModal();
  actualiserPdf();
};
boite.addEventListener('input', () => {
  memoriser({ pdf: lireChamps(CHAMPS_PDF), mode: mode() });
  clearTimeout(attenteApercu);
  attenteApercu = setTimeout(actualiserPdf, 250);
});
boite.querySelector('form').addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.matches('input')) e.preventDefault();  // Entrée ne ferme pas la fenêtre
});

$('lancer-pdf').onclick = async () => {
  if (feuilles > PAGES_A_CONFIRMER && !confirm(`Ce PDF aura ${feuilles} pages. Continuer ?`)) return;
  const m = mode(), reglages = reglagesPdf(), { titre, choix } = affiche;
  $('lancer-pdf').disabled = true;
  try {
    const fait = await enregistrer('pdf', { mosaique: '_mosaique', livret: '_livret', page: '' }[m], chemin => {
      bilan('Création du PDF…');
      if (m === 'livret') return invoke('exporter_livret', { chemin, choix, titre, reglages });
      const svg = copierDessin($('surbrillance').checked);
      if (m === 'mosaique') return invoke('exporter_mosaique', { chemin, svg, titre, reglages });
      return invoke('exporter_page', { chemin, svg, titre, papier: reglages.papier, orientation: reglages.orientation });
    });
    if (fait) boite.close();
  } catch (e) {
    bilan(String(e), true);
  } finally {
    $('lancer-pdf').disabled = false;
  }
};

// ---------------------------------------------------------------- démarrage

async function demarrer() {
  memoire = await lireMemoire();
  remettreChamps(CHAMPS_DESSIN, memoire.dessin);
  remettreChamps(CHAMPS_PDF, memoire.pdf);
  for (const bouton of boite.querySelectorAll('[name="mode"]')) if (bouton.value === memoire.mode) bouton.checked = true;
  montrerOptions();
  if (memoire.fichier) ouvrir(memoire.fichier, memoire.personne);
}

montrerOptions();
demarrer();
