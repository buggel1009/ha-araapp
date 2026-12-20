"""Client fuer die (inoffizielle) araApp-Schnittstelle von arasys.

Die Web-App meldet sich per Keycloak (Authorization Code + PKCE) an. Passwort- und
Geraete-Code-Login sind fuer den Client gesperrt, deshalb wird die Anmeldeseite wie
in einem Browser ausgefuellt. Danach genuegt das Offline-Refresh-Token.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import date
import hashlib
import html
import json
import logging
import re
import secrets
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

from .const import (
    AUTH_API,
    CLIENT_ID,
    COST_TYPES,
    ENERGY_API,
    REALESTATE_API,
    REALM_URL,
    REDIRECT_URI,
)

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=45)
USER_AGENT = "Mozilla/5.0 (Home Assistant; ara_app)"


class AraError(Exception):
    """Allgemeiner Fehler."""


class AraAuthError(AraError):
    """Anmeldung fehlgeschlagen (Zugangsdaten falsch oder Login geaendert)."""


class AraApiError(AraError):
    """Schnittstelle nicht erreichbar oder unerwartete Antwort."""


@dataclass
class TenantUnit:
    """Eine Nutzeinheit (Wohnung)."""

    tenant_unit_id: str
    real_estate_id: str
    area: int
    label: str


def _jwt_claims(token: str) -> dict[str, Any]:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError) as err:
        raise AraAuthError("Ungueltiges Token") from err


def _month_back(today: date, back: int) -> date:
    year, month = today.year, today.month - back
    while month <= 0:
        year, month = year - 1, month + 12
    return date(year, month, 1)


# Umrechnung der Zaehlereinheiten in HA-Einheiten
_UNIT_FACTORS: dict[str, tuple[float, str]] = {
    "MWH": (1000.0, "kWh"),
    "KWH": (1.0, "kWh"),
    "GJ": (277.7778, "kWh"),
    "CBM": (1.0, "m³"),
}


def parse_consumption(data: list[dict[str, Any]], month: date) -> dict[str, Any]:
    """Wandelt die calculate-eed-Antwort in ein flaches Dict um."""
    result: dict[str, Any] = {
        "month": month.strftime("%Y-%m"),
        "month_start": month.isoformat(),
        "reading_date": None,
    }
    for item in data:
        key = COST_TYPES.get(item.get("costType", ""))
        if not key:
            continue
        current = item.get("currentConsumptionPeriod") or {}
        devices = current.get("deviceConsumptions") or []
        entry: dict[str, Any] = {
            "meter": None,
            "meter_unit": None,
            "month": current.get("totalConsumption"),
            "month_kwh": current.get("totalConsumptionAsKwh"),
            "average_kwh": item.get("averageConsumption"),
            "devices": [d.get("deviceNumber") for d in devices],
        }
        if devices:
            unit = devices[0].get("unit")
            factor = _UNIT_FACTORS.get(unit or "")
            if factor and all(d.get("unit") == unit for d in devices):
                total = sum(float(d.get("periodEndValue") or 0) for d in devices)
                entry["meter"] = round(total * factor[0], 3)
                entry["meter_unit"] = factor[1]
            entry["raw_unit"] = unit
            for dev in devices:
                readings = (dev.get("energyBaseCalculation") or {}).get(
                    "infoReadingValues"
                ) or []
                for reading in readings:
                    rdate = reading.get("readingDate")
                    if rdate and (
                        result["reading_date"] is None or rdate > result["reading_date"]
                    ):
                        result["reading_date"] = rdate
        last_year = item.get("lastYearConsumptionPeriod") or {}
        entry["last_year_month"] = last_year.get("totalConsumption")
        entry["last_year_month_kwh"] = last_year.get("totalConsumptionAsKwh")
        last_month = item.get("lastMonthConsumptionPeriod") or {}
        entry["previous_month"] = last_month.get("totalConsumption")
        entry["previous_month_kwh"] = last_month.get("totalConsumptionAsKwh")
        result[key] = entry
    return result


class AraApi:
    """Zugriff auf die araApp-Daten."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        refresh_token: str | None = None,
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self.refresh_token = refresh_token
        self._access_token: str | None = None
        self.user_id: str | None = None

    # ------------------------------------------------------------------ Login
    async def _token_request(self, data: dict[str, str]) -> dict[str, Any] | None:
        async with self._session.post(
            f"{REALM_URL}/token", data=data, timeout=TIMEOUT
        ) as resp:
            if resp.status != 200:
                _LOGGER.debug("Token-Anfrage %s: %s", data["grant_type"], resp.status)
                return None
            return await resp.json()

    def _store_tokens(self, tokens: dict[str, Any]) -> None:
        self._access_token = tokens["access_token"]
        self.refresh_token = tokens.get("refresh_token", self.refresh_token)
        self.user_id = _jwt_claims(self._access_token).get("sub")

    async def _async_refresh(self) -> bool:
        if not self.refresh_token:
            return False
        tokens = await self._token_request(
            {
                "grant_type": "refresh_token",
                "client_id": CLIENT_ID,
                "refresh_token": self.refresh_token,
            }
        )
        if not tokens:
            return False
        self._store_tokens(tokens)
        return True

    async def _async_login(self) -> None:
        """Browser-Login nachbauen (Authorization Code + PKCE)."""
        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        # Eigene Sitzung mit eigenem Cookie-Speicher fuer die Keycloak-Anmeldung
        async with aiohttp.ClientSession(
            cookie_jar=aiohttp.CookieJar(), headers={"User-Agent": USER_AGENT}
        ) as login_session:
            async with login_session.get(
                f"{REALM_URL}/auth",
                params={
                    "client_id": CLIENT_ID,
                    "response_type": "code",
                    "scope": "openid offline_access",
                    "redirect_uri": REDIRECT_URI,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "state": secrets.token_urlsafe(16),
                },
                timeout=TIMEOUT,
            ) as resp:
                if resp.status != 200:
                    raise AraApiError(f"Anmeldeseite nicht erreichbar ({resp.status})")
                page = await resp.text()
            match = re.search(
                r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page
            ) or re.search(r'action="([^"]+login-actions/authenticate[^"]*)"', page)
            if not match:
                raise AraApiError("Anmeldeformular nicht gefunden")
            async with login_session.post(
                html.unescape(match.group(1)),
                data={
                    "username": self._username,
                    "password": self._password,
                    "credentialId": "",
                },
                allow_redirects=False,
                timeout=TIMEOUT,
            ) as resp:
                location = resp.headers.get("Location", "")
                status = resp.status
        if status not in (302, 303) or not location.startswith(REDIRECT_URI):
            raise AraAuthError("Anmeldung fehlgeschlagen")
        query = parse_qs(urlparse(location).query)
        if "code" not in query:
            raise AraAuthError(f"Anmeldung abgelehnt: {query.get('error', ['?'])[0]}")
        tokens = await self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": CLIENT_ID,
                "code": query["code"][0],
                "redirect_uri": REDIRECT_URI,
                "code_verifier": verifier,
            }
        )
        if not tokens:
            raise AraAuthError("Token-Tausch fehlgeschlagen")
        self._store_tokens(tokens)

    async def async_authenticate(self, force_login: bool = False) -> None:
        """Gueltiges Access-Token holen: erst Refresh, sonst neu anmelden."""
        try:
            if not force_login and await self._async_refresh():
                return
            await self._async_login()
        except aiohttp.ClientError as err:
            raise AraApiError(f"Verbindungsfehler: {err}") from err

    # -------------------------------------------------------------- Anfragen
    async def _request(
        self, method: str, url: str, area: int, json_body: Any = None
    ) -> Any:
        if not self._access_token:
            await self.async_authenticate()
        for attempt in (1, 2):
            try:
                async with self._session.request(
                    method,
                    url,
                    json=json_body,
                    headers={
                        "Authorization": f"Bearer {self._access_token}",
                        "area": str(area),
                    },
                    timeout=TIMEOUT,
                ) as resp:
                    if resp.status == 401 and attempt == 1:
                        await self.async_authenticate()
                        continue
                    if resp.status != 200:
                        raise AraApiError(f"{url.split('.eu')[-1]}: HTTP {resp.status}")
                    return await resp.json()
            except aiohttp.ClientError as err:
                raise AraApiError(f"Verbindungsfehler: {err}") from err
        raise AraApiError("Nicht autorisiert")

    async def async_get_tenant_units(self) -> list[TenantUnit]:
        """Alle freigeschalteten Wohnungen des Kontos."""
        if not self.user_id:
            await self.async_authenticate()
        perms = await self._request(
            "GET", f"{AUTH_API}/user-id/{self.user_id}/group-permissions", -1
        )
        units: list[TenantUnit] = []
        seen: set[str] = set()
        for perm in perms or []:
            tu_id = perm.get("tenantUnitId")
            if not tu_id or not perm.get("active", True) or tu_id in seen:
                continue
            seen.add(tu_id)
            area = int(perm.get("area", 0))
            estate = await self._request(
                "GET", f"{REALESTATE_API}/realestate/tenantunit/{tu_id}", area
            )
            label = tu_id[:8]
            streets = ((estate.get("address") or {}).get("streets")) or []
            if streets:
                street = streets[0]
                label = f"{street.get('streetName', '')} {street.get('houseNumber', '')}".strip()
            units.append(TenantUnit(tu_id, estate["id"], area, label))
        return units

    async def async_get_month(
        self, real_estate_id: str, tenant_unit_id: str, area: int, month: date
    ) -> list[dict[str, Any]] | None:
        data = await self._request(
            "POST",
            f"{ENERGY_API}/real-estate/{real_estate_id}/tenant-unit-id/{tenant_unit_id}/calculate-eed",
            area,
            {"readingDate": month.isoformat()},
        )
        return data if isinstance(data, list) and data else None

    async def async_get_latest(
        self, real_estate_id: str, tenant_unit_id: str, area: int, today: date
    ) -> dict[str, Any]:
        """Neuesten Monat mit vollstaendigen Zaehlerstaenden holen."""
        for back in range(4):
            month = _month_back(today, back)
            try:
                data = await self.async_get_month(
                    real_estate_id, tenant_unit_id, area, month
                )
            except AraApiError as err:
                _LOGGER.debug("Monat %s nicht verfuegbar: %s", month, err)
                continue
            if not data:
                continue
            parsed = parse_consumption(data, month)
            meters = [
                parsed[k]["meter"]
                for k in COST_TYPES.values()
                if k in parsed and parsed[k]["meter"] is not None
            ]
            if meters and all(m > 0 for m in meters):
                return parsed
        raise AraApiError("Keine Verbrauchsdaten fuer die letzten Monate gefunden")
