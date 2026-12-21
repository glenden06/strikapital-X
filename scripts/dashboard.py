# -*- coding: utf-8 -*-
"""
Dashboard local Strikapital X (lecture seule).

Genere dashboard/index.html a partir des fichiers du journal. Aucune donnee ne sort
du PC, aucun bouton d'ordre, de depot ou de wallet.

Usage :
  python -I scripts/dashboard.py
"""
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal as J  # noqa: E402

SORTIE = J.ROOT / "dashboard" / "index.html"


def esc(x):
    return html.escape(str(x), quote=True)


def md_inline(t):
    t = esc(t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               lambda m: f'<a href="{m.group(2)}" target="_blank" rel="noopener">{m.group(1)}</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"`(.+?)`", r"<code>\1</code>", t)
    return t


def md_bloc(t):
    res = []
    for l in t.splitlines():
        if not l.strip() or l.strip().startswith("|"):
            continue
        m = re.match(r"^(\s*)-\s+(.*)", l)
        if m:
            niv = min(len(m.group(1)) // 2, 3)
            res.append(f'<div class="li n{niv}">{md_inline(m.group(2))}</div>')
        elif l.startswith("### "):
            res.append(f"<h4>{md_inline(l[4:])}</h4>")
        else:
            res.append(f"<p>{md_inline(l)}</p>")
    return "\n".join(res)


def fmt(x, d=2):
    if x is None:
        return "—"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return esc(x)
    s = f"{v:,.{d}f}".replace(",", " ")
    return s


def brief_du_jour():
    briefs = sorted(J.BRIEFS.glob("*.md"))
    if not briefs:
        return None, ""
    p = briefs[-1]
    return p.stem, p.read_text(encoding="utf-8")


def generer():
    cfg = J.config()
    cr = cfg.get("capital_reel", {})
    trades = J.trades_load()
    latest = J.load_json(J.LATEST, {})
    compte = J.load_json(J.ROOT / "journal" / "reel" / "compte.json", {})
    reel = J.load_json(J.REEL, {"futures": [], "forex": []})
    bilan = J.bilan_mois_reel(cfg) if cr else None
    taux, taux_src = J.taux_eur_usd(cr) if cr else (None, "")
    date_brief, txt = brief_du_jour()
    signaux = J.load_json(J.SIGNAUX / f"{date_brief}.json", []) if date_brief else []

    phrase = ""
    m = re.search(r"\*\*En une phrase :\*\*(.*)", txt)
    if m:
        phrase = m.group(1).strip()
    s3 = J_section(txt, "## 3. Decisions du jour")
    s1 = J_section(txt, "## 1. Contexte et news")
    i = s1.find("Agenda a risque")
    agenda = s1[i:] if i >= 0 else "Donnee indisponible."

    res = (compte or {}).get("resume", {})
    solde = res.get("solde_unifie_usdt")
    pos_reelles = res.get("positions_ouvertes")
    eq = J.equity(cfg, trades)
    ouverts = J.ouverts(trades)
    fermes = [t for t in trades if t["statut"] == "ferme"][-15:][::-1]

    # Garde-fou
    seuil_usdt = None
    if cr and taux:
        seuil_usdt = cr["montant"] * cr["perte_max_pct"] / 100.0 * taux
    pnl_mois = bilan["pnl_periode_usdt"] if bilan else 0.0
    perte = -pnl_mois if pnl_mois < 0 else 0.0
    jauge = min(100.0, perte / seuil_usdt * 100) if seuil_usdt else 0.0
    pause = bilan["pause_obligatoire"] if bilan else False

    # Plan de risque du capital reel (feu vert / orange / rouge)
    rq = J.evaluer_risque(cfg) if cr.get("regles_risque") else None
    if rq:
        couleurs = {"vert": "ok", "orange": "warn", "rouge": "danger"}
        alertes = "".join(f"<div class='li'>{esc(a['message'])}</div>" for a in rq.get("alertes", []))
        alertes += "".join(f"<div class='li'>{esc(m)}</div>" for m in rq.get("infos", []))
        j, s = rq.get("jour", {}), rq.get("semaine", {})
        risque_html = (
            f"<div class='feu {couleurs.get(rq['feu'], 'warn')}'>{esc(rq['feu'].upper())}</div>"
            f"<p><strong>{esc(rq.get('resume', ''))}</strong></p>"
            f"<p class='sub'>Nouveau trade réel autorisé : {'oui' if rq.get('nouveau_trade_autorise') else 'non'} · "
            f"risque par trade {fmt(rq.get('risque_par_trade_usdt'))} USDT ({fmt(rq.get('risque_par_trade_pct'), 1)} %) · "
            f"levier max ×{fmt(rq.get('levier_max'), 0)}, marge isolée · "
            f"perte du jour {fmt(j.get('pnl_usdt'))} / limite {fmt(j.get('limite_usdt'))} USDT · "
            f"semaine {fmt(s.get('pnl_usdt'))} / limite {fmt(s.get('limite_usdt'))} USDT · "
            f"baisse depuis le plus haut ({fmt(rq.get('pic_usdt'))} USDT) : {fmt(rq.get('baisse_depuis_pic_pct'), 1)} %</p>"
            + (alertes or "<p class='sub'>Aucune alerte.</p>"))
    else:
        risque_html = "<p>Donnee indisponible.</p>"

    mes_symboles = {s.upper() for s in cr.get("symboles", [])}
    lignes_sig = []
    for s in signaux:
        n = s.get("niveaux", {})
        b = s.get("biais", "")
        cls = "up" if b.startswith("hauss") else "down" if b.startswith("baiss") else "flat"
        mien = '<span class="tag">tes marchés</span>' if s.get("symbole", "").upper() in mes_symboles else ""
        lignes_sig.append(
            f"<tr><td><strong>{esc(s.get('symbole'))}</strong> {mien}</td><td class='num'>{fmt(s.get('prix'), 4 if (s.get('prix') or 0) < 10 else 2)}</td>"
            f"<td><span class='pill {cls}'>{esc(b)}</span></td><td>{esc(s.get('conviction'))}</td>"
            f"<td class='num'>{fmt(n.get('support'), 4 if (n.get('support') or 0) < 10 else 2)}</td>"
            f"<td class='num'>{fmt(n.get('resistance'), 4 if (n.get('resistance') or 0) < 10 else 2)}</td>"
            f"<td class='num'>{fmt(n.get('invalidation'), 4 if (n.get('invalidation') or 0) < 10 else 2)}</td>"
            f"<td>{esc(s.get('action_fictive'))}</td></tr>")

    def ligne_trade(t, ferme=False):
        base = (f"<tr><td>{esc(t['symbole'])}</td><td>{esc(t['sens'])}</td><td class='num'>{fmt(t['entree'])}</td>"
                f"<td class='num'>{fmt(t['stop'])}</td><td class='num'>{fmt(t['cible'])}</td>")
        if ferme:
            v = t.get("pnl_usdt", 0)
            return base + f"<td>{esc(t.get('motif_sortie'))}</td><td class='num {'pos' if v > 0 else 'neg'}'>{fmt(v)}</td><td>{esc(t.get('ferme_le', '')[:10])}</td></tr>"
        v = t.get("pnl_latent_usdt")
        return base + f"<td class='num {'pos' if (v or 0) > 0 else 'neg'}'>{fmt(v)}</td></tr>"

    reel_liste = []
    for typ in ("futures", "forex"):
        for t in reel.get(typ, []):
            reel_liste.append((J._date_trade_reel(t), typ, t))
    reel_liste.sort(key=lambda x: x[0].timestamp() if x[0] else 0, reverse=True)
    lignes_reel = []
    for d, typ, t in reel_liste[:15]:
        sym = J._champ(t, ("symbol", "symbole", "pair", "instrument", "coin")) or "?"
        sens = J._champ(t, ("side", "direction", "type", "sens")) or "?"
        p = J._pnl_trade_reel(t)
        lignes_reel.append(f"<tr><td>{esc(d.strftime('%Y-%m-%d') if d else '?')}</td><td>{esc(typ)}</td><td>{esc(sym)}</td>"
                           f"<td>{esc(sens)}</td><td class='num {'pos' if (p or 0) > 0 else 'neg'}'>{fmt(p)}</td></tr>")

    calc_cfg = {
        "montant": cr.get("montant"), "devise": cr.get("devise", "EUR"), "risque_pct": cr.get("risque_par_trade_pct", 1.0),
        "rr_min": cfg["rr_minimum"], "frais_pct": cfg["frais_aller_retour_pct"], "taux": taux,
        "symboles": cr.get("symboles", []), "pause": pause,
        "prix": {k: v.get("prix") for k, v in latest.items()},
    }

    genere = datetime.now().strftime("%Y-%m-%d %H:%M")
    page = TEMPLATE
    remp = {
        "{{GENERE}}": esc(genere),
        "{{DATE_BRIEF}}": esc(date_brief or "aucun"),
        "{{PHRASE}}": md_inline(phrase) or "Donnee indisponible.",
        "{{SOLDE}}": fmt(solde) if solde is not None else "—",
        "{{COMPTE_MAJ}}": esc((compte or {}).get("maj", "jamais")[:16].replace("T", " ")),
        "{{POS_REELLES}}": esc(pos_reelles if pos_reelles is not None else "—"),
        "{{PNL_MOIS}}": fmt(pnl_mois),
        "{{RISQUE}}": risque_html,
        "{{SEUIL}}": esc(bilan["seuil_pause"] if bilan else "—"),
        "{{JAUGE}}": f"{jauge:.0f}",
        "{{JAUGE_CLS}}": "danger" if pause else ("warn" if jauge >= 50 else "ok"),
        "{{PAUSE_MSG}}": f"PAUSE OBLIGATOIRE jusqu'au {(bilan.get('fin_pause') or '').replace('T', ' ')[:16]}" if pause else "Pas de pause",
        "{{EQUITY}}": fmt(eq),
        "{{CAPITAL_FICTIF}}": fmt(cfg["capital_fictif_usdt"], 0),
        "{{N_OUVERTS}}": str(len(ouverts)),
        "{{SCENARIOS}}": md_bloc(s3) or "<p>Donnee indisponible.</p>",
        "{{AGENDA}}": md_bloc(agenda),
        "{{SIGNAUX}}": "\n".join(lignes_sig) or "<tr><td colspan='8'>Aucun signal.</td></tr>",
        "{{OUVERTS}}": "\n".join(ligne_trade(t) for t in ouverts) or "<tr><td colspan='6'>Aucune position fictive ouverte.</td></tr>",
        "{{FERMES}}": "\n".join(ligne_trade(t, True) for t in fermes) or "<tr><td colspan='8'>Aucun trade fictif ferme pour l'instant.</td></tr>",
        "{{REEL}}": "\n".join(lignes_reel) or "<tr><td colspan='5'>Aucun trade reel synchronise.</td></tr>",
        "{{CAPITAL_REEL}}": esc(f"{cr.get('montant', '—')} {cr.get('devise', '')}"),
        "{{TAUX_SRC}}": esc(taux_src),
        "{{CALC_CFG}}": json.dumps(calc_cfg, ensure_ascii=False).replace("</", "<\\/"),
    }
    for k, v in remp.items():
        page = page.replace(k, v)
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    SORTIE.write_text(page, encoding="utf-8")
    J.out({"ok": True, "dashboard": str(SORTIE), "brief": date_brief, "signaux": len(signaux)})


def J_section(txt, titre):
    m = re.search(rf"^{re.escape(titre)}.*?$(.*?)(?=^## |^_AUCUN|\Z)", txt, re.S | re.M)
    return m.group(1).strip() if m else ""


TEMPLATE = r"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Strikapital X · Dashboard</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#1b1f24;--mute:#5d6672;--line:#e3e6ea;--acc:#2f5bd3;--up:#1a7f4b;--down:#c0392b;--warn:#b7791f;--soft:#eef2fb}
@media (prefers-color-scheme:dark){:root{--bg:#111418;--card:#1a1e24;--ink:#e8ebef;--mute:#9aa3ad;--line:#2b3139;--acc:#7da2ff;--up:#4cc38a;--down:#ff7b6e;--warn:#e3b341;--soft:#1f2633}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{padding:20px 28px 8px;display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 18px}
h1{font-size:22px;margin:0}
.meta{color:var(--mute);font-size:13px}
.banner{margin:8px 28px 0;padding:10px 14px;border-radius:10px;background:var(--soft);font-size:13px;color:var(--mute)}
.banner strong{color:var(--ink)}
main{padding:16px 28px 40px;display:grid;gap:16px;grid-template-columns:repeat(12,1fr)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;min-width:0}
.c3{grid-column:span 3}.c4{grid-column:span 4}.c5{grid-column:span 5}.c6{grid-column:span 6}.c7{grid-column:span 7}.c8{grid-column:span 8}.c12{grid-column:span 12}
@media (max-width:980px){.c3,.c4,.c5,.c6,.c7,.c8{grid-column:span 12}}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--mute);margin:0 0 10px;font-weight:600}
h4{margin:12px 0 4px;font-size:14px}
.kpi{font-size:28px;font-weight:650;font-variant-numeric:tabular-nums}
.sub{color:var(--mute);font-size:12.5px}
.phrase{font-size:17px}
.bar{height:10px;border-radius:6px;background:var(--line);overflow:hidden;margin:10px 0 6px}
.bar>div{height:100%;border-radius:6px}
.feu{display:inline-block;font-weight:700;padding:4px 12px;border-radius:8px;color:#fff;margin-bottom:6px}
.feu.ok{background:var(--up)}.feu.warn{background:var(--warn)}.feu.danger{background:var(--down)}
.ok>div{background:var(--up)}.warn>div{background:var(--warn)}.danger>div{background:var(--down)}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);white-space:nowrap}
th{color:var(--mute);font-weight:600;font-size:12px}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.scroll{overflow-x:auto}
.pill{padding:2px 8px;border-radius:20px;font-size:12px;font-weight:600}
.pill.up{color:var(--up);background:color-mix(in srgb,var(--up) 14%,transparent)}
.pill.down{color:var(--down);background:color-mix(in srgb,var(--down) 14%,transparent)}
.pill.flat{color:var(--mute);background:var(--soft)}
.tag{font-size:11px;color:var(--acc);border:1px solid var(--acc);border-radius:10px;padding:0 6px;margin-left:4px}
.pos{color:var(--up)}.neg{color:var(--down)}
.li{padding:3px 0 3px 14px;position:relative}
.li:before{content:"";position:absolute;left:2px;top:12px;width:5px;height:5px;border-radius:50%;background:var(--mute)}
.li.n1{margin-left:16px}.li.n2{margin-left:32px}.li.n3{margin-left:48px}
.prose p{margin:4px 0}
a{color:var(--acc)}
code{font-size:12.5px}
form.calc{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px;margin-bottom:12px}
label{font-size:12px;color:var(--mute);display:flex;flex-direction:column;gap:4px}
input,select{font:inherit;padding:7px 9px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--ink)}
.res{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:8px}
.res div{background:var(--soft);border-radius:8px;padding:8px 10px}
.res b{display:block;font-size:16px;font-variant-numeric:tabular-nums}
.err{color:var(--down);font-weight:600}
.warnings{margin-top:10px;font-size:12.5px;color:var(--mute)}
footer{padding:0 28px 30px;color:var(--mute);font-size:12.5px}
</style>
</head>
<body>
<header>
  <h1>Strikapital X</h1>
  <span class="meta">Brief du {{DATE_BRIEF}} · page générée le {{GENERE}}</span>
</header>
<div class="banner"><strong>Lecture seule.</strong> Ce tableau ne passe aucun ordre et ne touche ni à ton argent ni à ton wallet. Les ordres et les dépôts se font sur MoonX, par toi seul.</div>
<main>
  <section class="card c12"><h2>En une phrase</h2><div class="phrase">{{PHRASE}}</div></section>

  <section class="card c12 prose"><h2>Plan de risque · capital réel</h2>{{RISQUE}}</section>

  <section class="card c3"><h2>Compte MoonX réel</h2><div class="kpi">{{SOLDE}} <span class="sub">USDT</span></div><div class="sub">Solde unifié · relevé le {{COMPTE_MAJ}} UTC</div></section>
  <section class="card c3"><h2>Positions réelles</h2><div class="kpi">{{POS_REELLES}}</div><div class="sub">futures + forex ouvertes</div></section>
  <section class="card c3"><h2>Garde-fou 24 h</h2><div class="kpi">{{PNL_MOIS}} <span class="sub">USDT</span></div>
    <div class="bar {{JAUGE_CLS}}"><div style="width:{{JAUGE}}%"></div></div>
    <div class="sub">Seuil de pause : {{SEUIL}} · {{PAUSE_MSG}}</div></section>
  <section class="card c3"><h2>Journal fictif</h2><div class="kpi">{{EQUITY}} <span class="sub">USDT</span></div><div class="sub">Départ {{CAPITAL_FICTIF}} · {{N_OUVERTS}} position(s) ouverte(s)</div></section>

  <section class="card c7 prose"><h2>Décisions et scénarios du jour</h2>{{SCENARIOS}}</section>
  <section class="card c5 prose"><h2>Agenda à risque</h2>{{AGENDA}}</section>

  <section class="card c12"><h2>Calculatrice de taille · capital réel {{CAPITAL_REEL}}</h2>
    <form class="calc" onsubmit="return false">
      <label>Marché<select id="sym"></select></label>
      <label>Sens<select id="sens"><option value="long">Achat (long)</option><option value="short">Vente (short)</option></select></label>
      <label>Entrée<input id="entree" type="number" step="any"></label>
      <label>Stop loss<input id="stop" type="number" step="any"></label>
      <label>Take profit<input id="cible" type="number" step="any"></label>
    </form>
    <div id="calcout" class="res"></div>
    <div class="warnings">Mêmes règles que <code>journal.py taille</code> : 1 % de risque, ratio ≥ 1,5, stop loss obligatoire. Conversion : {{TAUX_SRC}}. Vérifie toujours la taille minimale d'ordre sur MoonX : si elle t'oblige à risquer plus, ne prends pas le trade.</div>
  </section>

  <section class="card c12"><h2>Signaux du jour</h2><div class="scroll"><table>
    <thead><tr><th>Marché</th><th class="num">Prix</th><th>Biais</th><th>Conviction</th><th class="num">Support</th><th class="num">Résistance</th><th class="num">Invalidation</th><th>Action fictive</th></tr></thead>
    <tbody>{{SIGNAUX}}</tbody></table></div></section>

  <section class="card c6"><h2>Positions fictives ouvertes</h2><div class="scroll"><table>
    <thead><tr><th>Marché</th><th>Sens</th><th class="num">Entrée</th><th class="num">Stop loss</th><th class="num">Take profit</th><th class="num">P&amp;L latent</th></tr></thead>
    <tbody>{{OUVERTS}}</tbody></table></div></section>
  <section class="card c6"><h2>Trades réels (MoonX)</h2><div class="scroll"><table>
    <thead><tr><th>Date</th><th>Type</th><th>Marché</th><th>Sens</th><th class="num">P&amp;L</th></tr></thead>
    <tbody>{{REEL}}</tbody></table></div></section>
  <section class="card c12"><h2>Derniers trades fictifs fermés</h2><div class="scroll"><table>
    <thead><tr><th>Marché</th><th>Sens</th><th class="num">Entrée</th><th class="num">Stop loss</th><th class="num">Take profit</th><th>Sortie</th><th class="num">P&amp;L USDT</th><th>Date</th></tr></thead>
    <tbody>{{FERMES}}</tbody></table></div></section>
</main>
<footer>AUCUN ORDRE REEL n'est passé par l'agent. Analyse, pas un conseil en investissement. Les chiffres viennent des sorties MoonX enregistrées au dernier brief.</footer>
<script>
const C = {{CALC_CFG}};
const $ = id => document.getElementById(id);
const nf = (v, d=2) => Number(v).toLocaleString('fr-FR', {minimumFractionDigits:d, maximumFractionDigits:d});
C.symboles.forEach(s => { const o = document.createElement('option'); o.value = o.textContent = s; $('sym').appendChild(o); });
function prefill(){ const p = C.prix[$('sym').value]; if (p) $('entree').value = p; calc(); }
function calc(){
  const out = $('calcout');
  const e = parseFloat($('entree').value), s = parseFloat($('stop').value), c = parseFloat($('cible').value);
  const sens = $('sens').value;
  if (C.pause) { out.innerHTML = '<div class="err">Garde-fou atteint : pause obligatoire (24 h glissantes).</div>'; return; }
  if (!C.taux) { out.innerHTML = '<div class="err">Taux EUR/USD indisponible : lance un brief.</div>'; return; }
  if (!(e > 0) || !(s > 0)) { out.innerHTML = '<div class="sub">Entre au moins l\'entrée et le stop.</div>'; return; }
  const okSide = sens === 'long' ? (s < e && (isNaN(c) || c > e)) : (s > e && (isNaN(c) || c < e));
  if (!okSide) { out.innerHTML = '<div class="err">' + (sens === 'long' ? 'Achat : il faut stop loss < entrée < take profit.' : 'Vente : il faut take profit < entrée < stop loss.') + '</div>'; return; }
  const rr = isNaN(c) ? null : Math.round(Math.abs(c - e) / Math.abs(e - s) * 100) / 100;
  if (rr !== null && rr < C.rr_min) { out.innerHTML = '<div class="err">Ratio gain/risque ' + nf(rr) + ' < ' + C.rr_min + ' : pas de trade.</div>'; return; }
  const capU = C.montant * C.taux, risqueDev = C.montant * C.risque_pct / 100, risqueU = risqueDev * C.taux;
  const dist = Math.abs(e - s) / e, notion = risqueU / dist, frais = notion * C.frais_pct / 100;
  const cells = [
    ['Risque max', nf(risqueDev) + ' ' + C.devise + ' (~' + nf(risqueU) + ' USDT)'],
    ['Quantité', nf(notion / e, 6)],
    ['Taille (notionnel)', nf(notion) + ' USDT'],
    ['Levier minimum', nf(notion / capU) + 'x'],
    ['Distance au stop', nf(dist * 100) + ' %'],
    ['Perte si stop loss', nf(risqueU + frais) + ' USDT'],
    ['Gain si take profit', rr === null ? '—' : nf(risqueU * rr - frais) + ' USDT'],
    ['Ratio gain/risque', rr === null ? '—' : nf(rr)],
  ];
  let h = cells.map(([k, v]) => '<div><span class="sub">' + k + '</span><b>' + v + '</b></div>').join('');
  if (frais / risqueU > 0.25) h += '<div class="err">Frais = ' + nf(frais / risqueU * 100, 0) + ' % du risque : stop loss trop serré.</div>';
  out.innerHTML = h;
}
$('sym').addEventListener('change', prefill);
['sens','entree','stop','cible'].forEach(id => $(id).addEventListener('input', calc));
prefill();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    generer()
