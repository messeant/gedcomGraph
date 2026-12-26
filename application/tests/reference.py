"""Lance les scripts Python sur une liste de cas, pour tests/comparaison.rs.

Usage : reference.py DOSSIER — DOSSIER contient une copie des scripts et cas.json, une liste de
{"script", "args", "vers"}. Les fichiers produits par chaque cas vont dans DOSSIER/<vers>/.
"""
import contextlib
import io
import json
import runpy
import sys
import traceback
from pathlib import Path

dossier = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(dossier))
sys.stdin = None  # comme sans clavier : aucune question
sorties = dossier / "sorties"

def numeroter():
    """Remplace id() : graphe_relations_html.py range certaines cases selon leur adresse en mémoire, qui est arbitraire.

    Ici, elles sont numérotées dans l'ordre où elles sont créées, comme en Rust.
    """
    vus = {}
    return lambda objet: vus.setdefault(id(objet), len(vus))


elk = (dossier / "elkjs" / "elk.bundled.js").read_text(encoding="utf-8")

for cas in json.loads((dossier / "cas.json").read_text(encoding="utf-8")):
    vers = dossier / cas["vers"]
    vers.mkdir(parents=True)
    sys.argv = [cas["script"], *cas["args"]]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            globales = {"id": numeroter()}
            runpy.run_path(str(dossier / cas["script"]), init_globals=globales, run_name="__main__")
    except BaseException:
        (vers / "erreur.txt").write_text(traceback.format_exc(), encoding="utf-8")
    for fichier in list(sorties.iterdir()) if sorties.is_dir() else []:
        if fichier.name.endswith("_elk.html"):  # 1,6 Mo identiques à chaque page
            texte = fichier.read_text(encoding="utf-8")
            assert elk in texte
            fichier.write_text(texte.replace(elk, "ELKJS"), encoding="utf-8")
        fichier.replace(vers / fichier.name)
