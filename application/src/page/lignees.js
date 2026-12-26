
(() => {
  const arbre = document.getElementById('arbre');
  const texte = document.getElementById('chemin');
  const cases = Array.from(arbre.querySelectorAll('.case'));
  const unions = Array.from(arbre.querySelectorAll('.union'));
  // Comme dans les graphes : une couleur par lignée, vert pour les parties communes ou s'il y a trop de lignées
  const COMMUN = '#16a34a', COULEURS = ['#2563eb', '#c026d3', '#a16207', '#0891b2', '#7c3aed', '#be123c'];
  let choisi = null, contours = [];

  function effacer() {
    choisi = null;
    texte.textContent = '';
    contours.forEach(c => c.remove());
    contours = [];
    [...cases, ...unions].forEach(el => el.classList.remove('estompe'));
  }

  function montrer(clic) {
    effacer();
    if (!clic.dataset.place) return;  // la personne de départ n'a pas de descendance dans l'arbre
    choisi = clic.dataset.pid;
    const places = cases.filter(c => c.dataset.pid === choisi).map(c => c.dataset.place);
    places.sort((a, b) => a.length - b.length);
    const couleur = i => places.length > 1 && places.length <= COULEURS.length ? COULEURS[i] : COMMUN;
    const surligner = (el, passe) => {
      const lignees = places.flatMap((p, i) => passe(p) ? [i] : []);
      el.classList.toggle('estompe', !lignees.length);
      if (!lignees.length) return;
      // Contour dessiné par-dessus l'arbre, pour ne pas être recouvert par les cases voisines
      const contour = el.querySelector(':scope > path, :scope > circle').cloneNode();
      contour.removeAttribute('stroke-width');
      contour.setAttribute('class', 'lignee');
      contour.setAttribute('stroke', lignees.length === 1 ? couleur(lignees[0]) : COMMUN);
      contours.push(contour);
    };
    cases.forEach(c => surligner(c, p => p.startsWith(c.dataset.place)));
    unions.forEach(u => surligner(u, p => p !== u.dataset.place && p.startsWith(u.dataset.place)));
    // Les parties communes en dernier, pour que leur contour reste entier
    contours.sort((a, b) => (a.getAttribute('stroke') === COMMUN) - (b.getAttribute('stroke') === COMMUN));
    cases[0].parentNode.append(...contours);

    const nom = clic.querySelector('.node').dataset.nom;
    const generations = p => `${p.length} génération${p.length > 1 ? 's' : ''}`;
    texte.textContent = `${nom} : ${places.length > 1 ? `${places.length} lignées` : generations(places[0])}`;
    if (places.length > 1 && places.length <= COULEURS.length) places.forEach((p, i) => {
      const legende = document.createElement('span');
      legende.style.color = couleur(i);
      legende.textContent = ` ● ${generations(p)}`;
      texte.appendChild(legende);
    });
  }

  // Un clic qui termine un déplacement de l'arbre ne compte pas
  let appui = null;
  arbre.addEventListener('pointerdown', e => { appui = [e.clientX, e.clientY]; });
  arbre.addEventListener('click', e => {
    if (appui && Math.hypot(e.clientX - appui[0], e.clientY - appui[1]) >= 4) return;
    const clic = e.target.closest('.case[data-pid]');
    if (clic && clic.dataset.pid !== choisi) montrer(clic);
    else effacer();
  });
  addEventListener('keydown', e => { if (e.key === 'Escape') effacer(); });
})();
