# -*- coding: utf-8 -*-
"""
Strategie Strikapital X "Cassure 20 jours dans la tendance" (depuis le 2026-12-25 pour le brief) : evaluation
deterministe des setups, sortie anticipee et suivi du copy trading.

Les regles sont dans config/strategie.json. Ce script ne passe aucun ordre et ne lance
jamais de copie : il lit des sorties MoonX deja enregistrees et ecrit un verdict.

Usage :
  python -I scripts/strategie.py regles
  python -I scripts/strategie.py evaluer SYMBOLE FICHIER_1D BOUGIES_1D        # indicateurs 1d + get_candles 1d (limit 30)
  python -I scripts/strategie.py sortie SYMBOLE --sens long|short BOUGIES_1D    # sortie anticipee sur le canal de 10 jours
  python -I scripts/strategie.py copie                                   # classement des traders a surveiller
"""
import argparse
from datetime import datetime, timezone
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal as J  # noqa: E402

REGLES = J.ROOT / "config" / "strategie.json"
DOSSIER = J.JOURNAL / "strategie"


def regles():
    return J.load_json(REGLES, None) or J.die("config/strategie.json absent ou illisible")


def arrondi(x, ref):
    if x is None:
        return None
    a = abs(ref or x)
    return round(x, 5 if a < 10 else 3 if a < 100 else 2 if a < 10000 else 1)


def _ind(d, *chemin):
    for k in chemin:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _fermees(bougies, maintenant_ms):
    if isinstance(bougies, dict):
        bougies = bougies.get("candles", [])
    ok = [c for c in bougies or [] if isinstance(c, dict) and c.get("time") is not None and c["time"] + 86400000 <= maintenant_ms]
    return sorted(ok, key=lambda c: c["time"])


def _fr(x):
    d = 4 if abs(x) < 10 else 2
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def evaluer(sym, d1, bougies, cfg, maintenant=None):
    """Cassure 20 jours. Meme logique que evaluer() dans dashboard/mobile/en_ligne/index.html : garder les deux identiques."""
    S = cfg["setup"]
    maintenant = maintenant or J.now_local()
    m_ms = maintenant.timestamp() * 1000
    notes = []
    fermees = _fermees(bougies, m_ms)
    N = S["canal_jours"]
    dern = fermees[-1] if fermees else None
    p = d1.get("lastPrice")
    if p is None or not dern:
        return {"symbole": sym, "verdict": "donnee indisponible", "sens": None, "conditions": {}, "notes": ["prix ou bougies 1d absents"]}
    if len(fermees) < N + 1:
        return {"symbole": sym, "prix": p, "verdict": "donnee indisponible", "sens": None, "conditions": {}, "notes": [f"moins de {N + 1} bougies 1d cloturees"]}
    avant = fermees[-N - 1:-1]
    haut, bas = max(c["high"] for c in avant), min(c["low"] for c in avant)
    e200, e50, e20 = (_ind(d1, "indicators", "ema", k) for k in ("ema200", "ema50", "ema20"))
    atr = _ind(d1, "indicators", "atr", "value")
    ref, partielle = e200, False
    if ref is None:
        ref = e50 if e50 is not None else e20
        partielle = True
        notes.append(f"historique 1d trop court sur MoonX (pas d'EMA 200, tendance lue sur l'EMA {50 if e50 is not None else 20}) : verdict plafonne a « a surveiller »")
    if ref is None:
        return {"symbole": sym, "prix": p, "verdict": "donnee indisponible", "sens": None, "conditions": {}, "notes": notes + ["aucune EMA 1d disponible"]}
    c = dern["close"]
    sens = "long" if c > ref else "short"
    h = sens == "long"
    niveau = haut if h else bas
    cond = {"tendance_1d": True, "cassure_20j": c > haut if h else c < bas}
    reel = sym in J.config().get("capital_reel", {}).get("symboles", [])
    if cond["cassure_20j"] and not partielle:
        verdict = "setup valide"
    elif cond["cassure_20j"] or (atr and abs(p - niveau) <= atr):
        verdict = "a surveiller"
    else:
        verdict = "pas de setup"
    plan = None
    if atr and verdict != "pas de setup":
        e = p if verdict == "setup valide" else niveau
        sg = 1 if h else -1
        plan = {"type": "au prix" if verdict == "setup valide" else "declencheur : cloture 1d au-dela de ce niveau",
                "entree": e, "stop": e - sg * S["stop_atr_1d"] * atr, "cible": e + sg * S["cible_atr_1d"] * atr,
                "ratio": round(S["cible_atr_1d"] / S["stop_atr_1d"], 2)}
    elif not atr:
        notes.append("ATR 1d indisponible")
    dist = f"{abs(p - niveau) / p * 100:.1f}".replace(".", ",")
    jour_c = datetime.fromtimestamp(dern["time"] / 1000, timezone.utc).astimezone().strftime("%d/%m/%Y")
    notes.append(f"cloture du {jour_c} {'au-dessus du plus haut' if h else 'sous le plus bas'} des {N} jours ({_fr(niveau)})" if cond["cassure_20j"]
                 else f"pas de cassure : il faut une cloture 1d {'au-dessus de' if h else 'sous'} {_fr(niveau)} (a {dist} % du prix)")
    if not reel:
        notes.append("hors de tes marches reels : information seulement")
    mn = maintenant.hour * 60 + maintenant.minute
    if verdict == "setup valide" and (maintenant.weekday() >= 5 or mn < 540 or mn > 960):
        notes.append("hors de la fenetre d'entree (lundi-vendredi 9 h-16 h) : attends l'ouverture de Londres")
    return {"symbole": sym, "prix": p, "sens": sens, "verdict": verdict, "conditions": cond, "obligatoires_ok": cond["cassure_20j"],
            "bonus": 0, "niveau": niveau, "plan": plan, "reel": reel, "notes": notes}


def sortie_canal(sens, bougies, cfg, maintenant=None):
    """Sortie anticipee : derniere cloture 1d sous le plus bas (achat) ou au-dessus du plus haut (vente) des 10 bougies precedentes."""
    maintenant = maintenant or J.now_local()
    fermees = _fermees(bougies, maintenant.timestamp() * 1000)
    n = cfg["setup"]["sortie_canal_jours"]
    if len(fermees) < n + 1:
        return {"sortir": None, "raison": f"moins de {n + 1} bougies 1d cloturees"}
    dern, avant = fermees[-1], fermees[-n - 1:-1]
    if sens == "long":
        seuil = min(c["low"] for c in avant); sortir = dern["close"] < seuil
    else:
        seuil = max(c["high"] for c in avant); sortir = dern["close"] > seuil
    return {"sortir": sortir, "cloture": dern["close"], "seuil": seuil,
            "raison": (f"cloture {_fr(dern['close'])} {'sous' if sens == 'long' else 'au-dessus de'} {_fr(seuil)} : sortie, la raison du trade n'est plus vraie"
                       if sortir else f"pas de sortie : cloture {_fr(dern['close'])}, seuil {_fr(seuil)}")}


def cmd_regles(_):
    J.out(regles())


def _lire_bougies(f):
    b = J.load_json(Path(f), None)
    if isinstance(b, dict) and b.get("interval") not in (None, "1d"):
        J.die(f"Les bougies doivent etre en 1d, pas {b.get('interval')}")
    if not (isinstance(b, list) or (isinstance(b, dict) and isinstance(b.get("candles"), list))):
        J.die("Fichier de bougies illisible (sortie brute de get_candles en 1d attendue)")
    return b


def cmd_evaluer(a):
    cfg = regles()
    d1 = J.load_json(Path(a.fichier_1d), None)
    if not isinstance(d1, dict) or d1.get("interval") not in (None, "1d"):
        J.die("Fichier d'indicateurs 1d illisible (sortie brute de get_technical_indicators en 1d attendue)")
    sym = a.symbole.upper()
    res = evaluer(sym, d1, _lire_bougies(a.bougies_1d), cfg)
    date = J.now_local().strftime("%Y-%m-%d")
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = DOSSIER / f"{date}.json"
    tout = J.load_json(f, {})
    tout[sym] = {**res, "evalue_le": J.iso(J.now_utc())}
    J.save_json(f, tout)
    J.out({"ok": True, **res})


def cmd_sortie(a):
    if a.sens not in ("long", "short"):
        J.die("--sens long ou short")
    J.out({"ok": True, "symbole": a.symbole.upper(), "sens": a.sens, **sortie_canal(a.sens, _lire_bougies(a.bougies_1d), regles())})


def _cle(t):
    # Le nom + k1 (et non l'id) : les premiers releves ne gardaient pas l'id MoonX.
    return t["nom"] + ("|k1" if t.get("k1") else "")


def classement_copie(cfg):
    rc = cfg["copie"]
    res = {}
    for typ in ("futures", "forex"):
        snaps = sorted(J.TRADERS.glob(f"20??-??-??_{typ}.json"))  # releves dates seulement, pas les tmp_*
        series, dernier = {}, None
        for f in snaps:
            d = J.load_json(f, {})
            date = d.get("date") or f.stem.split("_")[0]
            dernier = date
            for t in d.get("credibles", []):
                series.setdefault(_cle(t), []).append({"date": date, **t})
        candidats, ecartes = [], []
        for cle, s in series.items():
            a, b = s[0], s[-1]
            var = round(b["pnl"] - a["pnl"], 2)
            ligne = {"nom": b["nom"], "type": typ, "jours_credible": len(s), "depuis": a["date"], "vu_le": b["date"],
                     "pnl_debut": a["pnl"], "pnl_fin": b["pnl"], "variation_pnl": var,
                     "variation_pct": round(var / abs(a["pnl"]) * 100, 1) if a["pnl"] else None,
                     "trades_debut": a["trades"], "trades_fin": b["trades"], "win_rate": b["winRate"],
                     "copieurs": b.get("copiers")}
            raisons = []
            if b["date"] != dernier:
                raisons.append("plus dans les credibles au dernier releve")
            if len(s) < rc["snapshots_minimum"]:
                raisons.append(f"credible sur {len(s)} releve(s) seulement (minimum {rc['snapshots_minimum']})")
            if b["trades"] < rc["trades_minimum"]:
                raisons.append(f"{b['trades']} trades (minimum {rc['trades_minimum']})")
            if not rc["win_rate_min"] <= b["winRate"] <= rc["win_rate_max"]:
                raisons.append(f"win rate {b['winRate']} % hors de {rc['win_rate_min']}-{rc['win_rate_max']} %")
            if var < 0:
                raisons.append("P&L en baisse sur la periode suivie")
            if any(y["trades"] < x["trades"] for x, y in zip(s, s[1:])):
                raisons.append("nombre de trades en baisse d'un releve a l'autre : stats incoherentes")
            if b["trades"] <= a["trades"] and len(s) > 1:
                raisons.append("aucun nouveau trade sur la periode : impossible de juger")
            (ecartes if raisons else candidats).append({**ligne, **({"raisons": raisons} if raisons else {})})
        candidats.sort(key=lambda x: (-(x["variation_pct"] or 0), -x["jours_credible"]))
        res[typ] = {"releves": len(snaps), "dernier_releve": dernier, "suivis": len(series),
                    "candidats": candidats[:5], "ecartes": len(ecartes),
                    "exemples_ecartes": [{"nom": e["nom"], "raisons": e["raisons"]} for e in ecartes[:5]]}
    res["avertissement"] = ("Variation du P&L publie par MoonX entre deux releves, en dollars, sans le capital engage : "
                            "ce n'est pas un rendement et le passe ne garantit rien. MoonX ne montre pas leurs positions.")
    res["regles_si_tu_copies"] = rc["regles_si_tu_copies"]
    return res


def cmd_copie(_):
    res = classement_copie(regles())
    date = J.now_local().strftime("%Y-%m-%d")
    DOSSIER.mkdir(parents=True, exist_ok=True)
    J.save_json(DOSSIER / f"copie_{date}.json", {"date": date, **res})
    J.out({"ok": True, **res})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("regles").set_defaults(f=cmd_regles)
    s = sub.add_parser("evaluer"); s.add_argument("symbole"); s.add_argument("fichier_1d"); s.add_argument("bougies_1d")
    s.set_defaults(f=cmd_evaluer)
    s = sub.add_parser("sortie"); s.add_argument("symbole"); s.add_argument("--sens", required=True); s.add_argument("bougies_1d")
    s.set_defaults(f=cmd_sortie)
    sub.add_parser("copie").set_defaults(f=cmd_copie)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
