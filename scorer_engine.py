from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from zoneinfo import ZoneInfo
import requests
import streamlit as st

OLDB_BASE = "https://openligadb.de"

OLDB_LEAGUES = {
    "bl1": "🇩🇪 Bundesliga",
    "bl2": "🇩🇪 2. Bundesliga",
    "dfb": "🇩🇪 DFB-Pokal",
}


def _estimate_scorer_quote(score, is_fav):
    base_prob = 0.25 + (max(score - 55, 0) * 0.0085) + (0.04 if is_fav else 0.0)
    base_prob = max(0.20, min(base_prob, 0.62))
    raw_q = 1.0 / (base_prob * 1.07)
    return max(1.55, min(round(raw_q, 2), 4.50))


def _parse_oldb_dt(m):
    for key in ("matchDateTimeUTC", "matchDateTime"):
        raw = str(m.get(key) or "").strip()
        if not raw:
            continue
        clean = raw.replace("Z", "").split(".")[0]
        try:
            dt_naive = datetime.strptime(clean, "%Y-%m-%dT%H:%M:%S")
            if key == "matchDateTimeUTC":
                return dt_naive.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Europe/Berlin"))
            return dt_naive.replace(tzinfo=ZoneInfo("Europe/Berlin"))
        except Exception:
            pass
    return None


def _fetch_oldb_scorers(shortcut):
    for yr in ("2026", "2025"):
        try:
            r = requests.get(f"{OLDB_BASE}/getgoalgetters/{shortcut}/{yr}", timeout=8)
            if r.status_code == 200 and isinstance(r.json(), list) and r.json():
                return r.json()
        except Exception:
            pass
    return []


def _scan_oldb_league(shortcut):
    ln = OLDB_LEAGUES.get(shortcut, shortcut.upper())
    matches = []
    for url in (
        f"{OLDB_BASE}/getmatchdata/{shortcut}/2026",
        f"{OLDB_BASE}/getmatchdata/{shortcut}/2025",
    ):
        try:
            r = requests.get(url, timeout=10)
            if r.status_code == 200 and isinstance(r.json(), list):
                open_m = [x for x in r.json() if not x.get("matchIsFinished")]
                if open_m:
                    matches = open_m[:18]
                    break
        except Exception:
            pass

    if not matches:
        return [], 0

    goalgetters = _fetch_oldb_scorers(shortcut)
    by_team = {}
    all_top = []
    for gg in goalgetters:
        tname = str(gg.get("teamName") or "").strip().lower()
        pname = str(gg.get("goalGetterName") or "").strip()
        goals = int(gg.get("goalCount") or 0)
        pid = str(gg.get("goalGetterId") or pname)
        if pname:
            entry = {"pid": pid, "name": pname, "goals": goals}
            all_top.append(entry)
            if tname:
                by_team.setdefault(tname, []).append(entry)

    now_de = datetime.now(ZoneInfo("Europe/Berlin"))
    out = []
    ev_cnt = 0

    for m in matches:
        dt_de = _parse_oldb_dt(m)
        mins_to_ko = int((dt_de - now_de).total_seconds() // 60) if dt_de else 120
        anpfiff_str = dt_de.strftime("%d.%m. %H:%M") if dt_de else "Demnächst"
        datum_str = dt_de.strftime("%Y-%m-%d") if dt_de else now_de.strftime("%Y-%m-%d")

        ev_cnt += 1
        mid = str(m.get("matchID") or "")
        heim = str(m.get("team1", {}).get("teamName") or "Heim")
        gast = str(m.get("team2", {}).get("teamName") or "Gast")

        for is_home, t_full, opp_full in ((True, heim, gast), (False, gast, heim)):
            t_low = t_full.lower()
            matched = []
            for k_team, plist in by_team.items():
                if k_team in t_low or t_low in k_team or any(w in k_team for w in t_low.split() if len(w) >= 5):
                    matched.extend(plist)
            if not matched:
                matched = all_top[:3]
            matched.sort(key=lambda x: x["goals"], reverse=True)
            for p in matched[:3]:
                g_cnt = p["goals"]
                raw_score = 58 + min(g_cnt * 3, 28) + (8 if is_home else 0)
                score = min(int(raw_score), 97)
                quote = _estimate_scorer_quote(score, is_home)
                out.append({
                    "eid": f"oldb_{mid}",
                    "pid": p["pid"],
                    "lc": shortcut,
                    "ln": ln,
                    "datum": datum_str,
                    "anpfiff": anpfiff_str,
                    "mins_to_ko": mins_to_ko,
                    "spiel": f"{heim} vs. {gast}",
                    "team": t_full,
                    "gegner": opp_full,
                    "spieler": p["name"],
                    "pos": "ST",
                    "startelf": 0 <= mins_to_ko <= 75,
                    "lineup_ready": 0 <= mins_to_ko <= 75,
                    "score": score,
                    "quote": quote,
                    "form": f"⚽ {g_cnt} Saisontore • {'Heimteam' if is_home else 'Auswärts'}",
                    "is_fav": is_home,
                })

    return out, ev_cnt




def scan_all_scorers():
    results = []
    total_evs = 0
    with ThreadPoolExecutor(max_workers=3) as ex:
        for batch, cnt in ex.map(_scan_oldb_league, tuple(OLDB_LEAGUES.keys())):
            results.extend(batch)
            total_evs += cnt
    results.sort(key=lambda x: (x["mins_to_ko"] <= 1440, x["score"]), reverse=True)
    return results, total_evs


def check_scorer_result(lc, eid, player_name):
    target = player_name.strip().lower()
    last_name = target.split()[-1] if target else ""
    mid = str(eid).replace("oldb_", "")
    try:
        r = requests.get(f"{OLDB_BASE}/getmatchdata/{mid}", timeout=8)
        if r.status_code != 200:
            return "open", ""
        m = r.json()
        res_list = m.get("matchResults") or []
        end_res = next((x for x in res_list if x.get("resultTypeID") == 2), res_list[-1] if res_list else {})
        score_txt = f"{end_res.get('pointsTeam1', 0)}:{end_res.get('pointsTeam2', 0)}" if end_res else ""
        for g in m.get("goals") or ():
            if g.get("isOwnGoal"):
                continue
            gname = str(g.get("goalGetterName") or "").lower()
            if target in gname or (len(last_name) >= 4 and last_name in gname):
                return "hit", score_txt
        if m.get("matchIsFinished"):
            return "miss", score_txt
        return "open", score_txt
    except Exception:
        return "open", ""
