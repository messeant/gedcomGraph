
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
  const simplifier = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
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
    const mots = simplifier(champ.value).split(/\s+/).filter(Boolean);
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
