# -*- coding: utf-8 -*-
"""
Envoi des briefs Strikapital X sur Telegram (sens unique : agent -> Glenden).

Le token du bot n'est JAMAIS ecrit dans le projet : il est lu dans la variable
d'environnement TELEGRAM_BOT_TOKEN. Le chat_id (pas secret) est garde dans
config/telegram.json par la commande chat-id.

Usage :
  python -I scripts/telegram.py statut
  python -I scripts/telegram.py chat-id          # apres avoir envoye un message au bot
  python -I scripts/telegram.py brief [--date AAAA-MM-JJ] [--apercu]   # --apercu : affiche sans envoyer
  python -I scripts/telegram.py dashboard [--mobile]  # envoie dashboard/index.html (ou l'app mobile) en piece jointe
  python -I scripts/telegram.py envoyer --texte "..." | --fichier CHEMIN [--apercu]
      (texte mis en forme en HTML ; un fichier de journal/semaine/ est envoye en resume court)
  python -I scripts/telegram.py news --fichier journal/news/AAAA-MM-JJ.json [--apercu]
      (une news = une photo avec sa legende ; sans image, apercu de l'article avec sa grande image)
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

# Dans le cloud (Linux, horloge en UTC), on force l'heure de Paris. Sur le PC Windows, rien ne change.
import time as _time
if os.name != "nt" and not os.environ.get("TZ"):
    os.environ["TZ"] = "Europe/Paris"
    _time.tzset()

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
CONF = ROOT / "config" / "telegram.json"
BRIEFS = ROOT / "journal" / "briefs"
LIMITE = 4000  # Telegram coupe a 4096 caracteres


def out(d):
    print(json.dumps(d, ensure_ascii=False, indent=2))


def die(msg):
    print(json.dumps({"erreur": msg}, ensure_ascii=False))
    sys.exit(2)


def token():
    t = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not t:
        die("TELEGRAM_BOT_TOKEN absent : Telegram non configure")
    return t


def conf():
    if CONF.exists():
        return json.loads(CONF.read_text(encoding="utf-8"))
    return {}


def api(methode, params=None, tolerant=False):
    url = f"https://api.telegram.org/bot{token()}/{methode}"
    data = urllib.parse.urlencode(params).encode() if params else None
    try:
        with urllib.request.urlopen(url, data=data, timeout=20) as r:
            rep = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            rep = json.loads(e.read().decode("utf-8"))
        except Exception:
            die(f"Telegram HTTP {e.code}")
    except urllib.error.URLError as e:
        die(f"Telegram injoignable : {e.reason}")
    if not rep.get("ok"):
        if tolerant:
            return None
        die(f"Telegram a refuse : {rep.get('description', 'raison inconnue')}")
    return rep["result"]


def api_fichier(methode, champs, nom_champ, chemin, type_mime="text/html"):
    """Envoi multipart (piece jointe) sans dependance externe."""
    limite = "----strikapital" + os.urandom(8).hex()
    corps = bytearray()
    for k, v in champs.items():
        corps += f"--{limite}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
    corps += (f"--{limite}\r\nContent-Disposition: form-data; name=\"{nom_champ}\"; filename=\"{chemin.name}\"\r\n"
              f"Content-Type: {type_mime}\r\n\r\n").encode("utf-8")
    corps += chemin.read_bytes() + f"\r\n--{limite}--\r\n".encode("utf-8")
    req = urllib.request.Request(f"https://api.telegram.org/bot{token()}/{methode}", data=bytes(corps),
                                 headers={"Content-Type": f"multipart/form-data; boundary={limite}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            rep = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            rep = json.loads(e.read().decode("utf-8"))
        except Exception:
            die(f"Telegram HTTP {e.code}")
    except urllib.error.URLError as e:
        die(f"Telegram injoignable : {e.reason}")
    if not rep.get("ok"):
        die(f"Telegram a refuse : {rep.get('description', 'raison inconnue')}")
    return rep["result"]


def morceaux(texte):
    res, cur = [], ""
    for ligne in texte.splitlines(keepends=True):
        if len(cur) + len(ligne) > LIMITE:
            res.append(cur); cur = ""
        cur += ligne[:LIMITE]
    if cur.strip():
        res.append(cur)
    return res


def md_html(texte):
    """Markdown simple (titres, **gras**, puces) -> HTML Telegram propre."""
    lignes = []
    for l in texte.strip().splitlines():
        l = l.rstrip()
        if not l.strip():
            if lignes and lignes[-1] != "":
                lignes.append("")
            continue
        m = re.match(r"^#{1,6}\s+(.*)", l)
        t = html.escape(re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", m.group(1) if m else l), quote=False)
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t).replace("**", "").replace("`", "")
        t = re.sub(r"^(\s*)[-*] ", lambda x: ("   " if x.group(1) else "") + "• ", t)
        lignes.append(f"<b>{re.sub(r'</?b>', '', t)}</b>" if m else t)
    return "\n".join(lignes).strip()


def envoyer(texte):
    """Message ecrit par un agent : mis en forme en HTML, repli en texte brut si Telegram le refuse."""
    cid = conf().get("chat_id")
    if not cid:
        die("chat_id absent : envoie un message a ton bot puis lance 'telegram.py chat-id'")
    n = 0
    for p in assembler([b for b in md_html(texte).split("\n\n") if b.strip()]):
        if api("sendMessage", {"chat_id": cid, "text": p, "parse_mode": "HTML", "disable_web_page_preview": "true"}, tolerant=True) is None:
            brut = html.unescape(re.sub(r"<[^>]+>", "", p))
            api("sendMessage", {"chat_id": cid, "text": brut, "disable_web_page_preview": "true"})
        n += 1
    return n


def section(txt, titre):
    m = re.search(rf"^{re.escape(titre)}.*?$(.*?)(?=^## |\Z)", txt, re.S | re.M)
    return m.group(1).strip() if m else ""


def propre(t):
    """Markdown du brief -> texte HTML sur pour Telegram."""
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", t)
    t = re.sub(r"\*\*|__|`", "", t)
    return html.escape(t.strip(), quote=False)


def majuscule(t):
    return t[:1].upper() + t[1:]


def puce(sec, debut):
    """Puce de premier niveau commencant par `debut`, avec ses sous-puces : (texte, [lignes])."""
    m = re.search(rf"^- {re.escape(debut)}[^\n]*(?:\n(?!- |\n)[^\n]*)*", sec, re.M)
    if not m:
        return "", []
    lignes = m.group(0).splitlines()
    tete = re.sub(r"^- [^:]*:\s*", "", lignes[0])
    return tete.strip(), lignes[1:]


def lire_idees(sec):
    """Idees numerotees de la section 3. None si une idee ne suit pas le modele (repli sur le texte complet)."""
    _, lignes = puce(sec, "Idees pour tes 100 EUR")
    idees, notes, cur = [], [], None
    for l in lignes:
        if re.match(r"^  - ", l):
            t = l[4:].strip()
            if "verdict" in t.split(":")[0]:
                cur = {"tete": t, "details": []}
                idees.append(cur)
            else:
                cur = None
                notes.append(t)
        elif cur is not None and l.strip():
            cur["details"].append(re.sub(r"^\s*- ", "", l).strip())
    for i in idees:
        t = re.sub(r"\*\*", "", i["tete"])
        m = re.match(r"(?:\d+\.\s*)?(.+?)\s*\|\s*verdict\s*:\s*(.+)", t)
        niv = next((d for d in i["details"] if re.match(r"Entr[ée]e\b", d)), "")
        n = re.match(r"Entr[ée]e\s+(.+?)\s*\|\s*Stop(?: loss)?\s+(.+?)\s*\|\s*(?:Cible|Take profit)\s+([^|]+)", niv, re.I)
        taille = next((d for d in i["details"] if d.startswith("Pour tes 100 EUR")), niv)
        perte = re.search(r"perte si stop(?: loss)?\s+([\d.,]+ \w+)", taille, re.I)
        gain = re.search(r"gain si (?:cible|take profit)\s+([\d.,]+ \w+)", taille, re.I)
        quantite = re.search(r"quantit[ée]\s+([\d.,]+(?:\s[A-Za-z]+)?)", taille)
        if not (m and n and perte and gain and quantite):
            return None, notes
        i.update(nom=m.group(1), verdict=m.group(2).strip(), niveaux=[x.strip().rstrip(".") for x in n.groups()],
                 perte=perte.group(1), gain=gain.group(1), quantite=quantite.group(1))
    return idees, notes


def court(t, n=110):
    """Coupe une phrase trop longue a la fin d'un mot."""
    t = t.strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def bloc_idee(i):
    """Une idee en 3 lignes : nom, prix d'entree, stop loss / take profit. Le detail reste replie."""
    pret = i["verdict"].lower().startswith("conditions r")
    e, s, c = (propre(x) for x in i["niveaux"])
    sens = "📈" if re.search(r"achat|long", i["nom"], re.I) else "📉"
    lignes = [f"{'🟢' if pret else '🟡'} {sens} <b>{propre(i['nom'])}</b> · {propre(i['verdict'])}",
              f"🎯 Prix d'entrée <b>{e}</b>",
              f"🛑 Stop loss {s} → −{propre(i['perte'])}",
              f"💰 Take profit {c} → +{propre(i['gain'])}"]
    ordre = next((d for d in i["details"] if d.startswith("L'ordre")), "")
    attention = [d for d in i["details"] if d.startswith("Attention")]
    # Les conditions d'annulation et mises en garde restent visibles, jamais repliees.
    etapes = []
    for ph in re.split(r"(?<=[.!])\s+(?=[A-ZÉ])", re.sub(r"^L'ordre[^:]*:\s*", "", ordre)):
        if re.match(r"(Si |Id[ée]e annul|Ne |Pas d|Attention|Risque|M[êe]me r[ée]serve)", ph):
            attention.append(ph)
        elif ph:
            etapes.append(ph)
    lignes += [f"⚠️ {propre(a)}" for a in attention]
    replie = [f"📦 Quantité : {propre(i['quantite'])}"]
    replie += [propre(d).replace(" | ", "\n") for d in i["details"] if d.startswith("Mon analyse")]
    if etapes:
        replie.append("🧭 L'ordre pas à pas : " + propre(" ".join(etapes)))
    lignes.append("<blockquote expandable>" + "\n\n".join(replie) + "</blockquote>")
    return "\n".join(lignes)


def resume_brief(txt):
    """Message Telegram court : la phrase du jour, les idees en 3 lignes, 4 dates, le compte en une ligne."""
    m = re.match(r"# Brief Strikapital X du (\S+) \((\w+), ([\d:]+)", txt)
    titre = f"{majuscule(m.group(2))} {m.group(1)[8:]}/{m.group(1)[5:7]} · {m.group(3)}" if m else ""
    blocs = ["☀️ <b>Brief Strikapital X</b>" + (f" · {titre}" if titre else "")]
    m = re.search(r"\*\*En une phrase :\*\*(.*)", txt)
    if m:
        blocs[0] += "\n\n💬 " + majuscule(propre(m.group(1)))

    s1 = section(txt, "## 1. Contexte et news")
    s3 = section(txt, "## 3. Decisions du jour")
    s4 = section(txt, "## 4. Journal fictif")
    s5 = section(txt, "## 5. Compte MoonX reel")

    garde = puce(s5, "Garde-fou")[0]
    pause = bool(re.search(r"pause obligatoire", s5, re.I) and not re.search(r"pas de pause", garde, re.I))
    if pause:
        blocs.append(f"⛔ <b>PAUSE : pas de trade réel</b>\n{propre(garde)}")

    idees, notes = lire_idees(s3)
    if idees is None:  # modele non suivi : on envoie tout plutot que d'omettre une information
        blocs.append("💡 <b>Décisions du jour</b>")
        blocs += [propre(l) for l in s3.splitlines() if l.strip()]
    elif idees:
        blocs.append("💡 <b>Les idées du jour</b> · <i>tu décides, tu exécutes</i>")
        blocs += [bloc_idee(i) for i in idees]
        if notes:
            blocs.append("ℹ️ <b>À lire avant un ordre</b>\n<blockquote expandable>"
                         + "\n\n".join(propre(n) for n in notes) + "</blockquote>")
    else:
        blocs.append("😴 <b>Aucune idée aujourd'hui.</b> Pas de trade vaut mieux qu'un mauvais trade.")

    _, agenda = puce(s1, "Agenda a risque")
    agenda = [re.sub(r"\s*Sources? :.*$", "", re.sub(r"^\s*- ", "", l)).strip() for l in agenda]
    agenda = [a for a in agenda if a and not a.lower().startswith("plus loin")]
    if agenda:
        blocs.append("📅 <b>À venir</b>\n" + "\n".join(f"⏰ {propre(court(a))}" for a in agenda[:4]))

    solde = re.sub(r",? ?entièrement libre|,? ?tout libre", "", puce(s5, "Solde unifie")[0]).split("·")[0].split("|")[0]
    eq = re.split(r"\s*\(|\s*\|", puce(s4, "Equity fictive")[0])[0]
    ligne = "💼 " + (propre(solde.strip().rstrip(".")) or "solde : donnée indisponible")
    ligne += " · " + ("⛔ pause en cours" if pause else "✅ pas de pause")
    if eq:
        ligne += f"\n🧪 Journal fictif : {propre(eq)}"
    blocs.append(ligne)
    blocs.append("🤖 <i>Aucun ordre passé par l'agent. Analyse, pas un conseil en investissement.</i>")
    return blocs


def resume_semaine(txt):
    """Plan de la semaine en version courte : position, dates cles, heures a eviter, marches a surveiller."""
    m = re.search(r"du (\d{4})-(\d\d)-(\d\d) \((\w+), ([\d:]+)", txt.splitlines()[0])
    blocs = ["🗓 <b>Plan de la semaine</b>" + (f" · {majuscule(m.group(4))} {m.group(3)}/{m.group(2)}" if m else "")]
    pos = section(txt, "## Ta position réelle")
    l = [re.sub(r"^- ", "", x) for x in pos.splitlines() if x.startswith("- ")]
    garde = next((x for x in l if x.startswith("Garde-fou")), "")
    feu = re.search(r"feu (vert|orange|rouge)", garde)
    pos_txt = "aucune position" if l and l[0].lower().startswith("aucune position") else court(l[0], 90) if l else "donnée indisponible"
    solde = next((re.sub(r"^Solde[^:]*:\s*", "", x) for x in l if x.startswith("Solde")), "")
    blocs.append("💼 " + propre(pos_txt.rstrip(".")) + (f" · {propre(solde.rstrip('.'))}" if solde else "")
                 + (f" · feu {feu.group(1)}" if feu else ""))
    ag = [re.sub(r"^- ", "", x) for x in section(txt, "## Agenda à risque").splitlines() if x.startswith("- ")]
    cles = [x for x in ag if x.startswith("**")] or ag[:3]
    if cles:
        blocs.append("📅 <b>Dates clés</b>\n" + "\n".join(
            "• " + propre(court(re.sub(r"\s*\(.*?\)\s*$", "", re.search(r"\*\*(.+?)\*\*", x).group(1) if "**" in x else x).rstrip("."), 90))
            for x in cles[:4]))
    hs = [re.sub(r"^- ", "", x) for x in section(txt, "## Heures sans nouveau trade").splitlines() if x.startswith("- ")]
    if hs:
        blocs.append("⛔ <b>Pas de nouveau trade</b>\n" + "\n".join("🕐 " + propre(court(re.sub(r"\s*\([^)]*\)", "", x).rstrip("."), 100)) for x in hs[:3]))
    vus = []
    for x in section(txt, "## Niveaux à surveiller").splitlines():
        n = re.match(r"^- \*\*(.+?) \(([^)]*)\) ?:\*\*\s*(achat|vente)[^.]*\.\s*Verdict : ([^.(]+)", x)
        if not n or "pas de setup" in n.group(4):
            continue
        e = re.search(r"Prix d'entrée ([\d  ,.]+)", x); sl = re.search(r"stop loss ([\d  ,.]+)", x); tp = re.search(r"take profit ([\d  ,.]+)", x)
        niv = f"entrée {e.group(1).strip(' ,.')} · stop loss {sl.group(1).strip(' ,.')} · take profit {tp.group(1).strip(' ,.')}" if e and sl and tp else ""
        vus.append(f"{'🟢' if 'valide' in n.group(4) else '🟡'} <b>{propre(n.group(1))}</b> · {n.group(3)}" + (f"\n{propre(niv)}" if niv else ""))
    blocs.append("🎯 <b>À surveiller</b>\n" + ("\n".join(vus) if vus else "Rien cette semaine pour l'instant."))
    blocs.append("📱 <i>Plan complet dans l'app. Aucun ordre passé par l'agent.</i>")
    return blocs


def assembler(blocs):
    """Regroupe les blocs en messages sous la limite, sans jamais couper un bloc (donc une balise)."""
    res, cur = [], ""
    for b in blocs:
        if len(b) > LIMITE:  # bloc hors norme : on retire les balises pour pouvoir le couper
            brut = html.escape(html.unescape(re.sub(r"<[^>]+>", "", b)), quote=False)
            petits = morceaux(brut)
        else:
            petits = [b]
        for x in petits:
            if cur and len(cur) + 2 + len(x) > LIMITE:
                res.append(cur)
                cur = ""
            cur = f"{cur}\n\n{x}" if cur else x
    if cur:
        res.append(cur)
    return res


def envoyer_html(messages):
    cid = conf().get("chat_id")
    if not cid:
        die("chat_id absent : envoie un message a ton bot puis lance 'telegram.py chat-id'")
    for m in messages:
        api("sendMessage", {"chat_id": cid, "text": m, "parse_mode": "HTML", "disable_web_page_preview": "true"})
    return len(messages)


EMOJI_CAT = {"crypto": "🪙", "indices": "📈", "actions": "📈", "or": "🥇", "metaux": "🥇", "petrole": "🛢️",
             "forex": "💱", "banques centrales": "🏦", "macro": "🏦", "geopolitique": "🌍"}
NEWS_MAX, NEWS_AGE_JOURS, LEGENDE_MAX = 5, 3, 1024


def _https(u):
    u = str(u or "").strip()
    return u if re.match(r"^https://[^\s\"'<>]+$", u) else ""


def news_valides(d, aujourdhui):
    """Garde les news datees de moins de 3 jours (ni futures), avec un lien https. Rien d'invente : un champ manquant est vide."""
    res, jetees = [], []
    for n in (d.get("news") or [])[:20]:
        titre = str(n.get("titre") or "").strip()
        try:
            jour = datetime.strptime(str(n.get("date") or "")[:10], "%Y-%m-%d").date()
        except ValueError:
            jetees.append(f"{titre[:40]} : date illisible"); continue
        age = (aujourdhui - jour).days
        if age < 0 or age >= NEWS_AGE_JOURS:
            jetees.append(f"{titre[:40]} : date {jour} hors des 3 derniers jours"); continue
        if not titre or not _https(n.get("lien")):
            jetees.append(f"{titre[:40] or '?'} : titre ou lien https manquant"); continue
        res.append({**n, "titre": titre, "jour": jour, "lien": _https(n.get("lien")), "image": _https(n.get("image"))})
    return res[:NEWS_MAX], jetees


def legende_news(n):
    cat = str(n.get("categorie") or "").lower()
    emo = next((e for k, e in EMOJI_CAT.items() if k in cat), "📰")
    marches = ", ".join(str(m) for m in (n.get("marches") or [])[:4])
    pied = " · ".join(x for x in [f"🏷 {html.escape(marches, quote=False)}" if marches else "",
                                  f"🗞 {html.escape(str(n.get('source') or 'source ?'), quote=False)}",
                                  f"📅 {n['jour']:%d/%m}"] if x)
    impact = str(n.get("impact") or "").strip()
    corps = html.escape(str(n.get("resume") or "").strip(), quote=False)
    tete = f"{emo} <b>{html.escape(n['titre'], quote=False)}</b>"
    lien = f'🔗 <a href="{html.escape(n["lien"])}">Lire l\'article</a>'
    reste = LEGENDE_MAX - len(tete) - len(pied) - len(lien) - 40 - len(impact)
    if len(corps) > reste:
        corps = court(corps, max(60, reste))
    haut = [x for x in [tete, corps, f"👉 {html.escape(impact, quote=False)}" if impact else ""] if x]
    return "\n".join(haut) + "\n\n" + pied + "\n" + lien


def cmd_news(a):
    p = Path(a.fichier)
    if not p.exists():
        die(f"Fichier absent : {p}")
    d = json.loads(p.read_text(encoding="utf-8"))
    auj = datetime.now().date()
    news, jetees = news_valides(d, auj)
    jours = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    tete = f"📰 <b>Les news du jour</b> · {jours[auj.weekday()]} {auj:%d/%m}\n<i>{len(news)} news de moins de 3 jours, sources vérifiées.</i>"
    if a.apercu:
        print(tete); [print("\n----- " + ("photo " + n["image"] if n["image"] else "aperçu " + n["lien"]) + "\n" + legende_news(n)) for n in news]
        out({"ok": True, "news": len(news), "jetees": jetees}); return
    cid = conf().get("chat_id")
    if not cid:
        die("chat_id absent : envoie un message a ton bot puis lance 'telegram.py chat-id'")
    if not news:
        out({"ok": True, "news": 0, "jetees": jetees, "note": "aucune news valide : rien envoye"}); return
    api("sendMessage", {"chat_id": cid, "text": tete, "parse_mode": "HTML", "disable_web_page_preview": "true"})
    photos, apercus = 0, 0
    for n in news:
        cap = legende_news(n)
        if n["image"] and api("sendPhoto", {"chat_id": cid, "photo": n["image"], "caption": cap, "parse_mode": "HTML"}, tolerant=True):
            photos += 1; continue
        # sans image (ou image refusee) : Telegram affiche l'apercu de l'article avec sa grande image au-dessus du texte
        api("sendMessage", {"chat_id": cid, "text": cap, "parse_mode": "HTML",
                            "link_preview_options": json.dumps({"url": n["lien"], "prefer_large_media": True, "show_above_text": True})})
        apercus += 1
    out({"ok": True, "news": len(news), "photos": photos, "apercus_article": apercus, "jetees": jetees})


def cmd_statut(_):
    c = conf()
    out({"ok": True, "token_present": bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()),
         "chat_id_present": bool(c.get("chat_id"))})


def cmd_chat_id(_):
    maj = api("getUpdates")
    chats = {}
    for u in maj:
        msg = u.get("message") or u.get("edited_message") or {}
        ch = msg.get("chat") or {}
        if ch.get("type") == "private":
            chats[ch["id"]] = ch.get("first_name") or ch.get("username") or "?"
    if not chats:
        die("Aucun message prive recu par le bot : envoie-lui un message (par exemple /start) puis relance")
    if len(chats) > 1:
        die(f"Plusieurs conversations privees trouvees ({len(chats)}) : chat_id non enregistre, verification manuelle requise")
    cid, nom = next(iter(chats.items()))
    CONF.write_text(json.dumps({"chat_id": cid}, indent=2), encoding="utf-8")
    out({"ok": True, "chat_id_enregistre": True, "prenom_telegram": nom})


def cmd_brief(a):
    date = a.date or datetime.now().strftime("%Y-%m-%d")
    p = BRIEFS / f"{date}.md"
    if not p.exists():
        die(f"Brief absent : {p}")
    messages = assembler(resume_brief(p.read_text(encoding="utf-8")))
    if a.apercu:
        print("\n\n===== message suivant =====\n\n".join(messages))
        return
    n = envoyer_html(messages)
    out({"ok": True, "envoye": str(p), "messages": n})


def cmd_dashboard(a):
    mobile = getattr(a, "mobile", False)
    p = ROOT / "dashboard" / ("mobile/index.html" if mobile else "index.html")
    if not p.exists():
        die("Dashboard absent : lancer d'abord python -I scripts/" + ("mobile.py" if mobile else "dashboard.py"))
    cid = conf().get("chat_id")
    if not cid:
        die("chat_id absent : envoie un message a ton bot puis lance 'telegram.py chat-id'")
    date = datetime.now().strftime("%Y-%m-%d")
    copie = ROOT / "dashboard" / f"strikapital-{'mobile-' if mobile else ''}{date}.html"
    copie.write_bytes(p.read_bytes())
    try:
        lien = (json.loads((ROOT / "config" / "mobile.json").read_text(encoding="utf-8")).get("url", "")
                if mobile and (ROOT / "config" / "mobile.json").exists() else "")
        legende = (f"App Strikapital X du {date} (lecture seule), version hors ligne avec les données du brief. "
                   f"Prix en direct et équipe d'agents : {lien}" if mobile
                   else f"Dashboard Strikapital X du {date} (lecture seule). Ouvre-le dans ton navigateur.")
        api_fichier("sendDocument", {"chat_id": cid, "caption": legende},
                    "document", copie)
    finally:
        copie.unlink(missing_ok=True)
    out({"ok": True, "envoye": copie.name})


def cmd_fichier(a):
    """Envoie un fichier image du projet (icone, logo) en piece jointe, sans compression."""
    p = Path(a.chemin).resolve()
    if ROOT not in p.parents or not p.exists():
        die("Fichier introuvable ou hors du projet")
    types = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
    if p.suffix.lower() not in types:
        die("Seules les images PNG ou JPEG sont envoyees")
    cid = conf().get("chat_id")
    if not cid:
        die("chat_id absent : envoie un message a ton bot puis lance 'telegram.py chat-id'")
    api_fichier("sendDocument", {"chat_id": cid, "caption": a.legende or p.name}, "document", p, types[p.suffix.lower()])
    out({"ok": True, "envoye": p.name})


def cmd_envoyer(a):
    if a.fichier and Path(a.fichier).resolve().parent.name == "semaine":
        messages = assembler(resume_semaine(Path(a.fichier).read_text(encoding="utf-8")))
        if a.apercu:
            print("\n\n===== message suivant =====\n\n".join(messages))
            return
        out({"ok": True, "messages": envoyer_html(messages), "format": "resume court du plan"})
        return
    if a.fichier:
        texte = Path(a.fichier).read_text(encoding="utf-8")
    elif a.texte:
        texte = a.texte
    else:
        die("--texte ou --fichier requis")
    if a.apercu:
        print(md_html(texte))
        return
    out({"ok": True, "messages": envoyer(texte)})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("statut").set_defaults(f=cmd_statut)
    sub.add_parser("chat-id").set_defaults(f=cmd_chat_id)
    s = sub.add_parser("brief"); s.add_argument("--date"); s.add_argument("--apercu", action="store_true"); s.set_defaults(f=cmd_brief)
    s = sub.add_parser("dashboard"); s.add_argument("--mobile", action="store_true"); s.set_defaults(f=cmd_dashboard)
    s = sub.add_parser("fichier"); s.add_argument("chemin"); s.add_argument("--legende"); s.set_defaults(f=cmd_fichier)
    s = sub.add_parser("news"); s.add_argument("--fichier", required=True); s.add_argument("--apercu", action="store_true"); s.set_defaults(f=cmd_news)
    s = sub.add_parser("envoyer"); s.add_argument("--texte"); s.add_argument("--fichier"); s.add_argument("--apercu", action="store_true"); s.set_defaults(f=cmd_envoyer)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
