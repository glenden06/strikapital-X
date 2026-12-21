# -*- coding: utf-8 -*-
"""
Rapport mensuel Strikapital X : statistiques des trades fictifs et reels du mois.

Usage :
  python scripts/rapport.py                 # mois en cours
  python scripts/rapport.py --mois 2026-11  # un mois precis
  python scripts/rapport.py --mois 2026-11 --lecons FICHIER.md   # insere la section redigee par l'agent

Ecrit rapports/AAAA-MM.md et affiche un resume JSON.
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

# Dans le cloud (Linux, horloge en UTC), on force l'heure de Paris. Sur le PC Windows, rien ne change.
import os as _os, time as _time
if _os.name != "nt" and not _os.environ.get("TZ"):
    _os.environ["TZ"] = "Europe/Paris"
    _time.tzset()

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "watchlist.json"
TRADES = ROOT / "journal" / "paper_trades.json"
REEL = ROOT / "journal" / "reel" / "trades.json"
BRIEFS = ROOT / "journal" / "briefs"
RAPPORTS = ROOT / "rapports"
MARQUEUR = "<!-- LECONS -->"


def load(path, default):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fmt(x, dec=2):
    return f"{x:+.{dec}f}" if isinstance(x, (int, float)) else str(x)


def stats(trades):
    n = len(trades)
    if n == 0:
        return {"n": 0}
    pnl = [t["pnl_usdt"] for t in trades]
    gagnants = [p for p in pnl if p > 0]
    perdants = [p for p in pnl if p <= 0]
    r = [t["r_multiple"] for t in trades if t.get("r_multiple") is not None]
    gain_total = sum(gagnants)
    perte_totale = -sum(perdants)
    return {
        "n": n,
        "gagnants": len(gagnants),
        "perdants": len(perdants),
        "taux_reussite_pct": round(len(gagnants) / n * 100, 1),
        "pnl_total_usdt": round(sum(pnl), 2),
        "gain_moyen_usdt": round(gain_total / len(gagnants), 2) if gagnants else 0.0,
        "perte_moyenne_usdt": round(-perte_totale / len(perdants), 2) if perdants else 0.0,
        "profit_factor": round(gain_total / perte_totale, 2) if perte_totale > 0 else None,
        "r_moyen": round(sum(r) / len(r), 2) if r else None,
        "meilleur_usdt": round(max(pnl), 2),
        "pire_usdt": round(min(pnl), 2),
        "par_motif": dict(sorted(defaultdict_count(t["motif_sortie"] for t in trades).items())),
    }


def defaultdict_count(it):
    d = defaultdict(int)
    for x in it:
        d[x] += 1
    return d


def pnl_reel(t):
    for k in ("realisedPnl", "realizedPnl", "pnl", "profit", "realized_pnl", "realised_pnl"):
        if k in t:
            try:
                return float(t[k])
            except (TypeError, ValueError):
                pass
    return None


def date_reel(t):
    for k in ("closedAt", "closeTime", "closed_at", "updatedAt", "createdAt", "time", "timestamp"):
        if k in t and t[k]:
            v = t[k]
            try:
                if isinstance(v, (int, float)):
                    return datetime.utcfromtimestamp(v / 1000 if v > 1e11 else v).strftime("%Y-%m")
                return str(v)[:7]
            except (ValueError, OSError):
                pass
    return None


def tableau(trades):
    if not trades:
        return "_Aucun trade ferme ce mois._\n"
    lignes = ["| Date sortie | Instrument | Sens | Entree | Sortie | Motif | R | P&L (USDT) |",
              "|---|---|---|---|---|---|---|---|"]
    for t in sorted(trades, key=lambda x: x["ferme_le"]):
        lignes.append(f"| {t['ferme_le'][:10]} | {t['symbole']} | {t['sens']} | {t['entree']} | {t['prix_sortie']} "
                      f"| {t['motif_sortie']} | {fmt(t.get('r_multiple'), 2) if t.get('r_multiple') is not None else '-'} | {fmt(t['pnl_usdt'])} |")
    return "\n".join(lignes) + "\n"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mois", help="AAAA-MM (defaut: mois en cours)")
    p.add_argument("--lecons", help="Fichier markdown avec la section 'Analyse et lecons' redigee par l'agent")
    a = p.parse_args()
    mois = a.mois or datetime.now().strftime("%Y-%m")
    try:
        datetime.strptime(mois, "%Y-%m")
    except ValueError:
        print(json.dumps({"erreur": "--mois attendu au format AAAA-MM"})); sys.exit(2)

    cfg = load(CONFIG, {"capital_fictif_usdt": 0})
    trades = load(TRADES, [])
    reel = load(REEL, {"futures": [], "forex": []})

    fermes = [t for t in trades if t["statut"] == "ferme" and t["ferme_le"][:7] == mois]
    ouverts = [t for t in trades if t["statut"] == "ouvert"]
    tous_fermes_avant = [t for t in trades if t["statut"] == "ferme" and t["ferme_le"][:7] <= mois]
    s = stats(fermes)
    equity_fin = round(cfg["capital_fictif_usdt"] + sum(t["pnl_usdt"] for t in tous_fermes_avant), 2)
    equity_debut = round(equity_fin - s.get("pnl_total_usdt", 0.0), 2)
    perf_pct = round((equity_fin / equity_debut - 1) * 100, 2) if equity_debut else 0.0

    par_instrument = defaultdict(lambda: {"n": 0, "pnl": 0.0})
    for t in fermes:
        par_instrument[t["symbole"]]["n"] += 1
        par_instrument[t["symbole"]]["pnl"] = round(par_instrument[t["symbole"]]["pnl"] + t["pnl_usdt"], 2)
    par_sens = defaultdict(lambda: {"n": 0, "pnl": 0.0})
    for t in fermes:
        par_sens[t["sens"]]["n"] += 1
        par_sens[t["sens"]]["pnl"] = round(par_sens[t["sens"]]["pnl"] + t["pnl_usdt"], 2)

    reels_mois = []
    for typ in ("futures", "forex"):
        for t in reel.get(typ, []):
            if date_reel(t) == mois:
                reels_mois.append((typ, t))
    pnl_reels = [pnl_reel(t) for _, t in reels_mois]
    pnl_reels_connus = [x for x in pnl_reels if x is not None]

    briefs_mois = sorted(p.stem for p in BRIEFS.glob(f"{mois}-*.md"))

    lecons = ""
    if a.lecons:
        lp = Path(a.lecons)
        if not lp.exists():
            print(json.dumps({"erreur": f"Fichier lecons introuvable: {lp}"})); sys.exit(2)
        lecons = lp.read_text(encoding="utf-8").strip()

    md = []
    md.append(f"# Rapport mensuel Strikapital X : {mois}\n")
    md.append(f"_Genere le {datetime.now().strftime('%Y-%m-%d %H:%M')}. Journal fictif (paper trading) + compte MoonX reel en lecture seule. "
              f"AUCUN ORDRE REEL n'est passe par l'agent._\n")
    md.append("## 1. Resultat du mois (journal fictif)\n")
    md.append(f"- Capital fictif de depart du mois : {equity_debut} USDT")
    md.append(f"- Capital fictif en fin de mois : {equity_fin} USDT ({fmt(perf_pct)} %)")
    md.append(f"- Trades fermes : {s['n']}" + (f" | gagnants {s['gagnants']} | perdants {s['perdants']} | taux de reussite {s['taux_reussite_pct']} %" if s['n'] else ""))
    if s["n"]:
        md.append(f"- P&L net : {fmt(s['pnl_total_usdt'])} USDT | gain moyen {fmt(s['gain_moyen_usdt'])} | perte moyenne {fmt(s['perte_moyenne_usdt'])}")
        md.append(f"- Profit factor : {s['profit_factor'] if s['profit_factor'] is not None else 'n/a (aucune perte)'} | R moyen : {s['r_moyen']}")
        md.append(f"- Meilleur trade : {fmt(s['meilleur_usdt'])} USDT | pire trade : {fmt(s['pire_usdt'])} USDT")
        md.append(f"- Sorties : " + ", ".join(f"{k} x{v}" for k, v in s["par_motif"].items()))
    md.append(f"- Positions fictives encore ouvertes : {len(ouverts)}")
    md.append(f"- Briefs quotidiens produits : {len(briefs_mois)}\n")
    md.append("## 2. Detail des trades fictifs fermes\n")
    md.append(tableau(fermes))
    if par_instrument:
        md.append("\n### Par instrument\n")
        md.append("| Instrument | Trades | P&L (USDT) |\n|---|---|---|")
        for k, v in sorted(par_instrument.items(), key=lambda kv: -kv[1]["pnl"]):
            md.append(f"| {k} | {v['n']} | {fmt(v['pnl'])} |")
        md.append("\n### Par sens\n")
        md.append("| Sens | Trades | P&L (USDT) |\n|---|---|---|")
        for k, v in par_sens.items():
            md.append(f"| {k} | {v['n']} | {fmt(v['pnl'])} |")
    if ouverts:
        md.append("\n### Positions fictives ouvertes en fin de mois\n")
        md.append("| Instrument | Sens | Entree | Stop | Cible | Ouvert le | P&L latent |\n|---|---|---|---|---|---|---|")
        for t in ouverts:
            md.append(f"| {t['symbole']} | {t['sens']} | {t['entree']} | {t['stop']} | {t['cible']} | {t['ouvert_le'][:10]} | {fmt(t.get('pnl_latent_usdt', 0.0))} |")
    md.append("\n## 3. Compte MoonX reel\n")
    if reels_mois:
        md.append(f"- Trades reels fermes ce mois : {len(reels_mois)}")
        if pnl_reels_connus:
            md.append(f"- P&L reel declare par MoonX : {fmt(round(sum(pnl_reels_connus), 2))} USDT (sur {len(pnl_reels_connus)} trades avec P&L lisible)")
        md.append("- Ces trades ont ete passes par toi, pas par l'agent.")
    else:
        md.append("- Aucun trade reel ferme ce mois (ou historique non synchronise).")
    md.append(f"\n## 4. Analyse et lecons\n\n{MARQUEUR}\n{lecons if lecons else '_Section a rediger par l agent (voir /rapport)._'}\n")

    RAPPORTS.mkdir(parents=True, exist_ok=True)
    dest = RAPPORTS / f"{mois}.md"
    dest.write_text("\n".join(md), encoding="utf-8")
    print(json.dumps({"ok": True, "rapport": str(dest), "mois": mois, "stats": s, "equity_debut": equity_debut,
                      "equity_fin": equity_fin, "perf_pct": perf_pct, "trades_reels": len(reels_mois),
                      "briefs": len(briefs_mois), "lecons_inserees": bool(lecons)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
