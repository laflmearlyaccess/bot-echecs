import asyncio, io, math, os, shutil

import aiohttp
from aiohttp import web
import chess, chess.engine, chess.pgn
import discord
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()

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

    bilan = {c: {"??": 0, "?": 0, "?!": 0} for c in (chess.WHITE, chess.BLACK)}
    moments = []
    try:
        b = jeu.board()
        score, pv = await evaluer(b)
        for noeud in jeu.mainline():
            blanc, coup = b.turn, noeud.move
            num = f"{b.fullmove_number}{'.' if blanc else '...'}"
            joue = b.san(coup)
            mieux = b.san(pv[0]) if pv else None
            meilleur = bool(pv) and pv[0] == coup
            b.push(coup)
            apres, pv_apres = await evaluer(b)
            perte = chances(score) - chances(apres)
            perte = 0 if meilleur else max(0, perte if blanc else -perte)
            noeud.comments = [texte_eval(apres)]
            for seuil, sym, nag in ((20, "??", 4), (10, "?", 2), (5, "?!", 6)):
                if perte >= seuil:
                    bilan[blanc][sym] += 1
                    noeud.nags.add(nag)
                    if mieux:
                        noeud.comments.append(f"Il fallait jouer {mieux}.")
                        moments.append((perte, b.ply(), f"**{num} {joue}{sym}** → {mieux} "
                                        f"({texte_eval(score)} puis {texte_eval(apres)})"))
                    break
            score, pv = apres, pv_apres
    finally:
        await moteur.quit()
    pires = sorted(sorted(moments, reverse=True)[:8], key=lambda m: m[1])
    return bilan, [m[2] for m in pires]


async def importer_lichess(pgn):
    """Envoie la partie sur Lichess et renvoie le lien, ou None en cas d'échec."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post("https://lichess.org/api/import", data={"pgn": pgn},
                                    headers={"Accept": "application/json"}) as r:
                if r.status != 200:
                    print("Lichess a répondu", r.status)
                    return None
                url = (await r.json()).get("url", "")
                return url if url.startswith("https://lichess.org/") else None
    except Exception as e:
        print("Erreur Lichess :", repr(e))
        return None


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
            bilan, pires = await analyser(jeu)
        url = await importer_lichess(str(jeu))
        h = jeu.headers
        embed = discord.Embed(
            title=f"{h.get('White', '?')} - {h.get('Black', '?')} ({h.get('Result', '*')})"[:256],
            description="\n".join(pires) or "Aucune erreur notable détectée.")
        for couleur, nom in ((chess.WHITE, "Blancs"), (chess.BLACK, "Noirs")):
            s = bilan[couleur]
            embed.add_field(name=nom, value=f"Gaffes : {s['??']}\nErreurs : {s['?']}\nImprécisions : {s['?!']}")
        embed.set_footer(text=f"Stockfish, {TEMPS} s par position")
        fichier = discord.File(io.BytesIO(str(jeu).encode()), filename="analyse.pgn")
        options = {}
        if url:
            options["view"] = discord.ui.View().add_item(
                discord.ui.Button(label="Voir l'analyse", emoji="♟️", url=url))
        else:
            embed.description += "\n\n*Lien Lichess indisponible, voici le PGN annoté.*"
        await interaction.followup.send(embed=embed, file=fichier, ephemeral=True, **options)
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
        if os.getenv("PORT"):  # hébergeur web (Render) : page de vie pour UptimeRobot
            async def vie(requete):
                return web.Response(text="ok")

            app = web.Application()
            app.router.add_get("/", vie)
            runner = web.AppRunner(app)
            await runner.setup()
            await web.TCPSite(runner, "0.0.0.0", int(os.environ["PORT"])).start()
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
