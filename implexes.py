"""Affichage des implexes dans les graphes : ancêtres dont la personne de départ descend par plusieurs lignées."""
from html import escape

from gedcom import ancestors_of, find_implexes

IMPLEXE_COLOR, IMPLEXE_TEXT = "#ea580c", "#c2410c"  # contour et pastille ; texte orange sur fond clair


def implexe_svg(x: float, y: float, size: tuple, count: int, converges: bool) -> str:
    """Pastille « ×2 » au coin d'une fiche, avec un contour épais si les lignées se rejoignent à cette personne.

    x est le centre de la fiche, y son bord haut. Les couleurs sont dans "style" pour rester visibles quand la fiche
    est sur un chemin affiché au clic.
    """
    w, h = size
    out = ""
    if converges:
        out = (
            f'<rect x="{x - w / 2 - 2.5:.1f}" y="{y - 2.5:.1f}" width="{w + 5:.1f}" height="{h + 5:.1f}" rx="8" '
            f'style="fill:none;stroke:{IMPLEXE_COLOR};stroke-width:3"/>'
        )
    text = f"×{count}"
    width = 7 + 5 * len(text)
    left = x + w / 2 + 5 - width
    fill, color = (IMPLEXE_COLOR, "#ffffff") if converges else ("#ffffff", IMPLEXE_TEXT)
    return out + (
        f'<g><title>{count} lignées mènent à cette personne</title>'
        f'<rect x="{left:.1f}" y="{y - 8:.1f}" width="{width}" height="11" rx="5.5" '
        f'style="fill:{fill};stroke:{IMPLEXE_COLOR};stroke-width:1"/>'
        f'<text x="{left + width / 2:.1f}" y="{y + 0.6:.1f}" text-anchor="middle" font-size="8" font-weight="700" '
        f'fill="{color}" font-family="system-ui, sans-serif">{text}</text></g>'
    )


def implexe_attributes(root_id: str, active_fams: dict) -> dict:
    """Attributs HTML à ajouter aux fiches pour que le clic montre toutes les lignées (voir HOVER_SCRIPT)."""
    several, _ = find_implexes(root_id, active_fams)
    if not several:
        return {}
    attributes = {p: f' data-implexe="{n}"' for p, n in several.items()}
    parents_of = {}
    for fid, fam in active_fams.items():
        for c in fam["children"]:
            for p in fam["parents"]:
                parents_of.setdefault(c, {}).setdefault(p, fid)
    for c in ancestors_of(root_id, active_fams) | {root_id}:
        pairs = ",".join(f"{fid}:{p}" for p, fid in parents_of.get(c, {}).items())
        attributes[c] = attributes.get(c, "") + f' data-parents="{escape(pairs)}"'
    return attributes


def implexe_info(root_id: str, active_fams: dict) -> str:
    """Résumé pour la barre de la page."""
    several, convergences = find_implexes(root_id, active_fams)
    if not several:
        return "Implexes : aucun affiché"
    return (
        f"Implexes : {len(several)} ancêtres à plusieurs lignées (×2, ×3…), "
        f"dont {len(convergences)} où elles se rejoignent (contour orange) ; "
        "cliquez sur l'un d'eux pour voir toutes ses lignées"
    )
