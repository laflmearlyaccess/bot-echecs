"""Page d'analyse servie par le bot."""
import os, re, secrets
from pathlib import Path

import chess
from aiohttp import web

ANALYSES = {}  # gardées en mémoire : effacées au redémarrage
MAX_ANALYSES = 200
PAGE = Path(__file__).with_name("page.html")
SYMBOLES = {1: "!", 2: "?", 3: "!!", 4: "??", 6: "?!", 18: "!", 22: "!"}
CATEGORIES = {3: "Brillant", 18: "Meilleur", 22: "Excellent", 1: "Bon",
              6: "Imprécision", 2: "Erreur", 4: "Gaffe"}


def publier(jeu, bilan=None, synthese="", meilleurs=None, moments=None, evaluations=None):
    """Enregistre une partie annotée et renvoie l'adresse de sa page."""
    b = jeu.board()
    positions = [{"fen": b.fen()}]
    if evaluations:
        score = evaluations[0].white()
        if score.mate() is not None:
            positions[0]["eval"] = f"M{score.mate()}"
        else:
            positions[0]["eval"] = f"{score.score() / 100:+.2f}"
    if meilleurs and meilleurs[0]:
        positions[0]["meilleur_uci"] = meilleurs[0]
    for index, noeud in enumerate(jeu.mainline(), start=1):
        commentaires = getattr(noeud, "comments", None) or []
        texte = " ".join(commentaires)
        categorie = next((CATEGORIES[n] for n in noeud.nags if n in CATEGORIES), None)
        p = {"san": b.san(noeud.move), "coup": noeud.move.uci(),
             "sym": next((SYMBOLES[n] for n in noeud.nags if n in SYMBOLES), ""),
             "categorie": categorie}
        ev = re.search(r"[+-]\d+\.\d+|M-?\d+", texte)
        p["eval"] = ev.group() if ev else None
        mieux = re.search(r"Il fallait jouer ([\w=+#-]+)", texte)
        if mieux:
            try:
                p["mieux"], p["mieux_uci"] = mieux[1], b.parse_san(mieux[1]).uci()
            except ValueError:
                pass
        b.push(noeud.move)
        p["fen"] = b.fen()
        if meilleurs and index < len(meilleurs) and meilleurs[index]:
            p["meilleur_uci"] = meilleurs[index]
        if moments and index < len(moments) and moments[index]:
            p["moment"] = moments[index]
        p["categorie"] = getattr(noeud, "categorie", None)
        positions.append(p)

    cle = secrets.token_urlsafe(9)
    ANALYSES[cle] = {"blancs": jeu.headers.get("White", "?"), "noirs": jeu.headers.get("Black", "?"),
                     "resultat": jeu.headers.get("Result", "*"), "positions": positions,
                     "synthese": synthese,
                     "bilan": {"Blancs": bilan[chess.WHITE], "Noirs": bilan[chess.BLACK]} if bilan else None}
    while len(ANALYSES) > MAX_ANALYSES:
        del ANALYSES[next(iter(ANALYSES))]
    base = os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") \
        or f"http://127.0.0.1:{os.getenv('PORT', '8080')}"
    return f"{base.rstrip('/')}/a/{cle}"


async def vie(requete):
    return web.Response(text="ok")


async def page(requete):
    return web.FileResponse(PAGE)


async def donnees(requete):
    partie = ANALYSES.get(requete.match_info["cle"])
    if partie is None:
        raise web.HTTPNotFound()
    return web.json_response(partie)


async def demarrer():
    app = web.Application()
    app.router.add_get("/", vie)
    app.router.add_get("/a/{cle}", page)
    app.router.add_get("/api/{cle}", donnees)
    runner = web.AppRunner(app)
    await runner.setup()
    port = os.getenv("PORT")
    # sans PORT (ton PC), la page n'est accessible que depuis cette machine
    await web.TCPSite(runner, "0.0.0.0" if port else "127.0.0.1", int(port or 8080)).start()
