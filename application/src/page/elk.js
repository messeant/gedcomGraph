
const dessin = (async () => {
  const svg = document.getElementById('arbre');
  const donnees = JSON.parse(document.getElementById('donnees').textContent);
  const creer = (nom, attributs, parent) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', nom);
    for (const [k, v] of Object.entries(attributs)) el.setAttribute(k, v);
    parent.appendChild(el);
    return el;
  };
  const etat = document.getElementById('compteur');
  etat.textContent = 'Calcul en cours…';
  await new Promise(suite => setTimeout(suite, 50));  // laisse le message s'afficher
  try {
    const plan = await new ELK().layout(donnees.graphe);
    const gauche = 90, haut = 20;
    const hauteurs = {};
    for (const n of plan.children) {
      document.getElementById(n.id).setAttribute('transform', `translate(${gauche + n.x} ${haut + n.y})`);
      const g = donnees.generations[n.id];
      if (g !== undefined) hauteurs[g] = Math.min(hauteurs[g] ?? Infinity, haut + n.y);
    }
    for (const [g, y] of Object.entries(hauteurs)) {
      const t = creer('text', { x: 14, y: y + 22, 'font-size': 10, fill: '#475569', 'font-family': 'system-ui, sans-serif' }, svg);
      t.textContent = `Gén. ${g > 0 ? '+' : ''}${g}`;
    }
    // Famille par famille : le contour clair détache les liens qui se croisent
    const traces = {}, troncons = [];
    for (const lien of plan.edges) {
      const infos = donnees.liens[lien.id];
      for (const s of lien.sections || []) {
        const points = [s.startPoint, ...(s.bendPoints || []), s.endPoint];
        const d = 'M' + points.map(p => `${gauche + p.x} ${haut + p.y}`).join('L');
        (traces[infos.famille + infos.couleur] ??= { ...infos, d: '' }).d += d;
        troncons.push({ ...infos, d });
      }
    }
    const zone = document.getElementById('liens');
    for (const t of Object.values(traces)) {
      const commun = { d: t.d, fill: 'none', 'stroke-linejoin': 'round', 'data-fam': t.famille };
      creer('path', { ...commun, class: 'rel-halo', stroke: '#f8fafc', 'stroke-width': 4.4 }, zone);
      creer('path', { ...commun, class: 'rel-line', stroke: t.couleur, 'stroke-width': 1.35 }, zone);
    }
    for (const t of troncons) {
      creer('path', { class: 'trace', d: t.d, 'data-fam': t.famille, 'data-pids': t.membre }, zone);
    }
    svg.dataset.largeur = plan.width + gauche + 20;
    svg.dataset.hauteur = plan.height + 2 * haut;
    etat.textContent = '';
  } catch (erreur) {
    etat.textContent = `Le calcul du graphe a échoué : ${erreur.message || erreur}`;
    throw erreur;
  }
})();
