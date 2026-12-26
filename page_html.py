"""Page HTML autonome autour d'un arbre SVG : zoom, déplacement, recherche et impression.

Dans le SVG, chaque individu est un groupe <g class="node" data-nom="...">.
La personne de départ porte en plus l'attribut data-racine.
"""
from html import escape

STYLE = """
  html, body { margin: 0; height: 100%; overflow: hidden; font-family: system-ui, sans-serif; }
  #arbre { display: block; width: 100vw; height: 100vh; cursor: grab; touch-action: none; user-select: none; }
  #arbre.glisse { cursor: grabbing; }
  .bar { position: fixed; top: 8px; left: 8px; right: 8px; width: fit-content; z-index: 10; display: flex;
         flex-wrap: wrap; align-items: center; gap: 6px; padding: 6px 10px; font-size: 12px; color: #0f172a;
         background: rgba(255,255,255,0.96); border: 1px solid #cbd5e1; border-radius: 7px; }
  .bar button, .bar input { font: inherit; padding: 3px 8px; border: 1px solid #94a3b8; border-radius: 5px;
                            background: #fff; color: inherit; }
  .bar button { cursor: pointer; }
  .bar button:hover { background: #e2e8f0; }
  .bar button:disabled { opacity: 0.4; cursor: default; background: #fff; }
  .bar input { width: 170px; }
  #compteur { min-width: 70px; color: #475569; }
  .trouve { fill: none; stroke: #f59e0b; stroke-width: 2; pointer-events: none; }
  .trouve.courant { stroke: #dc2626; stroke-width: 4; }
  @page { size: landscape; margin: 8mm; }
  @media print {
    .bar, .trouve { display: none; }
    #arbre { position: fixed; inset: 0; width: 100%; height: 100%; }
    * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  }
"""

SCRIPT = """
(() => {
  const svg = document.getElementById('arbre');
  const champ = document.getElementById('recherche');
  const compteur = document.getElementById('compteur');
  const precedent = document.getElementById('precedent'), suivant = document.getElementById('suivant');
  const W = Number(svg.dataset.largeur), H = Number(svg.dataset.hauteur);
  const HAUT = 60;  // place réservée à la barre d'outils, en pixels
  let x = 0, y = 0, z = 1;  // coin haut gauche visible et niveau de zoom

  const appliquer = () =>
    svg.setAttribute('viewBox', `${x} ${y} ${innerWidth / z} ${innerHeight / z}`);
  const zoomAjuste = () => Math.min(innerWidth / W, Math.max(50, innerHeight - HAUT) / H);

  function zoomer(facteur, px = innerWidth / 2, py = innerHeight / 2) {
    const nz = Math.min(8, Math.max(Math.min(zoomAjuste() / 2, 1), z * facteur));
    x += px / z - px / nz;
    y += py / z - py / nz;
    z = nz;
    appliquer();
  }
  function ajuster() {
    z = Math.min(zoomAjuste(), 2);
    x = (W - innerWidth / z) / 2;
    y = -HAUT / z;
    appliquer();
  }
  // Rectangle d'un élément dans le repère de l'arbre, rotations comprises
  function rectangle(el) {
    const b = el.getBBox(), m = svg.getScreenCTM().inverse().multiply(el.getScreenCTM());
    const coins = [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]];
    const xs = coins.map(([u, v]) => m.a * u + m.c * v + m.e), ys = coins.map(([u, v]) => m.b * u + m.d * v + m.f);
    const gauche = Math.min(...xs), haut = Math.min(...ys);
    return { x: gauche, y: haut, width: Math.max(...xs) - gauche, height: Math.max(...ys) - haut };
  }
  function centrer(noeud) {
    const b = rectangle(noeud);
    x = b.x + b.width / 2 - innerWidth / z / 2;
    y = b.y + b.height / 2 - innerHeight / z / 2;
    appliquer();
  }
  function tailleReelle() {
    z = 1;
    const racine = svg.querySelector('[data-racine]');
    if (racine) centrer(racine);
    y = Math.max(y, -HAUT);
    appliquer();
  }

  document.getElementById('plus').onclick = () => zoomer(1.25);
  document.getElementById('moins').onclick = () => zoomer(0.8);
  document.getElementById('ajuster').onclick = ajuster;
  document.getElementById('cent').onclick = tailleReelle;
  document.getElementById('imprimer').onclick = () => print();
  svg.addEventListener('wheel', e => {
    e.preventDefault();
    const pas = e.deltaMode === 1 ? e.deltaY * 30 : e.deltaY;
    zoomer(Math.exp(-Math.max(-200, Math.min(200, pas)) * 0.0015), e.clientX, e.clientY);
  }, { passive: false });

  // Déplacement en glissant
  let depart = null;
  svg.addEventListener('pointerdown', e => {
    if (e.button === 0) depart = { id: e.pointerId, px: e.clientX, py: e.clientY, x, y, actif: false };
  });
  svg.addEventListener('pointermove', e => {
    if (!depart || e.pointerId !== depart.id) return;
    const dx = e.clientX - depart.px, dy = e.clientY - depart.py;
    if (!depart.actif) {
      if (Math.hypot(dx, dy) < 4) return;
      depart.actif = true;
      svg.setPointerCapture(e.pointerId);
      svg.classList.add('glisse');
    }
    x = depart.x - dx / z;
    y = depart.y - dy / z;
    appliquer();
  });
  const fin = () => { depart = null; svg.classList.remove('glisse'); };
  svg.addEventListener('pointerup', fin);
  svg.addEventListener('pointercancel', fin);
  addEventListener('resize', appliquer);

  // Recherche
  const simplifier = t => t.normalize('NFD').replace(/[\\u0300-\\u036f]/g, '').toLowerCase();
  const noeuds = Array.from(svg.querySelectorAll('.node'), el => ({ el, nom: simplifier(el.dataset.nom || '') }));
  let cadres = [], resultats = [], courant = 0;

  function montrer(i) {
    courant = (i + resultats.length) % resultats.length;
    cadres.forEach((c, k) => c.classList.toggle('courant', k === courant));
    compteur.textContent = `${courant + 1} / ${resultats.length}`;
    if (z < 0.8) z = 1;
    centrer(resultats[courant]);
  }
  function chercher() {
    cadres.forEach(c => c.remove());
    cadres = [];
    resultats = [];
    const mots = simplifier(champ.value).split(/\\s+/).filter(Boolean);
    compteur.textContent = '';
    if (mots.length) resultats = noeuds.filter(n => mots.every(m => n.nom.includes(m))).map(n => n.el);
    precedent.disabled = suivant.disabled = resultats.length < 2;
    if (!mots.length) return;
    if (!resultats.length) { compteur.textContent = 'Aucun résultat'; return; }
    cadres = resultats.map(el => {
      const b = rectangle(el), r = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
      const attrs = { x: b.x - 3, y: b.y - 3, width: b.width + 6, height: b.height + 6, rx: 4, class: 'trouve' };
      for (const [k, v] of Object.entries(attrs)) r.setAttribute(k, v);
      svg.appendChild(r);
      return r;
    });
    montrer(0);
  }
  champ.addEventListener('input', chercher);
  precedent.onclick = () => montrer(courant - 1);
  suivant.onclick = () => montrer(courant + 1);
  champ.addEventListener('keydown', e => {
    if (e.key === 'Enter' && resultats.length) montrer(courant + (e.shiftKey ? -1 : 1));
    if (e.key === 'Escape') { champ.value = ''; chercher(); }
  });

  // Impression : arbre entier sur la page
  addEventListener('beforeprint', () => svg.setAttribute('viewBox', `0 0 ${W} ${H}`));
  addEventListener('afterprint', appliquer);

  tailleReelle();
})();
"""

HOVER_STYLE = """
  .badge-demo { display: inline-block; background: #dc2626; color: #fff; font-weight: 700;
                border-radius: 3px; padding: 0 5px; font-size: 10px; margin-right: 4px; }
  .dimmed { opacity: 0.16; }
  .active-line, .active-line path { stroke-width: 2.6 !important; opacity: 1 !important; }
  .node, .union-badge, .rel-line, .rel-halo { transition: opacity 0.15s ease; }
  #chemin { font-weight: 600; color: #15803d; }
  .trace { display: none; fill: none; stroke-linejoin: round; stroke-linecap: round; pointer-events: none; }
  .trace.chemin { display: inline; }
  .trace.chemin, .rel-line.chemin path, .rel-line.chemin polygon,
  .node.chemin rect, .node.chemin path { stroke: var(--lignee, #16a34a); stroke-width: 3.2; }
  .rel-line.chemin polygon { fill: var(--lignee, #16a34a); }
"""

# Surbrillance des liens au survol : individus .node[data-fams], unions .union-badge[data-fam],
# liens .rel-line[data-fam] (et .rel-halo[data-fam] pour leur contour).
# Plus courts chemins au clic : individus .node[data-pid][data-fams] ; chaque tronçon [data-fam][data-pids] relie une
# union aux membres cités. Un tronçon de classe "trace" est invisible tant qu'il n'est pas sur un chemin.
# Implexes, facultatif : au clic sur .node[data-implexe], toutes les lignées depuis la personne de départ. Celle-ci et
# ses ancêtres portent alors data-parents : « famille:parent,famille:parent ».
HOVER_SCRIPT = """
(() => {
  const lines = Array.from(document.querySelectorAll('.rel-line'));
  const halos = Array.from(document.querySelectorAll('.rel-halo'));
  const badges = Array.from(document.querySelectorAll('.union-badge'));
  const nodes = Array.from(document.querySelectorAll('.node'));

  const troncons = Array.from(document.querySelectorAll('[data-fam][data-pids]'));
  const texteChemin = document.getElementById('chemin');
  const racine = document.querySelector('.node[data-racine]');
  const liste = texte => (texte || '').split(',').filter(Boolean);
  let choisi = null;  // personne dont le chemin est affiché ; le survol est alors suspendu

  const famillesDe = new Map(nodes.map(n => [n.dataset.pid, liste(n.dataset.fams)]));
  const membres = new Map();
  famillesDe.forEach((fams, pid) => fams.forEach(f => {
    if (!membres.has(f)) membres.set(f, []);
    membres.get(f).push(pid);
  }));

  // Nombre de liens depuis une personne : deux membres d'une même famille sont à 1 lien
  function distancesDepuis(pid) {
    const dist = new Map([[pid, 0]]);
    for (const p of dist.keys()) {  // les personnes ajoutées en cours de route sont parcourues aussi
      for (const f of famillesDe.get(p)) {
        for (const q of membres.get(f)) if (!dist.has(q)) dist.set(q, dist.get(p) + 1);
      }
    }
    return dist;
  }

  function effacerChemin() {
    choisi = null;
    texteChemin.textContent = '';
    [...nodes, ...troncons].forEach(el => {
      el.classList.remove('chemin');
      el.style.removeProperty('--lignee');
    });
    highlightFams(null);
  }

  // Met en couleur des personnes, des unions et des étapes « famille,personne » ; le reste est estompé.
  // couleur(clés) donne la couleur d'une fiche ou d'un tronçon, ou undefined pour le vert habituel.
  function surligner(personnes, unions, etapes, couleur = () => undefined) {
    const marquer = (el, cles) => {
      el.classList.add('chemin');
      const c = couleur(cles);
      if (c) el.style.setProperty('--lignee', c);
    };
    nodes.forEach(n => {
      const oui = personnes.has(n.dataset.pid);
      n.classList.toggle('dimmed', !oui);
      if (oui) marquer(n, [n.dataset.pid]);
    });
    [...lines, ...halos].forEach(el => el.classList.add('dimmed'));
    badges.forEach(el => el.classList.toggle('dimmed', !unions.has(el.dataset.fam)));
    troncons.forEach(el => {
      const cles = liste(el.dataset.pids).map(p => `${el.dataset.fam},${p}`).filter(c => etapes.has(c));
      if (!cles.length) return;
      marquer(el, cles);
      el.classList.remove('dimmed');
    });
  }

  // Liens de filiation parmi les ancêtres : parent -> [[enfant, famille]]
  const enfantsDe = new Map();
  nodes.forEach(n => liste(n.dataset.parents).forEach(lien => {
    const [f, p] = lien.split(':');
    if (!enfantsDe.has(p)) enfantsDe.set(p, []);
    enfantsDe.get(p).push([n.dataset.pid, f]);
  }));
  const COULEURS_LIGNEES = ['#2563eb', '#c026d3', '#a16207', '#0891b2', '#7c3aed', '#be123c'];

  // Toutes les lignées, même de longueurs différentes. Chacune a sa couleur, les parties communes restent en vert ;
  // au-delà du nombre de couleurs, les lignées ne sont plus énumérées et tout est en vert.
  function montrerLignees(noeud) {
    effacerChemin();
    choisi = noeud;
    const but = noeud.dataset.pid, depart = racine.dataset.pid, total = Number(noeud.dataset.implexe);
    const personnes = new Set([but]), unions = new Set(), etapes = new Set();
    for (const p of personnes) {  // les personnes ajoutées en cours de route sont parcourues aussi
      for (const [c, f] of enfantsDe.get(p) || []) {
        personnes.add(c);
        unions.add(f);
        etapes.add(`${f},${p}`).add(`${f},${c}`);
      }
    }
    texteChemin.textContent = `${noeud.dataset.nom} : ${total} lignées`;
    if (total > COULEURS_LIGNEES.length) {
      surligner(personnes, unions, etapes);
      return;
    }
    const lignees = [];  // pour chacune : ses clés (personnes et étapes) et sa longueur
    const descendre = (p, cles, longueur) => {
      if (p === depart) { lignees.push({ cles: new Set([...cles, p]), longueur }); return; }
      for (const [c, f] of enfantsDe.get(p) || []) descendre(c, [...cles, p, `${f},${p}`, `${f},${c}`], longueur + 1);
    };
    descendre(but, [], 0);
    lignees.sort((a, b) => a.longueur - b.longueur);
    surligner(personnes, unions, etapes, cles => {
      const passent = lignees.flatMap((l, i) => cles.some(c => l.cles.has(c)) ? [i] : []);
      return passent.length === 1 ? COULEURS_LIGNEES[passent[0]] : undefined;
    });
    lignees.forEach((l, i) => {
      const legende = document.createElement('span');
      legende.style.color = COULEURS_LIGNEES[i];
      legende.textContent = ` ● ${l.longueur} générations`;
      texteChemin.appendChild(legende);
    });
  }

  function montrerChemin(noeud) {
    effacerChemin();
    if (!racine || noeud === racine) return;
    choisi = noeud;
    const but = noeud.dataset.pid, depart = racine.dataset.pid;
    const aller = distancesDepuis(depart), retour = distancesDepuis(but), total = aller.get(but);
    if (total === undefined) {
      texteChemin.textContent = `${noeud.dataset.nom} : aucun chemin affiché`;
      return;
    }
    const surChemin = p => aller.get(p) + retour.get(p) === total;
    const etapes = new Set(), unions = new Set();  // étapes : « famille,personne »
    const nombre = new Map([[depart, 1]]);  // nombre de chemins jusqu'à chaque personne
    for (const [p, d] of aller) {  // de la plus proche à la plus éloignée
      if (!surChemin(p)) continue;
      const suivants = new Set();
      for (const f of famillesDe.get(p)) {
        for (const q of membres.get(f)) {
          if (aller.get(q) !== d + 1 || !surChemin(q)) continue;
          suivants.add(q);
          unions.add(f);
          etapes.add(`${f},${p}`).add(`${f},${q}`);
        }
      }
      suivants.forEach(q => nombre.set(q, (nombre.get(q) || 0) + nombre.get(p)));
    }
    surligner(new Set([...aller.keys()].filter(surChemin)), unions, etapes);
    const n = nombre.get(but);
    texteChemin.textContent =
      `${noeud.dataset.nom} : ${total} lien${total > 1 ? 's' : ''}${n > 1 ? `, ${n} chemins` : ''}`;
  }

  // Un clic qui termine un déplacement de l'arbre ne compte pas
  const arbre = document.getElementById('arbre');
  let appui = null;
  arbre.addEventListener('pointerdown', e => { appui = [e.clientX, e.clientY]; });
  arbre.addEventListener('click', e => {
    if (appui && Math.hypot(e.clientX - appui[0], e.clientY - appui[1]) >= 4) return;
    const noeud = e.target.closest('.node');
    if (noeud && noeud !== choisi) (racine && noeud.dataset.implexe ? montrerLignees : montrerChemin)(noeud);
    else if (choisi) effacerChemin();
  });
  addEventListener('keydown', e => { if (e.key === 'Escape' && choisi) effacerChemin(); });

  function highlightFams(famSet) {
    if (choisi) return;
    if (!famSet || famSet.size === 0) {
      [...lines, ...halos, ...badges, ...nodes].forEach(el => {
        el.classList.remove('dimmed', 'active-line');
      });
      return;
    }
    lines.forEach(el => {
      const match = famSet.has(el.dataset.fam);
      el.classList.toggle('dimmed', !match);
      el.classList.toggle('active-line', match);
    });
    halos.forEach(el => el.classList.toggle('dimmed', !famSet.has(el.dataset.fam)));
    badges.forEach(el => el.classList.toggle('dimmed', !famSet.has(el.dataset.fam)));
    nodes.forEach(el => {
      const nf = (el.dataset.fams || '').split(',').filter(Boolean);
      el.classList.toggle('dimmed', !nf.some(f => famSet.has(f)));
    });
  }

  nodes.forEach(n => {
    n.addEventListener('mouseenter', () => {
      const fs = new Set((n.dataset.fams || '').split(',').filter(Boolean));
      highlightFams(fs);
      if (!choisi) n.classList.remove('dimmed');
    });
    n.addEventListener('mouseleave', () => highlightFams(null));
  });

  badges.forEach(b => {
    b.addEventListener('mouseenter', () => highlightFams(new Set([b.dataset.fam])));
    b.addEventListener('mouseleave', () => highlightFams(null));
  });
})();
"""


def build_page(
    title: str,
    svg_content: str,
    width: float,
    height: float,
    info_html: str = "",
    background: str = "#fff",
    extra_style: str = "",
    extra_script: str = "",
    layout_script: str = "",
) -> str:
    """Assemble la page ; info_html, extra_style et les scripts sont insérés tels quels.

    layout_script : script facultatif qui dessine l'arbre dans la page. Il définit la promesse "dessin" ; la
    navigation et la recherche ne démarrent qu'une fois celle-ci tenue.
    """
    scripts = f"<script>{SCRIPT}</script>\n<script>{extra_script}</script>"
    if layout_script:
        scripts = f"<script>{layout_script}</script>\n<script>dessin.then(() => {{{SCRIPT}{extra_script}}});</script>"
    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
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
  <span>{info_html}</span>
</div>
<svg id="arbre" viewBox="0 0 {width:.1f} {height:.1f}" data-largeur="{width:.1f}" data-hauteur="{height:.1f}" xmlns="http://www.w3.org/2000/svg">
{svg_content}
</svg>
{scripts}
</body>
</html>"""
