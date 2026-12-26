# -*- coding: utf-8 -*-
"""
Day trading Strikapital X : evaluation intraday deterministe, agenda du jour, limites et cloture du soir.

Regles dans config/daytrade.json. Ce script ne passe aucun ordre : il lit des sorties MoonX deja
enregistrees (get_technical_indicators en 4h, 1h et 15m) et ecrit des verdicts dates.

DATES : toutes les dates viennent de l'horloge du PC (heure de Paris), jamais d'un agent.
Une donnee MoonX trop ancienne (bougie fermee depuis trop longtemps) est refusee.

Usage :
  python -I scripts/daytrade.py horloge                         # date, heure, sessions ouvertes : A LANCER EN PREMIER
  python -I scripts/daytrade.py regles
  python -I scripts/daytrade.py agenda --fichier F.json         # enregistre l'agenda du jour (veilleur news)
  python -I scripts/daytrade.py agenda                          # affiche l'agenda du jour
  python -I scripts/daytrade.py tri F.json                      # tri rapide : quels marches meritent l'analyse complete
  python -I scripts/daytrade.py evaluer SYMBOLE F4H F1H F15M --f1d F1D --bougies B15M   # verdict intraday
  python -I scripts/daytrade.py confirmer SYMBOLE --sens long|short F5M   # confirmation d'entree en 5 min (Master V2)
  python -I scripts/daytrade.py jour                            # bilan du jour, verrou, gestion suggeree
  python -I scripts/daytrade.py cloture [--raison "..."]        # ferme les positions fictives intraday au dernier prix
"""
import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal as J  # noqa: E402

REGLES = J.ROOT / "config" / "daytrade.json"
DOSSIER = J.JOURNAL / "intraday"
PRIX_MAX_AGE = timedelta(minutes=30)
TF_MINUTES = {"15m": 15, "1h": 60, "4h": 240, "1d": 1440}


def regles():
    return J.load_json(REGLES, None) or J.die("config/daytrade.json absent ou illisible")


def maintenant():
    return J.now_local()


def hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def minutes_du_jour(dt):
    return dt.hour * 60 + dt.minute


def famille(cfg, sym):
    return cfg["famille"].get(sym.upper())


def _dimanche(an, mois, n):
    """n-ieme dimanche du mois (n = -1 : le dernier)."""
    if n > 0:
        d = date(an, mois, 1)
        return d + timedelta(days=(6 - d.weekday()) % 7 + 7 * (n - 1))
    d = date(an, mois, 31)  # mars et octobre ont 31 jours
    return d - timedelta(days=(d.weekday() + 1) % 7)


def us_en_avance(d):
    """Vrai si la bourse US ouvre a 14:30 (et non 15:30) heure de Paris : les Etats-Unis passent a l'heure d'ete avant
    l'Europe (mars) et en sortent apres elle (automne). Meme calcul que usEnAvance() dans l'app."""
    ete_us = _dimanche(d.year, 3, 2) <= d < _dimanche(d.year, 11, 1)
    ete_eu = _dimanche(d.year, 3, -1) <= d < _dimanche(d.year, 10, -1)
    return ete_us and not ete_eu


def plages_du_jour(cfg, fam, d):
    """[(debut, fin, nom de session)] ; le debut de la session US avance d'une heure les semaines de decalage."""
    res = []
    for a, b, nom in cfg["sessions"][fam]["plages"]:
        if nom == "US" and us_en_avance(d):
            m = hm(a) - 60
            a = f"{m // 60:02d}:{m % 60:02d}"
        res.append((a, b, nom))
    return res


def session_en_cours(cfg, sym, dt):
    """"Europe", "US" ou None si aucune session n'est ouverte pour ce marche."""
    if not etat_session(cfg, sym, dt)[0]:
        return None
    m = minutes_du_jour(dt)
    return next(nom for a, b, nom in plages_du_jour(cfg, famille(cfg, sym), dt.date()) if hm(a) <= m < hm(b))


def etat_session(cfg, sym, dt):
    """(ouverte, texte) pour un symbole a l'instant dt (heure locale de Paris)."""
    fam = famille(cfg, sym)
    if fam is None:
        return False, f"{sym} hors du day trading"
    s = cfg["sessions"][fam]
    if dt.weekday() not in s["jours"]:
        return False, f"pas de session {fam} le {J.JOURS[dt.weekday()]}"
    if fam != "crypto" and not J.forex_ouvert(dt.astimezone(timezone.utc)):
        return False, "marche ferme"
    m = minutes_du_jour(dt)
    if m >= hm(cfg["fin_nouvelles_entrees"]):
        return False, f"apres {cfg['fin_nouvelles_entrees']} : plus de nouvelle entree aujourd'hui"
    plages = plages_du_jour(cfg, fam, dt.date())
    for a, b, nom in plages:
        if hm(a) <= m < hm(b):
            return True, f"session ouverte ({nom} {a}-{b})"
    prochaine = [(a, nom) for a, _, nom in plages if hm(a) > m]
    return False, "hors session" + (f", prochaine : {prochaine[0][1]} a {prochaine[0][0]}" if prochaine else "")


def fichier_agenda(d):
    return DOSSIER / f"agenda_{d.isoformat()}.json"


def charger_agenda(d):
    return J.load_json(fichier_agenda(d), None)


def fenetre_news(cfg, sym, dt, agenda):
    """Evenement majeur qui touche sym dans la fenetre [-avant, +apres] autour de dt, ou None."""
    if not agenda:
        return None
    av, ap = cfg["news"]["minutes_avant"], cfg["news"]["minutes_apres"]
    m = minutes_du_jour(dt)
    for ev in agenda.get("evenements", []):
        if ev.get("importance") != "majeur":
            continue
        marches = [x.upper() for x in ev.get("marches", [])]
        if "TOUS" not in marches and sym.upper() not in marches:
            continue
        h = hm(ev["heure"])
        if h - av <= m <= h + ap:
            return ev
    return None


def _ind(d, *chemin):
    for k in chemin:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def fraicheur(d, tf, cfg, dt_utc):
    """Age (minutes) de la derniere bougie fermee. Erreur si trop vieille ou mauvais intervalle."""
    if d.get("interval") != tf:
        return None, f"fichier {tf} : intervalle {d.get('interval')}"
    fin = _ind(d, "basedOn", "closesAt")
    if fin:
        fin = J.parse_iso(fin.replace("Z", "+00:00"))
    elif d.get("lastCandleTime"):
        fin = J.parse_iso(d["lastCandleTime"].replace("Z", "+00:00")) + timedelta(minutes=TF_MINUTES[tf])
    else:
        return None, f"{tf} : heure de la bougie absente"
    age = (dt_utc - fin).total_seconds() / 60
    if age < -5:
        return age, f"{tf} : bougie datee dans le futur ({fin.isoformat()})"
    if age > cfg["fraicheur_max_minutes"][tf]:
        return age, f"{tf} : derniere bougie fermee il y a {age:.0f} min (max {cfg['fraicheur_max_minutes'][tf]}), donnees perimees"
    return age, None


def arrondi(x, ref):
    if x is None:
        return None
    a = abs(ref or x)
    return round(x, 5 if a < 10 else 3 if a < 100 else 2 if a < 10000 else 1)


def bilan_jour(trades, d):
    """Trades intraday du jour d (date de Paris) : nombre, pertes d'affilee, R cumule, verrou."""
    cfg = regles()
    lim = cfg["limites_jour"]
    jour = [t for t in trades if t.get("type") == "intraday" and t.get("date_jour") == d.isoformat()]
    fermes = sorted([t for t in jour if t["statut"] == "ferme"], key=lambda t: t["ferme_le"])
    r_total = round(sum(t.get("r_multiple") or 0 for t in fermes), 2)
    pertes_suite = 0
    for t in reversed(fermes):
        if (t.get("pnl_usdt") or 0) < 0:
            pertes_suite += 1
        else:
            break
    raisons = []
    if len(jour) >= lim["trades_max"]:
        raisons.append(f"{len(jour)} trades aujourd'hui (max {lim['trades_max']})")
    if pertes_suite >= lim["pertes_consecutives_max"]:
        raisons.append(f"{pertes_suite} pertes d'affilee (max {lim['pertes_consecutives_max']})")
    if r_total <= lim["perte_max_r"]:
        raisons.append(f"{r_total}R cumules (limite {lim['perte_max_r']}R)")
    return {"date": d.isoformat(), "trades": len(jour), "fermes": len(fermes),
            "gagnants": sum(1 for t in fermes if (t.get("pnl_usdt") or 0) > 0),
            "pertes_consecutives": pertes_suite, "r_cumule": r_total,
            "pnl_usdt": round(sum(t.get("pnl_usdt") or 0 for t in fermes), 2),
            "ouverts": [t for t in jour if t["statut"] == "ouvert"],
            "verrou": bool(raisons), "raisons_verrou": raisons}


def controle_ouverture(sym, sens, entree, stop, trades):
    """Appele par journal.py ouvrir --type intraday. Renvoie la liste des refus (vide = ok)."""
    cfg = regles()
    dt = maintenant()
    refus = []
    if sym.upper() not in cfg["symboles"]:
        refus.append(f"{sym} n'est pas dans les symboles du day trading ({', '.join(cfg['symboles'])})")
    ouverte, txt = etat_session(cfg, sym, dt)
    if not ouverte:
        refus.append(txt)
    agenda = charger_agenda(dt.date())
    if cfg["news"]["agenda_obligatoire"] and not agenda:
        refus.append(f"agenda du {dt.date().isoformat()} absent : lance d'abord le veilleur news (daytrade.py agenda --fichier)")
    ev = fenetre_news(cfg, sym, dt, agenda)
    if ev:
        refus.append(f"fenetre news : {ev['titre']} a {ev['heure']}")
    b = bilan_jour(trades, dt.date())
    if b["verrou"]:
        refus.append("journee arretee : " + ", ".join(b["raisons_verrou"]))
    dist_pct = abs(entree - stop) / entree * 100
    frais_pct = J.config()["frais_aller_retour_pct"]
    if dist_pct > 0 and frais_pct / dist_pct * 100 > cfg["setup"]["frais_max_pct_du_risque"]:
        refus.append(f"stop loss trop serre ({dist_pct:.2f} %) : les frais mangeraient plus de {cfg['setup']['frais_max_pct_du_risque']} % du risque")
    gf = J.bilan_mois_reel(J.config()) if hasattr(J, "bilan_mois_reel") else None
    if gf and gf.get("pause_obligatoire"):
        refus.append(f"garde-fou du compte reel : pause jusqu'au {gf['fin_pause']}")
    return refus


def bougies_fermees(bougies, dt_utc, n):
    """Les n dernieres bougies 15 min FERMEES (la bougie en formation est exclue)."""
    if isinstance(bougies, dict):
        bougies = bougies.get("candles", [])
    fin_max = dt_utc.timestamp() * 1000
    ok = [c for c in bougies if isinstance(c, dict) and c.get("time") is not None and c["time"] + 15 * 60000 <= fin_max]
    return sorted(ok, key=lambda c: c["time"])[-n:]


def stop_structure(sens, entree, bougies, atr1, cfg, frais_pct):
    """Stop loss sous le dernier creux (achat) ou au-dessus du dernier sommet (vente) des bougies 15 min fermees.
    Renvoie (stop, distance, note, ok). ok = False si le creux/sommet est trop loin (stop loss trop large)."""
    ss = cfg["setup"]["stop_structure"]
    h = sens == "long"
    marge = ss["marge_atr_1h"] * atr1
    # frais_max_pct_du_risque est en % (25 = un quart) ; marge_frais couvre l'arrondi des prix
    d_min = max(ss["min_atr_1h"] * atr1, entree * frais_pct / (cfg["setup"]["frais_max_pct_du_risque"] / 100) * ss["marge_frais"])
    d_max = ss["max_atr_1h"] * atr1
    if not bougies:
        return None, None, "bougies 15 min absentes : stop loss de structure impossible", False
    if h:
        creux = min(c["low"] for c in bougies)
        stop = creux - marge
        dist = entree - stop
        note = f"stop loss sous le creux 15 min de {creux:g}"
    else:
        sommet = max(c["high"] for c in bougies)
        stop = sommet + marge
        dist = stop - entree
        note = f"stop loss au-dessus du sommet 15 min de {sommet:g}"
    if dist < d_min:
        dist = d_min
        stop = entree - dist if h else entree + dist
        note += " (elargi au minimum : bruit du marche et frais)"
    if dist > d_max:
        return (entree - dist if h else entree + dist), dist, note + f" : trop loin ({dist / atr1:.2f} ATR 1h, max {ss['max_atr_1h']})", False
    return stop, dist, note, True


TP_MASTER = (J.load_json(J.ROOT / "config" / "master_v2.json", {}).get("take_profit") or {}).get("niveaux") or [
    {"nom": "TP1", "r": 1.5, "part_pct": 40}, {"nom": "TP2", "r": 3.0, "part_pct": 30}, {"nom": "TP3", "r": 4.5, "part_pct": 30}]


def score_master(c, tendance_1d, h, fermees15):
    """Score MoonX Master Strategy V2 sur 100. Meme calcul que scoreMaster() dans l'app : garder les deux identiques."""
    vols = [x.get("volume") for x in fermees15]
    if len(vols) >= 2 and all(isinstance(v, (int, float)) for v in vols) and sum(vols[:-1]) > 0:
        moy = sum(vols[:-1]) / len(vols[:-1])
        ratio = vols[-1] / moy
        vol = 10 if ratio >= 1 else 5 if ratio >= 0.7 else 0
        note_vol = f"volume 15 min a {ratio * 100:.0f} % de la moyenne"
    else:
        vol, note_vol = 5, "volume non fourni par MoonX : 5 points par defaut"
    d = {
        "tendance": 20 if tendance_1d == ("hausse" if h else "baisse") else 10 if tendance_1d == "neutre" else 0,
        "structure": (10 if c["stop_structure"] else 0) + (10 if c["repli_15m"] else 0),
        "momentum": (5 if c["elan_15m"] else 0) + (5 if c["elan_1h"] else 0) + (5 if c["rsi_sain"] else 0),
        "volume": vol,
        "liquidite": 10 if c["volatilite"] else 0,
        "multi_timeframe": (10 if c["aligne_1h"] else 0) + (5 if c["force_1h"] else 0),
        "rendement_risque": 10 if c["stop_structure"] else 0,
    }
    tot = sum(d.values())
    return {"total": tot, "detail": d, "note_volume": note_vol,
            "lecture": "excellente" if tot >= 90 else "interessante" if tot >= 80 else "a surveiller" if tot >= 70 else "aucune entree"}


def confirmer_5m(d5, sens, cfg, dt):
    """Confirmation d'entree en 5 min (Master V2). Meme logique que confirmer5m() dans l'app."""
    dt_utc = dt.astimezone(timezone.utc)
    if d5.get("interval") != "5m":
        return {"confirme": False, "raison": f"fichier 5 min attendu, intervalle {d5.get('interval')}"}
    fin = _ind(d5, "basedOn", "closesAt")
    if fin and (dt_utc - J.parse_iso(fin.replace("Z", "+00:00"))).total_seconds() > 15 * 60:
        return {"confirme": False, "raison": "bougie 5 min de plus de 15 min : donnees perimees"}
    p, e20, macd = d5.get("lastPrice"), _ind(d5, "indicators", "ema", "ema20"), _ind(d5, "indicators", "macd", "trend")
    if None in (p, e20, macd):
        return {"confirme": False, "raison": "EMA 20 ou MACD 5 min absents"}
    h = sens == "long"
    ok = (p > e20 and macd == "bullish") if h else (p < e20 and macd == "bearish")
    return {"confirme": ok, "raison": ("5 min confirme : prix " + ("au-dessus" if h else "en dessous") + " de l'EMA 20 et MACD dans le bon sens") if ok
            else "5 min pas encore d'accord : attendre (prix ou MACD 5 min contre le trade)"}


def evaluer(sym, d1d, d4, d1, d15, bougies15, cfg, dt):
    """Meme logique que evaluerJour() dans scripts/mobile_template.html : garder les deux identiques."""
    st = cfg["setup"]
    dt_utc = dt.astimezone(timezone.utc)
    p = d15.get("lastPrice") or d1.get("lastPrice") or d4.get("lastPrice")
    base = {"symbole": sym, "prix": p, "date": dt.date().isoformat(), "heure": dt.strftime("%H:%M"),
            "jour": J.JOURS[dt.weekday()], "version_strategie": cfg.get("version")}
    perimes, ages = [], {}
    for d, tf in ((d1d, "1d"), (d4, "4h"), (d1, "1h"), (d15, "15m")):
        age, err = fraicheur(d, tf, cfg, dt_utc)
        ages[tf] = None if age is None else round(age)
        if err:
            perimes.append(err)
    if p is None:
        return {**base, "verdict": "donnee indisponible", "sens": None, "notes": ["prix absent"]}
    if perimes:
        return {**base, "verdict": "donnees perimees", "sens": None, "age_bougies_min": ages,
                "notes": perimes + ["rappelle MoonX : aucun verdict sur des donnees anciennes"]}
    g = _ind
    e20_d, e50_d = g(d1d, "indicators", "ema", "ema20"), g(d1d, "indicators", "ema", "ema50")
    e20_4, e50_4 = g(d4, "indicators", "ema", "ema20"), g(d4, "indicators", "ema", "ema50")
    e20_1, e50_1 = g(d1, "indicators", "ema", "ema20"), g(d1, "indicators", "ema", "ema50")
    atr1 = g(d1, "indicators", "atr", "value")
    atr1_pct = g(d1, "indicators", "atr", "percentOfPrice")
    adx1, dir1 = g(d1, "indicators", "adx", "adx"), g(d1, "indicators", "adx", "direction")
    macd1 = g(d1, "indicators", "macd", "trend")
    e20_15, atr15 = g(d15, "indicators", "ema", "ema20"), g(d15, "indicators", "atr", "value")
    k15, rsi15 = g(d15, "indicators", "stochastic", "k"), g(d15, "indicators", "rsi", "value")
    macd15 = g(d15, "indicators", "macd", "trend")
    if None in (e20_4, e50_4, e20_1, e50_1, atr1):
        return {**base, "verdict": "donnee indisponible", "sens": None, "notes": ["EMA ou ATR manquants"]}
    tendance_1d = None
    if e20_d is not None and e50_d is not None:
        tendance_1d = "hausse" if p > e50_d and e20_d > e50_d else "baisse" if p < e50_d and e20_d < e50_d else "neutre"
    if p > e50_4 and e20_4 > e50_4:
        sens = "long"
    elif p < e50_4 and e20_4 < e50_4:
        sens = "short"
    else:
        return {**base, "verdict": "pas de tendance", "sens": None, "age_bougies_min": ages, "tendance_1d": tendance_1d,
                "session": etat_session(cfg, sym, dt)[1], "filtres": [],
                "notes": ["4h sans sens clair (prix et EMA 20 de part et d'autre de l'EMA 50) : on ne trade pas ce marche aujourd'hui"]}
    h = sens == "long"
    fam = famille(cfg, sym)
    vmin, vmax = cfg["volatilite_atr_1h_pct"][fam]
    # prix d'entree : au prix si repli fait, sinon ordre limite sur l'EMA 20 15 min
    repli = e20_15 is not None and atr15 is not None and abs(p - e20_15) <= atr15
    entree = p
    if not repli and e20_15 is not None and ((h and e20_15 < p) or (not h and e20_15 > p)):
        entree = e20_15
    frais_pct = J.config()["frais_aller_retour_pct"] / 100.0 * 100  # en %
    stop, dist, note_stop, stop_ok = stop_structure(sens, entree, bougies_fermees(bougies15, dt_utc, st["stop_structure"]["bougies_15m"]),
                                                    atr1, cfg, frais_pct / 100.0)
    c = {
        "pas_contre_1d": tendance_1d is not None and tendance_1d != ("baisse" if h else "hausse"),
        "sens_4h": True,
        "aligne_1h": (p > e50_1 and e20_1 > e50_1) if h else (p < e50_1 and e20_1 < e50_1),
        "pas_etire": k15 is not None and rsi15 is not None and ((k15 < 80 and rsi15 < 70) if h else (k15 > 20 and rsi15 > 30)),
        "volatilite": atr1_pct is not None and vmin <= atr1_pct <= vmax,
        "stop_structure": bool(stop_ok),
        "repli_15m": repli,
        "elan_15m": macd15 == ("bullish" if h else "bearish"),
        "elan_1h": macd1 == ("bullish" if h else "bearish"),
        "force_1h": adx1 is not None and adx1 >= 20 and dir1 == ("up" if h else "down"),
        "rsi_sain": rsi15 is not None and (40 <= rsi15 <= 65 if h else 35 <= rsi15 <= 60),
    }
    oblig = all(c[x["id"]] for x in st["conditions_obligatoires"])
    bonus = sum(1 for x in st["conditions_bonus"] if c[x["id"]])
    manquantes = [x["texte"] for x in st["conditions_obligatoires"] if not c[x["id"]]]
    fermees15 = bougies_fermees(bougies15, dt_utc, 13)
    sc = score_master(c, tendance_1d, h, fermees15)
    vol_anormale = atr1_pct is not None and atr1_pct > vmax * st["volatilite_anormale_part_du_max"]
    if oblig and sc["total"] >= st["score_entree"]:
        verdict = "setup valide"
    elif oblig and sc["total"] >= st["score_surveiller"]:
        verdict = "a surveiller"
    else:
        verdict = "pas de setup"
    plan = None
    if stop is not None and dist:
        sg = 1 if h else -1
        rr = st["rr_cible"]
        plan = {"type": "au prix" if entree == p else "ordre limite sur l'EMA 20 15 min",
                "entree": arrondi(entree, p), "stop": arrondi(stop, p), "cible": arrondi(entree + sg * rr * dist, p),
                "ratio": rr, "distance_stop_pct": round(dist / entree * 100, 2),
                "distance_stop_atr_1h": round(dist / atr1, 2), "stop_loss": note_stop,
                "plus_1r": arrondi(entree + sg * dist, p), "plus_2r": arrondi(entree + sg * 2 * dist, p),
                "take_profits": [{"nom": x["nom"], "prix": arrondi(entree + sg * x["r"] * dist, p), "r": x["r"], "part_pct": x["part_pct"]}
                                 for x in TP_MASTER]}
    filtres = []
    ouverte, txt_sess = etat_session(cfg, sym, dt)
    if not ouverte:
        filtres.append(txt_sess)
    agenda = charger_agenda(dt.date())
    if not agenda and cfg["news"]["agenda_obligatoire"]:
        filtres.append(f"agenda du {dt.date().isoformat()} absent")
    ev = fenetre_news(cfg, sym, dt, agenda)
    if ev:
        filtres.append(f"fenetre news : {ev['titre']} a {ev['heure']}")
    trades = J.trades_load()
    b = bilan_jour(trades, dt.date())
    if b["verrou"]:
        filtres.append("journee arretee : " + ", ".join(b["raisons_verrou"]))
    groupes = J.load_json(J.ROOT / "config" / "strategie.json", {}).get("groupes_correles", [])
    for gr in groupes:
        if sym in gr:
            deja = [f"{t['symbole']} {t['sens']} ({t.get('type', 'swing')})" for t in J.ouverts(trades) if t["symbole"] in gr]
            if deja:
                filtres.append(f"position deja ouverte dans le meme groupe : {', '.join(deja)} (une seule par groupe)")
    if verdict == "setup valide" and filtres:
        verdict = "bloque"
    return {**base, "sens": sens, "tendance_1d": tendance_1d, "verdict": verdict, "conditions": c, "obligatoires_ok": oblig,
            "bonus": bonus, "score": sc, "volatilite_anormale": vol_anormale,
            "conditions_manquantes": manquantes, "plan": plan, "session": txt_sess,
            "session_nom": session_en_cours(cfg, sym, dt), "fictif_seulement": sym in cfg.get("fictif_seulement", []), "filtres": filtres,
            "atr_1h_pct": atr1_pct, "age_bougies_min": ages}


# ---------------------------------------------------------------- commandes
def cmd_horloge(_):
    cfg = regles()
    dt = maintenant()
    d = dt.date()
    agenda = charger_agenda(d)
    sess = {s: etat_session(cfg, s, dt)[1] for s in cfg["symboles"]}
    fin = hm(cfg["cloture_forcee"])
    J.out({"ok": True, "date": d.isoformat(), "jour": J.JOURS[dt.weekday()],
           "date_longue": f"{J.JOURS[dt.weekday()]} {d.day} {J.MOIS[d.month - 1]} {d.year}",
           "heure_paris": dt.strftime("%H:%M"), "utc": J.iso(J.now_utc()),
           "hier": (d - timedelta(days=1)).isoformat(), "demain": (d + timedelta(days=1)).isoformat(),
           "sessions": sess,
           "sessions_en_cours": sorted({x for x in (session_en_cours(cfg, s, dt) for s in cfg["symboles"]) if x}),
           "fictif_seulement": cfg.get("fictif_seulement", []), "fin_nouvelles_entrees": cfg["fin_nouvelles_entrees"],
           "cloture_forcee": cfg["cloture_forcee"], "cloture_due": minutes_du_jour(dt) >= fin,
           "agenda_du_jour": bool(agenda),
           "regle": "Date ton travail avec 'date', 'jour' et 'date_longue' ci-dessus, jamais de memoire. "
                    "Une date relative ('demain', 'mercredi') se convertit avec ces valeurs."})


def cmd_regles(_):
    J.out(regles())


def cmd_agenda(a):
    d = maintenant().date()
    if not a.fichier:
        ag = charger_agenda(d)
        J.out({"ok": bool(ag), "date": d.isoformat(), "agenda": ag} if ag else
              {"ok": False, "date": d.isoformat(), "erreur": "agenda du jour absent"})
        return
    src = J.load_json(Path(a.fichier), None)
    if not isinstance(src, dict) or not isinstance(src.get("evenements"), list):
        J.die('Format attendu : {"date": "AAAA-MM-JJ", "evenements": [{"heure": "14:30", "titre": "...", "importance": "majeur|moyen", "marches": ["TOUS" ou symboles], "source": "..."}]}')
    if src.get("date") != d.isoformat():
        J.die(f"Agenda date du {src.get('date')} alors que nous sommes le {d.isoformat()} ({J.JOURS[d.weekday()]}) : refuse")
    cfg = regles()
    connus = set(cfg["symboles"]) | {"TOUS", "XAGUSD", "EURUSD", "USOIL"}
    evs = []
    for ev in src["evenements"]:
        if not re.fullmatch(r"\d{2}:\d{2}", str(ev.get("heure", ""))):
            J.die(f"Heure invalide (HH:MM, heure de Paris) : {ev}")
        if ev.get("importance") not in ("majeur", "moyen"):
            J.die(f"importance doit etre 'majeur' ou 'moyen' : {ev}")
        m = [x.upper() for x in ev.get("marches", [])]
        if not m or not set(m) <= connus:
            J.die(f"marches inconnus dans {ev} (attendu : TOUS ou {', '.join(sorted(connus - {'TOUS'}))})")
        if not ev.get("titre"):
            J.die(f"titre manquant : {ev}")
        evs.append({"heure": ev["heure"], "titre": ev["titre"], "importance": ev["importance"], "marches": m,
                    "source": ev.get("source", "")})
    evs.sort(key=lambda e: e["heure"])
    res = {"date": d.isoformat(), "jour": J.JOURS[d.weekday()], "enregistre_le": J.iso(J.now_utc()), "evenements": evs}
    DOSSIER.mkdir(parents=True, exist_ok=True)
    J.save_json(fichier_agenda(d), res)
    J.out({"ok": True, **res})


CHAMPS_TRI = ("prix", "ema20_4h", "ema50_4h", "ema20_1h", "ema50_1h", "atr_1h_pct", "ema20_1d", "ema50_1d")


def trier(donnees, cfg, dt, trades):
    """Ecarte les marches qui echoueraient a coup sur aux conditions obligatoires d'evaluer(), classe les autres.
    Un marche avec une position fictive ouverte est toujours garde (gestion)."""
    dt_utc = dt.astimezone(timezone.utc)
    st = cfg["setup"]
    # sous ce mouvement 1h, le stop loss minimum (frais) depasse le stop loss maximum (en ATR 1h)
    atr_frais = J.config()["frais_aller_retour_pct"] / st["frais_max_pct_du_risque"] * 100 / st["stop_structure"]["max_atr_1h"]
    ouverts = {t["symbole"] for t in J.ouverts(trades)}
    reels = J.config().get("capital_reel", {}).get("symboles", [])
    gardes, ecartes = [], []
    for sym in [s for s in cfg["symboles"] if s in ouverts or etat_session(cfg, s, dt)[0]]:
        d, raison, force = donnees.get(sym), None, 0
        if not isinstance(d, dict) or not all(isinstance(d.get(k), (int, float)) and d[k] > 0 for k in CHAMPS_TRI):
            raison = "donnee indisponible (EMA, ATR ou prix absent)"
        else:
            for tf in ("1h", "4h", "1d"):
                try:
                    age = (dt_utc - J.parse_iso(str(d.get(f"ferme_{tf}")).replace("Z", "+00:00"))).total_seconds() / 60
                except ValueError:
                    raison = f"heure de la bougie {tf} absente"
                    break
                if not -5 <= age <= cfg["fraicheur_max_minutes"][tf]:
                    raison = f"donnees perimees (bougie {tf} fermee il y a {age:.0f} min)"
                    break
        if raison is None:
            p, atr = d["prix"], d["atr_1h_pct"]
            vmin, vmax = cfg["volatilite_atr_1h_pct"][famille(cfg, sym)]
            h = p > d["ema50_4h"] and d["ema20_4h"] > d["ema50_4h"]
            b = p < d["ema50_4h"] and d["ema20_4h"] < d["ema50_4h"]
            h1 = p > d["ema50_1h"] and d["ema20_1h"] > d["ema50_1h"]
            b1 = p < d["ema50_1h"] and d["ema20_1h"] < d["ema50_1h"]
            fond = "hausse" if p > d["ema50_1d"] and d["ema20_1d"] > d["ema50_1d"] else "baisse" if p < d["ema50_1d"] and d["ema20_1d"] < d["ema50_1d"] else "neutre"
            # MoonX arrondit l'ATR a 0,01 % : marge de 0,005 pour ne rien ecarter a tort
            if not (h or b):
                raison = "pas de tendance 4h claire"
            elif fond == ("baisse" if h else "hausse"):
                raison = f"contre la tendance de fond ({fond} en 1d)"
            elif not ((h and h1) or (b and b1)):
                raison = "1h pas d'accord avec le 4h"
            elif atr + 0.005 < atr_frais:
                raison = f"bouge trop peu : {atr:g} % par heure, il faut {atr_frais:g} % pour couvrir les frais"
            elif not vmin - 0.005 <= atr <= vmax + 0.005:
                raison = f"volatilite hors limites : {atr:g} % par heure, attendu {vmin:g} a {vmax:g} %"
            else:
                force = abs(d["ema20_4h"] - d["ema50_4h"]) / p * 100 / atr
        if raison and sym not in ouverts:
            ecartes.append({"symbole": sym, "raison": raison})
        else:
            gardes.append({"symbole": sym, "force": round(force, 2), "position_ouverte": sym in ouverts,
                           "marche_reel": sym in reels, **({"note": raison} if raison else {})})
    gardes.sort(key=lambda x: (not x["position_ouverte"], not x["marche_reel"], -x["force"]))
    n = max(cfg["tri"]["max_analyses"], sum(x["position_ouverte"] for x in gardes))
    ecartes += [{"symbole": x["symbole"], "raison": f"tendance moins nette que les {n} marches analyses"} for x in gardes[n:]]
    return gardes[:n], ecartes


def cmd_tri(a):
    donnees = J.load_json(Path(a.fichier), None)
    if not isinstance(donnees, dict):
        J.die('Format attendu : {"BTC": {"prix": .., "ema20_4h": .., "ema50_4h": .., "ferme_4h": "closesAt", "ema20_1h": .., "ema50_1h": .., "atr_1h_pct": .., "ferme_1h": "closesAt", "ema20_1d": .., "ema50_1d": .., "ferme_1d": "closesAt"}, ...}')
    cfg, dt = regles(), maintenant()
    donnees = {str(k).upper(): v for k, v in donnees.items()}
    inconnus = sorted(set(donnees) - set(cfg["symboles"]))
    if inconnus:
        J.die(f"Marches hors du day trading : {', '.join(inconnus)}")
    gardes, ecartes = trier(donnees, cfg, dt, J.trades_load())
    res = {"date": dt.date().isoformat(), "heure": dt.strftime("%H:%M"), "a_analyser": gardes, "ecartes": ecartes}
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = DOSSIER / f"{dt.date().isoformat()}.json"
    with J.verrou(f):
        tout = J.load_json(f, {"date": dt.date().isoformat(), "scans": []})
        tout.setdefault("tris", []).append(res)
        J.save_json(f, tout)
    J.out({"ok": True, **res})


def cmd_evaluer(a):
    cfg = regles()
    fichiers = [Path(a.f1d), Path(a.f4h), Path(a.f1h), Path(a.f15m)]
    ds = [J.load_json(f, None) for f in fichiers]
    if not all(isinstance(d, dict) for d in ds):
        J.die("Fichiers d'indicateurs illisibles (sorties brutes de get_technical_indicators en 1d, 4h, 1h, 15m attendues)")
    bougies = J.load_json(Path(a.bougies), None)
    if isinstance(bougies, dict) and bougies.get("interval") not in (None, "15m"):
        J.die(f"Le fichier de bougies doit etre en 15m, pas {bougies.get('interval')}")
    if not (isinstance(bougies, list) or (isinstance(bougies, dict) and isinstance(bougies.get("candles"), list))):
        J.die("Fichier de bougies illisible (sortie brute de get_candles en 15m attendue)")
    sym = a.symbole.upper()
    for d, tf in zip(ds, ("1d", "4h", "1h", "15m")):
        if d.get("interval") != tf:
            J.die(f"Le fichier attendu en {tf} contient l'intervalle {d.get('interval')}")
    for d in ds:
        norm = str(d.get("symbol", sym)).replace("/", "").upper()
        if not norm.startswith(sym):
            J.die(f"Le fichier contient {d.get('symbol')} et non {sym}")
    dt = maintenant()
    res = evaluer(sym, *ds, bougies, cfg, dt)
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = DOSSIER / f"{dt.date().isoformat()}.json"
    with J.verrou(f):
        tout = J.load_json(f, {"date": dt.date().isoformat(), "scans": []})
        tout["scans"].append({**res, "evalue_le": J.iso(J.now_utc())})
        J.save_json(f, tout)
    J.out({"ok": True, **res})


def cmd_confirmer(a):
    d5 = J.load_json(Path(a.f5m), None)
    if not isinstance(d5, dict):
        J.die("Fichier 5 min illisible (sortie brute de get_technical_indicators en 5m attendue)")
    if a.sens not in ("long", "short"):
        J.die("--sens long ou short")
    J.out({"ok": True, "symbole": a.symbole.upper(), "sens": a.sens, **confirmer_5m(d5, a.sens, regles(), maintenant())})


def cmd_jour(_):
    cfg = regles()
    dt = maintenant()
    trades = J.trades_load()
    b = bilan_jour(trades, dt.date())
    latest = J.load_json(J.LATEST, {})
    actions = []
    for t in [t for t in trades if t.get("type") == "intraday" and t["statut"] == "ouvert"]:
        if t.get("date_jour") != dt.date().isoformat():
            actions.append({"id": t["id"], "action": "fermer", "raison": f"position intraday du {t.get('date_jour')} encore ouverte : a fermer"})
            continue
        v = latest.get(t["symbole"])
        if not v or J.now_utc() - J.parse_iso(v["maj"]) > PRIX_MAX_AGE:
            actions.append({"id": t["id"], "action": "rafraichir le prix", "raison": "dernier prix MoonX de plus de 30 min"})
            continue
        px = float(v["prix"])
        r = abs(t["entree"] - t["stop"])
        gain_r = round((px - t["entree"]) * (1 if t["sens"] == "long" else -1) / r, 2) if r else 0
        stop_au_be = (t["stop"] >= t["entree"]) if t["sens"] == "long" else (t["stop"] <= t["entree"])
        r_init = abs(t["entree"] - (t["modifications"][0]["avant"]["stop"] if t.get("modifications") else t["stop"]))
        plus1 = t["entree"] + (r_init if t["sens"] == "long" else -r_init)
        stop_a_1r = (t["stop"] >= plus1) if t["sens"] == "long" else (t["stop"] <= plus1)
        gain_r = round((px - t["entree"]) * (1 if t["sens"] == "long" else -1) / r_init, 2) if r_init else 0
        if gain_r >= 2 and not stop_a_1r:
            p1 = round(plus1, 8)
            actions.append({"id": t["id"], "action": "remonter le stop loss a +1R (gain garanti)",
                            "commande": f"python -I scripts/journal.py modifier {t['id']} --stop {p1} --raison \"+2R atteint : stop loss a +1R\"",
                            "gain_r": gain_r})

        else:
            actions.append({"id": t["id"], "action": "garder", "gain_r": gain_r})
    if minutes_du_jour(dt) >= hm(cfg["cloture_forcee"]) and b["ouverts"]:
        actions.append({"action": "cloture du soir", "commande": "python -I scripts/daytrade.py cloture"})
    J.out({"ok": True, "date": dt.date().isoformat(), "jour": J.JOURS[dt.weekday()], "heure_paris": dt.strftime("%H:%M"),
           **b, "actions": actions})


def cmd_cloture(a):
    dt = maintenant()
    trades = J.trades_load()
    latest = J.load_json(J.LATEST, {})
    fermes, refus = [], []
    for t in trades:
        if t.get("type") != "intraday" or t["statut"] != "ouvert":
            continue
        v = latest.get(t["symbole"])
        if not v or J.now_utc() - J.parse_iso(v["maj"]) > PRIX_MAX_AGE:
            refus.append(f"{t['symbole']} : dernier prix de plus de 30 min, enregistre d'abord le prix MoonX (journal.py prix)")
            continue
        J.cloturer(t, float(v["prix"]), "fin de journee")
        t["raison_fermeture"] = a.raison or f"cloture du soir du {dt.date().isoformat()} (day trading : rien ne reste ouvert la nuit)"
        fermes.append({"id": t["id"], "symbole": t["symbole"], "sens": t["sens"], "prix_sortie": t["prix_sortie"],
                       "pnl_usdt": t["pnl_usdt"], "r": t["r_multiple"]})
    J.trades_save(trades)
    if refus:
        J.out({"ok": False, "fermes": fermes, "erreur": " ; ".join(refus)})
        sys.exit(2)
    J.out({"ok": True, "date": dt.date().isoformat(), "fermes": fermes,
           "bilan_jour": {k: v for k, v in bilan_jour(trades, dt.date()).items() if k != "ouverts"}})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("horloge").set_defaults(f=cmd_horloge)
    sub.add_parser("regles").set_defaults(f=cmd_regles)
    s = sub.add_parser("agenda"); s.add_argument("--fichier"); s.set_defaults(f=cmd_agenda)
    s = sub.add_parser("tri"); s.add_argument("fichier"); s.set_defaults(f=cmd_tri)
    s = sub.add_parser("evaluer"); s.add_argument("symbole"); s.add_argument("f4h"); s.add_argument("f1h"); s.add_argument("f15m")
    s.add_argument("--f1d", required=True, help="sortie brute de get_technical_indicators en 1d")
    s.add_argument("--bougies", required=True, help="sortie brute de get_candles en 15m (limit 20)")
    s.set_defaults(f=cmd_evaluer)
    s = sub.add_parser("confirmer"); s.add_argument("symbole"); s.add_argument("--sens", required=True); s.add_argument("f5m")
    s.set_defaults(f=cmd_confirmer)
    sub.add_parser("jour").set_defaults(f=cmd_jour)
    s = sub.add_parser("cloture"); s.add_argument("--raison"); s.set_defaults(f=cmd_cloture)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
