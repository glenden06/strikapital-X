# -*- coding: utf-8 -*-
"""
Strategie Strikapital X : evaluation deterministe des setups et suivi du copy trading.

Les regles sont dans config/strategie.json. Ce script ne passe aucun ordre et ne lance
jamais de copie : il lit des sorties MoonX deja enregistrees et ecrit un verdict.

Usage :
  python -I scripts/strategie.py regles
  python -I scripts/strategie.py evaluer SYMBOLE FICHIER_1D FICHIER_4H   # sorties brutes de get_technical_indicators
  python -I scripts/strategie.py copie                                   # classement des traders a surveiller
"""
import argparse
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


def evaluer(sym, d1, d4, cfg):
    """Meme logique que evaluer() dans scripts/mobile_template.html : garder les deux identiques."""
    st = cfg["setup"]
    p = d4.get("lastPrice") or d1.get("lastPrice")
    e20, e50, e200 = (_ind(d1, "indicators", "ema", k) for k in ("ema20", "ema50", "ema200"))
    h20, h50 = _ind(d4, "indicators", "ema", "ema20"), _ind(d4, "indicators", "ema", "ema50")
    atr = _ind(d4, "indicators", "atr", "value")
    k4 = _ind(d4, "indicators", "stochastic", "k")
    rsi4 = _ind(d4, "indicators", "rsi", "value")
    macd = _ind(d4, "indicators", "macd", "trend")
    adx = _ind(d1, "indicators", "adx", "adx")
    notes, partielle, sens = [], False, None
    if p is None:
        return {"symbole": sym, "verdict": "donnee indisponible", "sens": None, "notes": ["prix absent"]}
    if e50 is not None and e200 is not None:
        if p > e200 and e50 > e200:
            sens = "long"
        elif p < e200 and e50 < e200:
            sens = "short"
    elif e50 is not None and e20 is not None:
        partielle = True
        sens = "long" if p > e20 and p > e50 else "short" if p < e20 and p < e50 else None
    elif e20 is not None:
        partielle = True
        sens = "long" if p > e20 else "short"
    if partielle:
        notes.append("historique 1d trop court : tendance lue sur les EMA courtes, verdict plafonne a 'a surveiller'")
    if sens is None:
        return {"symbole": sym, "prix": p, "verdict": "pas de tendance", "sens": None, "conditions": {},
                "notes": notes + ["tendance 1d sans direction nette : on ne trade pas"]}
    hausse = sens == "long"
    c = {
        "tendance_1d": True,
        "aligne_4h": h50 is not None and (p > h50 if hausse else p < h50),
        "pas_etire": k4 is not None and (k4 < 80 if hausse else k4 > 20),
        "repli": atr is not None and h20 is not None and abs(p - h20) <= atr,
        "momentum": macd == ("bullish" if hausse else "bearish"),
        "force": adx is not None and adx >= 20,
        "rsi_sain": rsi4 is not None and (40 <= rsi4 <= 65 if hausse else 35 <= rsi4 <= 60),
    }
    if adx is None:
        notes.append("ADX 1d indisponible")
    obligatoires = all(c[x["id"]] for x in st["conditions_obligatoires"])
    bonus = sum(1 for x in st["conditions_bonus"] if c[x["id"]])
    if obligatoires and bonus >= st["bonus_minimum"] and not partielle:
        verdict = "setup valide"
    elif obligatoires:
        verdict = "a surveiller"
    else:
        verdict = "pas de setup"
    plan = None
    if atr and verdict != "pas de setup":
        entree = p
        if not c["repli"] and h20 is not None and (h20 < p if hausse else h20 > p):
            entree = h20
        sgn = 1 if hausse else -1
        plan = {"type": "au prix" if entree == p else "limite sur EMA 20 4h",
                "entree": arrondi(entree, p), "stop": arrondi(entree - sgn * st["stop_atr_4h"] * atr, p),
                "cible": arrondi(entree + sgn * st["cible_atr_4h"] * atr, p),
                "ratio": round(st["cible_atr_4h"] / st["stop_atr_4h"], 2)}
    return {"symbole": sym, "prix": p, "sens": sens, "verdict": verdict, "conditions": c,
            "obligatoires_ok": obligatoires, "bonus": bonus, "plan": plan, "notes": notes}


def cmd_regles(_):
    J.out(regles())


def cmd_evaluer(a):
    cfg = regles()
    d1, d4 = J.load_json(Path(a.fichier_1d), None), J.load_json(Path(a.fichier_4h), None)
    if not isinstance(d1, dict) or not isinstance(d4, dict):
        J.die("Fichiers d'indicateurs illisibles (sortie brute de get_technical_indicators attendue)")
    for d, tf in ((d1, "1d"), (d4, "4h")):
        if d.get("interval") not in (None, tf):
            J.die(f"Le fichier {tf} contient l'intervalle {d.get('interval')}")
    sym = a.symbole.upper()
    res = evaluer(sym, d1, d4, cfg)
    date = J.now_local().strftime("%Y-%m-%d")
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = DOSSIER / f"{date}.json"
    tout = J.load_json(f, {})
    tout[sym] = {**res, "evalue_le": J.iso(J.now_utc())}
    J.save_json(f, tout)
    J.out({"ok": True, **res})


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
    s = sub.add_parser("evaluer"); s.add_argument("symbole"); s.add_argument("fichier_1d"); s.add_argument("fichier_4h")
    s.set_defaults(f=cmd_evaluer)
    sub.add_parser("copie").set_defaults(f=cmd_copie)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
