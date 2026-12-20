"""Konstanten fuer die araApp-Integration."""

from datetime import timedelta

DOMAIN = "ara_app"
MANUFACTURER = "arasys"

REALM_URL = "https://login.ara-services.eu/auth/realms/tenant/protocol/openid-connect"
CLIENT_ID = "ara-app-web"
REDIRECT_URI = (
    "https://ara-app.de/assets/packages/authentication_repository/assets/"
    "authentication_callback.html"
)
AUTH_API = "https://ewsauthws.ara-prod.eu/v1/ewsauth"
REALESTATE_API = "https://ewsrealestatews.ara-prod.eu/v2/ewsrealestate"
ENERGY_API = "https://energyefficiencyws.ara-prod.eu/v2/energyefficiency"

CONF_REFRESH_TOKEN = "refresh_token"
CONF_TENANT_UNIT_ID = "tenant_unit_id"
CONF_REAL_ESTATE_ID = "real_estate_id"
CONF_AREA = "area"

UPDATE_INTERVAL = timedelta(hours=6)

COST_TYPES = {
    "HEATING": "heating",
    "WARMWATER": "warmwater",
    "COLDWATER": "coldwater",
}
