# gedcomGraph

Arbres généalogiques et graphes de parenté dessinés à partir d'un fichier GEDCOM (`.ged`), avec une application Windows ou des scripts Python.

## L'application

`application/` contient une application Windows, écrite en Rust avec [Tauri](https://tauri.app), qui reprend les sept dessins des scripts dans une seule fenêtre. Elle fonctionne sans Python, sans Graphviz et sans Internet ; elle utilise WebView2, déjà présent dans Windows 10 et 11.

1. Ouvrez un fichier GEDCOM, puis choisissez la personne de départ par son nom ou son identifiant.
2. Choisissez le dessin et ses options : il est recalculé à chaque changement. Les options sont celles des scripts, décrites plus bas. Le petit bouton en haut à droite du panneau le réduit pour laisser plus de place au dessin, puis le rouvre.
3. Exportez en PDF ou en page web ; le graphe Graphviz s'exporte aussi en SVG et en DOT.

Au lancement suivant, l'application rouvre le dernier fichier avec la même personne, le même dessin et les mêmes options, y compris celles de l'export en PDF. Ces réglages sont dans `gedcomgraph-reglages.json`, à côté du programme ; supprimez ce fichier pour repartir de zéro.

### Export en PDF

Le PDF est vectoriel : il reste net à toutes les tailles.

- **Mosaïque à assembler** : le dessin entier est découpé en pages A4 ou A3 à coller. On règle l'échelle ou le nombre de pages de large, la marge et le recouvrement. Chaque page porte son repère (1A, 1B, 2A… : ligne puis colonne) et des traits de coupe ; la première montre le plan d'assemblage. Les pages vides ne sont pas imprimées. Le dessin part du coin en haut à gauche, ou peut être centré en largeur et en hauteur dans l'ensemble des pages.
- **Livret par branches**, pour les quatre arbres : chaque page montre quelques générations, et « suite page N » indique où la branche continue. Ces renvois sont cliquables. Un ancêtre répété n'a qu'une page de suite. Si le texte devait faire moins de 6 points, la page prend moins de générations.
- **Une seule page** : tout le dessin, en A4, en A3 ou à sa taille réelle.

La fenêtre d'export annonce le nombre de pages et la taille du plus petit texte. Imprimez à 100 %, sans « ajuster à la page », pour que les pages de la mosaïque se raccordent.

### Compiler l'application

Il faut [Rust](https://rustup.rs) et les outils C++ de Microsoft (Visual Studio Build Tools) :

```
winget install Rustlang.Rustup
winget install Microsoft.VisualStudio.BuildTools --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
```

Puis, dans `application/` :

```
cargo run
cargo build --release
```

La première compilation est longue. Le programme final est `application/target/release/gedcomgraph-app.exe` ; il peut être copié seul où vous voulez.

## Installation des scripts

- **Python 3.10 ou plus récent**, sans autre bibliothèque à installer.
- **Graphviz**, seulement pour `graphe_relations_graphviz.py`. Le script utilise en priorité un dossier `Graphviz-*` placé dans le projet (il doit contenir `bin/dot.exe`), sinon le `dot` installé sur l'ordinateur.
- Placez votre fichier GEDCOM dans le dossier du projet sous le nom `arbre.ged`, ou indiquez-le avec `--fichier`.

### Essayer avec le fichier d'exemple

`arbre.ged.exemple` contient une famille entièrement fictive de 577 personnes, de 1540 à 2023. Il réunit les cas gérés par les scripts : implexes, remariages, adoptions, jumeaux, dates incomplètes ou républicaines, noms particuliers. Les fiches `I900` à `I912` contiennent des erreurs volontaires (liens cassés, boucle, dates impossibles).

```
python graphe_relations_elk.py --fichier arbre.ged.exemple --personne I1
```

Ce lancement remplace les dessins du même nom déjà présents dans `sorties/`.

## Les cinq scripts

| Script | Ce qu'il dessine | Fichiers créés dans `sorties/` |
|---|---|---|
| `arbre_genealogique.py` | arbre des descendants, des ascendants ou des deux | `arbre_horizontal.html`, `arbre_vertical.html` |
| `arbre_circulaire.py` | arbre des ascendants, en demi-cercle et en cercle | `arbre_eventail.html`, `arbre_sunburst.html` |
| `graphe_relations_graphviz.py` | graphe de la parenté, dessiné par Graphviz | `arbre_relations.dot`, `.svg`, `.pdf` et `arbre_relations_graphviz.html` |
| `graphe_relations_html.py` | graphe de la parenté par génération, sans Graphviz | `arbre_relations_generations.html` |
| `graphe_relations_elk.py` | graphe de la parenté, disposé par ELK dans le navigateur | `arbre_relations_elk.html` |

Chaque lancement remplace les fichiers précédents du même nom.

## Utilisation

Tous les scripts sauf `graphe_relations_html.py` posent leurs questions à l'écran quand un choix manque ; Entrée garde la valeur proposée.

```
python arbre_genealogique.py
python graphe_relations_graphviz.py
```

Les choix peuvent aussi être donnés directement :

```
python arbre_genealogique.py --personne "Jean Dupont" --deux --distance 3
python arbre_circulaire.py --personne "Jean Dupont" --distance 4
python graphe_relations_graphviz.py --personne I12 --relation ascendante --fratrie oui --distance 4
python graphe_relations_html.py --personne I12 --distance 3
python graphe_relations_elk.py --personne I12 --relation deux --fratrie oui --distance 3
```

### Options communes

| Option | Rôle |
|---|---|
| `--fichier` | fichier GEDCOM (par défaut : `arbre.ged`) |
| `--personne` | identifiant (`I12`) ou nom (`"Jean Dupont"`) de la personne de départ |
| `--distance` | étendue du dessin (par défaut : 3) |
| `--help` | liste complète des options |

`--distance` compte des **générations** dans `arbre_genealogique.py` et `arbre_circulaire.py` (`toutes` est accepté) et des **liens** dans les graphes : un parent, un enfant, un conjoint, un frère ou une sœur est à 1 lien ; un oncle à 2 ; un cousin germain à 3.

### `arbre_genealogique.py`

`--descendants`, `--ascendants` ou `--deux`. Avec `--deux`, les ascendants sont au-dessus de la personne (à gauche dans la version verticale) et les descendants au-dessous (à droite). Quand un seul parent d'une personne est dans le fichier, un « ? » tient la place de l'autre chez les ascendants.

Chez les descendants, le conjoint est sous la personne dans la version horizontale et à sa droite dans la version verticale. Si elle a eu plusieurs unions, les conjoints sont côte à côte (l'un sous l'autre dans la version verticale), numérotés `1&`, `2&`…, chacun relié à ses propres enfants. Un « ? » remplace un conjoint inconnu.

### `arbre_circulaire.py`

La personne de départ est au centre et chaque anneau est une génération d'ancêtres, le père à gauche et la mère à droite. L'éventail occupe un demi-cercle, le sunburst un cercle complet qui commence en bas. La date d'union des parents est écrite dans la bande blanche entre leur enfant et eux ; la bande est vide si la date est inconnue. Chaque branche de grand-parent a sa teinte.

Cliquer sur un ancêtre met en surbrillance sa descendance jusqu'à la personne de départ et estompe le reste. S'il est répété (« ×2 », « ×3 »…), toutes ses lignées sont montrées : une couleur par lignée, en vert pour les parties communes, avec le nombre de générations de chacune dans la barre ; au-delà de six lignées, tout est en vert. Pour l'effacer : Échap, un clic dans le vide ou un second clic sur l'ancêtre.

Dans une génération, toutes les places sont égales, et celles des ancêtres absents restent vides. Tous les textes y ont la même orientation et la même taille ; dans les générations serrées, chaque personne est écrite sur une ou deux lignes. Les places doublent à chaque génération : le dessin est limité à 10 générations, même avec `toutes`. L'original des dates républicaines n'est pas affiché, seulement la date convertie.

### `graphe_relations_graphviz.py`

| Option | Valeurs |
|---|---|
| `--relation` | `deux` (par défaut), `ascendante`, `descendante` |
| `--fratrie` | `oui` (par défaut) ou `non` : frères et sœurs avec leur descendance (oncles, cousins, neveux…) |
| `--orientation` | `haut-bas` (par défaut) ou `gauche-droite` |
| `--format` | `a4` ou `a3` : ajuste le PDF à une page |
| `--sans-pdf` | ne crée pas le PDF |

### `graphe_relations_elk.py`

Mêmes options `--relation`, `--fratrie` et `--distance` que la version Graphviz. La page contient la bibliothèque elkjs et fonctionne sans Internet. Pour obtenir un PDF, utilisez le bouton « Imprimer ».

### Homme à gauche

Dans les unions, l'homme est à gauche (au-dessus dans l'arbre vertical) pour tous les couples d'ancêtres, et pour toutes les unions avec `--relation ascendante` dans la version ELK. Avec Graphviz, cela ne s'applique qu'à `--relation ascendante` et le moteur ne le respecte pas toujours.

### Ordre des frères et sœurs

`graphe_relations_html.py` et `graphe_relations_elk.py` les rangent de l'aîné au plus jeune, dates inconnues en dernier, et gardent les couples côte à côte. Quand les frères et sœurs des deux conjoints sont affichés, le couple est placé dans une seule des deux fratries ; l'autre peut alors ne pas suivre l'ordre des naissances.

## Lire les dessins

- **Dates :** `°` naissance, `†` décès, `&` union, `~` environ, `<` avant, `>` après, `..` entre deux dates. Une date du calendrier républicain est convertie, avec l'originale entre parenthèses : `04/07/1803 (15 mess. an 11)`.
- **Plusieurs noms ou dates :** si une fiche donne plusieurs noms, naissances ou décès, ou une union plusieurs dates de mariage, le premier renseigné est affiché.
- **`…` :** la famille continue au-delà de ce qui est affiché.
- **Graphes Graphviz et ELK :** le fond indique la distance à la personne de départ (gris : elle-même, bleu : 1, vert : 2, crème : 3, blanc : au-delà) ; la bordure est bleue pour un homme, rose pour une femme, grise si le sexe est inconnu.

Les pages HTML permettent de zoomer, de se déplacer, de rechercher une personne et d'imprimer. Les boutons ‹ et › (ou Maj + Entrée et Entrée) passent d'un résultat de recherche à l'autre. Dans les graphes, survoler une fiche ou une union isole ses liens.

**Implexes :** dans les graphes, une pastille « ×2 », « ×3 »… indique le nombre de lignées par lesquelles la personne de départ descend d'un ancêtre. Un contour orange épais entoure ceux où ces lignées se rejoignent, par exemple les grands-parents communs de deux cousins mariés ; leurs propres ancêtres n'ont que la pastille. Seuls les ancêtres affichés sont pris en compte : augmentez `--distance` pour voir les implexes plus lointains. Cliquer sur un ancêtre à pastille montre toutes les lignées qui y mènent, même de longueurs différentes : une couleur par lignée, en vert pour les parties communes, avec le nombre de générations de chacune dans la barre. Au-delà de six lignées, tout est en vert. Avec Graphviz, la pastille est remplacée par une ligne « ×2 » et le contour par un cadre orange à l'intérieur de la fiche, visibles aussi dans le PDF.

Dans les arbres ascendants (éventail et sunburst compris), où un tel ancêtre est répété une fois par lignée, « ×2 » est écrit sous son nom à chaque fois. Un cadre entoure ceux où des lignées se rejoignent ; les répétitions d'un même couple ont la même couleur (six couleurs, réutilisées au-delà).

**Plus court chemin :** dans les trois graphes, cliquer sur une fiche (sans pastille d'implexe) met en vert le plus court chemin entre elle et la personne de départ, ou tous les chemins s'il y en a plusieurs de même longueur. Le nombre de liens s'affiche dans la barre. Seules les personnes affichées sont prises en compte. Pour l'effacer : Échap, un clic dans le vide ou un second clic sur la fiche.

## Bibliothèques incluses

`elkjs/` contient [elkjs](https://github.com/kieler/elkjs) 0.12.2, sous licence EPL-2.0 (voir `elkjs/LICENSE.md`).

`viz-js/` contient [viz-js](https://github.com/mdaines/viz-js) 3.32.0, le vrai Graphviz compilé en WebAssembly, utilisé par l'application (voir `viz-js/LICENSE.md`).

## Données personnelles

Les fichiers `.ged` et le dossier `sorties/` contiennent des données familiales : ils sont exclus de Git par `.gitignore`. `gedcomgraph-reglages.json`, exclu lui aussi, contient l'emplacement du dernier fichier ouvert et l'identifiant de la personne de départ : ne le joignez pas au programme si vous le partagez.
