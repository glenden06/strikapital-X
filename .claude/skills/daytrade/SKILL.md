---
name: daytrade
description: Day trading Strikapital X selon le MoonX Master Strategy V2, avec l'equipe d'agents (analyste technique, veilleur news, stratege, gestionnaire de risque avec veto) - argument "preparation" (matin : agenda du jour et sens de chaque marche), "scan" (pendant les sessions : verdicts 4h/1h/15 min, gestion, entrees fictives, alerte Telegram) ou "cloture" (soir : fermeture des positions intraday et bilan du jour). Aucun ordre reel.
---

# Day trading Strikapital X

Argument : `preparation`, `scan` ou `cloture`. Sans argument : `preparation` avant 9 h, `cloture` apres 21 h 45,
`scan` entre les deux. Procedure complete, sans question bloquante, dans le respect de `CLAUDE.md` :
aucun ordre reel, aucun chiffre invente, toute arithmetique par les scripts, un refus de script est final.

## Regle des dates (la plus importante)

Toujours commencer par :
```
python -I scripts/daytrade.py horloge
```
`date`, `jour`, `date_longue` et `heure_paris` sont les SEULES dates et heures que tu ecris. Jamais de memoire,
jamais celles d'un article. Chaque fichier du jour porte cette date dans son nom. Les scripts refusent les donnees
MoonX trop anciennes et l'agenda d'un autre jour : ne contourne jamais ces refus. Avant tout envoi Telegram,
le texte passe par `python -I scripts/journal.py dates FICHIER` et ne part que si `"ok": true`.

Le journal du jour est `journal/intraday/<date>.md`. Il commence par la ligne
`# Day trading Strikapital X du <date> (<jour>, <heure_paris> Paris)` puis chaque passage y ajoute une section
`## <heure_paris> <mode>`.

## Sessions (heure de Paris, config/daytrade.json)

- **Europe** (Paris et Londres ouvrent ensemble) : 9 h 15 - 12 h ; CAC 40 (FRA40), FTSE 100 (UK100), or, crypto (11 dont 8 altcoins), Forex (8 paires, des 9 h).
- **US** : 15 h 45 - 19 h (or : 18 h) ; NAS100, SPX500, or, crypto, Forex (14 h 30 - 18 h). Le script avance le debut d'une heure les semaines de mars
  et d'automne ou les Etats-Unis et l'Europe n'ont pas le meme decalage : suis toujours `horloge`.
- Limites du jour communes aux deux sessions. Une seule position parmi les quatre indices.
- `fictif_seulement` (SOL, altcoins, FRA40, UK100, Forex) : trades fictifs permis, JAMAIS d'idee pour le capital reel (`journal.py taille` les refuse).
- Dans le journal et sur Telegram, nomme la session (Europe ou US) de chaque scan (`sessions_en_cours` dans `horloge`).

## Mode preparation (vers 8 h 45)

1. Les verdicts de ce mode servent au plan du jour ; ils seront refaits a chaque scan. Lance EN MEME TEMPS l'agent `veilleur-news` (mode daytrade : agenda du jour enregistre avec `daytrade.py agenda`,
   news des 24 dernieres heures) et l'agent `analyste-technique` (mode daytrade, sa liste de
   preparation, ceux dont la session n'est pas "pas de session").
2. Verifie : `python -I scripts/daytrade.py agenda` doit renvoyer `"ok": true` avec la date du jour. Sinon fais
   l'etape du veilleur toi-meme.
3. Ecris le journal du jour (cree le fichier) :
   - le sens du jour par marche (verdict et sens du script ; "pas de tendance" = marche ignore aujourd'hui) ;
   - les niveaux du plan du script pour les marches "setup valide" ou "a surveiller" ;
   - l'agenda et les fenetres sans entree (30 min avant / apres chaque evenement majeur) ;
   - les sessions du jour (heure de Paris) depuis `horloge`.
4. Aucune entree fictive dans ce mode : la premiere session (Europe) ouvre a 9 h (Forex) ou 9 h 15 (le reste).
5. `python -I scripts/journal.py dates journal/intraday/<date>.md` doit renvoyer `"ok": true` (corrige sinon).
6. Telegram : ecris un resume TRES court (6 lignes max, pas de detail d'indicateur) dans `journal/intraday/tmp_telegram.txt` :
   un titre `# ⚡ Day trading <jour> <JJ/MM>`, une ligne par marche a jouer (`- 📉 BTC : vente (short)`, au plus 3, emojis de CLAUDE.md), une ligne
   heures a eviter, puis "Aucun ordre passe par l'agent." Rien a jouer : une seule ligne "Rien a jouer aujourd'hui" et pourquoi. Controle-le avec
   `journal.py dates`, puis `python -I scripts/telegram.py envoyer --fichier journal/intraday/tmp_telegram.txt`,
   puis supprime le fichier. Erreur Telegram : reessaie une fois, puis note-la et continue.

## Mode scan (pendant les sessions)

1. `python -I scripts/daytrade.py horloge` : liste les symboles dont la session est "session ouverte". Si aucun,
   et aucune position fictive intraday ouverte : ecris une ligne "aucune session ouverte" dans le journal du jour
   et arrete-toi.
2. Si `agenda_du_jour` est faux : lance d'abord l'agent `veilleur-news` (mode daytrade).
3. Agent `analyste-technique` (mode daytrade) sur les symboles en session ET ceux d'une position fictive ouverte.
   Il commence par le tri rapide (`daytrade.py tri`) et n'analyse en entier que les marches de `a_analyser` (6 au plus).
   Il enregistre les prix et les bougies 15 min des positions ouvertes.
4. `python -I scripts/journal.py mtm` : ferme les positions fictives dont le stop loss ou le take profit a ete touche.
   Puis plan de risque du capital reel (lecture seule) : `get_account_overview`, `list_futures_positions`,
   `list_forex_positions`, `list_futures_tp_sl_orders`, sorties brutes dans `journal/reel/tmp_overview.json`,
   `tmp_pos_futures.json`, `tmp_pos_forex.json`, `tmp_tpsl.json`, puis
   `python -I scripts/journal.py compte --overview journal/reel/tmp_overview.json --futures journal/reel/tmp_pos_futures.json --forex journal/reel/tmp_pos_forex.json --tpsl journal/reel/tmp_tpsl.json`
   et `python -I scripts/journal.py risque`. Supprime ensuite ces fichiers `tmp_*`.
5. Agent `stratege` (mode daytrade) avec le rapport de l'analyste (scores sur 100, confirmations 5 min), l'agenda et la
   sortie de `journal.py risque`.
5 bis. Agent `gestionnaire-risque` avec les idees du stratege : ACCORD ou VETO pour chacune (droit de veto du
   MoonX Master Strategy V2). Une idee sans ACCORD n'est ni ouverte en fictif, ni proposee a Glenden.
6. Execute toi-meme dans le journal fictif ce que le stratege propose, commande par commande :
   - gestion d'abord (`journal.py modifier` pour le stop loss a +1R quand +2R est atteint, `journal.py fermer` si la
     raison du trade n'est plus vraie) ;
   - puis entrees, seulement avec l'ACCORD du gestionnaire de risque : `python -I scripts/journal.py ouvrir --type intraday ...`
     avec le plan du script tel quel (take profit = TP2, 3R).
     Le script refuse hors session, sans agenda, en fenetre news, journee arretee, stop loss trop serre : refus final.
7. Ajoute au journal du jour la section `## <heure_paris> scan` : marches ecartes par le tri (une ligne par raison), verdicts par marche, entrees fictives ouvertes ou
   refusees (avec la raison du script), gestion faite, plan de risque (feu et alertes de `journal.py risque`),
   idees pour le capital reel avec la sortie de `journal.py taille` (aucune idee reelle si `nouveau_trade_autorise` est faux).
8. Telegram SEULEMENT s'il y a du nouveau (entree fictive ouverte, setup valide, position fermee, stop loss deplace,
   feu du plan de risque passe a orange ou rouge depuis le passage precedent ; le message commence alors par ce feu) :
   message court dans `journal/intraday/tmp_telegram.txt` avec pour chaque setup : marche, achat (long) ou vente
   (short), score sur 100, prix d'entree, stop loss, les trois take profit (TP1 40 %, TP2 30 %, TP3 30 %), et pour le
   capital reel la quantite, la perte si stop loss et le gain si les trois take profit sont touches (`journal.py taille --score N`). Termine par "Decision et ordre : toi seul, dans MoonX. Aucun ordre passe par l'agent."
   Controle `journal.py dates`, envoi `telegram.py envoyer --fichier`, suppression du fichier. Rien de nouveau :
   aucun message.

## Mode cloture (21 h 45)

1. `python -I scripts/daytrade.py horloge` puis `python -I scripts/daytrade.py jour`.
2. Pour chaque position fictive intraday ouverte : `get_price` MoonX puis `python -I scripts/journal.py prix SYMBOLE P`.
3. `python -I scripts/daytrade.py cloture` (refuse si un prix a plus de 30 min : rafraichis et relance).
4. Compte reel (lecture seule) : `get_futures_trade_history` et `get_forex_trade_history` (limit 50), sorties
   brutes dans `journal/reel/tmp_futures.json` et `tmp_forex.json`, puis `journal.py reel --type futures ...` et
   `--type forex ...`, puis `python -I scripts/journal.py garde-fou`.
5. Ajoute au journal du jour la section `## <heure_paris> cloture` : trades fictifs du jour (marche, sens, entree,
   sortie, motif, R), R cumule, P&L fictif, ce qui a marche, ce qui n'a pas marche (2 phrases chacun), trades reels
   du jour s'il y en a, et l'etat du garde-fou.
6. `journal.py dates` sur le journal du jour, puis Telegram : bilan en 8 lignes max (meme controle et envoi).
7. Supprime tous les fichiers `tmp_*` de `journal/intraday`, `journal/prix/bougies` et `journal/reel`.

## Message final (tous les modes)

5 a 10 lignes en francais : date et heure (depuis `horloge`), mode, verdicts cles, entrees ou refus, gestion,
R du jour, Telegram envoye ou non. Respecte la section "Vocabulaire" de `CLAUDE.md`.
