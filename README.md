# Kapital

**Strikapital X** : agent analyste marches pour Glenden, dans Claude Code. Il lit MoonX (prix, indicateurs, bougies, compte)
et les news sur internet, tient un journal de trades fictifs (paper trading) et produit :

- un **brief quotidien** : `/brief` (ou automatiquement par la tache planifiee « Strikapital X : brief quotidien »).
  Resultat dans `journal/briefs/AAAA-MM-JJ.md` et copie dans `DERNIER_BRIEF.md`.
- un **rapport mensuel** : `/rapport` (ou automatiquement le 1er du mois). Resultat dans `rapports/AAAA-MM.md`.

L'agent **ne passe aucun ordre reel**. Les trades reels, c'est toi qui les passes sur MoonX ; l'agent les
retrouve ensuite dans ton historique et les met dans le rapport.

## Regler le comportement

Modifie `config/watchlist.json` :

- `capital_fictif_usdt` : capital de depart du journal fictif (1000 par defaut).
- `risque_par_trade_pct` : pourcentage du capital risque par trade (1 % par defaut).
- `max_positions_ouvertes`, `rr_minimum`, `frais_aller_retour_pct`.
- `instruments` : mets `"actif": false` pour retirer un instrument, ou ajoute-en un (symbole MoonX).

## Verifier que tout va bien

```powershell
python -I scripts/journal.py sante
```

## Les taches planifiees

Elles tournent quand l'application Claude est ouverte et que le PC est allume. Si l'app etait fermee a
l'heure prevue, la tache part au prochain lancement. Tu peux aussi cliquer « Run now » dans la liste des
taches planifiees de l'app.
