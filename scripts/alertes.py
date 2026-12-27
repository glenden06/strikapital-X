# -*- coding: utf-8 -*-
"""
Alertes Telegram Strikapital X (lecture seule, aucun ordre).

Compare les derniers prix MoonX enregistres (journal/prix/latest.json, via journal.py prix)
aux idees du dernier brief, a la position fictive et a l'agenda a risque, puis envoie
chaque alerte une seule fois (etat dans journal/alertes/etat.json).

Alertes :
  - entree : le prix atteint l'entree d'une idee du brief (idee "sur rebond") ;
  - fictif : position fictive cloturee (stop ou cible, apres journal.py mtm) ou a +1R ;
  - copie : nouveau trade fictif de l'agent (a copier, avec la taille de Glenden ou la raison de ne pas le copier
    en reel) et chaque stop loss / take profit deplace (a reproduire dans MoonX) ;
  - agenda : evenement a risque dans l'heure qui vient.

Usage :
  python -I scripts/alertes.py verifier            # affiche les alertes nouvelles, n'envoie rien
  python -I scripts/alertes.py verifier --envoyer  # envoie sur Telegram et memorise
"""
import argparse
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal as J  # noqa: E402
import mobile as M  # noqa: E402

ETAT = J.JOURNAL / "alertes" / "etat.json"
PRIX_MAX_AGE = timedelta(hours=2)
AVANCE_AGENDA = timedelta(minutes=75)
MOIS_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def fr(x, ref=None):
    a = abs(ref if ref is not None else x)
    d = 4 if a < 10 else 2
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def prix_frais(latest, maintenant):
    res = {}
    for sym, v in latest.items():
        try:
            if maintenant - J.parse_iso(v["maj"]) <= PRIX_MAX_AGE:
                res[sym] = float(v["prix"])
        except (KeyError, TypeError, ValueError):
            continue
    return res


def evenements(agenda, date_brief):
    """Lignes d'agenda 'mardi 15, 14 h 30 : ...' -> [(datetime locale, texte)]. Les lignes sans heure sont ignorees."""
    base = datetime.strptime(date_brief, "%Y-%m-%d")
    res = []
    for ligne in agenda:
        m = re.match(rf"\s*(?:{'|'.join(MOIS_JOURS)})\s+(\d{{1,2}})\b", ligne, re.I)
        if not m:
            continue
        jour = int(m.group(1))
        an, mois = base.year, base.month
        if jour < base.day - 7:
            an, mois = (an + 1, 1) if mois == 12 else (an, mois + 1)
        for h, mn in re.findall(r"\b(\d{1,2}) h(?: ?(\d{2}))?\b", ligne):
            try:
                quand = datetime(an, mois, jour, int(h), int(mn or 0))
            except ValueError:
                continue
            res.append((quand, ligne.strip()))
    return res


SENS = {"long": "achat (long)", "short": "vente (short)"}


def majuscule(t):
    return t[:1].upper() + t[1:]


def texte_copie(t):
    """Message 'trade de l'agent a copier' : niveaux de l'agent + taille de Glenden, ou pourquoi ne pas copier en reel."""
    e, s, c = t["entree"], t["stop"], t.get("cible")
    tete = (f"🔁 <b>Nouveau trade de l'agent : {t['symbole']} {SENS.get(t['sens'], t['sens'])}</b> {'📈' if t['sens'] == 'long' else '📉'}\n"
            f"🎯 Prix d'entrée {fr(e, e)}\n🛑 Stop loss {fr(s, e)}\n" + (f"💰 Take profit {fr(c, e)}\n" if c else "") + "\n")
    try:
        r = J.evaluer_risque()
    except Exception as ex:  # compte non synchronise, etc.
        r = {"erreur": str(ex)}
    if r.get("arret_reel"):
        rt = r.get("retour_au_reel") or {}
        return tete + (f"🧪 Ne le copie PAS en réel : ton plan de risque a arrêté le réel (compte à -{str(r.get('baisse_depuis_pic_pct', '?')).replace('.', ',')} % "
                       f"depuis son plus haut). Suis-le en fictif : {rt.get('trades_fictifs_depuis_arret', '?')}/{rt.get('trades_requis', 20)} "
                       f"trades fictifs fermés depuis l'arrêt ({rt.get('pnl_fictif_depuis_arret_usdt', 0):+} USDT). Retour au réel quand c'est fait avec un résultat positif.")
    if r.get("erreur") or not r.get("nouveau_trade_autorise"):
        pourquoi = r.get("erreur") or "; ".join(a["message"] for a in r.get("alertes", []) if a.get("niveau") == "rouge") or r.get("resume", "")
        return tete + f"✋ Ne le copie pas en réel pour l'instant : {pourquoi}"
    import subprocess
    args = [sys.executable, "-I", str(Path(__file__).resolve().parent / "journal.py"), "taille", "--symbole", t["symbole"],
            "--sens", t["sens"], "--entree", str(e), "--stop", str(s)] + (["--cible", str(c)] if c else [])
    try:
        res = __import__("json").loads(subprocess.run(args, capture_output=True, text=True, timeout=60).stdout or "{}")
    except Exception as ex:
        res = {"erreur": str(ex)}
    if res.get("erreur") or not res.get("ok"):
        return tete + f"✋ Pas de copie en réel : {res.get('erreur', 'taille non calculée')}."
    v = lambda x: f"{x:g}".replace(".", ",")
    return tete + (f"👤 <b>Pour toi</b>\n📦 Quantité <b>{v(res['quantite'])}</b> (≈ {fr(res['notionnel_usdt'], 100)} USDT exposés)\n"
                   f"⚙️ Levier x{v(round(max(1, res['levier_minimum']), 2))} au plus · marge isolée\n"
                   f"📉 Perte si stop loss : {fr(res['perte_si_stop_usdt'], 100)} USDT\n💰 Gain si take profit : {fr(res['gain_si_cible_usdt'] or 0, 100)} USDT\n"
                   f"📌 Pose le stop loss et le take profit dès l'ouverture. Si MoonX impose une taille minimale plus grosse, ne copie pas.\n"
                   f"🤖 <i>Décision et ordre : toi seul.</i>")


def calculer(maintenant_utc=None):
    maintenant_utc = maintenant_utc or J.now_utc()
    maintenant = maintenant_utc.astimezone().replace(tzinfo=None)
    briefs = sorted(J.BRIEFS.glob("*.md"))
    if not briefs:
        return [], {}
    p = briefs[-1]
    txt = p.read_text(encoding="utf-8")
    s3 = M.T.section(txt, "## 3. Decisions du jour")
    s1 = M.T.section(txt, "## 1. Contexte et news")
    idees, _, _ = M.idees(s3)
    signaux = {s["symbole"]: s for s in J.load_json(J.SIGNAUX / f"{p.stem}.json", [])}
    prix = prix_frais(J.load_json(J.LATEST, {}), maintenant_utc)
    etat = J.load_json(ETAT, {"envoyees": {}, "derniere_verif": None})
    deja = etat["envoyees"]
    alertes = []

    def ajouter(cle, texte):
        if cle not in deja:
            alertes.append({"cle": cle, "texte": texte})

    # 1. Prix d'entree d'une idee atteint (seulement les idees qui attendent un retour du prix)
    for i in idees:
        sym, e, s = i.get("symbole"), i.get("entree_n"), i.get("stop_n")
        if not sym or e is None or sym not in prix:
            continue
        ref = (signaux.get(sym) or {}).get("prix")
        if ref is None or abs(ref - e) / e < 0.002:
            continue  # entree au prix du brief : deja signalee par le brief
        px = prix[sym]
        short = i["sens"] == "short"
        attend_hausse = e > ref
        touche = px >= e if attend_hausse else px <= e
        if touche:
            invalide = s is not None and (px >= s if short else px <= s)
            etat_idee = "stop loss dépassé : idée annulée, ne rentre pas" if invalide else f"verdict du brief : {i['verdict']}"
            ajouter(f"entree|{p.stem}|{i['nom']}",
                    f"🎯 <b>{i['nom']} : prix d'entrée atteint</b>\n"
                    f"💵 Prix actuel {fr(px, e)} (entrée prévue {i['entree']})\n"
                    f"🛑 Stop loss {i['stop']} · 💰 Take profit {i['cible']}\n"
                    f"🧐 {majuscule(etat_idee)}. Vérifie les heures à risque avant de décider.\n"
                    f"🤖 <i>Aucun ordre passé par l'agent.</i>")

    # 2. Position fictive : clotures depuis la derniere verification, et +1R atteint
    trades = J.trades_load()
    for t in trades:
        if t["statut"] == "ferme":
            auto = t.get("motif_sortie") in ("stop", "cible")
            pnl = t.get("pnl_usdt", 0) or 0
            motif = {"stop": "stop loss touché", "cible": "take profit touché"}.get(t.get("motif_sortie"), t.get("motif_sortie", "?"))
            ajouter(f"ferme|{t['id']}",
                    f"{'✅' if pnl > 0 else '❌' if pnl < 0 else '➖'} <b>Trade de l'agent clôturé : {t['symbole']} {SENS.get(t['sens'], t['sens'])}</b>\n"
                    f"🏁 {majuscule(motif)} à {fr(t.get('prix_sortie', 0), t['entree'])}\n"
                    f"{'💰' if pnl > 0 else '📉'} Résultat fictif {'+' if pnl > 0 else ''}{fr(pnl, 100)} USDT"
                    + (f" ({'+' if (t.get('r_multiple') or 0) > 0 else ''}{fr(t['r_multiple'], 100)} R)" if t.get("r_multiple") is not None else "")
                    + ("" if auto else "\n⚠️ Si tu l'as copié, ferme-le aussi dans MoonX : ton stop loss et ton take profit ne le fermeront pas."))
        elif t["symbole"] in prix:
            px = prix[t["symbole"]]
            r = abs(t["entree"] - t["stop"])
            gain_r = (px - t["entree"]) * (1 if t["sens"] == "long" else -1) / r if r else 0
            if gain_r >= 1:
                ajouter(f"1R|{t['id']}",
                        f"🚀 <b>{t['symbole']} {SENS.get(t['sens'], t['sens'])} : +1R</b> (le trade gagne autant que ce qu'il risquait)\n"
                        f"💵 Prix {fr(px, t['entree'])}\n"
                        f"⏳ On laisse courir : pas de stop loss au prix d'entrée à +1R (nos tests montrent que ça coupe les gagnants).")

    # 4. Copie des trades de l'agent : nouveau trade fictif et stop loss / take profit deplaces
    ouverts = [t for t in trades if t["statut"] == "ouvert"]
    if ouverts:
        for t in ouverts:
            if f"copie|{t['id']}" not in deja:
                ajouter(f"copie|{t['id']}", texte_copie(t))
            for i, m in enumerate(t.get("modifications") or []):
                av, ap = m.get("avant") or {}, m.get("apres") or {}
                chg = []
                if av.get("stop") != ap.get("stop"):
                    chg.append(f"stop loss de {fr(av.get('stop') or 0, t['entree'])} à <b>{fr(ap.get('stop') or 0, t['entree'])}</b>")
                if av.get("cible") != ap.get("cible"):
                    chg.append(f"take profit de {fr(av.get('cible') or 0, t['entree'])} à <b>{fr(ap.get('cible') or 0, t['entree'])}</b>")
                if chg:
                    ajouter(f"modif|{t['id']}|{i}",
                            f"✏️ <b>À reproduire : {t['symbole']} {SENS.get(t['sens'], t['sens'])}</b>\n"
                            f"🔧 L'agent déplace son {' et son '.join(chg)}\n"
                            f"💭 {m.get('raison', 'sans raison notée')}\n"
                            f"👉 Si tu as copié ce trade, fais la même chose dans MoonX.")

    # 3. Evenement a risque dans l'heure qui vient
    _, agenda = M.T.puce(s1, "Agenda a risque")
    agenda = [M.brut(re.sub(r"^\s*- ", "", a)) for a in agenda]
    for quand, texte in evenements(agenda, p.stem):
        if maintenant < quand <= maintenant + AVANCE_AGENDA:
            ajouter(f"agenda|{quand.isoformat()}",
                    f"⏰ <b>Événement à risque à {quand:%H:%M}</b>\n📢 {texte.rstrip('.')}.\n🚫 Pas de nouvelle entrée avant la publication.")
    return alertes, etat


def cmd_verifier(a):
    alertes, etat = calculer()
    envoyees = 0
    if a.envoyer and alertes:
        import importlib.util
        spec = importlib.util.spec_from_file_location("tg", Path(__file__).resolve().parent / "telegram.py")
        tg = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tg)
        envoyees = tg.envoyer_html(tg.assembler([x["texte"] for x in alertes]))
        for x in alertes:
            etat["envoyees"][x["cle"]] = J.iso(J.now_utc())
    if a.envoyer:
        etat["derniere_verif"] = J.iso(J.now_utc())
        ETAT.parent.mkdir(parents=True, exist_ok=True)
        J.save_json(ETAT, etat)
    J.out({"ok": True, "alertes": [x["texte"] for x in alertes], "messages_envoyes": envoyees,
           "note": "Rien n'est envoye sans --envoyer." if not a.envoyer else ""})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("verifier"); s.add_argument("--envoyer", action="store_true"); s.set_defaults(f=cmd_verifier)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
