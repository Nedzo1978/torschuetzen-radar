from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from zoneinfo import ZoneInfo
import requests
import streamlit as st

BASE_URL = "https://espn.com"
HEADERS = {}

LEAGUES = {
    "ger.1": "🇩🇪 Bundesliga",
    "ger.2": "🇩🇪 2. Bundesliga",
    "ger.dfb_pokal": "🇩🇪 DFB-Pokal",
    "aut.1": "🇦🇹 Österreich Bundesliga",
    "sui.1": "🇨🇭 Schweiz Super League",
    "eng.1": "🇬🇧 Premier League",
    "eng.2": "🇬🇧 Championship",
    "eng.fa": "🇬🇧 FA Cup",
    "ita.1": "🇮🇹 Serie A",
    "ita.coppa_italia": "🇮🇹 Coppa Italia",
    "esp.1": "🇪🇸 LaLiga",
    "esp.copa_del_rey": "🇪🇸 Copa del Rey",
    "fra.1": "🇫🇷 Ligue 1",
    "fra.coupe_de_france": "🇫🇷 Coupe de France",
    "ned.1": "🇳🇱 Eredivisie",
    "por.1": "🇵🇹 Liga Portugal",
    "tur.1": "🇹🇷 Süper Lig",
    "bel.1": "🇧🇪 Jupiler Pro League",
    "sco.1": "🇬🇧 Schottland Premiership",
    "uefa.champions": "🇪🇺 Champions League",
    "uefa.europa": "🇪🇺 Europa League",
    "uefa.europa.conf": "🇪🇺 Conference League",
    "all": "🌍 International",
}

OFFENSIVE_POS = ("F", "FW", "ST", "CF", "LW", "RW", "AM", "CAM", "M", "MF")


def _get_secret(key):
    val = os.environ.get(key, "").strip()
    if val:
        return val
    try:
        return str(st.secrets.get(key, "")).strip()
    except Exception:
        return ""


def _num(v):
    try:
        return float(str(v).replace("%", "").strip())
    except Exception:
        return 0.0


def _parse_stat_map(athlete_entry):
    out = {}
    for st_item in athlete_entry.get("stats", ()):
        if isinstance(st_item, dict):
            k = st_item.get("name") or st_item.get("abbreviation", "")
            out[k] = _num(st_item.get("value", st_item.get("displayValue", 0)))
    return out


def _estimate_scorer_quote(score, pos_abbr, is_fav):
    base_prob = 0.24 + (max(score - 60, 0) * 0.0085)
    if pos_abbr in ("F", "FW", "ST", "CF"):
        base_prob += 0.05
    if is_fav:
        base_prob += 0.04
    base_prob = max(0.20, min(base_prob, 0.62))
    raw_q = 1.0 / (base_prob * 1.07)
    return max(1.55, min(round(raw_q, 2), 4.50))


def _fetch_team_squad(lc, team_id):
    if not team_id:
        return []
    try:
        data = requests.get(f"{BASE_URL}/{lc}/teams/{team_id}/roster", headers=HEADERS, timeout=6).json()
        athletes = data.get("athletes", ())
        entries = []
        for ath in athletes:
            if isinstance(ath, dict) and "items" in ath:
                for sub in ath.get("items", ()):
                    entries.append({"athlete": sub, "starter": False, "position": sub.get("position", {}), "stats": []})
            elif isinstance(ath, dict):
                entries.append({"athlete": ath, "starter": False, "position": ath.get("position", {}), "stats": []})
        return entries
    except Exception:
        return []
def _analyze_upcoming_event(ev):
    comp = next(iter(ev.get("competitions", ())), {})
    status_obj = ev.get("status", {}).get("type", {})
    if status_obj.get("state", "") != "pre":
        return []

    dt_raw = ev.get("date", "")
    try:
        dt_utc = datetime.fromisoformat(dt_raw.replace("Z", "+00:00"))
        dt_de = dt_utc.astimezone(ZoneInfo("Europe/Berlin"))
        now_de = datetime.now(ZoneInfo("Europe/Berlin"))
        mins_to_ko = int((dt_de - now_de).total_seconds() // 60)
        anpfiff_str = dt_de.strftime("%d.%m. %H:%M")
        datum_str = dt_de.strftime("%Y-%m-%d")
    except Exception:
        mins_to_ko = 999
        anpfiff_str = "--:--"
        datum_str = datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d")

    if mins_to_ko < -5 or mins_to_ko > 7200:
        return []

    cs = tuple(comp.get("competitors", ()))
    if len(cs) < 2:
        return []
    ch, ca = cs[0], cs[-1]
    heim = ch.get("team", {}).get("displayName", "Heim")
    gast = ca.get("team", {}).get("displayName", "Gast")
    lc = ev.get("_liga_code", "all")
    ln = ev.get("_liga_name", "International")

    odds_list = comp.get("odds", ())
    fav_home = True
    if odds_list and isinstance(odds_list[0], dict):
        det = str(odds_list[0].get("details", ""))
        fav_home = ch.get("team", {}).get("abbreviation", "###") in det

    try:
        summ = requests.get(f"{BASE_URL}/{lc}/summary?event={ev['id']}", headers=HEADERS, timeout=6).json()
    except Exception:
        summ = {}

    rosters = summ.get("rosters", ())
    if not rosters:
        rosters = (
            {"roster": _fetch_team_squad(lc, ch.get("team", {}).get("id", ""))},
            {"roster": _fetch_team_squad(lc, ca.get("team", {}).get("id", ""))},
        )

    candidates = []
    for idx, team_roster in enumerate(rosters[:2]):
        is_home = idx == 0
        team_name = heim if is_home else gast
        opp_name = gast if is_home else heim
        is_fav = fav_home if is_home else (not fav_home)
        entries = team_roster.get("roster", ())
        has_confirmed_lineup = any(bool(p.get("starter")) for p in entries)

        for p in entries:
            starter = bool(p.get("starter"))
            if has_confirmed_lineup and not starter:
                continue
            ath = p.get("athlete", {})
            pid = str(ath.get("id", ""))
            pname = ath.get("displayName") or ath.get("fullName") or ""
            if not pid or not pname:
                continue
            pos_abbr = str(p.get("position", {}).get("abbreviation", "")).upper()
            if pos_abbr and pos_abbr not in OFFENSIVE_POS:
                continue

            smap = _parse_stat_map(p)
            goals = smap.get("totalGoals", smap.get("goals", 0))
            sot = smap.get("shotsOnTarget", 0)
            shots = smap.get("totalShots", 0)
            assists = smap.get("goalAssists", smap.get("assists", 0))
            apps = max(smap.get("appearances", 1), 1)

            g_per_game = goals / apps
            sot_per_game = sot / apps
            pos_bonus = 18 if pos_abbr in ("F", "FW", "ST", "CF") else (10 if pos_abbr in ("LW", "RW", "AM", "CAM") else 2)
            fav_bonus = 10 if is_fav else 0
            lineup_bonus = 12 if starter else 0

            raw_score = (
                42
                + min(g_per_game * 45, 28)
                + min(sot_per_game * 14, 16)
                + min((shots / apps) * 4, 8)
                + min((assists / apps) * 10, 6)
                + pos_bonus
                + fav_bonus
                + lineup_bonus
            )
            score = min(int(round(raw_score)), 99)
            quote = _estimate_scorer_quote(score, pos_abbr, is_fav)
            form_txt = f"⚽ {int(goals)}T • 🎯 {int(sot)} Sch. aufs Tor" if (goals > 0 or sot > 0) else f"Pos: {pos_abbr or 'OFF'} • {'Favorit' if is_fav else 'Auswärts/Außenseiter'}"

            candidates.append({
                "eid": str(ev["id"]),
                "pid": pid,
                "lc": lc,
                "ln": ln,
                "datum": datum_str,
                "anpfiff": anpfiff_str,
                "mins_to_ko": mins_to_ko,
                "spiel": f"{heim} vs. {gast}",
                "team": team_name,
                "gegner": opp_name,
                "spieler": pname,
                "pos": pos_abbr or "OFF",
                "startelf": starter,
                "lineup_ready": has_confirmed_lineup,
                "score": score,
                "quote": quote,
                "form": form_txt,
                "is_fav": is_fav,
            })

    return candidates


def scan_all_scorers():
    seen, all_evs = set(), []
    errors = []
    now_de = datetime.now(ZoneInfo("Europe/Berlin"))
    from datetime import timedelta
    days = tuple((now_de + timedelta(days=d)).strftime("%Y%m%d") for d in range(4))

    for d_str in days:
        url = f"{BASE_URL}/all/scoreboard?dates={d_str}"
        try:
            r = requests.get(url, timeout=8)
            if r.status_code != 200:
                errors.append(f"{d_str}:HTTP {r.status_code}")
                continue
            for ev in r.json().get("events", ()):
                nm = ev.get("name", "")
                if any(x in nm for x in ("U17", "U18", "U19", "U20", "U21", "U23", "Women")):
                    continue
                slug = ev.get("league", {}).get("slug", "all")
                if slug not in LEAGUES and slug != "all":
                    continue
                if ev["id"] not in seen:
                    seen.add(ev["id"])
                    ev["_liga_code"] = slug
                    ev["_liga_name"] = LEAGUES.get(slug) or ev.get("league", {}).get("name") or slug
                    all_evs.append(ev)
        except Exception as exc:
            errors.append(f"{d_str}:{type(exc).__name__}")

    results = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for batch in ex.map(_analyze_upcoming_event, all_evs):
            results.extend(batch)

    results.sort(key=lambda x: (x["startelf"], x["score"]), reverse=True)
    if not all_evs and errors:
        st.warning(f"API-Diagnose: {', '.join(errors[:3])}")
    return results, len(all_evs)

    with ThreadPoolExecutor(max_workers=10) as ex:
        for board in ex.map(_safe_board, tuple(LEAGUES.keys())):
            for ev in board:
                nm = ev.get("name", "")
                if any(x in nm for x in ("U17", "U18", "U19", "U20", "U21", "U23", "Women")):
                    continue
                if ev["id"] not in seen:
                    seen.add(ev["id"])
                    all_evs.append(ev)

    results = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        for batch in ex.map(_analyze_upcoming_event, all_evs):
            results.extend(batch)

    results.sort(key=lambda x: (x["startelf"], x["score"]), reverse=True)
    if not all_evs and errors:
        st.warning(f"API-Diagnose: {', '.join(errors[:3])}")
    return results, len(all_evs)


def check_scorer_result(lc, eid, player_name):
    try:
        summ = requests.get(f"{BASE_URL}/{lc or 'all'}/summary?event={eid}", headers=HEADERS, timeout=6).json()
    except Exception:
        return "open", ""

    comp = next(iter(summ.get("header", {}).get("competitions", ())), {})
    st_obj = comp.get("status", {}).get("type", {})
    state = st_obj.get("state", "")
    cs = tuple(comp.get("competitors", ()))
    score_txt = f"{cs[0].get('score', '0')}:{cs[-1].get('score', '0')}" if len(cs) >= 2 else ""

    target = player_name.strip().lower()
    last_name = target.split()[-1] if target else ""

    for kev in summ.get("keyEvents", ()):
        ktype = str(kev.get("type", {}).get("text", "")).lower()
        ktext = str(kev.get("text", "")).lower()
        if "goal" in ktype and "own" not in ktype:
            if target in ktext or (len(last_name) >= 4 and last_name in ktext):
                return "hit", score_txt
            for part in kev.get("participants", ()):
                aname = str(part.get("athlete", {}).get("displayName", "")).lower()
                if target == aname or (len(last_name) >= 4 and last_name in aname):
                    return "hit", score_txt

    if state == "post":
        return "miss", score_txt
    return "open", score_txt
