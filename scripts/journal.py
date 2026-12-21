# -*- coding: utf-8 -*-
"""
Journal de trading fictif (paper trading) de Strikapital X.

Toute la partie deterministe (dates, tailles, P&L, stops touches) est faite ici,
jamais de tete par l'agent. Zero dependance externe : Python 3.10+ standard.

Usage :
  python scripts/journal.py sante
  python scripts/journal.py prix SYMBOLE PRIX
  python scripts/journal.py bougies SYMBOLE FICHIER_JSON
  python scripts/journal.py mtm
  python scripts/journal.py ouvrir --symbole BTC --sens long --entree 45100 --stop 43000 --cible 49000 --raison "..." [--horizon "2-5 jours"] [--type intraday]
  python scripts/journal.py modifier ID [--stop X] [--cible Y] --raison "..."
  python scripts/journal.py fermer ID --prix X --raison "..."
  python scripts/journal.py reel --type futures|forex FICHIER_JSON
  python scripts/journal.py traders --type futures|forex FICHIER_JSON
  python scripts/journal.py compte --overview F1 --futures F2 --forex F3
  python scripts/journal.py taille --symbole BTC --sens short --entree 47600 --stop 49800 [--cible 42000]
  python scripts/journal.py garde-fou
  python scripts/journal.py resume
  python scripts/journal.py brief [--date AAAA-MM-JJ]
  python scripts/journal.py dates FICHIER.md [--date AAAA-MM-JJ]   # controle des jours et des dates d'un texte
"""
import argparse
import json
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Dans le cloud (Linux, horloge en UTC), on force l'heure de Paris. Sur le PC Windows, rien ne change.
import os as _os, time as _time
if _os.name != "nt" and not _os.environ.get("TZ"):
    _os.environ["TZ"] = "Europe/Paris"
    _time.tzset()

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "watchlist.json"
JOURNAL = ROOT / "journal"
TRADES = JOURNAL / "paper_trades.json"
LATEST = JOURNAL / "prix" / "latest.json"
BOUGIES = JOURNAL / "prix" / "bougies"
REEL = JOURNAL / "reel" / "trades.json"
BRIEFS = JOURNAL / "briefs"
SIGNAUX = JOURNAL / "signaux"
TRADERS = JOURNAL / "traders"
DERNIER_BRIEF = ROOT / "DERNIER_BRIEF.md"

SECTIONS_BRIEF = [
    "## 1. Contexte et news",
    "## 2. Analyse par instrument",
    "## 3. Decisions du jour",
    "## 4. Journal fictif",
    "## 5. Compte MoonX reel",
]


# ---------------------------------------------------------------- utilitaires
def now_utc():
    return datetime.now(timezone.utc)


def now_local():
    return datetime.now().astimezone()


def iso(dt):
    return dt.replace(microsecond=0).isoformat()


def parse_iso(s):
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def load_json(path, default):
    if not path.exists():
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        die(f"JSON invalide dans {path}: {e}")


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def out(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def die(msg, code=2):
    print(json.dumps({"erreur": msg}, ensure_ascii=False))
    sys.exit(code)


def config():
    cfg = load_json(CONFIG, None)
    if cfg is None:
        die(f"Config absente: {CONFIG}")
    return cfg


def instrument(cfg, symbole):
    for i in cfg["instruments"]:
        if i["symbole"].upper() == symbole.upper():
            return i
    return None


def forex_ouvert(dt_utc):
    """Forex/CFD : ferme du vendredi 22h UTC au dimanche 22h UTC (approximation)."""
    wd = dt_utc.weekday()  # lundi=0 ... dimanche=6
    if wd == 5:
        return False
    if wd == 4 and dt_utc.hour >= 22:
        return False
    if wd == 6 and dt_utc.hour < 22:
        return False
    return True


def trades_load():
    data = load_json(TRADES, [])
    if not isinstance(data, list):
        die("paper_trades.json doit contenir une liste")
    return data


def trades_save(data):
    save_json(TRADES, data)


def ouverts(trades):
    return [t for t in trades if t["statut"] == "ouvert"]


def equity(cfg, trades):
    realise = sum(t.get("pnl_usdt", 0.0) for t in trades if t["statut"] == "ferme")
    return round(cfg["capital_fictif_usdt"] + realise, 2)


def pnl_brut(t, prix):
    direction = 1 if t["sens"] == "long" else -1
    return t["notionnel_usdt"] * (prix - t["entree"]) / t["entree"] * direction


def cloturer(t, prix, motif, quand=None):
    cfg = config()
    frais = t["notionnel_usdt"] * cfg["frais_aller_retour_pct"] / 100.0
    brut = pnl_brut(t, prix)
    t["statut"] = "ferme"
    t["ferme_le"] = iso(quand or now_utc())
    t["prix_sortie"] = prix
    t["motif_sortie"] = motif
    t["frais_usdt"] = round(frais, 4)
    t["pnl_usdt"] = round(brut - frais, 2)
    t["pnl_pct_capital"] = round(t["pnl_usdt"] / cfg["capital_fictif_usdt"] * 100, 2)
    r = abs(t["entree"] - t["stop"])
    t["r_multiple"] = round(((prix - t["entree"]) * (1 if t["sens"] == "long" else -1)) / r, 2) if r else None
    return t


# ---------------------------------------------------------------- dates
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre", "decembre"]
_ACCENTS = str.maketrans("éèêëàâîïôûùç", "eeeeaaiiouuc")


def _sans_accent(s):
    return s.lower().translate(_ACCENTS)


def aujourdhui():
    """LA date de reference : horloge du PC, heure de Paris. Jamais la memoire d'un agent."""
    return now_local().date()


def _date_proche(jour, mois, ref):
    """Date (jour, mois) la plus proche de ref, en essayant l'annee de ref et ses voisines."""
    from datetime import date
    cands = []
    for an in (ref.year - 1, ref.year, ref.year + 1):
        try:
            cands.append(date(an, mois, jour))
        except ValueError:
            pass
    return min(cands, key=lambda d: abs((d - ref).days)) if cands else None


def verifier_dates(texte, ref, age_max_jours=None):
    """Controle les dates d'un texte par rapport a la date ref (datetime.date).
    Erreurs : jour de la semaine qui ne correspond pas a la date ('mercredi 10' alors que le 10 est un jeudi),
    date impossible. Avertissements : date passee de plus de age_max_jours (si donne)."""
    from datetime import date
    erreurs, avert, vues = [], [], set()
    t = _sans_accent(texte)
    # "mercredi 9", "mercredi 9 decembre", "mercredi 9 decembre 2026"
    for m in re.finditer(r"\b(" + "|".join(JOURS) + r")\s+(\d{1,2})(?:er)?\b(?!\s*h\b)(?!\s*h\s*\d)(?!\s*:\d)(?:\s+(" + "|".join(MOIS) + r"))?(?:\s+(\d{4}))?", t):
        nom, j = m.group(1), int(m.group(2))
        if not 1 <= j <= 31:
            continue
        if m.group(3):
            mo = MOIS.index(m.group(3)) + 1
            try:
                d = date(int(m.group(4)), mo, j) if m.group(4) else _date_proche(j, mo, ref)
            except ValueError:
                erreurs.append(f"date impossible : '{m.group(0)}'"); continue
        else:
            # sans mois : le mois de ref ou un voisin, au plus proche
            cands = []
            for dm in (-1, 0, 1):
                mo = (ref.month - 1 + dm) % 12 + 1
                an = ref.year + ((ref.month - 1 + dm) // 12)
                try:
                    cands.append(date(an, mo, j))
                except ValueError:
                    pass
            d = min(cands, key=lambda x: abs((x - ref).days)) if cands else None
        if d is None:
            erreurs.append(f"date impossible : '{m.group(0)}'"); continue
        if JOURS[d.weekday()] != nom and (m.group(0), d) not in vues:
            vues.add((m.group(0), d))
            erreurs.append(f"jour faux : '{m.group(0).strip()}' alors que le {d.isoformat()} est un {JOURS[d.weekday()]}")
    # dates numeriques : 2026-12-09, 09/12/2026, 09/12
    trouvees = []
    for m in re.finditer(r"\b(20\d\d)-(\d\d)-(\d\d)\b", t):
        trouvees.append((m.group(0), int(m.group(1)), int(m.group(2)), int(m.group(3))))
    for m in re.finditer(r"(?<![\d/.,])(\d{1,2})/(\d{1,2})(?:/(20\d\d))?(?![\d/])", t):
        j, mo = int(m.group(1)), int(m.group(2))
        if not (1 <= mo <= 12 and 1 <= j <= 31):
            continue
        if m.group(3):
            trouvees.append((m.group(0), int(m.group(3)), mo, j))
        else:
            d = _date_proche(j, mo, ref)
            if d:
                trouvees.append((m.group(0), d.year, d.month, d.day))
    for brut, an, mo, j in trouvees:
        try:
            d = date(an, mo, j)
        except ValueError:
            erreurs.append(f"date impossible : '{brut}'"); continue
        if age_max_jours is not None and (ref - d).days > age_max_jours:
            avert.append(f"date ancienne : '{brut}' ({(ref - d).days} jours avant le {ref.isoformat()})")
    return sorted(set(erreurs)), sorted(set(avert))


def controle_entete(texte, attendu, prefixe):
    """L'en-tete '# <prefixe> du AAAA-MM-JJ (jour, HH:MM Paris)' doit porter la date attendue et le bon jour."""
    t = _sans_accent(texte.splitlines()[0] if texte else "")
    m = re.match(r"#\s*" + re.escape(_sans_accent(prefixe)) + r"\s+du\s+(\d{4}-\d{2}-\d{2})\s*\((\w+)", t)
    if not m:
        return [f"en-tete attendu : '# {prefixe} du {attendu.isoformat()} ({JOURS[attendu.weekday()]}, HH:MM Paris)'"]
    err = []
    if m.group(1) != attendu.isoformat():
        err.append(f"en-tete date {m.group(1)} au lieu de {attendu.isoformat()}")
    if m.group(2) != JOURS[attendu.weekday()]:
        err.append(f"en-tete jour '{m.group(2)}' au lieu de '{JOURS[attendu.weekday()]}'")
    return err


# ---------------------------------------------------------------- commandes
def cmd_sante(_):
    cfg = config()
    for p, d in [(TRADES, []), (LATEST, {}), (REEL, {"futures": [], "forex": []})]:
        if not p.exists():
            save_json(p, d)
    for d in [BRIEFS, SIGNAUX, BOUGIES, TRADERS, ROOT / "rapports"]:
        d.mkdir(parents=True, exist_ok=True)
    trades = trades_load()
    u = now_utc()
    l = now_local()
    briefs = sorted(p.stem for p in BRIEFS.glob("*.md"))
    out({
        "ok": True,
        "date_locale": l.strftime("%Y-%m-%d"),
        "heure_locale": l.strftime("%H:%M"),
        "fuseau": l.strftime("%Z %z"),
        "jour_semaine": JOURS[l.weekday()],
        "date_longue": f"{JOURS[l.weekday()]} {l.day} {MOIS[l.month - 1]} {l.year}",
        "regle_dates": "Utilise UNIQUEMENT date_locale, jour_semaine et date_longue pour dater ton travail, jamais ta memoire.",
        "utc": iso(u),
        "forex_ouvert": forex_ouvert(u),
        "capital_fictif_usdt": cfg["capital_fictif_usdt"],
        "equity_fictive_usdt": equity(cfg, trades),
        "positions_ouvertes": len(ouverts(trades)),
        "max_positions": cfg["max_positions_ouvertes"],
        "trades_fermes_total": len([t for t in trades if t["statut"] == "ferme"]),
        "dernier_brief": briefs[-1] if briefs else None,
        "brief_du_jour_existe": l.strftime("%Y-%m-%d") in briefs,
        "instruments_actifs": [i["symbole"] for i in cfg["instruments"] if i.get("actif", True)],
        "symboles_avec_position": sorted({t["symbole"] for t in ouverts(trades)}),
    })


def cmd_prix(a):
    cfg = config()
    if not instrument(cfg, a.symbole):
        die(f"Symbole inconnu dans la watchlist: {a.symbole}")
    latest = load_json(LATEST, {})
    latest[a.symbole.upper()] = {"prix": float(a.prix), "maj": iso(now_utc())}
    save_json(LATEST, latest)
    out({"ok": True, "symbole": a.symbole.upper(), "prix": float(a.prix)})


def _normaliser_bougies(data):
    """Accepte le JSON brut de MoonX get_candles ou une liste de bougies."""
    if isinstance(data, dict) and "candles" in data:
        data = data["candles"]
    if not isinstance(data, list):
        die("Fichier bougies: attendu {'candles': [...]} ou une liste")
    res = []
    for c in data:
        try:
            res.append({"time": int(c["time"]), "open": float(c["open"]), "high": float(c["high"]),
                        "low": float(c["low"]), "close": float(c["close"])})
        except (KeyError, TypeError, ValueError):
            die(f"Bougie invalide: {c}")
    return res


def cmd_bougies(a):
    cfg = config()
    sym = a.symbole.upper()
    if not instrument(cfg, sym):
        die(f"Symbole inconnu dans la watchlist: {sym}")
    src = Path(a.fichier)
    if not src.exists():
        die(f"Fichier introuvable: {src}")
    nouvelles = _normaliser_bougies(load_json(src, None))
    dest = BOUGIES / f"{sym}.json"
    existantes = {c["time"]: c for c in load_json(dest, [])}
    for c in nouvelles:
        existantes[c["time"]] = c
    fusion = [existantes[k] for k in sorted(existantes)][-1000:]
    save_json(dest, fusion)
    if nouvelles:
        latest = load_json(LATEST, {})
        latest[sym] = {"prix": nouvelles[-1]["close"], "maj": iso(now_utc())}
        save_json(LATEST, latest)
    out({"ok": True, "symbole": sym, "ajoutees": len(nouvelles), "total": len(fusion),
         "derniere": datetime.fromtimestamp(fusion[-1]["time"] / 1000, timezone.utc).isoformat() if fusion else None})


def cmd_mtm(_):
    """Mark-to-market : ferme les trades dont le stop ou la cible a ete touche."""
    cfg = config()
    trades = trades_load()
    latest = load_json(LATEST, {})
    events = []
    for t in ouverts(trades):
        sym = t["symbole"]
        bougies = load_json(BOUGIES / f"{sym}.json", [])
        depuis = parse_iso(t["ouvert_le"]).timestamp() * 1000
        derniere_verif = parse_iso(t.get("verifie_le", t["ouvert_le"])).timestamp() * 1000
        derniere_vue = None
        for c in bougies:
            if c["time"] < depuis or c["time"] < derniere_verif:
                continue
            derniere_vue = c["time"]
            quand = datetime.fromtimestamp(c["time"] / 1000, timezone.utc)
            if t["sens"] == "long":
                if c["low"] <= t["stop"]:
                    cloturer(t, t["stop"], "stop", quand); break
                if c["high"] >= t["cible"]:
                    cloturer(t, t["cible"], "cible", quand); break
            else:
                if c["high"] >= t["stop"]:
                    cloturer(t, t["stop"], "stop", quand); break
                if c["low"] <= t["cible"]:
                    cloturer(t, t["cible"], "cible", quand); break
        if t["statut"] == "ouvert" and derniere_vue is not None:
            # on repart de la derniere bougie vue : si elle etait en formation, ses extremes seront revus
            t["verifie_le"] = iso(datetime.fromtimestamp(derniere_vue / 1000, timezone.utc))
        if t["statut"] == "ferme":
            events.append({"id": t["id"], "symbole": sym, "sens": t["sens"], "ferme": t["motif_sortie"],
                           "prix_sortie": t["prix_sortie"], "pnl_usdt": t["pnl_usdt"], "ferme_le": t["ferme_le"]})
        else:
            p = latest.get(sym, {}).get("prix")
            if p is not None:
                t["pnl_latent_usdt"] = round(pnl_brut(t, p), 2)
                t["dernier_prix"] = p
    trades_save(trades)
    out({"ok": True, "fermetures": events, "ouverts": ouverts(trades), "equity_fictive_usdt": equity(cfg, trades)})


def cmd_ouvrir(a):
    cfg = config()
    sym = a.symbole.upper()
    inst = instrument(cfg, sym)
    if not inst:
        die(f"Symbole inconnu dans la watchlist: {sym}")
    if a.sens not in ("long", "short"):
        die("--sens doit etre long ou short")
    e, s, c = float(a.entree), float(a.stop), float(a.cible)
    if a.sens == "long" and not (s < e < c):
        die("Long: il faut stop < entree < cible")
    if a.sens == "short" and not (c < e < s):
        die("Short: il faut cible < entree < stop")
    rr = abs(c - e) / abs(e - s)
    if rr < cfg["rr_minimum"]:
        die(f"Ratio gain/risque {rr:.2f} < minimum {cfg['rr_minimum']}")
    trades = trades_load()
    if len(ouverts(trades)) >= cfg["max_positions_ouvertes"]:
        die(f"Deja {cfg['max_positions_ouvertes']} positions ouvertes (max)")
    if any(t["symbole"] == sym for t in ouverts(trades)):
        die(f"Position deja ouverte sur {sym}")
    strat = load_json(ROOT / "config" / "strategie.json", {})
    for groupe in strat.get("groupes_correles", []):
        if sym in groupe:
            deja = [t["symbole"] for t in ouverts(trades) if t["symbole"] in groupe]
            if deja:
                die(f"Deja une position sur {deja[0]}, du meme groupe correle que {sym} ({', '.join(groupe)}) : une seule par groupe")
    if not a.raison or len(a.raison.strip()) < 20:
        die("--raison obligatoire (au moins 20 caracteres)")
    type_trade = (getattr(a, "type", None) or "swing").lower()
    if type_trade not in ("swing", "intraday"):
        die("--type swing ou intraday")
    if type_trade == "intraday":
        sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I ne met pas scripts/ dans le chemin
        import daytrade  # controles du day trading : heure, session, agenda, limites du jour, frais
        refus = daytrade.controle_ouverture(sym, a.sens, e, s, trades)
        if refus:
            die("Day trading refuse : " + " ; ".join(refus))
    eq = equity(cfg, trades)
    risque = round(eq * cfg["risque_par_trade_pct"] / 100.0, 2)
    distance_pct = abs(e - s) / e
    notionnel = round(risque / distance_pct, 2)
    t = {
        "id": datetime.now().strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:6],
        "symbole": sym, "marche": inst["marche"], "sens": a.sens,
        "entree": e, "stop": s, "cible": c, "rr": round(rr, 2),
        "risque_usdt": risque, "notionnel_usdt": notionnel,
        "levier_implicite": round(notionnel / eq, 1),
        "type": type_trade,
        "date_jour": aujourdhui().isoformat(),
        "horizon": a.horizon or ("intraday, fermeture forcee le soir" if type_trade == "intraday" else "quelques jours"),
        "raison": a.raison.strip(),
        "statut": "ouvert", "ouvert_le": iso(now_utc()), "verifie_le": iso(now_utc()),
        "modifications": [],
    }
    trades.append(t)
    trades_save(trades)
    out({"ok": True, "trade": t})


def _trouver(trades, tid):
    for t in trades:
        if t["id"] == tid:
            return t
    die(f"Trade introuvable: {tid}")


def cmd_modifier(a):
    trades = trades_load()
    t = _trouver(trades, a.id)
    if t["statut"] != "ouvert":
        die("Trade deja ferme")
    if a.stop is None and a.cible is None:
        die("Rien a modifier (--stop et/ou --cible)")
    if not a.raison:
        die("--raison obligatoire")
    avant = {"stop": t["stop"], "cible": t["cible"]}
    ns = float(a.stop) if a.stop is not None else t["stop"]
    nc = float(a.cible) if a.cible is not None else t["cible"]
    e = t["entree"]
    if t["sens"] == "long" and not (ns < nc):
        die("Long: stop doit rester < cible")
    if t["sens"] == "short" and not (nc < ns):
        die("Short: cible doit rester < stop")
    t["stop"], t["cible"] = ns, nc
    t["modifications"].append({"le": iso(now_utc()), "avant": avant, "apres": {"stop": ns, "cible": nc}, "raison": a.raison})
    trades_save(trades)
    out({"ok": True, "trade": t})


def cmd_fermer(a):
    trades = trades_load()
    t = _trouver(trades, a.id)
    if t["statut"] != "ouvert":
        die("Trade deja ferme")
    if not a.raison:
        die("--raison obligatoire")
    cloturer(t, float(a.prix), "manuel")
    t["raison_fermeture"] = a.raison
    trades_save(trades)
    out({"ok": True, "trade": t, "equity_fictive_usdt": equity(config(), trades)})


def cmd_reel(a):
    if a.type not in ("futures", "forex"):
        die("--type futures ou forex")
    src = Path(a.fichier)
    if not src.exists():
        die(f"Fichier introuvable: {src}")
    data = load_json(src, None)
    if isinstance(data, dict):
        for k in ("trades", "data", "items", "rows"):
            if k in data and isinstance(data[k], list):
                data = data[k]; break
    if not isinstance(data, list):
        die("Fichier reel: attendu une liste de trades (sortie brute MoonX)")
    reel = load_json(REEL, {"futures": [], "forex": []})
    reel.setdefault(a.type, [])
    def cle(t):
        for k in ("id", "tradeId", "positionId", "orderId", "_id"):
            if k in t:
                return f"{k}:{t[k]}"
        return json.dumps(t, sort_keys=True)
    existants = {cle(t): t for t in reel[a.type]}
    ajout = 0
    for t in data:
        k = cle(t)
        if k not in existants:
            ajout += 1
        existants[k] = t
    reel[a.type] = list(existants.values())
    reel["maj"] = iso(now_utc())
    save_json(REEL, reel)
    out({"ok": True, "type": a.type, "nouveaux": ajout, "total": len(reel[a.type])})


COMPTE = JOURNAL / "reel" / "compte.json"


def cmd_compte(a):
    """Instantane du compte MoonX reel (sorties brutes get_account_overview / list_*_positions)."""
    snap = {"maj": iso(now_utc())}
    for cle, chemin in (("overview", a.overview), ("positions_futures", a.futures), ("positions_forex", a.forex)):
        p = Path(chemin)
        if not p.exists():
            die(f"Fichier introuvable: {p}")
        snap[cle] = load_json(p, None)
    ov = snap["overview"] or {}
    ub = ov.get("unifiedBalance") or {}
    fx = ov.get("forexWallet") or {}
    snap["resume"] = {
        "solde_unifie_usdt": ub.get("total") if ub.get("enabled") else None,
        "forex_equity": fx.get("equity"),
        "positions_ouvertes": len(snap["positions_futures"] or []) + len(snap["positions_forex"] or []),
    }
    save_json(COMPTE, snap)
    out({"ok": True, **snap["resume"], "maj": snap["maj"]})


def cmd_traders(a):
    """Filtre de credibilite du classement des traders copiables (lecture seule, sentiment secondaire)."""
    if a.type not in ("futures", "forex"):
        die("--type futures ou forex")
    src = Path(a.fichier)
    if not src.exists():
        die(f"Fichier introuvable: {src}")
    data = load_json(src, None)
    if isinstance(data, dict):
        for k in ("traders", "data", "items"):
            if k in data and isinstance(data[k], list):
                data = data[k]; break
    if not isinstance(data, list):
        die("Fichier traders: attendu une liste (sortie brute MoonX)")
    credibles, anomalies = [], []
    for tr in data:
        nom = tr.get("displayName") or tr.get("username") or tr.get("_id", "?")
        try:
            n = int(tr.get("totalTrades") or 0); w = int(tr.get("winningTrades") or 0)
            wr = float(tr.get("winRate") or 0); pnl = float(tr.get("totalPnL") or 0)
            copiers = int(tr.get("copiers") or 0)
        except (TypeError, ValueError):
            anomalies.append({"nom": nom, "probleme": "stats illisibles"}); continue
        pb = []
        if w > n: pb.append("plus de trades gagnants que de trades")
        if n and abs(w / n * 100 - wr) > 5: pb.append("winRate incoherent avec gagnants/total")
        if n < 50: pb.append("moins de 50 trades")
        if pnl <= 0: pb.append("P&L total negatif ou nul")
        pips = tr.get("totalPnLPips")
        if pips is not None:
            try:
                if float(pips) < 0 < pnl: pb.append("P&L en dollars positif mais P&L en pips negatif")
            except (TypeError, ValueError):
                pb.append("pips illisibles")
        if pb:
            anomalies.append({"nom": nom, "probleme": ", ".join(pb)})
        else:
            credibles.append({"id": tr.get("_id"), "nom": nom, "trades": n, "winRate": wr, "pnl": pnl, "copiers": copiers, "k1": tr.get("k1")})
    credibles.sort(key=lambda x: -x["copiers"])
    res = {"type": a.type, "date": now_local().strftime("%Y-%m-%d"), "total": len(data), "credibles": credibles,
           "anomalies": anomalies, "note": "MoonX n'expose pas les positions ouvertes de ces traders : aucune confirmation directionnelle possible."}
    TRADERS.mkdir(parents=True, exist_ok=True)
    save_json(TRADERS / f"{res['date']}_{a.type}.json", res)
    out({"ok": True, "type": a.type, "total": len(data), "credibles": len(credibles), "anomalies": len(anomalies),
         "top_credibles": credibles[:5], "exemples_anomalies": anomalies[:5]})


# ---------------------------------------------------------------- capital reel (calculs indicatifs, aucun ordre)
def capital_reel(cfg):
    cr = cfg.get("capital_reel")
    if not cr:
        die("Section capital_reel absente de config/watchlist.json")
    return cr


def taux_eur_usd(cr):
    """Taux pour convertir la devise du capital en USDT (approximation USDT = USD), depuis le dernier prix MoonX."""
    if cr.get("devise", "USDT").upper() in ("USDT", "USD"):
        return 1.0, "capital deja en dollars"
    if cr["devise"].upper() != "EUR":
        return None, f"devise {cr['devise']} non geree"
    p = load_json(LATEST, {}).get("EURUSD")
    if not p:
        return None, "prix EURUSD indisponible (lancer journal.py prix EURUSD ...)"
    return float(p["prix"]), f"EURUSD MoonX du {p['maj']}"


def _champ(t, cles):
    for k in cles:
        if k in t and t[k] not in (None, ""):
            return t[k]
    return None


def _date_trade_reel(t):
    v = _champ(t, ("closedAt", "closeTime", "closed_at", "updatedAt", "createdAt", "time", "timestamp"))
    if v is None:
        return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            v = float(v)
            return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc)
        return parse_iso(str(v).replace("Z", "+00:00"))
    except (ValueError, OverflowError):
        return None


def _pnl_trade_reel(t):
    v = _champ(t, ("realizedPnl", "realisedPnl", "realizedPnL", "pnl", "pnL", "PnL", "profit", "netPnl", "pnlUsd"))
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def bilan_mois_reel(cfg):
    """Garde-fou glissant : pause si la perte reelle des `pause_heures` dernieres heures atteint
    `perte_max_pct` % du capital reel. La pause se leve quand les trades perdants sortent de la fenetre."""
    cr = capital_reel(cfg)
    taux, src = taux_eur_usd(cr)
    reel = load_json(REEL, {"futures": [], "forex": []})
    heures = float(cr.get("pause_heures", 24))
    fenetre = timedelta(hours=heures)
    maintenant = datetime.now(timezone.utc)
    debut = maintenant - fenetre
    dans_fenetre, illisibles = [], 0
    for typ in ("futures", "forex"):
        for t in reel.get(typ, []):
            d = _date_trade_reel(t)
            p = _pnl_trade_reel(t)
            if d is None or p is None:
                illisibles += 1
                continue
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            if d > debut:
                dans_fenetre.append((d, p))
    dans_fenetre.sort()
    pnl = sum(p for _, p in dans_fenetre)
    seuil_devise = cr["montant"] * cr["perte_max_pct"] / 100.0
    seuil_usdt = round(seuil_devise * taux, 2) if taux else None
    perte = round(-pnl, 2) if pnl < 0 else 0.0
    pause = bool(seuil_usdt is not None and perte >= seuil_usdt)
    fin = None
    if pause:
        for i, (d, _) in enumerate(dans_fenetre):
            reste = sum(p for _, p in dans_fenetre[i + 1:])
            if -reste < seuil_usdt:
                fin = (d + fenetre).astimezone().isoformat(timespec="minutes")
                break
    return {
        "periode": f"{heures:g} dernieres heures", "trades_reels_periode": len(dans_fenetre),
        "pnl_periode_usdt": round(pnl, 2),
        "seuil_pause": f"{seuil_devise:g} {cr['devise']}" + (f" (~{seuil_usdt} USDT)" if seuil_usdt else ""),
        "pause_obligatoire": pause, "fin_pause": fin, "trades_illisibles": illisibles, "taux_source": src,
    }


def cmd_garde_fou(_):
    cfg = config()
    b = bilan_mois_reel(cfg)
    b["message"] = (f"PAUSE : perte maximale sur {b['periode']} atteinte, plus de trade reel jusqu'au {b['fin_pause']}."
                    if b["pause_obligatoire"] else f"Pas de pause : perte sur {b['periode']} sous le seuil.")
    if b["trades_illisibles"]:
        b["message"] += f" Attention : {b['trades_illisibles']} trade(s) reel(s) sans date ou P&L lisible, donnee partielle."
    out({"ok": True, **b})


def cmd_taille(a):
    """Taille de position indicative pour le capital reel de Glenden. Calcul seulement, aucun ordre."""
    cfg = config()
    cr = capital_reel(cfg)
    sym = a.symbole.upper()
    if sym not in [s.upper() for s in cr.get("symboles", [])]:
        die(f"{sym} n'est pas dans les marches reels de Glenden ({', '.join(cr.get('symboles', []))})")
    if a.sens not in ("long", "short"):
        die("--sens doit etre long ou short")
    e, s = float(a.entree), float(a.stop)
    c = float(a.cible) if a.cible is not None else None
    if a.sens == "long" and not (s < e and (c is None or e < c)):
        die("Long: il faut stop < entree < cible")
    if a.sens == "short" and not (s > e and (c is None or c < e)):
        die("Short: il faut cible < entree < stop")
    rr = round(abs(c - e) / abs(e - s), 2) if c is not None else None
    if rr is not None and rr < cfg["rr_minimum"]:
        die(f"Ratio gain/risque {rr:.2f} < minimum {cfg['rr_minimum']} : pas de trade")
    taux, src = taux_eur_usd(cr)
    if taux is None:
        die(f"Conversion impossible : {src}")
    b = bilan_mois_reel(cfg)
    if b["pause_obligatoire"]:
        die(f"Garde-fou atteint : pause obligatoire jusqu'au {b['fin_pause']}, aucune taille calculee")
    dev = cr["devise"]
    capital_usdt = cr["montant"] * taux
    risque_dev = cr["montant"] * cr["risque_par_trade_pct"] / 100.0
    risque_usdt = risque_dev * taux
    distance_pct = abs(e - s) / e
    # la perte au stop loss (mouvement + frais aller-retour) ne doit pas depasser le risque prevu
    notionnel = risque_usdt / (distance_pct + cfg["frais_aller_retour_pct"] / 100.0)
    frais = notionnel * cfg["frais_aller_retour_pct"] / 100.0
    avert = ["Verifie la taille minimale d'ordre MoonX : si elle impose plus de risque que prevu, ne prends pas le trade.",
             "Pose le stop des l'ouverture de la position."]
    if notionnel > capital_usdt:
        avert.append(f"Position plus grande que ton capital : levier minimum {notionnel / capital_usdt:.2f}. N'utilise pas plus de levier que ce minimum.")
    if frais / risque_usdt > 0.25:
        avert.append(f"Frais estimes = {frais / risque_usdt * 100:.0f} % du risque : stop trop serre pour ce petit capital.")
    res = {
        "ok": True, "symbole": sym, "sens": a.sens, "entree": e, "stop": s, "cible": c, "rr": rr,
        "capital": f"{cr['montant']:g} {dev} (~{capital_usdt:.2f} USDT)",
        "risque_max": f"{risque_dev:.2f} {dev} (~{risque_usdt:.2f} USDT)",
        "distance_stop_pct": round(distance_pct * 100, 2),
        "notionnel_usdt": round(notionnel, 2),
        "quantite": round(notionnel / e, 8),
        "levier_minimum": round(notionnel / capital_usdt, 2),
        "frais_estimes_usdt": round(frais, 4),
        "perte_si_stop_usdt": round(notionnel * distance_pct + frais, 2),
        "gain_si_cible_usdt": round(notionnel * distance_pct * rr - frais, 2) if rr else None,
        "taux_source": src,
        "avertissements": avert,
    }
    out(res)


def cmd_resume(_):
    cfg = config()
    trades = trades_load()
    mois = now_local().strftime("%Y-%m")
    fermes_mois = [t for t in trades if t["statut"] == "ferme" and t["ferme_le"][:7] == mois]
    gagnants = [t for t in fermes_mois if t["pnl_usdt"] > 0]
    out({
        "equity_fictive_usdt": equity(cfg, trades),
        "capital_initial_usdt": cfg["capital_fictif_usdt"],
        "ouverts": ouverts(trades),
        "mois": mois,
        "fermes_ce_mois": len(fermes_mois),
        "gagnants_ce_mois": len(gagnants),
        "pnl_ce_mois_usdt": round(sum(t["pnl_usdt"] for t in fermes_mois), 2),
    })


def cmd_brief(a):
    date = a.date or now_local().strftime("%Y-%m-%d")
    p = BRIEFS / f"{date}.md"
    if not p.exists():
        die(f"Brief absent: {p}")
    txt = p.read_text(encoding="utf-8")
    manquantes = [s for s in SECTIONS_BRIEF if s not in txt]
    if manquantes:
        die(f"Sections manquantes dans le brief: {manquantes}")
    if "AUCUN ORDRE REEL" not in txt:
        die("Le brief doit contenir la mention 'AUCUN ORDRE REEL n'a ete passe'")
    from datetime import date as _d
    ref = _d.fromisoformat(date)
    if not a.date and ref != aujourdhui():
        die(f"Brief date du {date} alors que nous sommes le {aujourdhui().isoformat()}")
    erreurs = controle_entete(txt, ref, "Brief Strikapital X")
    e2, avert = verifier_dates(txt, ref, age_max_jours=3)
    erreurs += e2
    if erreurs:
        die("Erreurs de dates dans le brief : " + " | ".join(erreurs))
    DERNIER_BRIEF.write_text(txt, encoding="utf-8")
    out({"ok": True, "brief": str(p), "copie": str(DERNIER_BRIEF), "taille": len(txt),
         "dates_verifiees": True, "avertissements_dates": avert})


def cmd_dates(a):
    from datetime import date as _d
    p = Path(a.fichier)
    if not p.exists():
        die(f"Fichier introuvable: {p}")
    ref = _d.fromisoformat(a.date) if a.date else aujourdhui()
    txt = p.read_text(encoding="utf-8")
    erreurs, avert = verifier_dates(txt, ref, age_max_jours=3)
    m = re.match(r"#\s*(.+?)\s+du\s+\d{4}-\d{2}-\d{2}", txt)
    if m:
        erreurs = controle_entete(txt, ref, m.group(1)) + erreurs
    out({"ok": not erreurs, "reference": ref.isoformat(), "jour": JOURS[ref.weekday()], "erreurs": erreurs, "avertissements": avert})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sante").set_defaults(f=cmd_sante)
    s = sub.add_parser("prix"); s.add_argument("symbole"); s.add_argument("prix", type=float); s.set_defaults(f=cmd_prix)
    s = sub.add_parser("bougies"); s.add_argument("symbole"); s.add_argument("fichier"); s.set_defaults(f=cmd_bougies)
    sub.add_parser("mtm").set_defaults(f=cmd_mtm)
    s = sub.add_parser("ouvrir")
    for n in ("--symbole", "--sens", "--entree", "--stop", "--cible", "--raison"):
        s.add_argument(n, required=True)
    s.add_argument("--horizon"); s.add_argument("--type", default="swing"); s.set_defaults(f=cmd_ouvrir)
    s = sub.add_parser("modifier"); s.add_argument("id"); s.add_argument("--stop"); s.add_argument("--cible"); s.add_argument("--raison"); s.set_defaults(f=cmd_modifier)
    s = sub.add_parser("fermer"); s.add_argument("id"); s.add_argument("--prix", required=True); s.add_argument("--raison"); s.set_defaults(f=cmd_fermer)
    s = sub.add_parser("reel"); s.add_argument("--type", required=True); s.add_argument("fichier"); s.set_defaults(f=cmd_reel)
    s = sub.add_parser("compte")
    for n in ("--overview", "--futures", "--forex"):
        s.add_argument(n, required=True)
    s.set_defaults(f=cmd_compte)
    s = sub.add_parser("traders"); s.add_argument("--type", required=True); s.add_argument("fichier"); s.set_defaults(f=cmd_traders)
    s = sub.add_parser("taille")
    for n in ("--symbole", "--sens", "--entree", "--stop"):
        s.add_argument(n, required=True)
    s.add_argument("--cible"); s.set_defaults(f=cmd_taille)
    sub.add_parser("garde-fou").set_defaults(f=cmd_garde_fou)
    sub.add_parser("resume").set_defaults(f=cmd_resume)
    s = sub.add_parser("brief"); s.add_argument("--date"); s.set_defaults(f=cmd_brief)
    s = sub.add_parser("dates"); s.add_argument("fichier"); s.add_argument("--date"); s.set_defaults(f=cmd_dates)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
