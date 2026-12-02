from datetime import datetime, timedelta
import os
from zoneinfo import ZoneInfo
import requests
import streamlit as st

SM_BASE = "https://sportmonks.com"


def _get_sm_key():
    val = os.environ.get("SPORTMONKS_KEY", "").strip()
    if val:
        return val
    try:
        return str(st.secrets.get("SPORTMONKS_KEY", "")).strip()
    except Exception:
        return ""


def _estimate_scorer_quote(score, is_fav):
    base_prob = 0.25 + (max(score - 55, 0) * 0.0085) + (0.04 if is_fav else 0.0)
    base_prob = max(0.20, min(base_prob, 0.62))
    raw_q = 1.0 / (base_prob * 1.07)
    return max(1.55, min(round(raw_q, 2), 4.50))


def scan_all_scorers():
    key = _get_sm_key()
    if not key:
        st.warning("⚠️ Bitte trage deinen SPORTMONKS_KEY in den Secrets ein, damit die Spiele & Aufstellungen geladen werden.")
        return [], 0

    now_de = datetime.now(ZoneInfo("Europe/Berlin"))
    d_from = now_de.strftime("%Y-%m-%d")
    d_to = (now_de + timedelta(days=3)).strftime("%Y-%m-%d")
    url = f"{SM_BASE}/fixtures/between/{d_from}/{d_to}?api_token={key}&include=participants;lineups.player;league"

    try:
        r = requests.get(url, timeout=12)
        if r.status_code != 200:
            st.warning(f"Sportmonks Status: HTTP {r.status_code}")
            return [], 0
        fixtures = r.json().get("data") or []
    except Exception as exc:
        st.warning(f"Sportmonks Fehler: {type(exc).__name__}")
        return [], 0

    results = []
    for fx in fixtures:
        st_id = fx.get("state_id", 1)
        if st_id not in (1, 22, 26):
            continue
        start_raw = str(fx.get("starting_at") or "").strip()
        try:
            dt_utc = datetime.strptime(start_raw[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("UTC"))
            dt_de = dt_utc.astimezone(ZoneInfo("Europe/Berlin"))
            mins_to_ko = int((dt_de - now_de).total_seconds() // 60)
            anpfiff_str = dt_de.strftime("%d.%m. %H:%M")
            datum_str = dt_de.strftime("%Y-%m-%d")
        except Exception:
            continue

        if mins_to_ko < -5 or mins_to_ko > 4320:
            continue

        parts = fx.get("participants") or []
        if len(parts) < 2:
            continue
        home_p = next((p for p in parts if p.get("meta", {}).get("location") == "home"), parts[0])
        away_p = next((p for p in parts if p.get("meta", {}).get("location") == "away"), parts[-1])
        heim = home_p.get("name", "Heim")
        gast = away_p.get("name", "Gast")
        hid = home_p.get("id")
        ln = (fx.get("league") or {}).get("name", "Top-Liga")
        eid = str(fx.get("id", ""))

        lineups = fx.get("lineups") or []
        starters = [x for x in lineups if x.get("type_id") == 11]
        for l_entry in starters:
            pos_id = l_entry.get("position_id") or 0
            if pos_id not in (26, 27, 0):
                continue
            pl = l_entry.get("player") or {}
            pname = pl.get("display_name") or pl.get("common_name") or l_entry.get("player_name") or ""
            pid = str(pl.get("id") or l_entry.get("player_id") or pname)
            if not pname:
                continue
            is_home = l_entry.get("team_id") == hid
            team_name = heim if is_home else gast
            opp_name = gast if is_home else heim
            score = 84 if pos_id == 27 else 78
            if is_home:
                score += 4
            quote = _estimate_scorer_quote(score, is_home)
            results.append({
                "eid": f"sm_{eid}",
                "pid": pid,
                "lc": "sm",
                "ln": ln,
                "datum": datum_str,
                "anpfiff": anpfiff_str,
                "mins_to_ko": mins_to_ko,
                "spiel": f"{heim} vs. {gast}",
                "team": team_name,
                "gegner": opp_name,
                "spieler": pname,
                "pos": "ST" if pos_id == 27 else "OM",
                "startelf": True,
                "lineup_ready": True,
                "score": score,
                "quote": quote,
                "form": f"✅ Startelf bestätigt • {'Heimteam' if is_home else 'Auswärts'}",
                "is_fav": is_home,
            })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results, len(fixtures)


def check_scorer_result(lc, eid, player_name):
    key = _get_sm_key()
    clean_id = str(eid).replace("sm_", "")
    if not key or not clean_id:
        return "open", ""
    try:
        r = requests.get(f"{SM_BASE}/fixtures/{clean_id}?api_token={key}&include=events;scores", timeout=8)
        if r.status_code != 200:
            return "open", ""
        fx = r.json().get("data") or {}
        target = player_name.strip().lower()
        last_name = target.split()[-1] if target else ""
        for ev in fx.get("events") or ():
            if ev.get("type_id") in (14, 16):
                pname = str(ev.get("player_name") or "").lower()
                if target in pname or (len(last_name) >= 4 and last_name in pname):
                    return "hit", "Tor erzielt!"
        if fx.get("state_id") in (5, 7, 8):
            return "miss", "Abpfiff"
    except Exception:
        pass
    return "open", ""
