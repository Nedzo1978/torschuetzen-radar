import base64
from datetime import datetime
import json
import os
from zoneinfo import ZoneInfo
import requests
from scorer_engine import check_scorer_result, scan_all_scorers

GH_TOKEN = os.environ.get("GH_TOKEN", "").strip()
TG_TOKEN = os.environ.get("TG_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()

# ⬇️ HIER DEINEN GITHUB-BENUTZERNAMEN UND DEINEN REPOSITORY-NAMEN EINTRAGEN:
GITHUB_USER = "Nedzo1978"
GITHUB_REPO = "HIER_DEIN_REPO_NAME"

REPO_BASE = f"https://github.com{GITHUB_USER}/{GITHUB_REPO}/contents"
STATE_URL = f"{REPO_BASE}/worker_state.json"
SETTINGS_URL = f"{REPO_BASE}/settings.json"
ARCHIVE_URL = f"{REPO_BASE}/torschuetzen_archiv.csv"

CSV_COLS = (
    "Datum", "Anpfiff", "Profil", "Liga", "Spiel", "Spieler",
    "Position", "Score", "Form", "Quote", "Status", "Ergebnis"
)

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


def gh_headers():
    return {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"}


def gh_get_json(url, fallback):
    if not GH_TOKEN:
        return fallback, None
    try:
        r = requests.get(url, headers=gh_headers(), timeout=8)
        if r.status_code == 200:
            data = r.json()
            raw = base64.b64decode(data["content"]).decode("utf-8")
            return json.loads(raw), data.get("sha")
    except Exception:
        pass
    return fallback, None


def gh_put_json(url, obj, sha, msg):
    if not GH_TOKEN:
        return
    payload = {
        "message": msg,
        "content": base64.b64encode(json.dumps(obj, ensure_ascii=False).encode("utf-8")).decode("ascii"),
    }
    if sha:
        payload["sha"] = sha
    try:
        requests.put(url, headers=gh_headers(), json=payload, timeout=10)
    except Exception:
        pass


def send_telegram(msg):
    if TG_TOKEN and TG_CHAT_ID:
        try:
            tg_url = ".".join(("https://api", "telegram", "org")) + f"/bot{TG_TOKEN}/sendMessage"
            requests.post(
                tg_url,
                json={"chat_id": TG_CHAT_ID, "text": msg, "parse_mode": "HTML"},
                timeout=5,
            )
        except Exception:
            pass


def append_archive(rows):
    if not rows or not GH_TOKEN:
        return
    r = requests.get(ARCHIVE_URL, headers=gh_headers(), timeout=8)
    if r.status_code == 200:
        data = r.json()
        raw = base64.b64decode(data["content"]).decode("utf-8-sig")
        sha = data.get("sha")
    else:
        raw, sha = ",".join(CSV_COLS) + "\n", None
    lines = [raw if raw.endswith("\n") else raw + "\n"]
    for item in rows:
        vals = [str(item.get(c, "")).replace(",", " ").replace(";", " ") for c in CSV_COLS]
        lines.append(",".join(vals) + "\n")
    payload = {
        "message": f"Torschützen-Worker: +{len(rows)} Auswertungen",
        "content": base64.b64encode("".join(lines).encode("utf-8")).decode("ascii"),
    }
    if sha:
        payload["sha"] = sha
    requests.put(ARCHIVE_URL, headers=gh_headers(), json=payload, timeout=10)


def run_worker():
    cfg, _ = gh_get_json(SETTINGS_URL, DEFAULT_CFG)
    state_obj, state_sha = gh_get_json(STATE_URL, {})

    active_log = state_obj.setdefault("active_log", [])
    completed = []
    still_open = []

    for row in active_log:
        status_res, score_txt = check_scorer_result(row.get("_lc", "all"), row.get("_eid", ""), row.get("Spieler", ""))
        if status_res == "hit":
            row["Ergebnis"] = f"✅ Treffer ({score_txt})"
            send_telegram(
                f"<blockquote>🟩🟩🟩 <b>TORSCHÜTZE HAT GETROFFEN!</b> 🟩🟩🟩\n🎯 <b>{row['Spieler']}</b> ({row['Spiel']} • {score_txt})\n✅ Pre-Match-Tipp (Quote <b>{row['Quote']}</b>) ist durch!</blockquote>"
            )
            completed.append(row)
        elif status_res == "miss":
            row["Ergebnis"] = f"❌ Daneben ({score_txt})"
            send_telegram(
                f"<blockquote>🟥🟥🟥 <b>KEIN TOR VOM SPIELER</b> 🟥🟥🟥\n🎯 <b>{row['Spieler']}</b> ({row['Spiel']} • {score_txt})\n❌ Leider ohne eigenen Treffer geblieben.</blockquote>"
            )
            completed.append(row)
        else:
            still_open.append(row)

    state_obj["active_log"] = still_open
    if completed:
        append_archive(completed)

    candidates, _ = scan_all_scorers()
    scharf = "Scharf" in cfg.get("profil", "")
    sent_keys = state_obj.setdefault("sent_keys", [])

    for c in candidates:
        startelf_ok = c["startelf"] if cfg.get("nur_startelf", True) else True
        fav_ok = c["is_fav"] if cfg.get("nur_favorit", False) else True
        zeit_ok = 0 <= c["mins_to_ko"] <= int(cfg.get("max_mins_vor_anpfiff", 75))
        if (
            startelf_ok
            and fav_ok
            and zeit_ok
            and (c["score"] >= int(cfg.get("min_score", 76)))
            and (float(cfg.get("min_quote", 1.80)) <= c["quote"] <= float(cfg.get("max_quote", 3.80)))
        ):
            log_key = f"{c['eid']}_{c['pid']}"
            if log_key not in sent_keys:
                sent_keys.append(log_key)
                state_obj["sent_keys"] = sent_keys[-300:]
                state_obj["active_log"].append({
                    "_key": log_key,
                    "_eid": c["eid"],
                    "_lc": c["lc"],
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
                })
                send_telegram(
                    f"<blockquote>🟨🟨🟨 <b>TORSCHÜTZEN-ALARM (24/7)</b> 🟨🟨🟨\n🏆 {c['ln']} • Anpfiff <b>{c['anpfiff']} Uhr</b>\n⚽ <b>{c['spiel']}</b>\n🎯 Spieler: <b>{c['spieler']}</b> ({c['team']})\n✅ Status: <b>{'Startelf bestätigt!' if c['startelf'] else 'Im Kader'}</b>\n🔥 Score: <b>{c['score']}/100</b> | Quote: <b>~{c['quote']:.2f}</b></blockquote>"
                )

    gh_put_json(STATE_URL, state_obj, state_sha, "24/7 Scorer Worker Update")


if __name__ == "__main__":
    run_worker()
