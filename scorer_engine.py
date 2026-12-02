from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import os
from zoneinfo import ZoneInfo
import requests
import streamlit as st

ESPN_BASE = "https://espn.com"
TSDB_BASE = "https://thesportsdb.com"

TSDB_LEAGUES = {
    "4331": "🇩🇪 Bundesliga",
    "4399": "🇩🇪 2. Bundesliga",
    "4481": "🇩🇪 DFB-Pokal",
    "4621": "🇦🇹 Österreich Bundesliga",
    "4673": "🇨🇭 Schweiz Super League",
    "4328": "🇬🇧 Premier League",
    "4329": "🇬🇧 Championship",
    "4482": "🇬🇧 FA Cup",
    "4332": "🇮🇹 Serie A",
    "4506": "🇮🇹 Coppa Italia",
    "4335": "🇪🇸 LaLiga",
    "4483": "🇪🇸 Copa del Rey",
    "4334": "🇫🇷 Ligue 1",
    "4484": "🇫🇷 Coupe de France",
    "4337": "🇳🇱 Eredivisie",
    "4344": "🇵🇹 Liga Portugal",
    "4339": "🇹🇷 Süper Lig",
    "4338": "🇧🇪 Jupiler Pro League",
    "4330": "🇬🇧 Schottland Premiership",
    "4480": "🇪🇺 Champions League",
    "4481_el": "🇪🇺 Europa League",
}

OFFENSIVE_POS = ("FORWARD", "STRIKER", "ATTACKER", "MIDFIELDER", "WINGER", "F", "FW", "ST", "CF", "LW", "RW", "AM", "CAM", "M", "MF")


def _num(v):
    try:
        return float(str(v).replace("%", "").strip())
    except Exception:
        return 0.0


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

    if mins_to_ko < -5 or mins_to_ko > 7200:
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
        players = _fetch_tsdb_players(tid)
        for p in players:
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
            pos_bonus = 20 if is_st else 10
            fav_bonus = 8 if is_home else 0
            lineup_bonus = 12 if is_starter else 0
            raw_score = 48 + pos_bonus + fav_bonus + lineup_bonus
            score = min(int(round(raw_score)), 96)
            quote = _estimate_scorer_quote(score, pos_raw, is_home)
            short_pos = "ST" if is_st else "OM"
            form_txt = f"Pos: {pos_raw or short_pos} • {'Heimteam' if is_home else 'Auswärts'}"

            candidates.append({
                "eid": eid,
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
                "form": form_txt,
                "is_fav": is_home,
            })

    return candidates


def scan_all_scorers():
    seen, all_evs = set(), []
    errors = []

    def _fetch_league_next(lid):
        if "_" in lid:
            return ()
        url = f"{TSDB_BASE}/eventsnextleague.php?id={lid}"
        try:
            r = requests.get(url, timeout=8)
            if r.status_code != 200:
                errors.append(f"{lid}:HTTP {r.status_code}")
                return ()
            return r.json().get("events") or ()
        except Exception as exc:
            errors.append(f"{lid}:{type(exc).__name__}")
            return ()

    with ThreadPoolExecutor(max_workers=6) as ex:
        for batch in ex.map(_fetch_league_next, tuple(TSDB_LEAGUES.keys())):
            for ev in batch:
                eid = str(ev.get("idEvent") or "")
                if eid and eid not in seen:
                    seen.add(eid)
                    all_evs.append(ev)

    results = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for batch in ex.map(_analyze_tsdb_event, all_evs):
            results.extend(batch)

    results.sort(key=lambda x: (x["startelf"], x["score"]), reverse=True)
    if not all_evs and errors:
        st.warning(f"API-Diagnose: {', '.join(errors[:3])}")
    return results, len(all_evs)

    results = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for batch in ex.map(_analyze_tsdb_event, all_evs):
            results.extend(batch)

    results.sort(key=lambda x: (x["startelf"], x["score"]), reverse=True)
    return results, len(all_evs)


def check_scorer_result(lc, eid, player_name):
    try:
        r = requests.get(f"{TSDB_BASE}/lookupevent.php?id={eid}", timeout=6)
        if r.status_code != 200:
            return "open", ""
        evs = r.json().get("events") or []
        if not evs:
            return "open", ""
        ev = evs[0]
    except Exception:
        return "open", ""

    hs = ev.get("intHomeScore")
    as_ = ev.get("intAwayScore")
    score_txt = f"{hs}:{as_}" if (hs is not None and as_ is not None) else ""
    status = str(ev.get("strStatus") or "").upper()
    goals_txt = f"{ev.get('strHomeGoalDetails') or ''} {ev.get('strAwayGoalDetails') or ''}".lower()

    target = player_name.strip().lower()
    last_name = target.split()[-1] if target else ""
    if goals_txt.strip() and (target in goals_txt or (len(last_name) >= 4 and last_name in goals_txt)):
        return "hit", score_txt

    if status in ("FT", "AET", "PEN"):
        return "miss", score_txt
    return "open", score_txt
