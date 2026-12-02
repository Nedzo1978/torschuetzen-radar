from datetime import datetime, timedelta
import os
from zoneinfo import ZoneInfo
import requests
import streamlit as st

SM_BASE = "https://sportmonks.com"
OLDB_BASE = "https://openligadb.de"

OLDB_LEAGUES = {
    "bl1": "🇩🇪 Bundesliga",
    "bl2": "🇩🇪 2. Bundesliga",
    "dfb": "🇩🇪 DFB-Pokal",
}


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


def _scan_openligadb():
    now_de = datetime.now(ZoneInfo("Europe/Berlin"))
    results = []
    ev_cnt = 0

    for sc, ln in OLDB_LEAGUES.items():
        matches = []
        for yr in ("2026", "2025"):
            try:
                r = requests.get(f"{OLDB_BASE}/getmatchdata/{sc}/{yr}", timeout=8)
                if r.status_code == 200 and isinstance(r.json(), list) and r.json():
                    matches = r.json()
                    break
            except Exception:
                pass
        if not matches:
            continue

        scorers = []
        for yr in ("2026", "2025"):
            try:
                sr = requests.get(f"{OLDB_BASE}/getgoalgetters/{sc}/{yr}", timeout=8)
                if sr.status_code == 200 and isinstance(sr.json(), list) and sr.json():
                    scorers = sr.json()
                    break
            except Exception:
                pass

        by_team = {}
        top_list = []
        for gg in scorers:
            pname = str(gg.get("goalGetterName") or "").strip()
            tname = str(gg.get("teamName") or "").strip().lower()
            goals = int(gg.get("goalCount") or 0)
            pid = str(gg.get("goalGetterId") or pname)
            if pname:
                item = {"pid": pid, "name": pname, "goals": goals}
                top_list.append(item)
                if tname:
                    by_team.setdefault(tname, []).append(item)

        upcoming = []
        for m in matches:
            if m.get("matchIsFinished"):
                continue
            raw_dt = str(m.get("matchDateTimeUTC") or m.get("matchDateTime") or "").replace("Z", "").split(".")[0]
            try:
                dt_de = datetime.strptime(raw_dt, "%Y-%m-%dT%H:%M:%S")
                if m.get("matchDateTimeUTC"):
                    dt_de = dt_de.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Europe/Berlin"))
                else:
                    dt_de = dt_de.replace(tzinfo=ZoneInfo("Europe/Berlin"))
            except Exception:
                dt_de = now_de + timedelta(hours=4)
            mins = int((dt_de - now_de).total_seconds() // 60)
            if mins >= -15:
                upcoming.append((mins, dt_de, m))

        upcoming.sort(key=lambda x: x[0])
        for mins, dt_de, m in upcoming[:9]:
            ev_cnt += 1
            mid = str(m.get("matchID") or "")
            heim = str(m.get("team1", {}).get("teamName") or "Heim")
            gast = str(m.get("team2", {}).get("teamName") or "Gast")
            anpfiff_str = dt_de.strftime("%d.%m. %H:%M")
            datum_str = dt_de.strftime("%Y-%m-%d")

            for is_home, t_full, opp_full in ((True, heim, gast), (False, gast, heim)):
                t_low = t_full.lower()
                matched = []
                for kt, plist in by_team.items():
                    if kt in t_low or t_low in kt or any(w in kt for w in t_low.split() if len(w) >= 5):
                        matched.extend(plist)
                if not matched:
                    matched = top_list[:2]
                matched.sort(key=lambda x: x["goals"], reverse=True)
                for p in matched[:2]:
                    g_cnt = p["goals"]
                    score = min(58 + min(g_cnt * 3, 28) + (8 if is_home else 0), 97)
                    quote = _estimate_scorer_quote(score, is_home)
                    results.append({
                        "eid": f"oldb_{mid}",
                        "pid": p["pid"],
                        "lc": sc,
                        "ln": ln,
                        "datum": datum_str,
                        "anpfiff": anpfiff_str,
                        "mins_to_ko": mins,
                        "spiel": f"{heim} vs. {gast}",
                        "team": t_full,
                        "gegner": opp_full,
                        "spieler": p["name"],
                        "pos": "ST",
                        "startelf": 0 <= mins <= 75,
                        "lineup_ready": 0 <= mins <= 75,
                        "score": score,
                        "quote": quote,
                        "form": f"⚽ {g_cnt} Saisontore • {'Heimteam' if is_home else 'Auswärts'}",
                        "is_fav": is_home,
                    })

    return results, ev_cnt
def scan_all_scorers():
    results, ev_cnt = _scan_openligadb()
    key = _get_sm_key()
    if key:
        now_de = datetime.now(ZoneInfo("Europe/Berlin"))
        for lid, lname in ((501, "🇬🇧 Schottland Premiership"), (271, "🇩🇰 Dänemark Superliga")):
            try:
                r = requests.get(
                    f"{SM_BASE}/leagues/{lid}?api_token={key}&include=upcoming.participants;upcoming.lineups.player",
                    timeout=8,
                )
                if r.status_code != 200:
                    continue
                up_list = (r.json().get("data") or {}).get("upcoming") or []
                for fx in up_list[:6]:
                    ev_cnt += 1
                    parts = fx.get("participants") or []
                    if len(parts) < 2:
                        continue
                    hp = next((p for p in parts if p.get("meta", {}).get("location") == "home"), parts[0])
                    ap = next((p for p in parts if p.get("meta", {}).get("location") == "away"), parts[-1])
                    heim, gast, hid = hp.get("name", "Heim"), ap.get("name", "Gast"), hp.get("id")
                    start_raw = str(fx.get("starting_at") or "")[:19]
                    try:
                        dt_de = datetime.strptime(start_raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Europe/Berlin"))
                    except Exception:
                        dt_de = now_de + timedelta(hours=3)
                    mins = int((dt_de - now_de).total_seconds() // 60)
                    for l_entry in fx.get("lineups") or ():
                        if l_entry.get("type_id") != 11 or l_entry.get("position_id") not in (26, 27):
                            continue
                        pl = l_entry.get("player") or {}
                        pname = pl.get("display_name") or l_entry.get("player_name") or ""
                        if not pname:
                            continue
                        is_home = l_entry.get("team_id") == hid
                        score = 84 if l_entry.get("position_id") == 27 else 78
                        results.append({
                            "eid": f"sm_{fx.get('id')}",
                            "pid": str(pl.get("id") or pname),
                            "lc": str(lid),
                            "ln": lname,
                            "datum": dt_de.strftime("%Y-%m-%d"),
                            "anpfiff": dt_de.strftime("%d.%m. %H:%M"),
                            "mins_to_ko": mins,
                            "spiel": f"{heim} vs. {gast}",
                            "team": heim if is_home else gast,
                            "gegner": gast if is_home else heim,
                            "spieler": pname,
                            "pos": "ST" if l_entry.get("position_id") == 27 else "OM",
                            "startelf": True,
                            "lineup_ready": True,
                            "score": score,
                            "quote": _estimate_scorer_quote(score, is_home),
                            "form": f"✅ Startelf bestätigt • {'Heimteam' if is_home else 'Auswärts'}",
                            "is_fav": is_home,
                        })
            except Exception:
                pass

    results.sort(key=lambda x: (x["startelf"], x["score"]), reverse=True)
    return results, ev_cnt


def check_scorer_result(lc, eid, player_name):
    target = player_name.strip().lower()
    last_name = target.split()[-1] if target else ""
    if str(eid).startswith("oldb_"):
        mid = str(eid).replace("oldb_", "")
        try:
            r = requests.get(f"{OLDB_BASE}/getmatchdata/{mid}", timeout=8)
            if r.status_code == 200:
                m = r.json()
                res_list = m.get("matchResults") or []
                end_res = next((x for x in res_list if x.get("resultTypeID") == 2), res_list[-1] if res_list else {})
                score_txt = f"{end_res.get('pointsTeam1', 0)}:{end_res.get('pointsTeam2', 0)}" if end_res else ""
                for g in m.get("goals") or ():
                    if not g.get("isOwnGoal"):
                        gname = str(g.get("goalGetterName") or "").lower()
                        if target in gname or (len(last_name) >= 4 and last_name in gname):
                            return "hit", score_txt
                if m.get("matchIsFinished"):
                    return "miss", score_txt
                return "open", score_txt
        except Exception:
            pass
        return "open", ""

    key = _get_sm_key()
    clean_id = str(eid).replace("sm_", "")
    if key and clean_id:
        try:
            r = requests.get(f"{SM_BASE}/fixtures/{clean_id}?api_token={key}&include=events", timeout=8)
            if r.status_code == 200:
                fx = r.json().get("data") or {}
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
