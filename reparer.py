"""Corrige bot.py, web_analyse.py et page.html. À lancer dans le dossier du projet."""
import shutil

C = {}  # fichier -> [(ancien, nouveau)]

# 1. Bloquant : les scores Stockfish ne sont pas convertibles en JSON
C["web_analyse.py"] = [(
    '        if evaluations and index < len(evaluations):\n            p["evaluation"] = evaluations[index]\n', '')]

# 2. Accords : « le dame », « le tour »
C["bot.py"] = [
    ('def plan_du_coup(board, coup):',
     'def avec_article(type_piece):\n'
     '    article = "la " if type_piece in (chess.ROOK, chess.QUEEN) else "le "\n'
     '    return article + nom_piece(type_piece)\n\n\n'
     'def plan_du_coup(board, coup):'),
    ('return f"prendre le {nom_piece(piece.piece_type)} adverse"',
     'return f"prendre {avec_article(piece.piece_type)} adverse"'),
    ('return f"développer le {nom_piece(piece.piece_type)} et améliorer sa participation au jeu"',
     'return f"développer {avec_article(piece.piece_type)} et améliorer sa participation au jeu"'),
    ('return f"placer le {nom_piece(piece.piece_type)} sur une case centrale où il pourra agir davantage"',
     'return f"placer {avec_article(piece.piece_type)} sur une case centrale pour gagner en activité"'),
    ('return f"améliorer la position du {nom_piece(piece.piece_type)} sans engager une tactique non vérifiée"',
     'return f"trouver une meilleure case pour {avec_article(piece.piece_type)}"'),
    # un retour sur la première rangée n'est pas un développement
    ('if rang_source == rang_initial:',
     'if rang_source == rang_initial and chess.square_rank(coup.to_square) != rang_initial:'),
    ('return "appliquer la règle de prise en passant et éviter qu\'un pion adverse passe"',
     'return "prendre le pion adverse en passant"'),
    # phrase complète pour les coups brillants
    ('                commentaire = plan_coup_stockfish(position_avant, coup)\n',
     '                commentaire = plan_coup_stockfish(position_avant, coup)\n'
     '                if categorie == "Brillants":\n'
     '                    commentaire = f"Superbe sacrifice. L\'idée : {commentaire}."\n'),
]

C["page.html"] = [
    # 3. Animation : elle ne se lançait pas, et la pièce passait sous les cases
    ('additive:"sum",fill:"freeze"});', 'additive:"sum",fill:"freeze",begin:"indefinite"});'),
    ('  const u=recommander&&P[i].meilleur_uci;',
     '  svg.append(...svg.querySelectorAll("text"));\n'
     '  svg.querySelectorAll("animateTransform").forEach(a=>a.beginElement());\n'
     '  const u=recommander&&P[i].meilleur_uci;'),
    # 4. La tour ne doit bouger que lors d'un roque
    ('if(origine[0]==="e"&&(destination[0]==="c"||destination[0]==="g")&&origine[1]===destination[1]){',
     'if(P[avance?i:positionDessinee].san.startsWith("O-O")){'),
    # 5. Le titre au-dessus du commentaire restait vide
    ('  const note=$("note");note.replaceChildren();',
     '  const avant=i?P[i-1].fen.split(" "):null;\n'
     '  $("eval").textContent=avant?avant[5]+(avant[1]==="w"?". ":"... ")+p.san:"Position de départ";\n'
     '  const note=$("note");note.replaceChildren();'),
]

nouveaux = {}
for fichier, paires in C.items():
    with open(fichier, encoding="utf-8") as f:
        texte = f.read()
    for ancien, nouveau in paires:
        if texte.count(ancien) != 1:
            raise SystemExit(f"Rien n'a été modifié. Passage introuvable dans {fichier} :\n{ancien}")
        texte = texte.replace(ancien, nouveau)
    nouveaux[fichier] = texte

for fichier, texte in nouveaux.items():
    shutil.copy(fichier, fichier + ".bak")
    with open(fichier, "w", encoding="utf-8") as f:
        f.write(texte)
print("Corrections appliquées. Anciennes versions : fichiers .bak")
