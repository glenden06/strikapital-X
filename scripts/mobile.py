# -*- coding: utf-8 -*-
"""
OBSOLETE depuis le 2026-12-23 : NE PAS PUBLIER sa sortie sur l'artefact. La page de reference est
dashboard/mobile/en_ligne/index.html et les donnees du jour (data.js) viennent du brief de Londres.

App mobile Strikapital X (lecture seule).

Genere dashboard/mobile/index.html a partir du dernier brief et du journal, en
remplissant scripts/mobile_template.html. La page est ensuite publiee comme page
privee claude.ai (outil publish_files) : prix MoonX en direct et chat avec
l'analyste, via les seuls outils MoonX de lecture declares pour la page.
Aucun bouton d'ordre, de depot ou de wallet.

Usage :
  python -I scripts/mobile.py
"""
import importlib.util
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal as J  # noqa: E402
import strategie as S  # noqa: E402

_spec = importlib.util.spec_from_file_location("telegram_brief", Path(__file__).resolve().parent / "telegram.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

MODELE = Path(__file__).resolve().parent / "mobile_template.html"
SORTIE = J.ROOT / "dashboard" / "mobile" / "index.html"


def brut(t):
    """Markdown du brief -> texte simple (la page l'affiche en textContent)."""
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", t or "")
    return re.sub(r"\*\*|__|`", "", t).strip()


def nombre(t):
    """Premier nombre d'un niveau ecrit a la francaise ('46 850 $', '1,0786') ou None."""
    m = re.search(r"-?\d[\d\s  ]*(?:,\d+)?", t or "")
    if not m:
        return None
    try:
        return float(re.sub(r"[\s  ]", "", m.group(0)).replace(",", "."))
    except ValueError:
        return None


def symbole(nom):
    n = nom.lower()
    for cle, sym in (("btc", "BTC"), ("bitcoin", "BTC"), ("eth", "ETH"), ("sol", "SOL"), ("or ", "XAUUSD"),
                     ("xau", "XAUUSD"), ("argent", "XAGUSD"), ("xag", "XAGUSD"), ("nasdaq", "NAS100"),
                     ("nas100", "NAS100"), ("s&p", "SPX500"), ("spx", "SPX500"), ("eurusd", "EURUSD"),
                     ("euro", "EURUSD"), ("pétrole", "USOIL"), ("petrole", "USOIL"), ("wti", "USOIL")):
        if n.startswith(cle) or f" {cle}" in f" {n}":
            return sym
    return None


def idees(s3):
    liste, notes = T.lire_idees(s3)
    res = []
    for i in liste or []:
        details = i["details"]
        ordre = next((d for d in details if d.startswith("L'ordre")), "")
        attention = [d for d in details if d.startswith("Attention")]
        etapes = []
        for ph in re.split(r"(?<=[.!])\s+(?=[A-ZÉ])", re.sub(r"^L'ordre[^:]*:\s*", "", ordre)):
            if re.match(r"(Si |Id[ée]e annul|Ne |Pas d|Attention|Risque|M[êe]me r[ée]serve)", ph):
                attention.append(ph)
            elif ph:
                etapes.append(ph)
        analyse = next((d for d in details if d.startswith("Mon analyse")), "")
        e, s, c = i["niveaux"]
        res.append({
            "nom": brut(i["nom"]), "symbole": symbole(brut(i["nom"])),
            "sens": "short" if re.search(r"vente|short", i["nom"], re.I) else "long",
            "verdict": brut(i["verdict"]), "pret": i["verdict"].lower().startswith("conditions r"),
            "entree": brut(e), "stop": brut(s), "cible": brut(c),
            "entree_n": nombre(e), "stop_n": nombre(s), "cible_n": nombre(c),
            "perte": brut(i["perte"]), "gain": brut(i["gain"]), "quantite": brut(i["quantite"]),
            "attention": [brut(a) for a in attention],
            "analyse": [brut(x) for x in brut(analyse).split(" | ") if x],
            "ordre": brut(" ".join(etapes)),
        })
    return res, [brut(n) for n in notes], liste is not None


def generer():
    cfg = J.config()
    cr = cfg.get("capital_reel", {})
    briefs = sorted(J.BRIEFS.glob("*.md"))
    if not briefs:
        J.die("Aucun brief : lancer d'abord le brief quotidien")
    p = briefs[-1]
    txt = p.read_text(encoding="utf-8")
    m = re.match(r"# Brief Strikapital X du (\S+) \((\w+), ([\d:]+)", txt)
    phrase = re.search(r"\*\*En une phrase :\*\*(.*)", txt)
    s1 = T.section(txt, "## 1. Contexte et news")
    s3 = T.section(txt, "## 3. Decisions du jour")
    liste, notes, lisible = idees(s3)
    _, agenda = T.puce(s1, "Agenda a risque")
    agenda = [brut(re.sub(r"\s*Sources? :.*$", "", re.sub(r"^\s*- ", "", a))) for a in agenda]
    trades = J.trades_load()
    fermes = [t for t in trades if t["statut"] == "ferme"]
    compte = J.load_json(J.ROOT / "journal" / "reel" / "compte.json", {})
    data = {
        "brief": {
            "date": p.stem, "jour": m.group(2) if m else "", "heure": m.group(3) if m else "",
            "phrase": brut(phrase.group(1)) if phrase else "",
            "idees": liste, "notes": notes, "idees_lisibles": lisible,
            "decisions_brutes": "" if lisible else brut(s3),
            "nouveaux": brut(T.puce(s3, "Nouveaux trades fictifs")[0]),
            "geres": brut(T.puce(s3, "Positions fictives gerees")[0]),
            "agenda": [a for a in agenda if a],
            "texte": brut(txt)[:24000],
        },
        "signaux": J.load_json(J.SIGNAUX / f"{p.stem}.json", []),
        "prix_journal": J.load_json(J.LATEST, {}),
        "ouverts": [{k: t.get(k) for k in ("id", "symbole", "sens", "entree", "stop", "cible", "rr", "risque_usdt",
                                           "notionnel_usdt", "horizon", "raison", "ouvert_le", "pnl_latent_usdt",
                                           "dernier_prix")} for t in J.ouverts(trades)],
        "fermes": [{k: t.get(k) for k in ("symbole", "sens", "entree", "prix_sortie", "motif_sortie", "pnl_usdt",
                                          "r_multiple", "ferme_le")} for t in fermes[-10:][::-1]],
        "equity": J.equity(cfg, trades),
        "capital_fictif": cfg["capital_fictif_usdt"],
        "regles": {"rr_minimum": cfg["rr_minimum"], "frais_pct": cfg["frais_aller_retour_pct"],
                   "risque_pct": cfg["risque_par_trade_pct"], "max_positions": cfg["max_positions_ouvertes"]},
        "capital_reel": {k: cr.get(k) for k in ("montant", "devise", "risque_par_trade_pct", "perte_max_pct", "pause_heures",
                                                "symboles", "regles_risque")},
        "daytrade": J.load_json(J.ROOT / "config" / "daytrade.json", {}),
        "garde_fou": J.bilan_mois_reel(cfg) if cr else None,
        "compte": {"maj": compte.get("maj"), **(compte.get("resume") or {})},
        "instruments": [{"symbole": i["symbole"], "nom": i["nom"], "marche": i["marche"]}
                        for i in cfg["instruments"] if i.get("actif", True)],
        "strategie": S.regles(),
        "copie": S.classement_copie(S.regles()),
        "evaluations": J.load_json(S.DOSSIER / f"{p.stem}.json", {}),
        "genere": J.iso(J.now_utc()),
    }
    js = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    page = MODELE.read_text(encoding="utf-8")
    if page.count("/*DONNEES*/null") != 1:
        J.die("Modele mobile invalide : marqueur /*DONNEES*/null absent ou en double")
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    SORTIE.write_text(page.replace("/*DONNEES*/null", js), encoding="utf-8")
    J.out({"ok": True, "page": str(SORTIE), "brief": p.stem, "idees": len(liste), "idees_lisibles": lisible,
           "taille": SORTIE.stat().st_size})


if __name__ == "__main__":
    generer()
