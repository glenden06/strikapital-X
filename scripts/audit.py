# -*- coding: utf-8 -*-
"""
Audit hebdomadaire Strikapital X (MoonX Master Strategy V2, section 14). Lecture seule, aucun ordre.

Statistiques de la semaine (lundi-dimanche, heure de Paris) sur le journal fictif et le compte reel :
par strategie (swing / intraday), par marche, par session (Europe / US), par sens, par motif de sortie, en R et en USDT, frais compris.

Usage :
  python -I scripts/audit.py semaine                     # semaine en cours
  python -I scripts/audit.py semaine --semaine 2026-W52  # une semaine ISO precise
  python -I scripts/audit.py semaine --texte FICHIER.md  # ecrit rapports/semaine_AAAA-Www.md avec l'analyse de l'auditeur
"""
import argparse
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal as J  # noqa: E402


def bornes(semaine):
    if semaine:
        try:
            an, num = semaine.split("-W")
            lundi = date.fromisocalendar(int(an), int(num), 1)
        except ValueError:
            J.die("--semaine attendu au format AAAA-Www, par exemple 2026-W52")
    else:
        auj = J.aujourdhui()
        lundi = auj - timedelta(days=auj.weekday())
    an, num, _ = lundi.isocalendar()
    return lundi, lundi + timedelta(days=6), f"{an}-W{num:02d}"


def stats(lst):
    n = len(lst)
    if not n:
        return {"trades": 0}
    r = [t.get("r_multiple") or 0 for t in lst]
    g = [t for t in lst if (t.get("pnl_usdt") or 0) > 0]
    pert = -sum(t["pnl_usdt"] for t in lst if (t.get("pnl_usdt") or 0) <= 0)
    gain = sum(t["pnl_usdt"] for t in g)
    return {"trades": n, "gagnants": len(g), "taux_reussite_pct": round(len(g) / n * 100, 1),
            "r_total": round(sum(r), 2), "r_moyen": round(sum(r) / n, 2),
            "pnl_usdt": round(sum(t.get("pnl_usdt") or 0 for t in lst), 2),
            "frais_usdt": round(sum(t.get("frais_usdt") or 0 for t in lst), 2),
            "profit_factor": round(gain / pert, 2) if pert > 0 else None}


def cmd_semaine(a):
    lundi, dimanche, cle = bornes(a.semaine)
    dans = lambda iso: iso and lundi <= J.parse_iso(iso).astimezone().date() <= dimanche
    trades = J.trades_load()
    fermes = [t for t in trades if t["statut"] == "ferme" and dans(t.get("ferme_le"))]
    groupes = {}
    for nom, f in (("strategie", lambda t: t.get("type", "swing")), ("marche", lambda t: t["symbole"]),
                   ("session", lambda t: t.get("session") or ("sans session" if t.get("type") == "intraday" else "swing")),
                   ("sens", lambda t: t["sens"]), ("motif_sortie", lambda t: t.get("motif_sortie", "?"))):
        d = defaultdict(list)
        for t in fermes:
            d[f(t)].append(t)
        groupes[nom] = {k: stats(v) for k, v in sorted(d.items())}
    # erreurs mesurables (pistes pour l'auditeur, pas un jugement)
    pistes = []
    for t in fermes:
        if (t.get("r_multiple") or 0) <= -1.2:
            pistes.append(f"{t['id']} {t['symbole']} : perte de {t['r_multiple']}R, plus que le risque prevu (glissement ou stop loss mal place ?)")
        if t.get("motif_sortie") == "manuel" and (t.get("r_multiple") or 0) > 0 and (t.get("r_multiple") or 0) < 1:
            pistes.append(f"{t['id']} {t['symbole']} : sortie manuelle a +{t['r_multiple']}R, peut-etre trop tot")
        if t.get("motif_sortie") == "fin de journee" and (t.get("r_multiple") or 0) < 0:
            pistes.append(f"{t['id']} {t['symbole']} : ferme le soir en perte ({t['r_multiple']}R) : entree trop tardive ?")
    reel = J.load_json(J.REEL, {"futures": [], "forex": []})
    reels = []
    for typ in ("futures", "forex"):
        for t in reel.get(typ, []):
            d, p = J._date_trade_reel(t), J._pnl_trade_reel(t)
            if d is not None and p is not None:
                d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
                if lundi <= d.astimezone().date() <= dimanche:
                    reels.append({"type": typ, "symbole": t.get("symbol"), "sens": t.get("side"), "levier": t.get("leverage"),
                                  "marge": t.get("marginMode"), "pnl_usdt": round(p, 2), "ferme_le": d.isoformat()})
    res = {"ok": True, "semaine": cle, "du": lundi.isoformat(), "au": dimanche.isoformat(),
           "fictif": {"global": stats(fermes), **groupes, "ouverts_fin_de_semaine": len(J.ouverts(trades))},
           "reel": {"trades": len(reels), "pnl_usdt": round(sum(x["pnl_usdt"] for x in reels), 2), "liste": reels,
                    "pertes_d_affilee": J.pertes_reelles_d_affilee()},
           "pistes": pistes,
           "regle": "Tester toute modification importante avant de la deployer ; un seul reglage a la fois (Master V2)."}
    if a.texte:
        tp = Path(a.texte)
        if not tp.exists():
            J.die(f"Fichier introuvable : {tp}")
        corps = tp.read_text(encoding="utf-8")
        entete = f"# Audit Strikapital X de la semaine {cle} (du {lundi.strftime('%d/%m')} au {dimanche.strftime('%d/%m/%Y')})\n\n"
        dest = J.ROOT / "rapports" / f"semaine_{cle}.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(entete + corps.strip() + "\n\n_Analyse, pas un conseil en investissement. Aucun ordre reel n'est passe par les agents._\n", encoding="utf-8")
        res["rapport"] = str(dest)
    J.out(res)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("semaine"); s.add_argument("--semaine"); s.add_argument("--texte"); s.set_defaults(f=cmd_semaine)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
