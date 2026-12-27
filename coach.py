"""Coach à règles : n'affirme que ce qui se vérifie sur l'échiquier ou dans les suites de Stockfish."""
import chess

NOMS = {1: "le pion", 2: "le cavalier", 3: "le fou", 4: "la tour", 5: "la dame", 6: "le roi"}
VALEURS = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9, 6: 100}


def materiel(b, camp):
    return sum((1 if p.color == camp else -1) * VALEURS[p.piece_type]
               for p in b.piece_map().values() if p.piece_type != chess.KING)


def gain(b, suite):
    """Matériel gagné par le camp au trait, en suivant la suite jusqu'à la fin des échanges."""
    s, camp, joues = b.copy(stack=False), b.turn, []
    depart = materiel(s, camp)
    for coup in suite[:8]:
        if len(joues) >= 2 and not s.is_capture(coup):
            break
        joues.append(coup)
        s.push(coup)
    return materiel(s, camp) - depart, b.variation_san(joues) if joues else ""


def fourchette(b, coup):
    """Cibles attaquées en même temps par la pièce qui vient de jouer."""
    s = b.copy(stack=False)
    s.push(coup)
    case, camp = coup.to_square, b.turn
    piece = s.piece_at(case)
    if s.is_attacked_by(not camp, case) and not s.is_attacked_by(camp, case):
        return []  # la pièce se fait simplement prendre
    cibles = []
    for c in s.attacks(case):
        p = s.piece_at(c)
        if p and p.color != camp and (p.piece_type == chess.KING
                                      or VALEURS[p.piece_type] > VALEURS[piece.piece_type]
                                      or (p.piece_type != chess.PAWN and not s.is_attacked_by(not camp, c))):
            cibles.append(f"{NOMS[p.piece_type]} en {chess.square_name(c)}")
    return cibles if len(cibles) > 1 else []


def idee(b, coup, suite):
    """Ce que fait un bon coup."""
    s = b.copy(stack=False)
    s.push(coup)
    piece, camp = b.piece_at(coup.from_square), b.turn
    if s.is_checkmate():
        return "il fait échec et mat"
    cibles = fourchette(b, coup)
    if cibles:
        return "il attaque à la fois " + " et ".join(cibles)
    if b.is_capture(coup):
        prise = b.piece_at(coup.to_square)
        nom = NOMS[prise.piece_type] if prise else "le pion"
        if not b.is_attacked_by(not camp, coup.to_square):
            accord = "e" if nom.startswith("la ") else ""
            return f"il prend {nom}, qui n'était pas défendu{accord}"
    g, ligne = gain(b, suite or [coup])
    if g >= 2:
        return f"il gagne du matériel après {ligne}"
    if b.is_castling(coup):
        return "il roque : le roi se met à l'abri et la tour entre en jeu"
    if coup.promotion:
        return "il fait une promotion"
    if (piece.piece_type != chess.PAWN and b.is_attacked_by(not camp, coup.from_square)
            and not s.is_attacked_by(not camp, coup.to_square)):
        return f"il met {NOMS[piece.piece_type]} à l'abri"
    if s.is_check():
        return "il fait échec et oblige l'adversaire à réagir"
    rang = 0 if camp == chess.WHITE else 7
    if piece.piece_type in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(coup.from_square) == rang:
        return f"il développe {NOMS[piece.piece_type]}"
    if piece.piece_type == chess.PAWN and coup.to_square in (chess.D4, chess.E4, chess.D5, chess.E5):
        return "il prend place au centre"
    return ""


def expliquer(b, coup, pv, pv_apres, score_apres, categorie):
    """b : position avant le coup ; pv / pv_apres : suites de Stockfish avant et après."""
    camp = b.turn
    s = b.copy(stack=False)
    s.push(coup)
    if s.is_checkmate():
        return "Échec et mat, bien joué !"
    san, texte = b.san(coup), []
    mauvais = categorie in ("Imprécisions", "Erreurs", "Gaffes")
    mat = score_apres.pov(camp).mate()

    if not mauvais:
        debut = {"Brillants": "Superbe sacrifice", "Meilleurs": "C'est le meilleur coup",
                 "Excellents": "Excellent coup", "Bons": "Bon coup"}[categorie]
        raison = idee(b, coup, [coup] + pv_apres)
        return f"{debut} : {raison}." if raison else f"{debut}."

    if mat is not None and mat < 0 and pv_apres:
        texte.append(f"{san} permet à l'adversaire de forcer le mat en {-mat} : {s.variation_san(pv_apres[:2 * -mat])}.")
    elif pv_apres:
        perte, ligne = gain(s, pv_apres)
        cibles = fourchette(s, pv_apres[0])
        reponse = s.san(pv_apres[0])
        if cibles:
            texte.append(f"{san} permet {reponse}, qui attaque à la fois {' et '.join(cibles)}.")
        elif perte >= 1 and materiel(s, camp) - perte < materiel(b, camp):
            texte.append(f"{san} coûte du matériel : {ligne}.")
        else:
            texte.append(f"{san} laisse l'adversaire prendre l'avantage, par exemple avec {reponse}.")

    if pv and pv[0] != coup:
        mieux = b.san(pv[0])
        raison = idee(b, pv[0], pv)
        texte.append(f"Il valait mieux jouer {mieux} : {raison}." if raison
                     else f"Il valait mieux jouer {mieux}, avec la suite {b.variation_san(pv[:5])}.")
    return " ".join(texte)
