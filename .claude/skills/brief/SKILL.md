---
name: brief
description: Brief quotidien des marches par Strikapital X (news, analyse technique MoonX, decisions de paper trading, synchro du compte reel). A lancer chaque jour, automatiquement ou a la demande.
---

# Brief quotidien Strikapital X

Tu suis cette procedure du debut a la fin, sans poser de question, en respectant les regles de `CLAUDE.md`
(aucun ordre reel, aucun chiffre invente, arithmetique par les scripts). Travaille depuis la racine du projet.
Lance les appels d'outils independants en parallele pour aller vite.

## Organisation en equipe

Trois agents specialises peuvent faire le travail en parallele (`.claude/agents/`) :
- `analyste-technique` : etape 2 et l'evaluation de la strategie (etape 4b) pour tous les instruments actifs ;
- `veilleur-news` : etapes 3 et 3b (news datees, agenda a risque, avis d'analystes) ;
- `stratege` : apres eux, propositions de decisions (etape 5), tailles (etape 5b) et point copy trading (etape 2c).
- `gestionnaire-risque` : apres le stratege, ACCORD ou VETO sur chaque idee (droit de veto du MoonX Master Strategy V2).
Lance les deux premiers en meme temps, puis le stratege avec leurs rapports. Toi, tu gardes la main : tu verifies
leurs chiffres contre les sorties des scripts, tu ouvres ou geres les trades fictifs avec `journal.py`, et tu ecris
le brief. Si un agent echoue, fais son etape toi-meme.

## Etape 1 : etat du journal

```
python -I scripts/journal.py sante
python -I scripts/daytrade.py horloge
```

Retiens `date_locale` et `date_longue` (c'est LA date du brief, ne te fie JAMAIS a ta memoire ; une erreur de jour
fausse toute l'analyse, et `journal.py brief` refuse un jour de la semaine qui ne correspond pas a son numero), `forex_ouvert`, `instruments_actifs`,
`symboles_avec_position`, `equity_fictive_usdt`. Si `brief_du_jour_existe` est vrai, tu refais quand meme le
brief (mise a jour) et tu ecrases le fichier.

## Etape 2 : donnees de marche MoonX (lecture seule)

Pour chaque instrument actif, en parallele :
- `get_technical_indicators` en `1d` et en `4h`.
- Enregistre le dernier prix : `python -I scripts/journal.py prix SYMBOLE <lastPrice du 4h>`.

Pour chaque symbole de `symboles_avec_position` :
- `get_candles` interval `1h` limit `100`.
- Ecris la sortie brute (le JSON complet renvoye par l'outil) dans `journal/prix/bougies/tmp_SYMBOLE.json`
  (heredoc Bash avec quotes simples, ou outil Write), puis :
  `python -I scripts/journal.py bougies SYMBOLE journal/prix/bougies/tmp_SYMBOLE.json`.

Puis une seule fois : `python -I scripts/journal.py mtm`. Note les `fermetures` (stop ou cible touches) et
les `ouverts` avec leur P&L latent : ils vont dans la section 4 du brief.

Si `forex_ouvert` est faux, les instruments forex/CFD (or, argent, indices, EURUSD, petrole) sont fermes :
analyse quand meme les niveaux pour la reouverture, mais n'ouvre aucun trade fictif dessus.

## Etape 2b : traders copiables MoonX (sentiment secondaire)

En parallele : `list_futures_copyable_traders` et `list_forex_copyable_traders`. Ecris les deux sorties brutes dans
`journal/traders/tmp_futures.json` et `journal/traders/tmp_forex.json`, puis :
```
python -I scripts/journal.py traders --type futures journal/traders/tmp_futures.json
python -I scripts/journal.py traders --type forex journal/traders/tmp_forex.json
```
Le script garde les traders credibles (stats coherentes, assez de trades, P&L positif) et liste les anomalies.
MoonX n'expose pas leurs positions ouvertes : tu ne peux donc PAS confirmer une direction avec eux. Tu notes
seulement, dans la section 1 du brief, combien de traders sont credibles et l'etat du classement. Tu ne lances
jamais `start_*_copy` : la copie est un ordre reel, interdit.

## Etape 2c : suivi du copy trading

Apres l'etape 2b : `python -I scripts/strategie.py copie`. Il compare tous les releves de `journal/traders/` et
liste les candidats a surveiller et les ecartes (stats incoherentes, trop peu de releves, P&L en baisse...).
Dans la section 3 du brief, une ligne "Copy trading :" resume les candidats (ou "aucun candidat") et rappelle que
l'agent ne lance jamais de copie : c'est une decision de Glenden, avec les regles de `config/strategie.json`.

## Etape 3 : news (internet)

Lance en parallele des recherches `WebSearch` (mode `standard`), en incluant la date du jour dans la requete :
- `marchés financiers actualité <date>` et `stock market today Fed Nasdaq S&P 500 <date>`
- `bitcoin ethereum crypto news <date>`
- `gold silver price news <date>`
- `EUR/USD dollar ECB news <date>` et `oil prices OPEC news <date>`
- `economic calendar this week CPI NFP FOMC ECB`

Regles : une news n'est retenue que si sa date est lisible et a moins de 3 jours. Si un resultat semble
important mais que sa date est floue, lis la page (agent `web-fetch`) pour la confirmer, sinon jette-la.
Liste les evenements macro programmes dans les 7 prochains jours (heure Paris) : ce sont des fenetres de risque.

## Etape 3b : avis des autres analystes et traders (source secondaire)

Pour chaque marche reel de Glenden (`capital_reel.symboles` : BTC, ETH, SOL, XAUUSD, NAS100, SPX500), lance en
parallele des recherches `WebSearch` (mode `standard`) du type `bitcoin price analysis <date>`,
`gold price forecast <date>`, `Nasdaq S&P 500 technical outlook <date>`, `ethereum solana analysis <date>`.
Retiens au plus 2 avis par marche, uniquement s'ils sont dates de moins de 3 jours, avec : source, date,
direction (haussier / baissier / neutre) et niveaux cites. Pas de date lisible = avis jete.
Ajoute l'etat du classement MoonX (traders credibles de l'etape 2b) : MoonX ne montre pas leurs positions, donc
ils ne donnent jamais de direction.
Ces avis servent a mesurer l'accord ou le desaccord avec ton analyse. Ils ne declenchent JAMAIS un scenario ou
un trade a eux seuls, et tu ne recopies jamais un niveau d'un tiers sans le verifier sur les donnees MoonX.

## Etape 4 : analyse par instrument

Pour chaque instrument, en 3 a 6 lignes : tendance 1d et 4h (prix vs EMA 50/200), momentum (RSI, MACD),
volatilite (ATR en % du prix), niveaux cles (Bollinger, plus hauts/bas recents), impact des news,
puis **biais** (haussier / baissier / neutre) et **conviction** (faible / moyenne / forte).

## Etape 4b : verdict de la strategie (swing "Cassure 20 jours dans la tendance")

Strategie testee le 23/12 (`config/strategie.json`), la meme que l'app et le brief de Londres. Pour chaque instrument actif :
`get_technical_indicators` en `1d` et `get_candles` interval `1d` limit `30`, sorties brutes dans
`journal/strategie/tmp_SYMBOLE_1d.json` et `journal/strategie/tmp_SYMBOLE_b1d.json`, puis :
`python -I scripts/strategie.py evaluer SYMBOLE journal/strategie/tmp_SYMBOLE_1d.json journal/strategie/tmp_SYMBOLE_b1d.json`.
Le verdict (setup valide, a surveiller, pas de setup, donnee indisponible), le niveau de cassure et les notes vont dans
l'analyse de l'instrument (section 2). Un trade fictif swing ne s'ouvre que sur un "setup valide", avec le plan du script
(stop loss 1,5 ATR 1d, take profit 4,5 ATR 1d = 3R), apres les filtres news et le veto du gestionnaire-risque.
`journal.py ouvrir` refuse une 2e position dans un meme groupe correle : refus final.

## Etape 5 : decisions du journal fictif

Ouvre un trade fictif swing seulement sur un "setup valide" de `strategie.py evaluer`, hors fenetre news, avec l'ACCORD
de l'agent `gestionnaire-risque`. Zero trade est une decision normale et frequente (1 a 2 cassures par mois).

```
python -I scripts/journal.py ouvrir --symbole BTC --sens short --entree E --stop S --cible C --horizon "jusqu'a sortie du canal" --raison "cassure du plus bas des 20 jours dans la tendance baissiere"
```

Gestion des positions fictives swing : `python -I scripts/strategie.py sortie SYMBOLE --sens ... journal/strategie/tmp_SYMBOLE_b1d.json`
pour chaque position ouverte ; si `sortir` est vrai : `journal.py fermer ID --prix <dernier prix MoonX> --raison "..."`.
Pas de stop loss au prix d'entree a +1R (le test du 23/12 montre que ca coupe les gagnants).
Un `{"erreur": ...}` renvoye par le script est une decision finale : tu la notes, tu ne la contournes pas.

## Etape 5b : tailles pour le capital reel de Glenden (calcul seulement)

Glenden trade lui-meme un petit capital reel (`capital_reel` dans la config : 100 EUR, 1 % de risque par trade,
marches crypto, or et indices). Il debute en reel (experience en fictif seulement).
Pour chaque scenario de la section 3 qui porte sur un symbole de `capital_reel.symboles` :
```
python -I scripts/journal.py taille --symbole BTC --sens short --entree 47600 --stop 49800 --cible 42000
```
La sortie donne aussi les trois take profit du Master V2 (TP1 1,5R 40 %, TP2 3R 30 %, TP3 4,5R 30 %) : reporte-les.
Chaque idee reelle passe d'abord par le veto de l'agent `gestionnaire-risque` (refus final).
Ces scenarios vont dans le bloc "Idees pour tes 100 EUR" de la section 3 (voir modele), tries du plus solide au
moins solide. Chaque idee indique : ce que dit ton analyse (biais, conviction, alignement 1d/4h), ce que disent
les autres analystes (accord / desaccord / donnee indisponible, avec source et date), et le verdict :
"a surveiller" (conditions pas encore reunies) ou "conditions reunies" (memes criteres que pour un trade
fictif : 1d et 4h alignes, ratio >= 1.5, stop >= 1 ATR 4h, pas d'evenement majeur dans les 12 h, marche ouvert).
Si aucune idee ne remplit les criteres, ecris-le franchement : "aucune idee solide aujourd'hui" est une reponse valable.
Reporte dans chaque idee : risque max, quantite, notionnel, levier minimum, perte si stop loss, gain si take profit,
et les avertissements. Un `{"erreur": ...}` (ratio trop faible, symbole hors marches reels, pause) se note tel quel.
Explique l'ordre pas a pas (type d'ordre, ou poser le stop loss et le take profit), sans jamais le passer toi-meme.
Respecte la section "Vocabulaire" de `CLAUDE.md` : mots simples, chaque abreviation expliquee.

## Etape 6 : compte MoonX reel (lecture seule)

En parallele : `get_account_overview`, `list_futures_positions`, `list_forex_positions`, `list_futures_tp_sl_orders`,
`get_futures_trade_history` (limit 50), `get_forex_trade_history` (limit 50).
Ecris les deux historiques bruts dans `journal/reel/tmp_futures.json` et `journal/reel/tmp_forex.json`, puis :
```
python -I scripts/journal.py reel --type futures journal/reel/tmp_futures.json
python -I scripts/journal.py reel --type forex journal/reel/tmp_forex.json
```
Si un historique est vide (`[]`), ecris quand meme `[]` dans le fichier et lance la commande.
Ecris aussi les sorties brutes de `get_account_overview`, `list_futures_positions` et `list_forex_positions`
dans `journal/reel/tmp_overview.json`, `tmp_pos_futures.json`, `tmp_pos_forex.json`, et celle de
`list_futures_tp_sl_orders` dans `tmp_tpsl.json`, puis :
`python -I scripts/journal.py compte --overview journal/reel/tmp_overview.json --futures journal/reel/tmp_pos_futures.json --forex journal/reel/tmp_pos_forex.json --tpsl journal/reel/tmp_tpsl.json`
Puis `python -I scripts/journal.py garde-fou` : si `pause_obligatoire` est vrai, la section 5 du brief l'ecrit
en premiere ligne et la section 3 ne propose aucun scenario reel.
Puis `python -I scripts/journal.py risque` (plan de risque du capital reel) : le feu (vert / orange / rouge) et ses
alertes vont en tete de la section 5. Si `nouveau_trade_autorise` est faux, la section 3 ne propose aucun nouveau
trade reel et dit pourquoi (alerte du script, ou position deja ouverte).
Dans le brief : solde, positions reelles ouvertes et un commentaire de risque (levier, marge, perte si stop loss).
Jamais d'action, jamais de suggestion de depot.

## Etape 7 : ecrire le brief et les signaux

Fichier `journal/briefs/<date_locale>.md`, avec EXACTEMENT ces titres de section (sans accents, le script
les verifie) :

```
# Brief Strikapital X du <date_locale> (<jour_semaine>, <heure_locale> Paris)

**En une phrase :** ...

## 1. Contexte et news
- ... (chaque news avec sa date et sa source)
- Agenda a risque (7 jours) : ...

## 2. Analyse par instrument
### BTC ... (un bloc par instrument : tendance, momentum, niveaux, biais, conviction)

## 3. Decisions du jour
- Idees pour tes 100 EUR (decision et execution par Glenden, jamais par l'agent) :
  - <MARCHE> <sens> | verdict : conditions reunies / a surveiller
    - Mon analyse : ... | Autres analystes : ... (source, date) | Traders MoonX : pas de direction visible
    - Entree ... | Stop loss ... | Take profit ... | Pour tes 100 EUR : quantite ..., perte si stop loss ..., gain si take profit ...
    - L'ordre pas a pas : ...
- Nouveaux trades fictifs : ... (ou "aucun, parce que ...")
- Positions fictives gerees : ...
- Scenarios a surveiller pour Glenden (niveaux d'entree, d'invalidation et d'objectif, pour decision humaine) : ...
  (pour chaque scenario crypto / or / indices : ligne "Pour tes 100 EUR :" issue de `journal.py taille`)

## 4. Journal fictif
- Equity fictive : X USDT (capital de depart Y) | positions ouvertes : N
- Fermetures du jour (stop loss / take profit) : ...
- Positions ouvertes : tableau marche / sens / prix d'entree / stop loss / take profit / gain ou perte en cours

## 5. Compte MoonX reel
- Plan de risque : feu vert / orange / rouge, alertes, nouveau trade autorise ou non (sortie de `journal.py risque`)
- Solde unifie : ... | positions ouvertes : ...
- Garde-fou 24 h : P&L reel des 24 dernieres heures / seuil de pause / fin de pause (sortie de `journal.py garde-fou`)
- Commentaire de risque : ...

_AUCUN ORDRE REEL n'a ete passe par l'agent. Ce brief est une analyse, pas un conseil en investissement._
```

Puis `journal/signaux/<date_locale>.json` : liste d'objets `{"symbole", "biais", "conviction", "prix",
"niveaux": {"support", "resistance", "invalidation"}, "action_fictive": "ouvert long|ouvert short|aucune|gere"}`.

Valide : `python -I scripts/journal.py brief` (corrige et relance jusqu'a `"ok": true`).
Supprime tous les fichiers `tmp_*.json` (journal/prix/bougies, journal/reel, journal/traders, journal/strategie).

## Etape 7a : dashboard local

`python -I scripts/dashboard.py` (apres la validation du brief) : regenere `dashboard/index.html`, page locale
en lecture seule. Une erreur ici se note dans le message final sans bloquer le reste.

## Etape 7a bis : app mobile (ne rien publier)

L'app mobile (artefact claude.ai, slug dans `config/mobile.json`) n'est plus generee par `scripts/mobile.py` :
- sa page `index.html` de reference est `dashboard/mobile/en_ligne/index.html` (onglet Trading calcule en direct
  avec MoonX, analyse de capture, agenda du jour par recherche web) ;
- ses donnees du jour (`data.js`) sont ecrites par le brief cloud "Brief Strikapital X (session de Londres)".
Ne republie JAMAIS la page depuis `scripts/mobile.py` : l'ancien modele effacerait l'onglet Trading et les donnees du jour.

## Etape 7b : envoi Telegram

```
python -I scripts/telegram.py brief
```
Envoie a Glenden le resume du brief du jour (phrase, decisions, agenda, journal fictif, compte reel).
Le script lit la section 3 du brief : garde exactement les lignes `Entree ... | Stop loss ... | Take profit ...` et
`perte si stop loss ..., gain si take profit ...` du modele, sinon il envoie la section complete sans mise en forme.
`python -I scripts/telegram.py brief --apercu` affiche le message sans l'envoyer.
Puis `python -I scripts/telegram.py dashboard --mobile` (apres l'etape 7a bis) : envoie l'app mobile regeneree en piece jointe, avec le lien de la page claude.ai (consultation
sur telephone).
Si la sortie est `{"erreur": ...}` (Telegram non configure, chat_id absent, reseau), tu reessaies une fois,
puis tu notes "Telegram : non envoye (raison)" dans le message final et tu continues.

## Etape 7c : les news du jour en images sur Telegram

Avec les news retenues a l'etape des news (au plus 5, les plus utiles pour les marches suivis, datees de moins de 3 jours) :
1. Pour chaque news, ouvre l'article avec WebFetch et demande l'URL de son image principale (balise `og:image`
   ou `twitter:image`). Garde-la seulement si c'est une URL `https://` lue sur la page ; sinon laisse `"image": ""`
   (Telegram affichera alors l'apercu de l'article avec sa propre image). N'invente jamais une URL d'image.
2. Ecris `journal/news/<date>.json` :
   `{"date": "AAAA-MM-JJ", "news": [{"titre": "...", "resume": "2 phrases simples", "impact": "ce que ca peut changer
   pour tes marches, une phrase", "source": "nom du site", "date": "AAAA-MM-JJ", "lien": "https://...", "image": "https://... ou vide",
   "categorie": "crypto|indices|or|petrole|forex|banques centrales|geopolitique", "marches": ["BTC", ...]}]}`.
   Titre et resume en francais simple (vocabulaire de CLAUDE.md), sans prix invente.
3. `python -I scripts/telegram.py news --fichier journal/news/<date>.json` : le script jette les news de plus de 3 jours ou
   sans lien https, envoie un titre puis une photo par news avec sa legende (emoji de categorie, resume, impact, marches,
   source, date, lien). `--apercu` affiche sans envoyer. Erreur : reessaie une fois puis note-la.
Tu n'envoies rien d'autre sur Telegram que ce resume, les news et le dashboard.

## Etape 8 : message final

En francais, 10 a 15 lignes maximum : la phrase du jour, les idees pour les 100 EUR (avec leur verdict), les decisions fictives prises, l'equity fictive,
les 2 ou 3 niveaux a surveiller, les fenetres de risque, et le chemin du brief. Rien d'autre.
