"""Barre retardée et couleurs par type de coup. À lancer dans le dossier du projet."""
import re, shutil

fichiers = {}
for nom in ("page.html", "bot.py", "web_analyse.py"):
    with open(nom, encoding="utf-8") as f:
        fichiers[nom] = f.read()


def remplacer(nom, motif, nouveau):
    texte, n = re.subn(motif, lambda m: nouveau, fichiers[nom], flags=re.S)
    if n != 1:
        raise SystemExit(f"Rien n'a été modifié. Passage introuvable dans {nom} :\n{motif}")
    fichiers[nom] = texte


def exact(nom, ancien, nouveau):
    remplacer(nom, re.escape(ancien), nouveau)


# La barre suit avec un coup de retard (réelle sur la dernière position)
exact("page.html", '$("blanc").style.height=chances(i)+"%";',
      'const vu=i===P.length-1?i:Math.max(0,i-1);\n  $("blanc").style.height=chances(vu)+"%";')

# Une couleur par type de coup
exact("page.html", '.g{color:#d33}.e{color:#e67300}.i{color:#b59000}',
      '.brillant{color:#0fa3a3}.meilleur{color:#3f9b2f}.excellent{color:#2f7fd0}.bon{color:#8a6fc0}\n'
      '.imprecision{color:#b59000}.erreur{color:#e67300}.gaffe{color:#d33}')
remplacer("page.html", r'const NOMS=\{.*?\};',
          'const CAT={Brillants:["brillant","Brillant"],Meilleurs:["meilleur","Meilleur"],'
          'Excellents:["excellent","Excellent"],Bons:["bon","Bon"],'
          '"Imprécisions":["imprecision","Imprécision"],Erreurs:["erreur","Erreur"],Gaffes:["gaffe","Gaffe"]};')
exact("page.html", 'if(p.categorie)el(note,"span",{},p.categorie+". ");',
      'if(p.categorie)el(note,"strong",{class:CAT[p.categorie][0]},CAT[p.categorie][1]);')
exact("page.html", 'const e=nom==="button"||nom==="span"||nom==="div"?',
      'const e=["button","span","div","strong"].includes(nom)?')
exact("page.html", 'el($("coups"),"button",{},p.san+(p.categorie?" — "+p.categorie:"")).onclick=()=>aller(k+1);',
      'const c=CAT[p.categorie];\n'
      '    el($("coups"),"button",{class:c?c[0]:""},p.san+(c?" · "+c[1]:"")).onclick=()=>aller(k+1);')
remplacer("page.html", r'for\(const \[camp,types\] of Object\.entries\(d\.bilan\)\).*?(?=\n  \}else)',
          'for(const [camp,types] of Object.entries(d.bilan)){\n'
          '      const ligne=el($("bilan"),"div",{},camp+" : ");\n'
          '      for(const [k,v] of Object.entries(types))\n'
          '        if(v>0)el(ligne,"span",{class:CAT[k][0]},v+" "+CAT[k][1].toLowerCase()+"  ");\n'
          '    }')

# La catégorie de chaque coup n'était pas envoyée à la page.
# Les symboles PGN 18 et 22 signifiaient autre chose : on ne garde que les symboles standards.
remplacer("bot.py", r'            nag = \{.*?(?=            commentaire = None\n)',
          '            noeud.categorie = categorie\n'
          '            nag = {"Brillants": 3, "Imprécisions": 6, "Erreurs": 2, "Gaffes": 4}.get(categorie)\n'
          '            if nag:\n'
          '                noeud.nags.add(nag)\n'
          '            if categorie in ("Imprécisions", "Erreurs", "Gaffes") and pv:\n'
          '                noeud.comments.append(f"Il fallait jouer {mieux}.")\n')
exact("web_analyse.py", '        positions.append(p)\n',
      '        p["categorie"] = getattr(noeud, "categorie", None)\n        positions.append(p)\n')

for nom, texte in fichiers.items():
    shutil.copy(nom, nom + ".bak")
    with open(nom, "w", encoding="utf-8") as f:
        f.write(texte)
print("Corrections appliquées. Anciennes versions : fichiers .bak")
