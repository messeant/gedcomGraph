# CLAUDE.md

Scripts Python et application Rust (`application/`) qui dessinent des arbres et des graphes de parenté à partir d'un fichier GEDCOM. L'utilisation est décrite dans `README.md`.

## Données privées

- Ne jamais lire `*.ged` ni les fichiers générés (`.html`, `.dot`, `.mmd`, `.svg`, `.pdf`) : ce sont des données familiales, et `.claude/settings.json` l'interdit. Ne pas contourner cette règle par un script.
- Ne pas mettre de noms ni de dates réels dans le code, la documentation ou les commits.

## Organisation

- `gedcom.py` : lecture du GEDCOM (`parse_gedcom`), dates (`fmt_date`), lignes d'une fiche (`person_lines`), parcours de la parenté (`collect_subgraph`), options et questions à l'écran (`argument_parser`, `ask`, `load_from_args`).
- `page_html.py` : page HTML autonome autour d'un SVG (`build_page`), avec zoom, recherche, impression et survol.
- `implexes.py` : pastille, contour, attributs et résumé des implexes, communs aux trois graphes ; le calcul est `find_implexes` dans `gedcom.py`. Les arbres ont le leur, `mark_implexes`.
- `arbre_genealogique.py` : arbres horizontal et vertical, calculés sans Graphviz.
- `arbre_circulaire.py` : éventail et sunburst des ascendants, à partir des cases d'`arbre_genealogique.py`. Dans une génération, toutes les places sont égales, même celles des ancêtres absents, avec une seule taille, orientation et présentation de texte.
- `graphe_relations_graphviz.py` : DOT, puis SVG, PDF et page web par Graphviz.
- `graphe_relations_html.py` : graphe par génération, calculé sans Graphviz.
- `graphe_relations_elk.py` : Python prépare les cases (un couple = une case) et leur ordre ; elkjs calcule les positions dans la page. `greedySwitch` doit rester à `OFF`, sinon ELK change l'ordre des fratries.
- `elkjs/`, `viz-js/` : bibliothèques non modifiées ; ne pas les lire ni les reformater.

`collect_subgraph` sert à tous les graphes : ses valeurs par défaut (`relation="deux"`, `fratrie=True`) doivent garder le même résultat pour `graphe_relations_html.py`.

## Application (`application/`)

Tauri 2, sans Node ni npm. Rust produit la même page HTML que Python ; la fenêtre (`ui/`) l'affiche dans une `iframe`.

- `src/` : un module par script Python, du même nom ou presque ; `dessins.rs` relie les choix de l'utilisateur aux dessins ; `commandes.rs` contient les commandes appelées par `ui/app.js`.
- `src/page/` : copies exactes des styles et scripts de `page_html.py`, `arbre_circulaire.py` et `graphe_relations_elk.py`.
- `src/pdf/` : une page, mosaïque et livret ; n'existe pas en Python.
- Le DOT est calculé par viz-js dans la fenêtre, puis `render_svg_page` annote le SVG.
- **Tout changement d'un dessin est à faire en Python et en Rust** ; `cargo test` compare les deux.

## Conventions

- Python : bibliothèque standard uniquement ; pas de dépendance à installer (elkjs est fourni dans le projet).
- Textes affichés, commentaires, docstrings, options et messages de commit en français.
- Fichiers Python en UTF-8 avec fins de ligne CRLF : les conserver.
- Un choix absent de la commande est demandé avec `ask` ; sans clavier, la valeur par défaut est prise.
- Les fichiers générés vont dans `SORTIES` (`sorties/`).
- `page_html.py` attend `class="node"` et `data-nom` sur chaque individu, et `data-racine` sur la personne de départ.
- Dans les graphes, le plus court chemin au clic (`HOVER_SCRIPT`) attend aussi `data-pid` et `data-fams` sur chaque individu, et `data-fam` et `data-pids` sur chaque tronçon entre une union et ses membres. Pour les lignées d'un implexe, il attend `data-implexe` sur l'ancêtre et `data-parents` sur la personne de départ et ses ancêtres.

## Tester

Application, depuis `application/` : `cargo test --no-default-features` compile sans la fenêtre, bien plus vite, et compare Rust à Python sur `arbre.ged.exemple`. Avec `dot` dans le `PATH`, la page Graphviz est comparée aussi, mais les tests sont plus longs.

Les scripts Python n'ont pas de tests propres. Pour vérifier un changement :

1. Copier les `*.py` dans un dossier temporaire hors du projet, pour ne pas écraser `sorties/`.
2. Y écrire un petit GEDCOM fictif : frères et sœurs, oncle, cousin, remariage, dates absentes.
3. Lancer le script avec `--fichier`, l'entrée standard fermée, et le dossier `Graphviz-*/bin` du projet dans le `PATH`.
4. Regarder le rendu (capture d'écran du HTML ou PNG de Graphviz), pas seulement le code de retour.

## Graphviz : tri des frères et sœurs par date de naissance

Essayé puis abandonné ; à relire avant de recommencer. Mesures sur des arbres fictifs :

- Une chaîne de liens invisibles entre frères et sœurs n'agit que si `weight` n'est pas nul et si elle est déclarée avant les fiches.
- Avec les groupes invisibles de couples (`cluster_U_*`), l'ordre reste souvent faux ; sans eux, il est presque toujours juste, mais environ la moitié des couples sont séparés.
- Des positions calculées par le script et dessinées par `neato` donnent un ordre exact, mais ce rendu n'a pas plu.
