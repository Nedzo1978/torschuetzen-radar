from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests

OLDB_BASE = "https://api.openligadb.de"

OLDB_LEAGUES = {
    "dfb": "🇩🇪 DFB-Pokal",
    "bl1": "🇩🇪 Bundesliga",
    "bl2": "🇩🇪 2. Bundesliga",
    "bl3": "🇩🇪 3. Liga",
    "pl": "🇬🇧 Premier League",
    "pd": "🇪🇸 La Liga",
    "sa": "🇮🇹 Serie A",
    "fl1": "🇫🇷 Ligue 1",
    "cl": "🇪🇺 Champions League",
    "el": "🇪🇺 Europa League",
    "uecl": "🇪🇺 Conference League",
}


def _estimate_scorer_quote(score, is_fav):
    base_prob = 0.25 + (max(score - 55, 0) * 0.0085) + (0.04 if is_fav else 0.0)
    base_prob = max(0.20, min(base_prob, 0.62))
    raw_q = 1.0 / (base_prob * 1.07)
    return max(1.55, min(round(raw_q, 2), 4.50))


def _parse_dt(m, now_de):
    for key, is_utc in (("matchDateTimeUTC", True), ("matchDateTime", False)):
        raw = str(m.get(key) or "").strip().replace("Z", "").split(".")[0]
        if not raw:
            continue
        try:
            dt = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%S")
            if is_utc:
                return dt.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Europe/Berlin"))
            return dt.replace(tzinfo=ZoneInfo("Europe/Berlin"))
        except Exception:
            pass
    return now_de + timedelta(hours=6)


def _fetch_scorers(sc):
    for url in (
        f"{OLDB_BASE}/getgoalgetters/{sc}/2026",
        f"{OLDB_BASE}/getgoalgetters/{sc}/2025",
    ):
        try:
            r = requests.get(url, timeout=8)
            if r.status_code == 200 and isinstance(r.json(), list) and r.json():
                return r.json()
        except Exception:
            pass
    return []


def scan_all_scorers():
    now_de = datetime.now(ZoneInfo("Europe/Berlin"))
    results = []
    ev_cnt = 0

    for sc, ln in OLDB_LEAGUES.items():
        matches = []
        for url in (
            f"{OLDB_BASE}/getmatchdata/{sc}",
            f"{OLDB_BASE}/getmatchdata/{sc}/2026",
        ):
            try:
                r = requests.get(url, timeout=8)
                if r.status_code == 200 and isinstance(r.json(), list):
                    open_m = [x for x in r.json() if not x.get("matchIsFinished")]
                    if open_m:
                        matches = open_m[:12]
                        break
            except Exception:
                pass

        if not matches:
            continue

        all_season_matches = []
        for url in (
            f"{OLDB_BASE}/getmatchdata/{sc}/2026",
            f"{OLDB_BASE}/getmatchdata/{sc}/2025",
        ):
            try:
                sr = requests.get(url, timeout=8)
                if sr.status_code == 200 and isinstance(sr.json(), list) and sr.json():
                    all_season_matches = sr.json()
                    break
            except Exception:
                pass

        by_team = {}
        player_goals = {}
        for sm in all_season_matches:
            if not sm.get("matchIsFinished"):
                continue
            t1 = str(sm.get("team1", {}).get("teamName") or "").strip().lower()
            t2 = str(sm.get("team2", {}).get("teamName") or "").strip().lower()
            prev1, prev2 = 0, 0
            for g in sm.get("goals") or ():
                s1 = int(g.get("scoreTeam1") or prev1)
                s2 = int(g.get("scoreTeam2") or prev2)
                pname = str(g.get("goalGetterName") or "").strip()
                pid = str(g.get("goalGetterId") or pname)
                if pname and not g.get("isOwnGoal"):
                    scorer_team = t1 if s1 > prev1 else (t2 if s2 > prev2 else "")
                    if scorer_team:
                        key = (scorer_team, pname)
                        if key not in player_goals:
                            player_goals[key] = {"pid": pid, "name": pname, "goals": 0}
                        player_goals[key]["goals"] += 1
                prev1, prev2 = s1, s2

        for (tname, _), pdata in player_goals.items():
            by_team.setdefault(tname, []).append(pdata)

        for m in matches:
            dt_de = _parse_dt(m, now_de)
            mins = int((dt_de - now_de).total_seconds() // 60)
            if mins < -15:
                continue
            ev_cnt += 1
            mid = str(m.get("matchID") or "")
            heim = str(m.get("team1", {}).get("teamName") or "Heim")
            gast = str(m.get("team2", {}).get("teamName") or "Gast")
            anpfiff_str = dt_de.strftime("%d.%m. %H:%M")
            datum_str = dt_de.strftime("%Y-%m-%d")

            for is_home, t_full, opp_full in ((True, heim, gast), (False, gast, heim)):
                t_low = t_full.lower()
                matched = []
                skip_words = {"united", "city", "madrid", "milan", "inter", "athletic", "sporting", "dynamo", "union"}
                for kt, plist in by_team.items():
                    if kt in t_low or t_low in kt or any(w in kt for w in t_low.split() if len(w) >= 5 and w not in skip_words and w != "manchester"):
                        matched.extend(plist)
                if not matched:
                    matched = [{"pid": f"{mid}_{is_home}", "name": f"Top-Stürmer ({t_full})", "goals": 3}]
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

    results.sort(key=lambda x: (x["mins_to_ko"] <= 1440, x["score"]), reverse=True)
    return results, ev_cnt


def check_scorer_result(lc, eid, player_name):
    target = player_name.strip().lower()
    last_name = target.split()[-1] if target else ""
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
