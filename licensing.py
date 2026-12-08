# =============================================================================
# LICENSING — připraveno pro budoucí paywall (Gumroad), zatím VYPNUTO
# =============================================================================
# Celý návrh + postup zapnutí: PAYMENTS.md
#
# Jediná brána pro aplikaci je allow_typing() — dokud je LICENSING_ENABLED
# False, vrací vždy True a nic jiného se neděje (žádná síť, žádné soubory).

import json
import math
import os
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

# ── Konfigurace (doplnit při zapnutí paywallu) ────────────────────────────────

LICENSING_ENABLED  = False   # ← hlavní vypínač paywallu
GUMROAD_PRODUCT_ID = ""      # Gumroad → produkt → "Product ID" (licence musí být zapnuté)
BUY_URL            = "https://TVUJ_OBCHOD.gumroad.com/l/docs-writer"

TRIAL_DAYS         = 7       # zkušební doba od prvního spuštění
REVERIFY_DAYS      = 14      # jak často klíč znovu ověřit online
OFFLINE_GRACE_DAYS = 30      # jak staré smí být poslední úspěšné ověření

_VERIFY_API = "https://api.gumroad.com/v2/licenses/verify"

# ── Stav licence ──────────────────────────────────────────────────────────────
# status: "disabled"  – paywall vypnutý, vše povoleno
#         "licensed"  – platný klíč
#         "trial"     – běží zkušební doba (days_left)
#         "expired"   – trial vypršel / klíč nejde ověřit → psaní zablokované


@dataclass
class LicenseState:
    status: str
    days_left: int = 0
    message: str = ""

    @property
    def allowed(self) -> bool:
        return self.status in ("disabled", "licensed", "trial")


# ── Uložení (~/Library/Application Support/Docs Writer/license.json) ──────────
# { "first_run": ISO, "license_key": str, "last_verified": ISO }

_lock = threading.Lock()


def _store_path() -> str:
    d = os.path.expanduser("~/Library/Application Support/Docs Writer")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "license.json")


def _load() -> dict:
    try:
        with open(_store_path(), encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict):
    path = _store_path()
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        pass


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _days_since(iso: str) -> float:
    """Spočítá dny od daného ISO data. Ošetřuje neplatné typy a manipulaci s časem."""
    if not iso or not isinstance(iso, str):
        return float("inf")
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            # Původní naivní čas převedeme na UTC pro konzistentní výpočet
            dt = dt.replace(tzinfo=timezone.utc)
        diff = (_now_utc() - dt).total_seconds() / 86400
        # Pokud je datum v budoucnosti o více než 15 minut, bereme jako manipulaci
        if diff < -0.01:
            return float("inf")
        return max(0.0, diff)
    except (ValueError, TypeError, AttributeError):
        return float("inf")


# ── Ověření klíče u Gumroadu ──────────────────────────────────────────────────

def verify_key(key: str, increment: bool = False) -> tuple[bool, str]:
    """Ověří klíč online. Vrací (ok, zpráva). Volat mimo UI vlákno!

    ok=False s prázdnou zprávou = chyba sítě (klíč se nezahazuje, platí grace).
    """
    if not key or not isinstance(key, str) or not key.strip():
        return False, "Neplatný licenční klíč."
    body = urllib.parse.urlencode({
        "product_id": GUMROAD_PRODUCT_ID,
        "license_key": key.strip(),
        "increment_uses_count": "true" if increment else "false",
    }).encode()
    try:
        req = urllib.request.Request(
            _VERIFY_API, data=body, method="POST",
            headers={"User-Agent": "DocsWriter"}
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (400, 404, 422):
            return False, "Neplatný licenční klíč."
        return False, ""
    except (OSError, ValueError):
        return False, ""

    if not isinstance(resp, dict) or not resp.get("success"):
        return False, "Neplatný licenční klíč."

    p = resp.get("purchase") or {}
    if p.get("refunded") or p.get("chargebacked") or p.get("disputed"):
        return False, "Licence byla vrácena / stornována."
    return True, ""


# ── Veřejné API pro aplikaci ──────────────────────────────────────────────────

def get_state() -> LicenseState:
    """Aktuální stav bez přístupu na síť (rychlé, bezpečné pro UI vlákno)."""
    if not LICENSING_ENABLED:
        return LicenseState("disabled")

    with _lock:
        data = _load()

        if data.get("license_key"):
            if _days_since(data.get("last_verified", "")) <= OFFLINE_GRACE_DAYS:
                return LicenseState("licensed")
            return LicenseState("expired",
                                message="Licenci se dlouho nepodařilo ověřit online.")

        if "first_run" not in data:
            data["first_run"] = _now_utc().isoformat()
            _save(data)
        left = TRIAL_DAYS - _days_since(data["first_run"])
        if left > 0:
            return LicenseState("trial", days_left=max(1, min(TRIAL_DAYS, math.ceil(left))))
        return LicenseState("expired", message="Zkušební doba vypršela.")


def allow_typing() -> bool:
    """Jediná brána: smí aplikace psát? Volá se v DocsWriterApp._on_start()."""
    return get_state().allowed


def activate(key: str) -> tuple[bool, str]:
    """Ověří a uloží klíč. Volat mimo UI vlákno. Vrací (ok, zpráva pro UI)."""
    ok, msg = verify_key(key, increment=True)
    if ok:
        with _lock:
            data = _load()
            data["license_key"] = key.strip()
            data["last_verified"] = _now_utc().isoformat()
            _save(data)
        return True, "Licence aktivována, díky za podporu!"
    return False, msg or "Ověření se nepodařilo — zkontroluj připojení k internetu."


def deactivate():
    """Odebere klíč z tohoto počítače (např. při přenosu licence)."""
    with _lock:
        data = _load()
        data.pop("license_key", None)
        data.pop("last_verified", None)
        _save(data)


def refresh_in_background():
    """Tiché průběžné přeověření klíče — spustit jednou při startu aplikace.

    Nic nedělá, dokud není paywall zapnutý nebo dokud je ověření čerstvé.
    Neplatný klíč (refund apod.) odebere; chybu sítě ignoruje (grace).
    """
    if not LICENSING_ENABLED:
        return

    def worker():
        with _lock:
            data = _load()
        key = data.get("license_key")
        if not key or _days_since(data.get("last_verified", "")) < REVERIFY_DAYS:
            return
        ok, msg = verify_key(key)
        with _lock:
            data = _load()
            # Ujistit se, že mezitím uživatel klíč nezměnil nebo neodstranil
            if data.get("license_key") == key:
                if ok:
                    data["last_verified"] = _now_utc().isoformat()
                    _save(data)
                elif msg:  # API potvrdilo neplatnost (refund apod.)
                    data.pop("license_key", None)
                    data.pop("last_verified", None)
                    _save(data)

    threading.Thread(target=worker, daemon=True).start()
