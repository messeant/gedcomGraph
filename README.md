# gedcomGraph

Scripts Python qui dessinent des arbres généalogiques et des graphes de parenté à partir d'un fichier GEDCOM (`.ged`).

## Installation

- **Python 3.10 ou plus récent**, sans autre bibliothèque à installer.
- **Graphviz**, seulement pour `graphe_relations_dot_mermaid.py`. Le script utilise en priorité un dossier `Graphviz-*` placé dans le projet (il doit contenir `bin/dot.exe`), sinon le `dot` installé sur l'ordinateur.
- Placez votre fichier GEDCOM dans le dossier du projet sous le nom `arbre.ged`, ou indiquez-le avec `--fichier`.

## Les trois scripts

| Script | Ce qu'il dessine | Fichiers créés dans `sorties/` |
|---|---|---|
| `arbre_genealogique.py` | arbre des descendants, des ascendants ou des deux | `arbre_horizontal.html`, `arbre_vertical.html` |
| `graphe_relations_dot_mermaid.py` | graphe de la parenté, dessiné par Graphviz | `arbre_relations.dot`, `.mmd`, `.svg`, `.pdf` et `arbre_relations_graphviz.html` |
| `graphe_relations_html.py` | graphe de la parenté par génération, sans Graphviz | `arbre_relations_generations.html` |

Chaque lancement remplace les fichiers précédents du même nom.

## Utilisation

Les deux premiers scripts posent leurs questions à l'écran quand un choix manque ; Entrée garde la valeur proposée.

```
python arbre_genealogique.py
python graphe_relations_dot_mermaid.py
```

Les choix peuvent aussi être donnés directement :

```
python arbre_genealogique.py --personne "Jean Dupont" --deux --distance 3
python graphe_relations_dot_mermaid.py --personne I12 --relation ascendante --fratrie oui --distance 4
python graphe_relations_html.py --personne I12 --distance 3
```

### Options communes

| Option | Rôle |
|---|---|
| `--fichier` | fichier GEDCOM (par défaut : `arbre.ged`) |
| `--personne` | identifiant (`I12`) ou nom (`"Jean Dupont"`) de la personne de départ |
| `--distance` | étendue du dessin (par défaut : 3) |
| `--help` | liste complète des options |

`--distance` compte des **générations** dans `arbre_genealogique.py` (`toutes` est accepté) et des **liens** dans les graphes : un parent, un enfant, un conjoint, un frère ou une sœur est à 1 lien ; un oncle à 2 ; un cousin germain à 3.

### `arbre_genealogique.py`

`--descendants`, `--ascendants` ou `--deux`. Avec `--deux`, les ascendants sont au-dessus de la personne (à gauche dans la version verticale) et les descendants au-dessous (à droite).

### `graphe_relations_dot_mermaid.py`

| Option | Valeurs |
|---|---|
| `--relation` | `deux` (par défaut), `ascendante`, `descendante` |
| `--fratrie` | `oui` (par défaut) ou `non` : frères et sœurs avec leur descendance (oncles, cousins, neveux…) |
| `--orientation` | `haut-bas` (par défaut) ou `gauche-droite` |
| `--format` | `a4` ou `a3` : ajuste le PDF à une page |
| `--sans-pdf` | ne crée pas le PDF |

## Lire les dessins

- **Dates :** `°` naissance, `†` décès, `&` union, `~` environ, `<` avant, `>` après, `..` entre deux dates.
- **`…` :** la famille continue au-delà de ce qui est affiché.
- **Graphe Graphviz :** le fond indique la distance à la personne de départ (gris : elle-même, bleu : 1, vert : 2, crème : 3, blanc : au-delà) ; la bordure est bleue pour un homme, rose pour une femme, grise si le sexe est inconnu.

Les pages HTML permettent de zoomer, de se déplacer, de rechercher une personne et d'imprimer. Dans les graphes, survoler une fiche ou une union isole ses liens.

## Données personnelles

Les fichiers `.ged` et le dossier `sorties/` contiennent des données familiales : ils sont exclus de Git par `.gitignore`.
