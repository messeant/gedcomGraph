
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
