import base64
import csv
import io
import json
import requests
import streamlit as st

# ⬇️ HIER DEINEN GITHUB-BENUTZERNAMEN UND DEINEN REPOSITORY-NAMEN EINTRAGEN:
GITHUB_USER = "Nedzo1978"
GITHUB_REPO = "HIER_DEIN_REPO_NAME"

REPO_BASE = ".".join(("https://api", "github", "com")) + f"/repos/{GITHUB_USER}/{GITHUB_REPO}/contents"
ARCHIVE_URL = f"{REPO_BASE}/torschuetzen_archiv.csv"
BANKROLL_URL = f"{REPO_BASE}/bankroll.json"
SETTINGS_URL = f"{REPO_BASE}/settings.json"

CSV_COLS = (
    "Datum", "Anpfiff", "Profil", "Liga", "Spiel", "Spieler",
    "Position", "Score", "Form", "Quote", "Status", "Ergebnis"
)


def _gh_headers():
    try:
        tok = st.secrets.get("GH_TOKEN", "").strip()
    except Exception:
        tok = ""
    if not tok:
        return None
    return {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}


def load_bankroll(default_val=40.0):
    hdr = _gh_headers()
    if not hdr:
        return default_val
    try:
        r = requests.get(BANKROLL_URL, headers=hdr, timeout=6)
        if r.status_code == 200:
            raw = base64.b64decode(r.json()["content"]).decode("utf-8")
            return float(json.loads(raw).get("bankroll", default_val))
    except Exception:
        pass
    return default_val


def save_bankroll(val):
    hdr = _gh_headers()
    if not hdr:
        return
    try:
        r = requests.get(BANKROLL_URL, headers=hdr, timeout=6)
        sha = r.json().get("sha") if r.status_code == 200 else None
        payload = {
            "message": f"Bankroll Update: {val:.2f} EUR",
            "content": base64.b64encode(json.dumps({"bankroll": round(float(val), 2)}).encode("utf-8")).decode("ascii"),
        }
        if sha:
            payload["sha"] = sha
        requests.put(BANKROLL_URL, headers=hdr, json=payload, timeout=8)
    except Exception:
        pass


def load_settings(default_cfg):
    hdr = _gh_headers()
    if not hdr:
        return dict(default_cfg)
    try:
        r = requests.get(SETTINGS_URL, headers=hdr, timeout=6)
        if r.status_code == 200:
            raw = base64.b64decode(r.json()["content"]).decode("utf-8")
            merged = dict(default_cfg)
            merged.update(json.loads(raw))
            return merged
    except Exception:
        pass
    return dict(default_cfg)


def save_settings(cfg):
    hdr = _gh_headers()
    if not hdr:
        return
    try:
        r = requests.get(SETTINGS_URL, headers=hdr, timeout=6)
        sha = r.json().get("sha") if r.status_code == 200 else None
        payload = {
            "message": "Settings Update",
            "content": base64.b64encode(json.dumps(cfg, ensure_ascii=False).encode("utf-8")).decode("ascii"),
        }
        if sha:
            payload["sha"] = sha
        requests.put(SETTINGS_URL, headers=hdr, json=payload, timeout=8)
    except Exception:
        pass


def load_archive_rows():
    hdr = _gh_headers()
    if not hdr:
        return []
    try:
        r = requests.get(ARCHIVE_URL, headers=hdr, timeout=6)
        if r.status_code != 200:
            return []
        raw = base64.b64decode(r.json()["content"]).decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(raw))
        rows = []
        for idx, row in enumerate(reader):
            clean = {c: row.get(c, "") for c in CSV_COLS}
            clean["_key"] = f"arch_{idx}_{clean['Datum']}_{clean['Spieler']}"
            clean["_locked"] = "⏳" not in clean.get("Ergebnis", "")
            clean["_archived"] = True
            rows.append(clean)
        return list(reversed(rows))
    except Exception:
        return []
