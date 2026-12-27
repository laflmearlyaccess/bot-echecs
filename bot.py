import asyncio, io, math, os, shutil

import chess, chess.engine, chess.pgn
import discord
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()
import web_analyse

MOTEUR = os.getenv("STOCKFISH_PATH", "stockfish")
if os.path.isfile(MOTEUR):
    MOTEUR = os.path.abspath(MOTEUR)
TEMPS = float(os.getenv("TEMPS_PAR_COUP", "0.5"))      # conservé pour compatibilité
PROFONDEUR = int(os.getenv("STOCKFISH_DEPTH", "12"))
PARALLELE = int(os.getenv("ANALYSES_PARALLELES", "1"))
FILE_MAX = 4 * PARALLELE
verrou = asyncio.Semaphore(PARALLELE)
en_cours = set()  # utilisateurs en attente ou en analyse


def chances(score):
    s = score.white()
    if s == chess.engine.MateGiven:
        return 100.0
    if s.mate() is not None:
        return 100.0 if s.mate() > 0 else 0.0
    cp = max(-2000, min(2000, s.score()))
    return 100 / (1 + math.exp(-0.00368208 * cp))


def texte_eval(score):
    s = score.white()
    if s.mate() is not None:
        return f"M{s.mate()}"
    return f"{s.score() / 100:+.2f}"


TYPES_COUPS = ("Brillants", "Meilleurs", "Excellents", "Bons",
              "Imprécisions", "Erreurs", "Gaffes")
VALEURS_PIECES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
                  chess.ROOK: 5, chess.QUEEN: 9}


def bilan_materiel(board):
    return sum(VALEURS_PIECES.get(piece.piece_type, 0) * (1 if piece.color else -1)
               for piece in board.piece_map().values())


def ligne_san(board, pv, limite=1):
    suite = board.copy(stack=False)
    san = []
    for coup in pv[:limite]:
        if coup not in suite.legal_moves:
            break
        san.append(suite.san(coup))
        suite.push(coup)
    return " ".join(san)


def detail_tactique(board, coup):
    details = []
    if board.is_capture(coup):
        case = board.ep_square if board.is_en_passant(coup) else coup.to_square
        piece = board.piece_at(case)
        if piece:
            nom = {chess.PAWN: "pion", chess.KNIGHT: "cavalier", chess.BISHOP: "fou",
                   chess.ROOK: "tour", chess.QUEEN: "dame", chess.KING: "roi"}[piece.piece_type]
            article = "la" if nom in ("tour", "dame") else "le"
            details.append(f"capture {article} {nom}")
    if board.gives_check(coup):
        details.append("donne échec")
    return " et ".join(details)


def commentaire_stockfish(evaluations, bilan, blancs, noirs, resultat):
    vainqueur = {"1-0": blancs, "0-1": noirs}.get(resultat)
    if vainqueur:
        bilan_partie = f"La partie a été remportée par {vainqueur}."
    elif resultat == "1/2-1/2":
        bilan_partie = "La partie s'est terminée par la nulle."
    elif resultat == "*":
        bilan_partie = "Le résultat de la partie n'est pas enregistré."
    else:
        bilan_partie = "Le résultat de la partie est indiqué sans vainqueur identifiable."

    erreurs_blancs = bilan[chess.WHITE]["Imprécisions"] + bilan[chess.WHITE]["Erreurs"] + bilan[chess.WHITE]["Gaffes"]
    erreurs_noires = bilan[chess.BLACK]["Imprécisions"] + bilan[chess.BLACK]["Erreurs"] + bilan[chess.BLACK]["Gaffes"]
    if erreurs_blancs and erreurs_noires:
        bilan_partie += " Les deux camps ont des moments à revoir, avec des alternatives Stockfish à comparer coup par coup."
    elif erreurs_blancs:
        bilan_partie += f" Pour {blancs}, certains moments demandent une autre orientation stratégique."
    elif erreurs_noires:
        bilan_partie += f" Pour {noirs}, certains moments demandent une autre orientation stratégique."
    else:
        bilan_partie += " Aucun coup testé n'a été classé comme une imprécision ou une erreur majeure."
    return bilan_partie


def lire_pgn(texte):
    jeu = chess.pgn.read_game(io.StringIO(texte.strip()))
    if jeu is None or jeu.next() is None:
        raise ValueError("Je ne trouve aucune partie dans ce PGN.")
    if jeu.errors:
        raise ValueError("Ce PGN contient un coup illisible ou illégal.")
    if type(jeu.board()) is not chess.Board or jeu.board().chess960:
        raise ValueError("Les variantes ne sont pas prises en charge.")
    if len(list(jeu.mainline_moves())) > 400:
        raise ValueError("Partie trop longue (200 coups maximum).")
    return jeu


async def analyser(jeu):
    _, moteur = await chess.engine.popen_uci(MOTEUR)
    await moteur.configure({"Threads": 1})

    async def evaluer(b):
        if b.is_checkmate():
            return chess.engine.PovScore(chess.engine.MateGiven, not b.turn), []
        if b.is_game_over():
            return chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE), []
        info = await moteur.analyse(b, chess.engine.Limit(depth=PROFONDEUR))
        return info["score"], info.get("pv", [])

    bilan = {c: {nom: 0 for nom in TYPES_COUPS} for c in (chess.WHITE, chess.BLACK)}
    pertes = {chess.WHITE: [], chess.BLACK: []}
    try:
        b = jeu.board()
        score, pv = await evaluer(b)
        evaluations = [score]
        meilleurs = [pv[0].uci() if pv else None]
        moments = [None]
        for noeud in jeu.mainline():
            blanc, coup = b.turn, noeud.move
            meilleur = bool(pv) and pv[0] == coup
            mieux = b.san(pv[0]) if pv else None
            ligne_meilleure = ligne_san(b, pv)
            joue = b.san(coup)
            materiel_avant = bilan_materiel(b)
            position_avant = b.copy(stack=False)
            b.push(coup)
            apres, pv_apres = await evaluer(b)
            if blanc:
                perte = chances(score) - chances(apres)
            else:
                perte = (100 - chances(score)) - (100 - chances(apres))
            perte = 0 if meilleur else max(0, perte)
            noeud.comments = [texte_eval(apres)]
            # sacrifice : matériel après la réponse adverse et la reprise
            suite = b.copy(stack=False)
            for reponse in pv_apres[:2]:
                suite.push(reponse)
            variation_materielle = bilan_materiel(suite) - materiel_avant
            perte_materielle = -variation_materielle if blanc else variation_materielle
            if meilleur and perte_materielle >= 1:
                categorie = "Brillants"
            elif meilleur:
                categorie = "Meilleurs"
            elif perte < 1:
                categorie = "Excellents"
            elif perte < 5:
                categorie = "Bons"
            elif perte < 10:
                categorie = "Imprécisions"
            elif perte < 20:
                categorie = "Erreurs"
            else:
                categorie = "Gaffes"
            bilan[blanc][categorie] += 1
            pertes[blanc].append(perte)
            nag = {
                "Brillants": 3,
                "Meilleurs": 18,
                "Excellents": 22,
                "Bons": 1,
                "Imprécisions": 6,
                "Erreurs": 2,
                "Gaffes": 4,
            }.get(categorie)
            if nag:
                noeud.nags.add(nag)
                if categorie in ("Imprécisions", "Erreurs", "Gaffes") and pv:
                    noeud.comments.append(f"Il fallait jouer {mieux}.")
            commentaire = None
            if categorie in ("Brillants", "Meilleurs", "Excellents", "Bons"):
                commentaire = plan_coup_stockfish(position_avant, coup)
                if categorie == "Brillants":
                    commentaire = f"Superbe sacrifice. L'idée : {commentaire}."
            elif categorie in ("Imprécisions", "Erreurs", "Gaffes"):
                commentaire = "Le coup joué n'était pas la meilleure continuité. "
                if pv:
                    commentaire += f"Alternative : {mieux}, {plan_coup_stockfish(position_avant, pv[0])}."
            moments.append(commentaire if categorie in ("Brillants", "Meilleurs", "Erreurs", "Gaffes") else None)
            score, pv = apres, pv_apres
            evaluations.append(score)
            meilleurs.append(pv[0].uci() if pv else None)
    finally:
        await moteur.quit()
    return bilan, evaluations, meilleurs, moments, pertes


async def traiter(interaction, texte):
    uid = interaction.user.id
    if uid in en_cours or len(en_cours) >= FILE_MAX:
        msg = "Tu as déjà une analyse en cours." if uid in en_cours else "File pleine, réessaie dans quelques minutes."
        return await interaction.response.send_message(msg, ephemeral=True)
    try:
        jeu = lire_pgn(texte)
    except ValueError as e:
        return await interaction.response.send_message(str(e), ephemeral=True)
    en_cours.add(uid)
    try:
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with verrou:
            bilan, evaluations, meilleurs, moments, pertes = await analyser(jeu)
        h = jeu.headers
        blancs = h.get("White", "Blancs")
        noirs = h.get("Black", "Noirs")
        elo_blancs = h.get("WhiteElo")
        elo_noirs = h.get("BlackElo")
        nom_blancs = f"{blancs} ({elo_blancs})" if elo_blancs and elo_blancs.isdigit() else blancs
        nom_noirs = f"{noirs} ({elo_noirs})" if elo_noirs and elo_noirs.isdigit() else noirs
        synthese = commentaire_stockfish(evaluations, bilan, blancs, noirs, h.get("Result", "*"))
        url = web_analyse.publier(jeu, bilan, synthese, meilleurs, moments, evaluations)
        embed = discord.Embed(title="♟️ Analyse de la partie",
                              description=f"**Synthèse Stockfish :** {synthese}")
        for couleur, nom in ((chess.WHITE, "Blancs"), (chess.BLACK, "Noirs")):
            s = bilan[couleur]
            precision = precision_joueur(pertes[couleur])
            joueur = nom_blancs if couleur else nom_noirs
            embed.add_field(name=f"{nom} — {joueur} — Précision : {precision}/100"[:256],
                            value="\n".join(f"{type_coup} : {s[type_coup]}" for type_coup in TYPES_COUPS),
                            inline=True)
        embed.set_footer(text=f"Analyse déterministe · Stockfish profondeur {PROFONDEUR} · brillant = meilleur coup avec sacrifice")
        fichier = discord.File(io.BytesIO(str(jeu).encode()), filename="analyse.pgn")
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Voir l'analyse", emoji="♟️", url=url))
        await interaction.followup.send(embed=embed, file=fichier, view=view, ephemeral=True)
    except Exception as e:
        print("Erreur d'analyse :", repr(e))
        await interaction.followup.send("L'analyse a échoué.", ephemeral=True)
    finally:
        en_cours.discard(uid)


class SaisiePGN(discord.ui.Modal, title="Analyser une partie"):
    pgn = discord.ui.TextInput(label="PGN", style=discord.TextStyle.paragraph, max_length=4000)

    async def on_submit(self, interaction):
        await traiter(interaction, self.pgn.value)


class Panneau(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)  # reste actif après un redémarrage

    @discord.ui.button(label="Coller un PGN", emoji="📋", style=discord.ButtonStyle.primary,
                       custom_id="panneau:pgn")
    async def ouvrir(self, interaction, bouton):
        await interaction.response.send_modal(SaisiePGN())


class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default(),
                         allowed_mentions=discord.AllowedMentions.none())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await web_analyse.demarrer()
        self.add_view(Panneau())
        await self.tree.sync()


bot = Bot()


@bot.tree.command(name="analyser", description="Analyse une partie d'échecs avec Stockfish")
@app_commands.describe(fichier="Fichier .pgn (laisse vide pour coller le texte)")
async def commande(interaction: discord.Interaction, fichier: discord.Attachment = None):
    if fichier is None:
        return await interaction.response.send_modal(SaisiePGN())
    if fichier.size > 100_000:
        return await interaction.response.send_message("Fichier trop gros (100 Ko max).", ephemeral=True)
    texte = (await fichier.read()).decode("utf-8-sig", errors="replace")
    await traiter(interaction, texte)


@bot.tree.command(name="panneau", description="Publie le panneau d'analyse dans ce salon")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
async def panneau(interaction: discord.Interaction):
    embed = discord.Embed(title="♟️ Analyse de parties d'échecs", color=0x5865F2,
                          description="Clique sur **Coller un PGN** pour analyser ta partie.")
    try:
        await interaction.channel.send(embed=embed, view=Panneau())
    except discord.Forbidden:
        return await interaction.response.send_message(
            "Il me manque le droit de voir ce salon, d'y écrire ou d'y intégrer des liens.", ephemeral=True)
    await interaction.response.send_message("Panneau publié.", ephemeral=True)


def nom_piece(type_piece):
    return {chess.PAWN: "pion", chess.KNIGHT: "cavalier", chess.BISHOP: "fou",
            chess.ROOK: "tour", chess.QUEEN: "dame", chess.KING: "roi"}[type_piece]


def avec_article(type_piece):
    article = "la " if type_piece in (chess.ROOK, chess.QUEEN) else "le "
    return article + nom_piece(type_piece)


def plan_du_coup(board, coup):
    """Explique uniquement une idée vérifiable sur la position avant le coup."""
    if board.is_castling(coup):
        return "effectuer le roque et déplacer le roi avec la tour"

    if board.is_en_passant(coup):
        return "prendre le pion adverse en passant"

    if board.is_capture(coup):
        case = board.ep_square if board.is_en_passant(coup) else coup.to_square
        piece = board.piece_at(case)
        if piece:
            return f"prendre {avec_article(piece.piece_type)} adverse"
        return "prendre une pièce adverse"

    if board.gives_check(coup):
        return "forcer une réponse immédiate à l'échec et limiter les choix adverses"

    piece = board.piece_at(coup.from_square)
    if piece is None:
        return "jouer un coup vérifié comme meilleur sans lui attribuer une idée non prouvée"

    if piece.piece_type == chess.PAWN:
        rang_arrivee = chess.square_rank(coup.to_square)
        if rang_arrivee in (0, 7):
            return "pousser le pion jusqu'à une promotion"
        if chess.square_file(coup.to_square) in (3, 4):
            return "prendre une place importante au centre avec le pion"
        if chess.square_rank(coup.from_square) in (1, 6):
            return "faire avancer un pion de sa case initiale et ouvrir les possibilités de jeu"

    if piece.piece_type != chess.KING:
        rang_source = chess.square_rank(coup.from_square)
        rang_initial = 0 if board.turn == chess.WHITE else 7
        sur_case_centrale = (chess.square_file(coup.to_square) in (3, 4)
                             and chess.square_rank(coup.to_square) in (3, 4))
        if rang_source == rang_initial and chess.square_rank(coup.to_square) != rang_initial:
            return f"développer {avec_article(piece.piece_type)} et améliorer sa participation au jeu"
        if sur_case_centrale:
            return f"placer {avec_article(piece.piece_type)} sur une case centrale pour gagner en activité"

    if piece.piece_type == chess.KING:
        return "déplacer le roi vers une autre case"

    return f"trouver une meilleure case pour {avec_article(piece.piece_type)}"


def plan_coup_stockfish(board, coup):
    """Renvoie uniquement l’idée vérifiable derrière le coup."""
    return plan_du_coup(board, coup)


def precision_joueur(pertes):
    """Note moyenne des coups selon la formule Lichess."""
    if not pertes:
        return 100
    notes = [max(0, min(100, 103.17 * math.exp(-0.0435 * perte) - 3.17))
             for perte in pertes]
    return max(0, min(100, round(sum(notes) / len(notes))))


if __name__ == "__main__":
    if not os.getenv("DISCORD_TOKEN"):
        raise SystemExit("DISCORD_TOKEN manquant : vérifie le fichier .env")
    if not shutil.which(MOTEUR):
        raise SystemExit("Stockfish introuvable : vérifie STOCKFISH_PATH dans .env")
    bot.run(os.environ["DISCORD_TOKEN"])
