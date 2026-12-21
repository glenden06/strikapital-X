---
name: rapport
description: Rapport mensuel Strikapital X des trades fictifs et reels (statistiques, erreurs repetees, lecons, ajustements proposes). A lancer le 1er du mois ou a la demande, avec un mois optionnel (AAAA-MM).
---

# Rapport mensuel Strikapital X

Procedure complete, sans question bloquante, dans le respect de `CLAUDE.md`. Travaille depuis la racine du projet.

## Etape 1 : quel mois ?

```
python -I scripts/journal.py sante
```
Si un argument `AAAA-MM` t'a ete donne, prends-le. Sinon : si `date_locale` est entre le 1er et le 5 du mois,
le rapport porte sur le **mois precedent** ; sinon sur le mois en cours (rapport intermediaire, dis-le).

## Etape 2 : synchroniser le compte reel (lecture seule)

`get_futures_trade_history` (limit 200) et `get_forex_trade_history` (limit 200), sorties brutes ecrites dans
`journal/reel/tmp_futures.json` et `journal/reel/tmp_forex.json`, puis :
```
python -I scripts/journal.py reel --type futures journal/reel/tmp_futures.json
python -I scripts/journal.py reel --type forex journal/reel/tmp_forex.json
```
Ajoute aussi `get_account_overview` pour le solde actuel.

## Etape 3 : statistiques

```
python -I scripts/rapport.py --mois AAAA-MM
```
Lis le JSON affiche et le fichier `rapports/AAAA-MM.md` genere. Lis aussi `journal/paper_trades.json`
(trades du mois, leurs raisons et modifications) et parcours les briefs du mois dans `journal/briefs/`.

## Etape 4 : analyse et lecons

Ecris `rapports/tmp_lecons.md` (markdown, 25 a 50 lignes, honnete, sans promesse), avec ces sous-titres :

- `### Ce qui a marche` : setups, instruments, conditions de marche ou les trades fictifs ont gagne.
- `### Ce qui n'a pas marche` : pertes, stops trop serres ou trop larges, trades contre tendance, news mal lues.
- `### Erreurs repetees` : patterns qui reviennent (au moins 2 fois) ; sinon dis qu'il n'y en a pas encore.
- `### News vs resultat` : les news anticipees dans les briefs ont-elles eu l'effet prevu ?
- `### Compte reel` : si Glenden a trade, compare ses trades aux scenarios des briefs, sans jugement, factuel.
- `### Ajustements proposes pour le mois prochain` : 3 changements concrets maximum (par exemple un
  parametre de `config/watchlist.json`, un instrument a retirer, une regle d'entree). Tu les PROPOSES,
  tu ne modifies pas la config toi-meme.
- `### Rappel` : une ligne qui rappelle que les resultats passes ne garantissent rien et que l'agent ne passe
  aucun ordre.

Si le mois compte moins de 5 trades fictifs fermes, dis clairement que l'echantillon est trop petit pour
conclure, et concentre-toi sur la qualite des briefs et des scenarios.

## Etape 5 : finaliser

```
python -I scripts/rapport.py --mois AAAA-MM --lecons rapports/tmp_lecons.md
```
Verifie `"lecons_inserees": true`, supprime `rapports/tmp_lecons.md` et les `tmp_*.json`.

## Etape 6 : message final

En francais, 10 lignes maximum : capital fictif debut et fin de mois, nombre de trades, taux de reussite,
profit factor, la lecon principale, les ajustements proposes, et le chemin du rapport.
