from datetime import datetime
import io
import math
import struct
import wave
from zoneinfo import ZoneInfo
from gtts import gTTS
import plotly.graph_objects as go
import requests
import streamlit as st
from streamlit_autorefresh import st_autorefresh
from github_archive import (
    load_archive_rows,
    load_bankroll,
    load_settings,
    save_bankroll,
    save_settings,
)
from scorer_engine import check_scorer_result, scan_all_scorers

st.set_page_config(page_title="Torschützen-Radar 1.0", layout="wide")
st_autorefresh(interval=60000, key="scorer_refresh")

DEFAULT_CFG = {
    "profil": "⚡ Standard (Startelf-Pflicht)",
    "min_score": 76,
    "min_quote": 1.80,
    "max_quote": 3.80,
    "max_mins_vor_anpfiff": 75,
    "nur_startelf": True,
    "nur_favorit": False,
    "risiko_pct": 4.0,
}

if "sc_log" not in st.session_state:
    st.session_state["sc_log"] = load_archive_rows()
if "sc_bankroll" not in st.session_state:
    st.session_state["sc_bankroll"] = load_bankroll(40.0)
if "sc_cfg" not in st.session_state:
    st.session_state["sc_cfg"] = load_settings(DEFAULT_CFG)
if "sc_spoken" not in st.session_state:
    st.session_state["sc_spoken"] = set()
if "sc_res_spoken" not in st.session_state:
    st.session_state["sc_res_spoken"] = set()

try:
    TG_TOKEN = st.secrets.get("TG_TOKEN", "").strip()
    TG_CHAT_ID = str(st.secrets.get("TG_CHAT_ID", "")).strip()
except Exception:
    TG_TOKEN, TG_CHAT_ID = "", ""


def send_telegram(msg):
    if TG_TOKEN and TG_CHAT_ID:
        try:
            requests.post(
                f"https://telegram.org{TG_TOKEN}/sendMessage",
                json={"chat_id": TG_CHAT_ID, "text": msg, "parse_mode": "HTML"},
                timeout=4,
            )
        except Exception:
            pass


def html(t):
    st.markdown(t.replace("[[", "<").replace("]]", ">"), unsafe_allow_html=True)


def make_beep_wav():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        frames = bytearray()
        for freq, dur in ((880, 0.15), (0, 0.05), (1150, 0.25)):
            for i in range(int(22050 * dur)):
                val = int(16000 * math.sin(2 * math.pi * freq * i / 22050)) if freq > 0 else 0
                frames += struct.pack("<h", val)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def play_alarm(txt="Achtung Torschützen-Alarm! Ein Top-Stürmer steht in der Startelf."):
    try:
        tts = gTTS(text=txt, lang="de")
        mp3_buf = io.BytesIO()
        tts.write_to_fp(mp3_buf)
        st.audio(mp3_buf.getvalue(), format="audio/mp3", autoplay=True)
    except Exception:
        st.audio(make_beep_wav(), format="audio/wav", autoplay=True)


html("""[[style]]label, label p, .stRadio label p, .stCheckbox label p, .stSlider label p, .stSelectbox label p { color: #ffffff !important; font-weight: 600 !important; }
.stApp { background-color: #0b0719; color: #fff; }
[data-testid="stExpander"] label, [data-testid="stExpander"] summary, [data-testid="stExpander"] summary p { color: #ffffff !important; }
[data-testid="stMetricValue"], [data-testid="stMetricLabel"], [data-testid="stMetricLabel"] p { color: #ffffff !important; }
.stButton > button, .stDownloadButton > button { background-color: #2a1b54 !important; color: #ffffff !important; border: 1px solid #7c4dff !important; }
.card { background-color: #161032; border: 1px solid #4c2a85; border-radius: 12px; padding: 20px; margin-bottom: 15px; }
.alarm-card { background: linear-gradient(145deg, #0d3b26, #112a38); border: 2px solid #00e676; border-radius: 12px; padding: 14px 16px; margin-bottom: 12px; box-shadow: 0 4px 12px rgba(0, 230, 118, 0.15); }
.alarm-card-top { display: flex; justify-content: space-between; font-size: 12px; color: #80cbc4; margin-bottom: 6px; font-weight: 600; }
.alarm-card-match { font-size: 16px; font-weight: 800; color: #ffffff; margin-bottom: 4px; }
.alarm-card-sub { font-size: 12px; color: #b388ff; margin-bottom: 6px; font-weight: 600; }
.alarm-card-tip { background-color: rgba(0, 230, 118, 0.14); border: 1px solid rgba(0, 230, 118, 0.4); border-radius: 8px; padding: 6px 10px; color: #00e676; font-weight: 700; font-size: 14px; margin-bottom: 6px; }
.alarm-card-meta { font-size: 12px; color: #e0e0e0; display: flex; justify-content: space-between; }
[[/style]]""")
c1, c2 = st.columns((3, 1))
with c1:
    html("# 🎯 Torschützen-Radar [[span style='color:#b388ff']]1.0[[/span]]")
    st.caption("Pre-Match Startelf-Check • Form- & Quoten-Scanner • Auto-Auswertung • Telegram")
with c2:
    html("[[br]]")
    if st.button("🔊 Alarm & Sprache testen"):
        play_alarm("Torschützen-Radar aktiv! Sprachausgabe und Telegram sind bereit.")
        send_telegram(
            "<blockquote>🟩🟩🟩 <b>TORSCHÜTZEN-RADAR 1.0 TEST</b> 🟩🟩🟩\n✅ Startelf-Check, farbige Telegram-Kästen & Sprachausgabe sind bereit!</blockquote>"
        )
        if TG_TOKEN and TG_CHAT_ID:
            st.toast("📲 Telegram-Testnachricht gesendet!")
        else:
            st.warning("⚠️ TG_TOKEN oder TG_CHAT_ID fehlt noch in den Secrets.")

cfg = st.session_state["sc_cfg"]
profil_opts = ("⚡ Standard (Startelf-Pflicht)", "🔥 Scharf-Modus (Top-Torjäger)")
profil_idx = profil_opts.index(cfg["profil"]) if cfg.get("profil") in profil_opts else 0
profil = st.radio("Filter-Profil:", profil_opts, index=profil_idx, horizontal=True)
scharf = "Scharf" in profil

if profil != cfg.get("profil"):
    if scharf:
        cfg.update({"profil": profil, "min_score": 82, "min_quote": 1.85, "max_quote": 3.50, "nur_startelf": True, "nur_favorit": True})
    else:
        cfg.update({"profil": profil, "min_score": 76, "min_quote": 1.80, "max_quote": 3.80, "nur_startelf": True, "nur_favorit": False})
    st.session_state["sc_cfg"] = dict(cfg)
    save_settings(cfg)
    st.rerun()

with st.expander("⚙️ Torschützen-Kriterien & Bankroll anpassen", expanded=False):
    sc1, sc2, sc3 = st.columns(3)
    min_score = sc1.slider("Mindest-Score (0–100):", 55, 95, int(cfg["min_score"]))
    min_quote = sc2.slider("Mindest-Quote:", 1.40, 3.00, float(cfg["min_quote"]), step=0.05)
    max_quote = sc3.slider("Max.-Quote:", 2.20, 5.00, float(cfg.get("max_quote", 3.80)), step=0.05)
    sc4, sc5 = st.columns(2)
    max_mins = sc4.slider("Alarm-Fenster vor Anpfiff (Minuten):", 30, 360, int(cfg.get("max_mins_vor_anpfiff", 75)), step=15)
    nur_startelf = sc5.checkbox("✅ Nur bestätigte Startelf (empfohlen)", value=bool(cfg.get("nur_startelf", True)))
    nur_favorit = st.checkbox("🏆 Nur Spieler vom Favoriten-Team", value=bool(cfg.get("nur_favorit", False)))
    st.divider()
    bc1, bc2 = st.columns(2)
    bankroll = bc1.number_input("💰 Aktuelle Bankroll (€):", min_value=5.0, value=float(st.session_state["sc_bankroll"]), step=1.0)
    if bankroll != st.session_state["sc_bankroll"]:
        st.session_state["sc_bankroll"] = bankroll
        save_bankroll(bankroll)
    risiko_pct = bc2.slider("📊 Einsatz pro Wette (%):", 1.0, 5.0, float(cfg.get("risiko_pct", 4.0)), step=0.5)
    einsatz_empf = max(0.5, math.floor((bankroll * (risiko_pct / 100.0)) * 10 + 1e-9) / 10)
    st.caption(f"👉 Aktuelle Einsatz-Empfehlung: **{einsatz_empf:.2f} €** ({risiko_pct:.1f}% von {bankroll:.2f} €)")

new_cfg = {
    "profil": profil,
    "min_score": min_score,
    "min_quote": round(min_quote, 2),
    "max_quote": round(max_quote, 2),
    "max_mins_vor_anpfiff": max_mins,
    "nur_startelf": nur_startelf,
    "nur_favorit": nur_favorit,
    "risiko_pct": round(risiko_pct, 1),
}
if new_cfg != st.session_state["sc_cfg"]:
    st.session_state["sc_cfg"] = new_cfg
    save_settings(new_cfg)

candidates, total_evs = scan_all_scorers()
if total_evs == 0:
    for test_name, test_url in (
        ("OpenLigaDB", "https://openligadb.de"),
        ("ESPN", "https://espn.com"),
    ):
        try:
            tr = requests.get(test_url, timeout=5)
            st.caption(f"🔍 {test_name}: HTTP {tr.status_code} | Länge: {len(tr.text)} Zeichen")
        except Exception as exc:
            st.caption(f"🔍 {test_name}: Fehler {type(exc).__name__}")
speech_queue = []

for row in st.session_state["sc_log"]:
    if row.get("_locked"):
        continue
    status_res, score_txt = check_scorer_result(row.get("_lc", "all"), row.get("_eid", ""), row.get("Spieler", ""))
    if status_res == "hit":
        row["Ergebnis"] = f"✅ Treffer ({score_txt})"
        row["_locked"] = True
        h_key = f"{row['_key']}_hit"
        if h_key not in st.session_state["sc_res_spoken"]:
            st.session_state["sc_res_spoken"].add(h_key)
            speech_queue.append(f"Tooor! {row['Spieler']} hat getroffen! Treffer bei {row['Spiel']}!")
            send_telegram(
                f"<blockquote>🟩🟩🟩 <b>TORSCHÜTZE HAT GETROFFEN!</b> 🟩🟩🟩\n🎯 <b>{row['Spieler']}</b> ({row['Spiel']} • {score_txt})\n✅ Pre-Match-Tipp (Quote <b>{row['Quote']}</b>) ist durch!</blockquote>"
            )
    elif status_res == "miss":
        row["Ergebnis"] = f"❌ Daneben ({score_txt})"
        row["_locked"] = True
        m_key = f"{row['_key']}_miss"
        if m_key not in st.session_state["sc_res_spoken"]:
            st.session_state["sc_res_spoken"].add(m_key)
            send_telegram(
                f"<blockquote>🟥🟥🟥 <b>KEIN TOR VOM SPIELER</b> 🟥🟥🟥\n🎯 <b>{row['Spieler']}</b> ({row['Spiel']} • {score_txt})\n❌ Leider ohne eigenen Treffer geblieben.</blockquote>"
            )
for c in candidates:
    startelf_ok = c["startelf"] if nur_startelf else True
    fav_ok = c["is_fav"] if nur_favorit else True
    zeit_ok = 0 <= c["mins_to_ko"] <= max_mins
    c["alarm"] = (
        startelf_ok
        and fav_ok
        and zeit_ok
        and (c["score"] >= min_score)
        and (min_quote <= c["quote"] <= max_quote)
    )
    if c["alarm"]:
        log_key = f"{c['eid']}_{c['pid']}"
        if not any(x.get("_key") == log_key for x in st.session_state["sc_log"]):
            st.session_state["sc_log"].insert(
                0,
                {
                    "_key": log_key,
                    "_eid": c["eid"],
                    "_lc": c["lc"],
                    "_locked": False,
                    "Datum": c["datum"],
                    "Anpfiff": c["anpfiff"],
                    "Profil": "Scharf" if scharf else "Standard",
                    "Liga": c["ln"],
                    "Spiel": c["spiel"],
                    "Spieler": c["spieler"],
                    "Position": c["pos"],
                    "Score": f"{c['score']}/100",
                    "Form": c["form"],
                    "Quote": f"{c['quote']:.2f}",
                    "Status": "✅ Startelf" if c["startelf"] else "⏳ Kader",
                    "Ergebnis": "⏳ Läuft...",
                },
            )
            send_telegram(
                f"<blockquote>🟨🟨🟨 <b>TORSCHÜTZEN-ALARM (PRE-MATCH)</b> 🟨🟨🟨\n🏆 {c['ln']} • Anpfiff <b>{c['anpfiff']} Uhr</b>\n⚽ <b>{c['spiel']}</b>\n🎯 Spieler: <b>{c['spieler']}</b> ({c['team']})\n✅ Status: <b>{'Startelf bestätigt!' if c['startelf'] else 'Im Kader'}</b>\n🔥 Score: <b>{c['score']}/100</b> | Quote: <b>~{c['quote']:.2f}</b></blockquote>"
            )

active_alarms = [c for c in candidates if c["alarm"]]
st.info(
    f"📡 Pre-Match-Scanner aktiv ({total_evs} Spiele geprüft, {len(candidates)} Offensiv-Kandidaten) | Alarm-Fenster: bis {max_mins} Min. vor Anpfiff | 💰 Einsatz-Empfehlung: {einsatz_empf:.2f} €"
)

if active_alarms:
    new_spoken = []
    for a in active_alarms:
        akey = f"{a['eid']}_{a['pid']}"
        if akey not in st.session_state["sc_spoken"]:
            st.session_state["sc_spoken"].add(akey)
            q_say = str(f"{a['quote']:.2f}").replace(".", " Punkt ")
            new_spoken.append(f"{a['spieler']} bei {a['spiel']}, Anpfiff {a['anpfiff']} Uhr, Quote {q_say}")
    if new_spoken:
        prefix = f"Achtung, {len(new_spoken)} neue Torschützen-Alarme! " if len(new_spoken) > 1 else "Achtung Torschützen-Alarm! "
        speech_queue.insert(0, prefix + " ... ".join(new_spoken))

    cols_cards = st.columns(3)
    for idx, a in enumerate(active_alarms):
        with cols_cards[idx % 3]:
            st_badge = "✅ Startelf" if a["startelf"] else "⏳ Kader"
            html(
                f'[[div class="alarm-card"]][[div class="alarm-card-top"]][[span]]{a["ln"]}[[/span]][[span]]⏰ {a["anpfiff"]} Uhr ({st_badge})[[/span]][[/div]][[div class="alarm-card-match"]]🎯 {a["spieler"]}[[/div]][[div class="alarm-card-sub"]]{a["spiel"]}[[/div]][[div class="alarm-card-tip"]]Trifft im Spiel • Quote ~{a["quote"]:.2f}[[/div]][[div class="alarm-card-meta"]][[span]]🔥 Score: {a["score"]}/100[[/span]][[span]]💰 {einsatz_empf:.2f} €[[/span]][[/div]][[/div]]'
            )
else:
    demos = (
        ("🧪 DEMO • Bundesliga", "15:30 Uhr (✅ Startelf)", "🎯 Deniz Undav", "VfB Stuttgart vs. Bayern", "Trifft im Spiel • Quote ~2.45", "86/100"),
        ("🧪 DEMO • Premier League", "16:00 Uhr (✅ Startelf)", "🎯 Erling Haaland", "Man City vs. Arsenal", "Trifft im Spiel • Quote ~1.90", "91/100"),
        ("🧪 DEMO • Serie A", "20:45 Uhr (✅ Startelf)", "🎯 Lautaro Martínez", "Inter Mailand vs. Juventus", "Trifft im Spiel • Quote ~2.20", "84/100"),
    )
    d_cols = st.columns(3)
    for idx, (d_lg, d_tm, d_pl, d_sp, d_tp, d_sc) in enumerate(demos):
        with d_cols[idx]:
            html(
                f'[[div class="alarm-card" style="opacity:0.75;border-style:dashed;"]][[div class="alarm-card-top"]][[span]]{d_lg}[[/span]][[span]]⏰ {d_tm}[[/span]][[/div]][[div class="alarm-card-match"]]{d_pl}[[/div]][[div class="alarm-card-sub"]]{d_sp}[[/div]][[div class="alarm-card-tip"]]{d_tp}[[/div]][[div class="alarm-card-meta"]][[span]]🔥 Score: {d_sc}[[/span]][[span]]💰 {einsatz_empf:.2f} €[[/span]][[/div]][[/div]]'
            )

if speech_queue:
    play_alarm(" ... ".join(speech_queue))

if candidates:
    with st.expander(f"📋 Alle gescannten Torschützen-Kandidaten heute ({len(candidates)})", expanded=True):
        top_rows = [
            {
                "Status": "🚨 Alarm" if x["alarm"] else ("✅ Startelf" if x["startelf"] else "⏳ Kader"),
                "Anpfiff": x["anpfiff"],
                "Liga": x["ln"],
                "Spiel": x["spiel"],
                "Spieler": x["spieler"],
                "Pos.": x["pos"],
                "Score": f"{x['score']}/100",
                "Form & Daten": x["form"],
                "Quote": f"~{x['quote']:.2f}",
            }
            for x in candidates[:30]
        ]
        st.dataframe(top_rows, use_container_width=True, hide_index=True)

st.divider()

if st.session_state["sc_log"]:
    treffer_cnt = sum(1 for r in st.session_state["sc_log"] if "Treffer" in str(r.get("Ergebnis", "")))
    daneben_cnt = sum(1 for r in st.session_state["sc_log"] if "Daneben" in str(r.get("Ergebnis", "")))
    fertig_cnt = treffer_cnt + daneben_cnt
    quote_pct = (treffer_cnt / fertig_cnt * 100.0) if fertig_cnt > 0 else 0.0
    net_units = 0.0
    for r in st.session_state["sc_log"]:
        res_str = str(r.get("Ergebnis", ""))
        if "Treffer" in res_str:
            try:
                net_units += float(str(r.get("Quote", 1.0)).replace("~", "").replace(",", ".")) - 1.0
            except Exception:
                pass
        elif "Daneben" in res_str:
            net_units -= 1.0

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("✅ Treffer", f"{treffer_cnt} / {fertig_cnt}")
    m2.metric("📊 Trefferquote", f"{quote_pct:.1f} %")
    m3.metric("❌ Fehlschläge", f"{daneben_cnt}")
    m4.metric("💰 Bilanz (1 Einh.)", f"{net_units:+.2f} E")

l1, l2, l3 = st.columns((3, 1, 1))
with l1:
    st.subheader(f"📋 Torschützen-Logbuch ({len(st.session_state['sc_log'])})")

if st.session_state["sc_log"]:
    clean_rows = [{k: v for k, v in r.items() if not str(k).startswith("_")} for r in st.session_state["sc_log"]]
    st.dataframe(clean_rows, use_container_width=True, hide_index=True)
    heute_str = datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d")
    cols = ("Datum", "Anpfiff", "Profil", "Liga", "Spiel", "Spieler", "Position", "Score", "Form", "Quote", "Status", "Ergebnis")
    csv_lines = [";".join(cols)]
    for r in clean_rows:
        csv_lines.append(";".join(str(r.get(c, "")) for c in cols))
    csv_data = "\ufeff" + "\n".join(csv_lines)
    with l2:
        st.download_button("📥 CSV laden", csv_data, f"torschuetzen_{heute_str}.csv", "text/csv")
    with l3:
        if st.button("🗑️ Logbuch leeren"):
            st.session_state["sc_log"] = []
            st.rerun()
else:
    st.caption("Noch keine Torschützen-Alarme ausgelöst – sobald vor einem Spiel ein Top-Stürmer in der Startelf steht, erscheint er hier automatisch.")
