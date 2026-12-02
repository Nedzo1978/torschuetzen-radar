from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from zoneinfo import ZoneInfo
import requests
import streamlit as st

TSDB_BASE = "https://thesportsdb.com"
OLDB_BASE = "https://openligadb.de"

OLDB_LEAGUES = {
    "bl1": "🇩🇪 Bundesliga",
    "bl2": "🇩🇪 2. Bundesliga",
    "dfb": "🇩🇪 DFB-Pokal",
}

TSDB_LEAGUES = {
    "4328": "🇬🇧 Premier League",
    "4329": "🇬🇧 Championship",
    "4332": "🇮🇹 Serie A",
    "4335": "🇪🇸 LaLiga",
    "4334": "🇫🇷 Ligue 1",
    "4337": "🇳🇱 Eredivisie",
    "4344": "🇵🇹 Liga Portugal",
    "4339": "🇹🇷 Süper Lig",
    "4338": "🇧🇪 Jupiler Pro League",
    "4330": "🇬🇧 Schottland Premiership",
    "4480": "🇪🇺 Champions League",
}

OFFENSIVE_POS = ("FORWARD", "STRIKER", "ATTACKER", "MIDFIELDER", "WINGER", "F", "FW", "ST", "CF", "LW", "RW", "AM", "CAM", "M", "MF")


def _estimate_scorer_quote(score, pos_str, is_fav):
    base_prob = 0.24 + (max(score - 60, 0) * 0.0085)
    p_up = pos_str.upper()
    if any(k in p_up for k in ("FORWARD", "STRIKER", "ATTACK", "ST", "CF", "FW")):
        base_prob += 0.05
    if is_fav:
        base_prob += 0.04
    base_prob = max(0.20, min(base_prob, 0.62))
    raw_q = 1.0 / (base_prob * 1.07)
    return max(1.55, min(round(raw_q, 2), 4.50))


def _fetch_oldb_scorers(shortcut):
    try:
        r = requests.get(f"{OLDB_BASE}/getgoalgetters/{shortcut}/2026", timeout=6)
        if r.status_code != 200 or not r.json():
            r = requests.get(f"{OLDB_BASE}/getgoalgetters/{shortcut}/2025", timeout=6)
        return r.json() if r.status_code == 200 else []
    except Exception:
        return []


def _scan_oldb_league(shortcut):
    ln = OLDB_LEAGUES.get(shortcut, shortcut.upper())
    matches = []
    endpoints = (
        f"{OLDB_BASE}/getmatchdata/{shortcut}/2026",
        f"{OLDB_BASE}/getmatchdata/{shortcut}/2025",
        f"{OLDB_BASE}/getmatchdata/{shortcut}",
    )
    for url in endpoints:
        try:
            r = requests.get(url, timeout=10)
            if r.status_code == 200:
                payload = r.json()
                if isinstance(payload, list) and len(payload) > 0:
                    matches = payload
                    break
        except Exception:
            continue

    if not matches:
        return [], 0

    goalgetters = _fetch_oldb_scorers(shortcut)
    by_team = {}
    for gg in goalgetters:
        tname = str(gg.get("teamName") or "").strip().lower()
        pname = str(gg.get("goalGetterName") or "").strip()
        goals = int(gg.get("goalCount") or 0)
        pid = str(gg.get("goalGetterId") or pname)
        if tname and pname:
            by_team.setdefault(tname, []).append({"pid": pid, "name": pname, "goals": goals})

    now_de = datetime.now(ZoneInfo("Europe/Berlin"))
    out = []
    ev_cnt = 0

    for m in matches:
        if m.get("matchIsFinished"):
            continue
        dt_str = str(m.get("matchDateTimeUTC") or m.get("matchDateTime") or "")
        try:
            if dt_str.endswith("Z"):
                dt_de = datetime.fromisoformat(dt_str.replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Berlin"))
            else:
                dt_de = datetime.fromisoformat(dt_str).replace(tzinfo=ZoneInfo("Europe/Berlin"))
            mins_to_ko = int((dt_de - now_de).total_seconds() // 60)
            anpfiff_str = dt_de.strftime("%d.%m. %H:%M")
            datum_str = dt_de.strftime("%Y-%m-%d")
        except Exception:
            continue

        if mins_to_ko < -5 or mins_to_ko > 14400:
            continue
        ev_cnt += 1
        mid = str(m.get("matchID") or "")
        heim = str(m.get("team1", {}).get("teamName") or "Heim")
        gast = str(m.get("team2", {}).get("teamName") or "Gast")

        for is_home, t_full, opp_full in ((True, heim, gast), (False, gast, heim)):
            t_low = t_full.lower()
            matched_players = []
            for k_team, plist in by_team.items():
                if k_team in t_low or t_low in k_team:
                    matched_players.extend(plist)
            matched_players.sort(key=lambda x: x["goals"], reverse=True)
            for p in matched_players[:4]:
                g_cnt = p["goals"]
                raw_score = 56 + min(g_cnt * 3, 28) + (8 if is_home else 0)
                score = min(int(raw_score), 97)
                quote = _estimate_scorer_quote(score, "ST", is_home)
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
                    "startelf": False,
                    "lineup_ready": False,
                    "score": score,
                    "quote": quote,
                    "form": f"⚽ {g_cnt} Saisontore • {'Heimteam' if is_home else 'Auswärts'}",
                    "is_fav": is_home,
                })

    return out, ev_cnt


def _fetch_tsdb_players(team_id):
    if not team_id:
        return []
    try:
        r = requests.get(f"{TSDB_BASE}/lookup_all_players.php?id={team_id}", timeout=6)
        if r.status_code != 200:
            return []
        return r.json().get("player") or []
    except Exception:
        return []


def _analyze_tsdb_event(ev):
    status = str(ev.get("strStatus") or "").upper()
    if status in ("FT", "AET", "PEN", "CANC", "PST", "ABD"):
        return []

    date_s = str(ev.get("dateEvent") or "")
    time_s = str(ev.get("strTime") or "00:00:00")[:8]
    try:
        dt_utc = datetime.fromisoformat(f"{date_s}T{time_s}+00:00")
        dt_de = dt_utc.astimezone(ZoneInfo("Europe/Berlin"))
        now_de = datetime.now(ZoneInfo("Europe/Berlin"))
        mins_to_ko = int((dt_de - now_de).total_seconds() // 60)
        anpfiff_str = dt_de.strftime("%d.%m. %H:%M")
        datum_str = dt_de.strftime("%Y-%m-%d")
    except Exception:
        return []

    if mins_to_ko < -5 or mins_to_ko > 10080:
        return []

    eid = str(ev.get("idEvent") or "")
    heim = str(ev.get("strHomeTeam") or "Heim")
    gast = str(ev.get("strAwayTeam") or "Gast")
    hid = str(ev.get("idHomeTeam") or "")
    aid = str(ev.get("idAwayTeam") or "")
    lid = str(ev.get("idLeague") or "")
    ln = TSDB_LEAGUES.get(lid) or str(ev.get("strLeague") or "International")

    lineup_confirmed = False
    confirmed_names = set()
    try:
        lr = requests.get(f"{TSDB_BASE}/lookuplineup.php?id={eid}", timeout=5)
        if lr.status_code == 200:
            l_items = lr.json().get("lineup") or []
            starters = [x for x in l_items if str(x.get("strSubstitute") or "").lower() in ("no", "0", "false", "")]
            if len(starters) >= 11:
                lineup_confirmed = True
                confirmed_names = {str(x.get("strPlayer") or "").strip().lower() for x in starters}
    except Exception:
        pass

    candidates = []
    for is_home, team_name, opp_name, tid in ((True, heim, gast, hid), (False, gast, heim, aid)):
        for p in _fetch_tsdb_players(tid):
            pid = str(p.get("idPlayer") or "")
            pname = str(p.get("strPlayer") or "").strip()
            if not pid or not pname:
                continue
            pos_raw = str(p.get("strPosition") or "").strip()
            p_up = pos_raw.upper()
            if any(bad in p_up for bad in ("GOALKEEPER", "DEFENDER", "BACK", "GK", "CB", "LB", "RB")):
                continue
            if p_up and not any(ok in p_up for ok in OFFENSIVE_POS):
                continue

            is_starter = pname.lower() in confirmed_names if lineup_confirmed else False
            if lineup_confirmed and not is_starter:
                continue

            is_st = any(k in p_up for k in ("FORWARD", "STRIKER", "ATTACK", "ST", "CF", "FW"))
            raw_score = 48 + (20 if is_st else 10) + (8 if is_home else 0) + (12 if is_starter else 0)
            score = min(int(round(raw_score)), 96)
            quote = _estimate_scorer_quote(score, pos_raw, is_home)
            short_pos = "ST" if is_st else "OM"

            candidates.append({
                "eid": f"tsdb_{eid}",
                "pid": pid,
                "lc": lid,
                "ln": ln,
                "datum": datum_str,
                "anpfiff": anpfiff_str,
                "mins_to_ko": mins_to_ko,
                "spiel": f"{heim} vs. {gast}",
                "team": team_name,
                "gegner": opp_name,
                "spieler": pname,
                "pos": short_pos,
                "startelf": is_starter,
                "lineup_ready": lineup_confirmed,
                "score": score,
                "quote": quote,
                "form": f"Pos: {pos_raw or short_pos} • {'Heimteam' if is_home else 'Auswärts'}",
                "is_fav": is_home,
            })

    return candidates


def scan_all_scorers():
    results = []
    total_evs = 0

    with ThreadPoolExecutor(max_workers=3) as ex:
        for batch, cnt in ex.map(_scan_oldb_league, tuple(OLDB_LEAGUES.keys())):
            results.extend(batch)
            total_evs += cnt

    seen, tsdb_evs = set(), []

    def _fetch_tsdb_next(lid):
        try:
            r = requests.get(f"{TSDB_BASE}/eventsnextleague.php?id={lid}", timeout=6)
            if r.status_code != 200:
                return ()
            return r.json().get("events") or ()
        except Exception:
            return ()

    with ThreadPoolExecutor(max_workers=6) as ex:
        for batch in ex.map(_fetch_tsdb_next, tuple(TSDB_LEAGUES.keys())):
            for ev in batch:
                eid = str(ev.get("idEvent") or "")
                if eid and eid not in seen:
                    seen.add(eid)
                    tsdb_evs.append(ev)

    total_evs += len(tsdb_evs)
    with ThreadPoolExecutor(max_workers=6) as ex:
        for batch in ex.map(_analyze_tsdb_event, tsdb_evs):
            results.extend(batch)

    results.sort(key=lambda x: (x["startelf"], x["score"]), reverse=True)
    return results, total_evs


def check_scorer_result(lc, eid, player_name):
    target = player_name.strip().lower()
    last_name = target.split()[-1] if target else ""

    if str(eid).startswith("oldb_"):
        mid = str(eid).replace("oldb_", "")
        try:
            r = requests.get(f"{OLDB_BASE}/getmatchdata/{mid}", timeout=6)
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

    clean_id = str(eid).replace("tsdb_", "")
    try:
        r = requests.get(f"{TSDB_BASE}/lookupevent.php?id={clean_id}", timeout=6)
        if r.status_code != 200:
            return "open", ""
        evs = r.json().get("events") or []
        if not evs:
            return "open", ""
        ev = evs[0]
        hs, as_ = ev.get("intHomeScore"), ev.get("intAwayScore")
        score_txt = f"{hs}:{as_}" if (hs is not None and as_ is not None) else ""
        goals_txt = f"{ev.get('strHomeGoalDetails') or ''} {ev.get('strAwayGoalDetails') or ''}".lower()
        if goals_txt.strip() and (target in goals_txt or (len(last_name) >= 4 and last_name in goals_txt)):
            return "hit", score_txt
        if str(ev.get("strStatus") or "").upper() in ("FT", "AET", "PEN"):
            return "miss", score_txt
    except Exception:
        pass
    return "open", ""
