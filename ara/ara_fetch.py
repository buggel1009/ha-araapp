#!/usr/bin/env python3
"""Liest die Zaehlerstaende (Heizung, Warmwasser, Kaltwasser) aus der araApp (arasys)
und gibt sie als JSON aus - fuer einen command_line-Sensor in Home Assistant.

Konfiguration: ara_config.json im selben Ordner (siehe ara_config.example.json).
Test von Hand:  python ara_fetch.py --test   (fragt das Passwort ab, wenn keins in der Config steht)
"""
import base64
import datetime as dt
import getpass
import hashlib
import html
import json
import os
import re
import secrets
import sys
import urllib.parse

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(HERE, "ara_config.json")
TOKEN_FILE = os.path.join(HERE, ".ara_token.json")

REALM = "https://login.ara-services.eu/auth/realms/tenant/protocol/openid-connect"
CLIENT_ID = "ara-app-web"
REDIRECT_URI = "https://ara-app.de/assets/packages/authentication_repository/assets/authentication_callback.html"
API = "https://energyefficiencyws.ara-prod.eu/v2/energyefficiency"
UA = "Mozilla/5.0 (HomeAssistant ara_fetch)"
TIMEOUT = 30


class AraError(Exception):
    pass


def load_config():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)


def save_token(tok):
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        json.dump({"refresh_token": tok.get("refresh_token")}, f)
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass


def load_refresh_token():
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            return json.load(f).get("refresh_token")
    except (OSError, ValueError):
        return None


def refresh(rt):
    r = requests.post(f"{REALM}/token", data={
        "grant_type": "refresh_token", "client_id": CLIENT_ID, "refresh_token": rt,
    }, timeout=TIMEOUT)
    if r.status_code != 200:
        return None
    return r.json()


def login(username, password):
    """Browser-Login nachbauen: Authorization Code + PKCE ueber die Keycloak-Anmeldeseite."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    s = requests.Session()
    s.headers["User-Agent"] = UA
    r = s.get(f"{REALM}/auth", params={
        "client_id": CLIENT_ID, "response_type": "code", "scope": "openid offline_access",
        "redirect_uri": REDIRECT_URI, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": secrets.token_urlsafe(16),
    }, timeout=TIMEOUT)
    r.raise_for_status()
    m = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', r.text) or \
        re.search(r'action="([^"]+login-actions/authenticate[^"]*)"', r.text)
    if not m:
        raise AraError("Anmeldeformular nicht gefunden (Seite von ara geaendert?)")
    action = html.unescape(m.group(1))
    r = s.post(action, data={"username": username, "password": password, "credentialId": ""},
               allow_redirects=False, timeout=TIMEOUT)
    loc = r.headers.get("Location", "")
    if r.status_code not in (302, 303) or not loc.startswith(REDIRECT_URI):
        err = re.search(r'class="[^"]*(?:kc-feedback-text|alert)[^"]*"[^>]*>\s*([^<]+)', r.text or "")
        raise AraError("Anmeldung fehlgeschlagen" + (f": {err.group(1).strip()}" if err else
                       " (falsche Zugangsdaten oder zusaetzlicher Bestaetigungsschritt)"))
    q = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query)
    if "code" not in q:
        raise AraError(f"Kein Code in der Weiterleitung: {q.get('error', ['?'])[0]}")
    r = requests.post(f"{REALM}/token", data={
        "grant_type": "authorization_code", "client_id": CLIENT_ID, "code": q["code"][0],
        "redirect_uri": REDIRECT_URI, "code_verifier": verifier,
    }, timeout=TIMEOUT)
    if r.status_code != 200:
        raise AraError(f"Token-Tausch fehlgeschlagen: {r.text[:200]}")
    return r.json()


def get_access_token(cfg):
    rt = load_refresh_token()
    tok = refresh(rt) if rt else None
    if not tok:
        tok = login(cfg["username"], cfg["password"])
    save_token(tok)
    return tok["access_token"]


def fetch_month(token, cfg, month_start):
    url = f"{API}/real-estate/{cfg['real_estate_id']}/tenant-unit-id/{cfg['tenant_unit_id']}/calculate-eed"
    r = requests.post(url, json={"readingDate": month_start.isoformat()}, headers={
        "Authorization": f"Bearer {token}", "area": str(cfg.get("area", 50)),
    }, timeout=TIMEOUT)
    if r.status_code != 200:
        return None
    data = r.json()
    return data if isinstance(data, list) and data else None


def first_of_month(d, back):
    y, m = d.year, d.month - back
    while m <= 0:
        y, m = y - 1, m + 12
    return dt.date(y, m, 1)


def parse(data, month_start):
    out = {"month": month_start.strftime("%Y-%m")}
    keys = {"HEATING": "heating", "WARMWATER": "warmwater", "COLDWATER": "coldwater"}
    for item in data:
        key = keys.get(item.get("costType"))
        if not key:
            continue
        period = item.get("currentConsumptionPeriod") or {}
        devices = period.get("deviceConsumptions") or []
        if not devices:
            continue
        unit = devices[0].get("unit")
        total = sum(float(d.get("periodEndValue") or 0) for d in devices)
        if key == "heating" and unit == "MWH":
            total, unit = total * 1000, "KWH"
        out[f"{key}_meter"] = round(total, 3)
        out[f"{key}_unit"] = unit
        out[f"{key}_month_consumption"] = period.get("totalConsumption")
        out[f"{key}_month_kwh"] = period.get("totalConsumptionAsKwh")
        if item.get("averageConsumption") is not None:
            out[f"{key}_average_kwh"] = item["averageConsumption"]
        dates = [r.get("readingDate") for d in devices
                 for r in ((d.get("energyBaseCalculation") or {}).get("infoReadingValues") or [])]
        if dates:
            out["reading_date"] = max(dates)
        out[f"{key}_devices"] = [d.get("deviceNumber") for d in devices]
    return out


def main():
    cfg = load_config()
    if "--test" in sys.argv and not cfg.get("password"):
        cfg["password"] = getpass.getpass("araApp-Passwort: ")
    token = get_access_token(cfg)
    today = dt.date.today()
    # Neuester Monat zuerst; der laufende Monat ist meist noch nicht abgerechnet.
    for back in (0, 1, 2):
        ms = first_of_month(today, back)
        data = fetch_month(token, cfg, ms)
        if data:
            res = parse(data, ms)
            meters = [v for k, v in res.items() if k.endswith("_meter")]
            if meters and all(v > 0 for v in meters):
                print(json.dumps(res, ensure_ascii=False))
                return 0
    raise AraError("Keine Verbrauchsdaten fuer die letzten Monate gefunden")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        sys.exit(1)
