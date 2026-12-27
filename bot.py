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
TEMPS = float(os.getenv("TEMPS_PAR_COUP", "0.5"))      # secondes par position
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


def ligne_san(board, pv, limite=5):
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
    chances_blanches = [chances(score) for score in evaluations]
    ecarts = [chance - 50 for chance in chances_blanches]
    avantage_moyen = sum(ecarts) / len(ecarts)
    marge_moyenne = sum(abs(ecart) for ecart in ecarts) / len(ecarts)

    if marge_moyenne < 6:
        bilan_partie = "La partie est restée très serrée, les évaluations étant proches de l'équilibre."
    elif abs(avantage_moyen) < 4:
        bilan_partie = "La partie a été disputée, avec des occasions des deux côtés et sans domination durable."
    else:
        camp = "Blancs" if avantage_moyen > 0 else "Noirs"
        joueur = blancs if avantage_moyen > 0 else noirs
        intensite = "légèrement" if abs(avantage_moyen) < 9 else "globalement" if abs(avantage_moyen) < 20 else "largement"
        bilan_partie = f"Les {camp} ({joueur}) ont {intensite} dominé la partie."

    vainqueur = {"1-0": blancs, "0-1": noirs}.get(resultat)
    if vainqueur:
        camp_gagnant = "Blancs" if resultat == "1-0" else "Noirs"
        camp_dominant = "Blancs" if avantage_moyen > 4 else "Noirs" if avantage_moyen < -4 else None
        if camp_dominant and camp_dominant != camp_gagnant:
            bilan_partie += f" Malgré l'ascendant moyen des {camp_dominant.lower()}, {vainqueur} a fini par gagner."
        else:
            bilan_partie += f" {vainqueur} remporte la partie."
    elif resultat == "1/2-1/2":
        bilan_partie += " La partie s'est terminée par la nulle."
    else:
        evaluation_finale = chances_blanches[-1]
        if evaluation_finale >= 85:
            bilan_partie += f" La position finale favorise nettement les Blancs ({blancs})."
        elif evaluation_finale <= 15:
            bilan_partie += f" La position finale favorise nettement les Noirs ({noirs})."
        else:
            bilan_partie += " La position finale reste équilibrée."

    erreurs_blancs = bilan[chess.WHITE]["Erreurs"] + bilan[chess.WHITE]["Gaffes"]
    erreurs_noirs = bilan[chess.BLACK]["Erreurs"] + bilan[chess.BLACK]["Gaffes"]
    if erreurs_blancs or erreurs_noirs:
        bilan_partie += (f" Erreurs et gaffes : {blancs}, {erreurs_blancs} ; "
                         f"{noirs}, {erreurs_noirs}.")
    else:
        bilan_partie += " Aucune erreur majeure n'a été détectée selon les seuils retenus."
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

    async def evaluer(b):
        if b.is_checkmate():
            return chess.engine.PovScore(chess.engine.MateGiven, not b.turn), []
        if b.is_game_over():
            return chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE), []
        info = await moteur.analyse(b, chess.engine.Limit(time=TEMPS))
        return info["score"], info.get("pv", [])

    bilan = {c: {nom: 0 for nom in TYPES_COUPS} for c in (chess.WHITE, chess.BLACK)}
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
            b.push(coup)
            apres, pv_apres = await evaluer(b)
            perte = chances(score) - chances(apres)
            perte = 0 if meilleur else max(0, perte if blanc else -perte)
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
            nag = {"Imprécisions": 6, "Erreurs": 2, "Gaffes": 4}.get(categorie)
            if nag:
                noeud.nags.add(nag)
                if mieux:
                    noeud.comments.append(f"Il fallait jouer {mieux}.")
            commentaire = None
            if categorie == "Brillants":
                commentaire = (f"Sacrifice brillant : {joue} est le meilleur coup de Stockfish. "
                               f"La suite principale est {ligne_meilleure}.")
            elif categorie in ("Imprécisions", "Erreurs", "Gaffes"):
                commentaire = (f"{categorie} : après {joue}, l'évaluation passe de "
                               f"{texte_eval(score)} à {texte_eval(apres)}.")
                if ligne_meilleure:
                    commentaire += f" La meilleure option était {ligne_meilleure}."
                ligne_refutation = ligne_san(b, pv_apres)
                if ligne_refutation:
                    commentaire += f" Après {joue}, Stockfish trouve {ligne_refutation}."
                    tactique = detail_tactique(b, pv_apres[0]) if pv_apres else ""
                    if tactique:
                        commentaire += f" Sa première réponse {tactique}."
            moments.append(commentaire)
            score, pv = apres, pv_apres
            evaluations.append(score)
            meilleurs.append(pv[0].uci() if pv else None)
    finally:
        await moteur.quit()
    return bilan, evaluations, meilleurs, moments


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
            bilan, evaluations, meilleurs, moments = await analyser(jeu)
        h = jeu.headers
        blancs = h.get("White", "Blancs")
        noirs = h.get("Black", "Noirs")
        elo_blancs = h.get("WhiteElo")
        elo_noirs = h.get("BlackElo")
        nom_blancs = f"{blancs} ({elo_blancs})" if elo_blancs and elo_blancs.isdigit() else blancs
        nom_noirs = f"{noirs} ({elo_noirs})" if elo_noirs and elo_noirs.isdigit() else noirs
        synthese = commentaire_stockfish(evaluations, bilan, blancs, noirs, h.get("Result", "*"))
        url = web_analyse.publier(jeu, bilan, synthese, meilleurs, moments)
        embed = discord.Embed(title="♟️ Analyse de la partie",
                              description=f"**Synthèse Stockfish :** {synthese}")
        for couleur, nom in ((chess.WHITE, "Blancs"), (chess.BLACK, "Noirs")):
            s = bilan[couleur]
            joueur = nom_blancs if couleur else nom_noirs
            embed.add_field(name=f"{nom} — {joueur}"[:256],
                            value="\n".join(f"{type_coup} : {s[type_coup]}" for type_coup in TYPES_COUPS),
                            inline=True)
        embed.set_footer(text=f"Synthèse automatique · Stockfish {TEMPS} s/position · brillant = meilleur coup avec sacrifice")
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


if __name__ == "__main__":
    if not os.getenv("DISCORD_TOKEN"):
        raise SystemExit("DISCORD_TOKEN manquant : vérifie le fichier .env")
    if not shutil.which(MOTEUR):
        raise SystemExit("Stockfish introuvable : vérifie STOCKFISH_PATH dans .env")
    bot.run(os.environ["DISCORD_TOKEN"])
