---
name: audit
description: Audit hebdomadaire Strikapital X (MoonX Master Strategy V2, section 14) - resultats nets fictifs et reels par strategie, marche, sens et motif de sortie, erreurs, pertes evitables, un seul changement a tester. A lancer le week-end ou a la demande (argument optionnel AAAA-Www).
---

# Audit hebdomadaire

Lance l'agent `auditeur-performance` avec la semaine demandee (par defaut la semaine en cours, donnee par
`python -I scripts/daytrade.py horloge`). Il suit sa procedure et ecrit `rapports/semaine_AAAA-Www.md`.
Verifie ensuite que le fichier existe et passe `python -I scripts/journal.py dates`.
Si Telegram est configure : resume de 6 lignes dans `rapports/tmp_telegram.txt`, controle des dates, puis
`python -I scripts/telegram.py envoyer --fichier rapports/tmp_telegram.txt` et suppression du fichier.
Aucun ordre, aucune regle modifiee : l'audit propose, Glenden decide.
