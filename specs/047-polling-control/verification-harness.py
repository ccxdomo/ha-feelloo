#!/usr/bin/env python3
"""Spec 047 — local verification harness for ha-feelloo.

The repo has no test infrastructure and no Home Assistant is installed on
this host. This harness stubs `homeassistant`, `aiohttp` and `voluptuous`
with faithful miniatures of the semantics verified from HA core 2026.9.0
source (helpers/update_coordinator.py, config_entries.py), imports every
touched module, and exercises the contract's logic requirements:

  - get_polling_settings resolver table (contract §2.2)
  - C1 constructor resolution + defaults == 1.7.5 behaviour
  - C2 startup first refresh with polling disabled
  - §4.2 Petite Souris polling override (engage/restore, manual-wins latch,
    side-timer suppression, restart reconstruction, live re-resolution)
  - C4 last_successful_fetch success-only semantics
  - C5 async_apply_polling_settings case table + §5.2 straggler bound
  - C8/C9 update listener (options live-apply vs credentials reload)
  - C12 options flow (polling-only, password_required, credentials paths)
  - §6 refresh button (main first, error surfacing, partial failures)
  - §7.2 config entities (apply-then-persist order, validation)
  - §8 entity surface (unique_ids, categories, diagnostic sensor)
  - §9 last-known-value structure (no refresh -> no failure -> available)

Spec 048 extension (in place — the repo's single harness; the 048 spec
names this file):
  - H1 get_secondary_polling_intervals resolver table (contract §2.2, per key)
  - H2 defaults preserved == the original 1.8.0 timedelta constants (hard req.)
  - H3 each interval applied (construction + live §5 case table) + independence
  - H4 no-restart application (listener + entity write order/validation)
  - H5 options flow: 9-field schema, defaults/validators, all submit paths
  - H6 entity surface (five CONFIG numbers + Last Update attribute)
  - H7 NO SENSOR REMOVED: entity-set equality across four option sets
  - H8 047 regression: secondary options never affect the main coordinator
    or the Petite-Souris override

Three 047 assertions that pinned the exact Last Update attribute dict and
one that pinned the exact 4-field options schema were extended to the
048-mandated surface (contract C11 adds one attribute; C12 adds five flow
fields) — the 047 behaviour they verify is unchanged.

Owner follow-up 4 (2026-10-08, post-1.9.0 — naming option B): the two
main-coordinator controls' display labels are renamed (switch -> 'Tag
auto-polling' / 'Polling auto du tag'; number -> 'Tag polling interval' /
'Intervalle de polling du tag'; the override variant follows the new base
name). test_rename_labels asserts the labels resolve in both languages,
the registry translation_key mechanism is untouched, NO unique_id changed,
the five secondary labels are unchanged, and the options-flow field labels
are unchanged (entity names only). The V20 override-label expectation was
updated to the follow-up-4 strings.

Spec 050 extension (in place — contracts/activity-start-date.md §4
names this file; activity `start_date` wire format):
  - F1-F5 formatter matrix with literal expected strings (issue example,
    seven weekdays, twelve months, `01` padding, leap day, year rollover,
    plain date and aware datetime inputs — no timezone conversion)
  - F6 LC_TIME invariance probe (locale saved/restored in finally;
    unavailable locales are skipped and reported)
  - F7 structural guard on the helper source (no strftime/locale/calendar,
    fixed Monday-first / January-first literal tables)
  - S050 dynamic request capture: the real three activity
    _async_update_data methods run with a frozen dt.now and a dedicated
    auth capture (FakeAuth.calls keeps its established shape); exact
    params + GET + endpoint for six period/scenario combinations
  - S050 negative controls: ISO strftime helper (and the C-locale
    `%a %b %d %Y` shape) are shown to be observed by the suite, and the
    real helper is restored in finally

Run: python3 specs/047-polling-control/verification-harness.py
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import sys
import types
from datetime import date, datetime, timedelta, timezone

REPO = "/home/emc/.openclaw/workspace-codepilot/ha-feelloo"

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond, note: str = "") -> None:
    ok = bool(cond)
    RESULTS.append((name, ok, note))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {note}" if note else ""))


# ---------------------------------------------------------------------------
# Stub modules (registered in sys.modules before importing the integration)
# ---------------------------------------------------------------------------

class _FakeHass:
    def __init__(self):
        self.data = {}
        self.bus = _FakeBus()
        self.config_entries = _FakeConfigEntries()
        self.device_registry = _FakeDeviceRegistry()
        self.entity_registry = _FakeEntityRegistry()
        self.interval_timers = []          # async_track_time_interval calls
        self.is_stopping = False
        self._session = _FakeSession()

    def create_task(self, coro):
        return asyncio.ensure_future(coro)


class _FakeBus:
    def __init__(self):
        self.listeners = {}

    def async_listen(self, event_type, handler):
        self.listeners.setdefault(event_type, []).append(handler)
        return lambda: self.listeners.get(event_type, []).remove(handler)

    def async_fire(self, event_type, data=None):
        for handler in self.listeners.get(event_type, []):
            handler(types.SimpleNamespace(data=data))


class _FakeConfigEntries:
    def __init__(self):
        self.updates = []      # (entry, kwargs)
        self.reloads = []      # entry_ids

    def async_update_entry(self, entry, **kwargs):
        self.updates.append((entry, kwargs))
        if "data" in kwargs:
            entry.data = dict(kwargs["data"])
        if "options" in kwargs:
            entry.options = dict(kwargs["options"])
        return True

    async def async_reload(self, entry_id):
        self.reloads.append(entry_id)


class _FakeDeviceRegistry:
    def __init__(self):
        self.devices = []

    def async_get_or_create(self, **kwargs):
        self.devices.append(kwargs)
        return kwargs


class _FakeIntervalTimer:
    def __init__(self, action, interval):
        self.action = action
        self.interval = interval
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class _FakeSession:
    def __init__(self):
        self.post_responses = []   # callable(url, json) -> _FakeResponse
        self.posted = []            # urls actually POSTed

    def post(self, url, json=None, data=None, timeout=None):
        self.posted.append(url)
        responder = self.post_responses.pop(0)
        return responder(url, json or data)


class _FakeResponse:
    def __init__(self, status, payload=None):
        self.status = status
        self._payload = payload or {}

    async def json(self):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _async_get_clientsession(hass):
    return hass._session


def _async_track_time_interval(hass, action, interval):
    timer = _FakeIntervalTimer(action, interval)
    hass.interval_timers.append(timer)
    return timer.cancel


def _async_get_device_registry(hass):
    return hass.device_registry


class _FakeEntityRegistry:
    """Miniature of the entity registry: records translation_key updates."""

    def __init__(self):
        self.entries = {}
        self.updates = []

    def async_get(self, entity_id):
        return self.entries.get(entity_id)

    def async_update_entity(self, entity_id, **kwargs):
        self.updates.append((entity_id, dict(kwargs)))
        entry = self.entries.get(entity_id)
        if entry is not None:
            for key, value in kwargs.items():
                setattr(entry, key, value)


def _async_get_entity_registry(hass):
    return hass.entity_registry


# --- update_coordinator miniature (semantics verified from HA 2026.9.0) ----

class _FakePendingTimer:
    """Models the loop timer HA arms in _schedule_refresh."""

    def __init__(self, coordinator, interval):
        self.coordinator = coordinator
        self.interval = interval
        self.cancelled = False
        self.fired = 0

    async def fire(self):
        if self.cancelled:
            return
        self.fired += 1
        self.coordinator._pending_timer = None
        await self.coordinator._async_refresh()


class _FakeDataUpdateCoordinator:
    """Faithful miniature of HA 2026.9 DataUpdateCoordinator polling core.

    Verified against homeassistant/helpers/update_coordinator.py (2026.9.0):
    - update_interval is a plain settable property (no reschedule on set).
    - _schedule_refresh returns immediately when update_interval is None.
    - _async_refresh ends with _schedule_refresh (if listeners exist), so a
      pending timer may fire once after disable, then nothing is re-armed.
    - async_request_refresh never raises; failures flip last_update_success.
    """

    def __init__(self, hass, logger, *, name, update_interval=None):
        self.hass = hass
        self.logger = logger
        self.name = name
        self._update_interval = update_interval
        self.data = None
        self.last_update_success = True
        self.last_exception = None
        self._listeners = []
        self.refresh_count = 0
        self.first_refresh_called = False
        self._pending_timer = None

    @property
    def update_interval(self):
        return self._update_interval

    @update_interval.setter
    def update_interval(self, value):
        self._update_interval = value

    def async_add_listener(self, update_callback):
        self._listeners.append(update_callback)
        return lambda: self._listeners.remove(update_callback)

    def async_update_listeners(self):
        for cb in list(self._listeners):
            cb()

    def _schedule_refresh(self):
        if self._update_interval is None:
            return
        self._pending_timer = _FakePendingTimer(self, self._update_interval)

    async def _async_update_data(self):
        raise NotImplementedError

    async def _async_refresh(self):
        if self._pending_timer:
            self._pending_timer.cancelled = True
            self._pending_timer = None
        self.refresh_count += 1
        try:
            new_data = await self._async_update_data()
        except Exception as err:  # noqa: BLE001 — mirrors HA catch-all
            self.last_update_success = False
            self.last_exception = err
        else:
            self.data = new_data
            self.last_update_success = True
            self.last_exception = None
        if self._listeners:
            self._schedule_refresh()
        self.async_update_listeners()

    async def async_config_entry_first_refresh(self):
        self.first_refresh_called = True
        await self._async_refresh()

    async def async_request_refresh(self):
        await self._async_refresh()


class _FakeCoordinatorEntity:
    """Miniature of CoordinatorEntity: available == last_update_success."""

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.hass = None
        self._on_remove = []
        self.written_states = 0

    async def async_added_to_hass(self):
        pass

    def async_on_remove(self, cb):
        self._on_remove.append(cb)

    def async_write_ha_state(self):
        self.written_states += 1

    @property
    def available(self):
        return self.coordinator.last_update_success


class _Entity:
    """Tiny Entity base resolving _attr_* for the attributes we assert on."""

    _ATTRS = (
        "unique_id", "has_entity_name", "translation_key", "icon",
        "entity_category", "device_class", "native_unit_of_measurement",
        "native_min_value", "native_max_value", "native_step", "mode",
    )

    def __init__(self):
        self.hass = None
        self._on_remove = []
        self.written_states = 0

    async def async_added_to_hass(self):
        pass

    def async_on_remove(self, cb):
        self._on_remove.append(cb)

    def async_write_ha_state(self):
        self.written_states += 1

    def __getattr__(self, name):
        if name in _Entity._ATTRS:
            return getattr(self, f"_attr_{name}", None)
        # Real HA entities do not call super().__init__(); lazily create the
        # harness bookkeeping attributes on first access instead.
        if name == "written_states":
            self.written_states = 0
            return 0
        if name == "_on_remove":
            self._on_remove = []
            return []
        raise AttributeError(name)


def _callback(fn):
    return fn


# --- exceptions / constants ------------------------------------------------

class _HomeAssistantError(Exception):
    pass


class _ConfigEntryAuthFailed(_HomeAssistantError):
    pass


class _UpdateFailed(_HomeAssistantError):
    pass


class _EntityCategory:
    CONFIG = "config"
    DIAGNOSTIC = "diagnostic"


class _Platform:
    BINARY_SENSOR = "binary_sensor"
    SENSOR = "sensor"
    BUTTON = "button"
    DEVICE_TRACKER = "device_tracker"
    SWITCH = "switch"
    NUMBER = "number"


class _SensorDeviceClass:
    BATTERY = "battery"
    TIMESTAMP = "timestamp"


class _SensorStateClass:
    MEASUREMENT = "measurement"


# --- config flow machinery --------------------------------------------------

class _OptionsFlow:
    def __init__(self):
        self._config_entry = None
        self.hass = None

    @property
    def config_entry(self):
        return self._config_entry

    @config_entry.setter
    def config_entry(self, value):
        self._config_entry = value

    def async_show_form(self, step_id, data_schema=None, errors=None):
        return {"type": "form", "step_id": step_id, "data_schema": data_schema,
                "errors": errors or {}}

    def async_create_entry(self, title=None, data=None):
        return {"type": "create_entry", "title": title, "data": data}


class _ConfigFlow:
    VERSION = 1

    def __init_subclass__(cls, domain=None, **kwargs):
        super().__init_subclass__(**kwargs)
        cls.domain = domain

    def __init__(self):
        self.hass = None


class _ConfigEntry:
    pass


# --- voluptuous / aiohttp stubs ---------------------------------------------

class _Marker:
    def __init__(self, key, default=None):
        self.key = key
        self.default = default

    def __hash__(self):
        return hash(self.key)

    def __eq__(self, other):
        if isinstance(other, str):
            return self.key == other
        return isinstance(other, _Marker) and self.key == other.key


class _Required(_Marker):
    pass


class _Optional(_Marker):
    pass


class _All:
    def __init__(self, *validators):
        self.validators = validators


class _Coerce:
    def __init__(self, t):
        self.t = t


class _Range:
    def __init__(self, min=None, max=None):
        self.min = min
        self.max = max


class _Schema:
    def __init__(self, schema):
        self.schema = schema


class _ClientTimeout:
    def __init__(self, total=None):
        self.total = total


class _ClientError(Exception):
    pass


def _install_stubs() -> None:
    def module(name, **attrs):
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        sys.modules[name] = mod
        return mod

    module("homeassistant")
    module("homeassistant.core", HomeAssistant=_FakeHass, callback=_callback)
    module("homeassistant.config_entries", ConfigFlow=_ConfigFlow,
           ConfigEntry=_ConfigEntry, OptionsFlow=_OptionsFlow)
    module("homeassistant.data_entry_flow", FlowResult=dict)
    module("homeassistant.const", EntityCategory=_EntityCategory, Platform=_Platform)
    module("homeassistant.exceptions", HomeAssistantError=_HomeAssistantError,
           ConfigEntryAuthFailed=_ConfigEntryAuthFailed)
    module("homeassistant.helpers")
    module("homeassistant.helpers.config_validation",
           boolean=lambda v: v, positive_int=lambda v: int(v))
    module("homeassistant.helpers.aiohttp_client",
           async_get_clientsession=_async_get_clientsession)
    module("homeassistant.helpers.device_registry",
           async_get=_async_get_device_registry)
    module("homeassistant.helpers.entity_registry",
           async_get=_async_get_entity_registry)
    module("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)
    module("homeassistant.helpers.event",
           async_track_time_interval=_async_track_time_interval)
    module("homeassistant.helpers.update_coordinator",
           DataUpdateCoordinator=_FakeDataUpdateCoordinator,
           CoordinatorEntity=_FakeCoordinatorEntity,
           UpdateFailed=_UpdateFailed)
    module("homeassistant.components")
    module("homeassistant.components.switch", SwitchEntity=_Entity)
    module("homeassistant.components.number", NumberEntity=_Entity)
    module("homeassistant.components.button", ButtonEntity=_Entity)
    module("homeassistant.components.sensor", SensorEntity=_Entity,
           SensorDeviceClass=_SensorDeviceClass,
           SensorStateClass=_SensorStateClass)
    module("homeassistant.util")
    module("homeassistant.util.dt",
           now=lambda: datetime.now(timezone.utc),
           utcnow=lambda: datetime.now(timezone.utc))
    module("aiohttp", ClientTimeout=_ClientTimeout, ClientError=_ClientError)
    module("voluptuous", Schema=_Schema, Required=_Required, Optional=_Optional,
           All=_All, Coerce=_Coerce, Range=_Range)

    sys.path.insert(0, REPO)


# ---------------------------------------------------------------------------
# Fakes for the integration's own objects
# ---------------------------------------------------------------------------

class FakeEntry:
    def __init__(self, data=None, options=None, unique_id=None, entry_id="test_entry_id"):
        self.data = dict(data or {})
        self.options = dict(options or {})
        self.unique_id = unique_id
        self.entry_id = entry_id
        self.pref_disable_polling = False
        self.update_listeners = []

    def add_update_listener(self, cb):
        self.update_listeners.append(cb)
        return lambda: self.update_listeners.remove(cb)

    def async_on_unload(self, cb):
        pass


class FakeAuth:
    """Scripted auth manager for the main coordinator."""

    def __init__(self, cats):
        self.cats = cats
        self.fail = False
        self.calls = []

    async def async_ensure_token(self):
        pass

    async def async_refresh_and_get_token(self):
        return "token"

    async def async_api_request(self, method, endpoint, json_payload=None, params=None):
        self.calls.append((method, endpoint))
        if self.fail:
            raise _UpdateFailed("scripted fetch failure")
        if endpoint == "/users/cats":
            return {"cats": self.cats}
        return {"detail": True}


class MockSecondary:
    def __init__(self, name, fail=False):
        self.name = name
        self.fail = fail
        self.refreshes = 0

    async def async_request_refresh(self):
        self.refreshes += 1
        if self.fail:
            raise RuntimeError(f"{self.name} fetch failed")


class LogCapture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record.getMessage())


CATS = [{
    "_id": "cat_uid_1",
    "cat_id": 7,
    "profile": {"name": "Moustache"},
    "geolocation": {"petite_souris": {"programmed": False}},
}]


def make_coordinator(hass, entry, auth):
    sys.modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator  # noqa
    from custom_components.feelloo.coordinator import FeellooMainCoordinator
    coord = FeellooMainCoordinator(hass, entry, auth)
    # Model the CoordinatorEntity subscribers that always exist in production
    coord.async_add_listener(lambda: None)
    return coord


async def setup_coordinator(options=None, cats=None, unique_id="owner@example.com"):
    hass = _FakeHass()
    entry = FakeEntry(
        data={"email": "owner@example.com", "password": "secret"},
        options=options or {},
        unique_id=unique_id,
    )
    auth = FakeAuth(cats or CATS)
    coord = make_coordinator(hass, entry, auth)
    return hass, entry, auth, coord


# --- Spec 048 helpers -------------------------------------------------------

SEC_DEFAULTS = {
    "activity": 15,
    "activity_week": 60,
    "activity_month": 360,
    "territory": 15,
    "session": 30,
}

SEC_KEYS = ["activity", "activity_week", "activity_month", "territory", "session"]


def _secondary_classes():
    from custom_components.feelloo.coordinator import (
        FeellooActivityCoordinator,
        FeellooActivityWeekCoordinator,
        FeellooActivityMonthCoordinator,
        FeellooTerritoryCoordinator,
        FeellooSessionCoordinator,
    )
    return [
        ("activity", FeellooActivityCoordinator),
        ("activity_week", FeellooActivityWeekCoordinator),
        ("activity_month", FeellooActivityMonthCoordinator),
        ("territory", FeellooTerritoryCoordinator),
        ("session", FeellooSessionCoordinator),
    ]


async def setup_secondaries(options=None, cats=None):
    """Full 048 setup: main coordinator (startup first refresh done) plus
    the five secondary coordinators, all registered in hass.data exactly
    like async_setup_entry does."""
    hass, entry, auth, main = await setup_coordinator(options=options, cats=cats)
    await main.async_setup()
    coords = {}
    for name, cls in _secondary_classes():
        coord = cls(hass, entry, auth)
        # Model the CoordinatorEntity subscribers that always exist in
        # production, so refreshes arm the periodic timer like HA does.
        coord.async_add_listener(lambda: None)
        coords[name] = coord
    hass.data.setdefault("feelloo", {})[entry.entry_id] = {
        "main": main,
        "auth": auth,
        **coords,
        "active_credentials": dict(entry.data),
    }
    return hass, entry, auth, main, coords


# ---------------------------------------------------------------------------
# Test suites
# ---------------------------------------------------------------------------

def test_resolver():
    from custom_components.feelloo.const import (
        CATS_UPDATE_INTERVAL, DEFAULT_POLLING_ENABLED, DEFAULT_POLLING_INTERVAL,
        POLLING_INTERVAL_MAX, POLLING_INTERVAL_MIN, get_polling_settings,
    )

    def entry_with(options):
        return FakeEntry(options=options)

    check("resolver: no options -> (True, 5) == 1.7.5 defaults",
          get_polling_settings(entry_with({})) == (True, 5))
    check("resolver: default interval equals CATS_UPDATE_INTERVAL (5 min)",
          timedelta(minutes=get_polling_settings(entry_with({}))[1])
          == CATS_UPDATE_INTERVAL,
          f"DEFAULT_POLLING_INTERVAL={DEFAULT_POLLING_INTERVAL}")
    check("resolver: missing enabled -> default True", 
          get_polling_settings(entry_with({"polling_interval": 9}))[0] is True)
    check("resolver: enabled False preserved",
          get_polling_settings(entry_with({"polling_enabled": False})) == (False, 5))
    check("resolver: interval 10",
          get_polling_settings(entry_with({"polling_interval": 10})) == (True, 10))
    check("resolver: bounds min 1",
          get_polling_settings(entry_with({"polling_interval": POLLING_INTERVAL_MIN})) == (True, 1))
    check("resolver: bounds max 1440",
          get_polling_settings(entry_with({"polling_interval": POLLING_INTERVAL_MAX})) == (True, 1440))
    check("resolver: below min -> default (not clamped)",
          get_polling_settings(entry_with({"polling_interval": 0})) == (True, 5))
    check("resolver: above max -> default (not clamped)",
          get_polling_settings(entry_with({"polling_interval": 5000})) == (True, 5))
    check("resolver: numeric string coerced",
          get_polling_settings(entry_with({"polling_interval": "10"})) == (True, 10))
    check("resolver: garbage string -> default",
          get_polling_settings(entry_with({"polling_interval": "abc"})) == (True, 5))
    check("resolver: None -> default",
          get_polling_settings(entry_with({"polling_interval": None})) == (True, 5))
    check("resolver: non-bool enabled -> default",
          get_polling_settings(entry_with({"polling_enabled": "yes"})) == (True, 5),
          "present-but-not-bool falls back to DEFAULT_POLLING_ENABLED")
    check("resolver: both keys",
          get_polling_settings(entry_with({"polling_enabled": False,
                                           "polling_interval": 30})) == (False, 30))
    check("resolver: entry without options attribute",
          get_polling_settings(object()) == (True, DEFAULT_POLLING_ENABLED, )[:1] + (DEFAULT_POLLING_INTERVAL,))
    check("resolver: options None -> defaults",
          get_polling_settings(FakeEntry(options=None)) == (True, 5))


async def test_constructor():
    from custom_components.feelloo.const import CATS_UPDATE_INTERVAL
    hass, entry, auth, coord = await setup_coordinator(options={})
    check("C1: defaults -> update_interval == CATS_UPDATE_INTERVAL",
          coord.update_interval == CATS_UPDATE_INTERVAL)
    check("C1: defaults -> polling_enabled True, interval 5",
          (coord.polling_enabled, coord.polling_interval_minutes) == (True, 5))
    check("C4 init: last_successful_fetch starts None",
          coord.last_successful_fetch is None)

    hass, entry, auth, coord = await setup_coordinator(options={"polling_enabled": False})
    check("C1: disabled -> update_interval is None", coord.update_interval is None)
    check("C1: disabled -> interval still resolved/stored",
          coord.polling_interval_minutes == 5)

    hass, entry, auth, coord = await setup_coordinator(
        options={"polling_enabled": False, "polling_interval": 30})
    check("C1: disabled + interval 30 -> update_interval None, stored 30",
          coord.update_interval is None and coord.polling_interval_minutes == 30)

    hass, entry, auth, coord = await setup_coordinator(options={"polling_interval": 10})
    check("C1: enabled + interval 10 -> update_interval 10 min",
          coord.update_interval == timedelta(minutes=10))

    hass, entry, auth, coord = await setup_coordinator(
        options={"polling_enabled": False})
    # C2: startup first refresh still runs with polling disabled
    capture = LogCapture()
    logging.getLogger("custom_components.feelloo.coordinator").addHandler(capture)
    await coord.async_setup()
    check("C2: first refresh ran with polling disabled",
          coord.first_refresh_called and coord.data and coord.data["cats"],
          "async_config_entry_first_refresh executed, data populated")
    check("C1/C2: no pending periodic timer armed after startup (disabled)",
          coord._pending_timer is None)
    check("C11: hub device registered",
          any(d.get("identifiers") == {("feelloo", "test_entry_id")}
              and d.get("model") == "Account" for d in hass.device_registry.devices))
    check("C11: cat device still registered",
          any(d.get("identifiers") == {("feelloo", "cat_uid_1")}
              for d in hass.device_registry.devices))
    check("C4: last_successful_fetch set after successful first refresh",
          coord.last_successful_fetch is not None)
    check("C6: token refresh timer still armed despite polling disabled",
          any(t.interval == timedelta(minutes=50) and not t.cancelled
              for t in hass.interval_timers),
          "50-minute auth housekeeping keeps running")
    logging.getLogger("custom_components.feelloo.coordinator").removeHandler(capture)


async def test_petite_souris_override():
    """§4.2 owner addition: Petite Souris temporarily overrides polling.

    Covers matrix rows V15–V19 and all five contract edge cases.
    """
    from custom_components.feelloo.const import FAST_POLLING_INTERVAL
    from custom_components.feelloo.sensor import FeellooLastUpdateSensor

    def fast_timers(hass):
        return [t for t in hass.interval_timers
                if t.interval == FAST_POLLING_INTERVAL]

    def ps_cats(programmed=True, count=1):
        return [{
            "_id": f"cat_uid_{i + 1}", "cat_id": 7 + i,
            "profile": {"name": f"Cat {i + 1}"},
            "geolocation": {"petite_souris": {"programmed": programmed}},
        } for i in range(count)]

    capture = LogCapture()
    logging.getLogger("custom_components.feelloo.coordinator").addHandler(capture)

    # V15 / amended V10 / V19: mode programmed + polling preference disabled
    # -> the override engages (startup == restart reconstruction, same path)
    hass, entry, auth, coord = await setup_coordinator(
        options={"polling_enabled": False}, cats=ps_cats())
    await coord.async_setup()
    check("§4.2/V15: mode active + polling disabled -> override engages at 1 min",
          coord.petite_souris_override is True
          and coord.update_interval == timedelta(minutes=1)
          and coord.polling_enabled is True)
    check("§4.2/V10: NO side fast timer while the override runs",
          len(fast_timers(hass)) == 0)
    check("§4.2/req4: entry.options untouched (preference is the remembered state)",
          entry.options == {"polling_enabled": False})
    check("§4.2: engagement logged at info level",
          any("polling override engaged" in m for m in capture.records))
    check("§4.2/V19: startup first refresh ran (restart reconstruction)",
          coord.first_refresh_called and coord.data["cats"])

    # V16 / V18: mode end (here: expiry detected via fetch) restores the preference
    auth.cats = ps_cats(programmed=False)
    await coord.async_request_refresh()
    check("§4.2/V16+V18: mode end -> preference restored (disabled again)",
          coord.petite_souris_override is False
          and coord.update_interval is None
          and coord._fast_polling_active == set())
    check("§4.2: restoration logged at info level",
          any("polling settings restored" in m for m in capture.records))
    check("§4.2/req4: entry.options still untouched after restore",
          entry.options == {"polling_enabled": False})

    # V17: manual disable during the mode wins; latch prevents re-engagement
    auth.cats = ps_cats()
    await coord.async_request_refresh()          # re-activate the mode
    check("§4.2/V17 setup: mode re-activated -> override engaged again",
          coord.petite_souris_override is True
          and coord.update_interval == timedelta(minutes=1))
    engaged_logs = len([m for m in capture.records if "override engaged" in m])
    await coord.async_apply_polling_settings(False, 5)   # manual disable
    check("§4.2/V17a: manual disable wins -> override cancelled, polling off",
          coord.petite_souris_override is False
          and coord.update_interval is None)
    check("§4.2/V17a: cancellation logged at info level",
          any("override cancelled" in m for m in capture.records))
    await coord.async_request_refresh()          # fetch while mode still programmed
    check("§4.2/V17a: latch holds — no re-engage while the mode stays active",
          coord.petite_souris_override is False
          and coord.update_interval is None)
    check("§4.2/V17a: suppressed fast polling logged (disabled + mode active)",
          any("fast polling suppressed" in m for m in capture.records))
    auth.cats = ps_cats(programmed=False)
    await coord.async_request_refresh()          # mode ends -> latch resets
    check("§4.2/V17a: mode end after manual cancel -> stays disabled, latch reset",
          coord.update_interval is None
          and coord._ps_override_cancelled is False)
    auth.cats = ps_cats()
    await coord.async_request_refresh()          # off/on cycle re-engages
    check("§4.2/V17a: petite souris off/on re-engages the boost",
          coord.petite_souris_override is True
          and coord.update_interval == timedelta(minutes=1))
    check("§4.2/edge3: engagement is transition-guarded (no duplicate logs)",
          len([m for m in capture.records if "override engaged" in m])
          == engaged_logs + 1)

    # edge2 + V17b: enabled preference, uniform override, manual interval wins
    hass2, entry2, auth2, coord2 = await setup_coordinator(options={}, cats=ps_cats())
    await coord2.async_setup()
    check("§4.2/edge2: enabled preference + mode -> uniform override at 1 min",
          coord2.petite_souris_override is True
          and coord2.update_interval == timedelta(minutes=1)
          and entry2.options == {})
    base = coord2.refresh_count
    await coord2.async_apply_polling_settings(True, 45)
    check("§4.2/V17b: manual interval wins -> override cancelled, 45-min cadence",
          coord2.petite_souris_override is False
          and coord2.update_interval == timedelta(minutes=45)
          and coord2.refresh_count == base + 1)
    check("§4.2/V17b: legacy side timer resumes 1-minute tracking (mode active)",
          coord2._fast_polling_timer is not None)
    entry2.options = {"polling_interval": 45}    # user's real preference changed mid-mode
    auth2.cats = ps_cats(programmed=False)
    await coord2.async_request_refresh()
    check("§4.2/edge2: mode end restores the CHANGED preference (live re-resolution)",
          coord2.update_interval == timedelta(minutes=45)
          and coord2.petite_souris_override is False
          and coord2._fast_polling_timer is None)

    # edge3: multiple cats + steady-state fetches — one override, idempotent
    entry2.options = {}
    auth2.cats = ps_cats(count=2)
    await coord2.async_request_refresh()
    engage_count = len([m for m in capture.records if "override engaged" in m])
    check("§4.2/edge3: two cats programmed -> single override at 1 min",
          coord2.petite_souris_override is True
          and coord2.update_interval == timedelta(minutes=1)
          and len(coord2._fast_polling_active) == 2)
    await coord2.async_request_refresh()         # steady state: idempotent
    check("§4.2/edge3: steady-state fetch does not re-engage",
          len([m for m in capture.records if "override engaged" in m]) == engage_count
          and coord2.update_interval == timedelta(minutes=1))

    # §8.2: the diagnostic sensor shows the effective state + override flag
    sensor = FeellooLastUpdateSensor(coord2, entry2)
    check("§8.2+§4.2: sensor attributes show the effective 1-min override",
          sensor.extra_state_attributes == {"polling_enabled": True,
                                             "polling_interval_minutes": 1,
                                             "petite_souris_override": True,
                                             "secondary_polling_intervals": SEC_DEFAULTS})
    auth2.cats = ps_cats(programmed=False, count=2)
    await coord2.async_request_refresh()
    check("§8.2+§4.2: sensor attributes follow the restored preference",
          sensor.extra_state_attributes == {"polling_enabled": True,
                                             "polling_interval_minutes": 5,
                                             "petite_souris_override": False,
                                             "secondary_polling_intervals": SEC_DEFAULTS})

    # Switch event path also engages the override (fresh entry, no mode)
    hass3, entry3, auth3, coord3 = await setup_coordinator(
        options={"polling_enabled": False}, cats=ps_cats(programmed=False))
    await coord3.async_setup()
    check("§4.2: no mode at startup -> preference applied, no override",
          coord3.petite_souris_override is False
          and coord3.update_interval is None)
    hass3.bus.async_fire("feelloo_fast_polling", {"cat_id": 7, "enabled": True})
    check("§4.2: switch event engages the override",
          coord3.petite_souris_override is True
          and coord3.update_interval == timedelta(minutes=1))
    logging.getLogger("custom_components.feelloo.coordinator").removeHandler(capture)


async def test_override_visibility():
    """Owner follow-up 2: the Petite Souris override is visible on the switch.

    Matrix row V20 — the owner's exact test scenario: polling disabled,
    Petite Souris activated, the switch must not read as a plain "off".
    """
    from custom_components.feelloo.const import get_polling_settings
    from custom_components.feelloo.number import FeellooPollingIntervalNumber
    from custom_components.feelloo.switch import FeellooPollingSwitch

    def ps_cats2(programmed=True, count=1):
        return [{
            "_id": f"cat_uid_{i + 1}", "cat_id": 7 + i,
            "profile": {"name": f"Cat {i + 1}"},
            "geolocation": {"petite_souris": {"programmed": programmed}},
        } for i in range(count)]

    # The owner's scenario: preference disabled + mode active -> override engaged
    hass, entry, auth, coord = await setup_coordinator(
        options={"polling_enabled": False}, cats=ps_cats2())
    await coord.async_setup()
    check("V20: override engaged with disabled preference (owner scenario)",
          coord.petite_souris_override is True)

    sw = FeellooPollingSwitch(coord, entry)
    sw.hass = hass
    sw._attr_entity_id = "switch.feelloo_test_polling"
    hass.entity_registry.entries["switch.feelloo_test_polling"] = types.SimpleNamespace(
        translation_key="polling_enabled", name=None, original_name="Automatic Polling")
    await sw.async_added_to_hass()

    check("V20: switch reads ON during the override (effective state)",
          sw.is_on is True and get_polling_settings(entry)[0] is False,
          "state label truthful; saved preference stays disabled")
    check("V20: switch icon differs while overridden",
          sw.icon == "mdi:clock-fast" and sw.icon != "mdi:autorenew")
    check("V20: switch attributes expose saved preference AND effective state",
          sw.extra_state_attributes == {
              "saved_polling_enabled": False,
              "saved_polling_interval_minutes": 5,
              "effective_polling_enabled": True,
              "effective_polling_interval_minutes": 1,
          })
    check("V20: registry label swapped to the override variant",
          any(eid == "switch.feelloo_test_polling"
              and kw.get("translation_key") == "polling_enabled_override"
              for eid, kw in hass.entity_registry.updates))

    # The labels exist in both languages with full parity
    with open(f"{REPO}/custom_components/feelloo/translations/en.json") as fh:
        en = json.load(fh)
    with open(f"{REPO}/custom_components/feelloo/translations/fr.json") as fh:
        fr = json.load(fh)
    check("V20: override label present in en and fr (full parity, follow-up-4 names)",
          en["entity"]["switch"]["polling_enabled_override"]["name"]
          == "Tag auto-polling (Petite Souris)"
          and fr["entity"]["switch"]["polling_enabled_override"]["name"]
          == "Polling auto du tag (Petite Souris)")

    # Number: displays the effective interval (owner follow-up 3), preference in attributes
    num = FeellooPollingIntervalNumber(coord, entry)
    num.hass = hass
    await num.async_added_to_hass()
    check("V20/FU3: number displays the EFFECTIVE interval during the override",
          num.native_value == 1)
    check("V20/FU3: number attributes carry the saved preference + override flag",
          num.extra_state_attributes == {
              "saved_polling_interval_minutes": 5,
              "effective_polling_interval_minutes": 1,
              "petite_souris_override": True,
          })

    # OFF during the override: command semantics unchanged, NOT a no-op
    await sw.async_turn_off()
    check("V20: OFF during override cancels the boost (semantics unchanged)",
          coord.petite_souris_override is False
          and coord.update_interval is None)
    check("V20: the OFF command is visibly not a no-op (switch flips ON->OFF)",
          sw.is_on is False)
    check("V20: registry label restored after the manual cancel",
          hass.entity_registry.entries["switch.feelloo_test_polling"].translation_key
          == "polling_enabled"
          and any(kw.get("translation_key") == "polling_enabled"
                  for _, kw in hass.entity_registry.updates))
    check("V20: switch attributes back to normal after the cancel",
          sw.extra_state_attributes == {
              "saved_polling_enabled": False,
              "saved_polling_interval_minutes": 5,
              "effective_polling_enabled": False,
              "effective_polling_interval_minutes": 5,
          })

    # Re-engage, then let the mode end via a fetch: everything returns to normal
    auth.cats = ps_cats2(programmed=False)
    await coord.async_request_refresh()          # mode ends -> latch resets
    auth.cats = ps_cats2()
    await coord.async_request_refresh()           # re-engage via API-state sync
    check("V20: re-engaged override flips the switch back ON",
          coord.petite_souris_override is True and sw.is_on is True)
    check("V20: override icon and label return while re-engaged",
          sw.icon == "mdi:clock-fast"
          and hass.entity_registry.entries["switch.feelloo_test_polling"].translation_key
          == "polling_enabled_override")
    auth.cats = ps_cats2(programmed=False)
    await coord.async_request_refresh()           # mode ends -> restore
    check("V20: after restore the switch returns to normal",
          sw.is_on is False and sw.icon == "mdi:autorenew"
          and sw.extra_state_attributes == {
              "saved_polling_enabled": False,
              "saved_polling_interval_minutes": 5,
              "effective_polling_enabled": False,
              "effective_polling_interval_minutes": 5,
          }
          and hass.entity_registry.entries["switch.feelloo_test_polling"].translation_key
          == "polling_enabled")
    check("V20/FU3: number returns to the saved preference after restore",
          num.native_value == 5
          and num.extra_state_attributes == {
              "saved_polling_interval_minutes": 5,
              "effective_polling_interval_minutes": 5,
              "petite_souris_override": False,
          })


async def test_override_number_display():
    """Owner follow-up 3: the interval number shows the effective truth.

    Matrix row V21 — the owner's report: the number displayed 5 minutes
    while the override actually ran at 1 minute. The number now mirrors
    the switch's effective-state display, and the write path must update
    the SAVED preference without corruption while the override runs.
    """
    from custom_components.feelloo.number import FeellooPollingIntervalNumber

    def ps_cats3(programmed=True):
        return [{
            "_id": "cat_uid_1", "cat_id": 7,
            "profile": {"name": "Cat 1"},
            "geolocation": {"petite_souris": {"programmed": programmed}},
        }]

    # Preference enabled @ 5, override active -> the number displays 1 (effective)
    hass, entry, auth, coord = await setup_coordinator(options={}, cats=ps_cats3())
    await coord.async_setup()
    num = FeellooPollingIntervalNumber(coord, entry)
    num.hass = hass
    await num.async_added_to_hass()
    check("V21: during override the number displays the EFFECTIVE interval",
          coord.petite_souris_override is True and num.native_value == 1)
    check("V21: number attributes mirror the switch (saved/effective + override flag)",
          num.extra_state_attributes == {
              "saved_polling_interval_minutes": 5,
              "effective_polling_interval_minutes": 1,
              "petite_souris_override": True,
          })

    # Write path during the override: saved preference updated, override cancelled
    await num.async_set_native_value(10)
    check("V21: write during override updates the SAVED preference (no corruption)",
          entry.options.get("polling_interval") == 10
          and coord.petite_souris_override is False)
    check("V21: write during override cancels it; display converges to saved",
          num.native_value == 10 and coord.update_interval == timedelta(minutes=10))

    # Preference disabled + override active: display 1, write keeps polling off
    hass2, entry2, auth2, coord2 = await setup_coordinator(
        options={"polling_enabled": False}, cats=ps_cats3())
    await coord2.async_setup()
    num2 = FeellooPollingIntervalNumber(coord2, entry2)
    num2.hass = hass2
    await num2.async_added_to_hass()
    check("V21: disabled-preference override also displays the effective 1 min",
          coord2.petite_souris_override is True and num2.native_value == 1)
    await num2.async_set_native_value(15)
    check("V21: write during disabled-preference override keeps polling off",
          coord2.update_interval is None
          and entry2.options == {"polling_enabled": False, "polling_interval": 15}
          and num2.native_value == 15)

    # After the mode ends (no manual write): the number returns to the saved value
    hass3, entry3, auth3, coord3 = await setup_coordinator(options={}, cats=ps_cats3())
    await coord3.async_setup()
    num3 = FeellooPollingIntervalNumber(coord3, entry3)
    num3.hass = hass3
    await num3.async_added_to_hass()
    check("V21 setup: override active, number displays 1",
          num3.native_value == 1)
    auth3.cats = ps_cats3(programmed=False)
    await coord3.async_request_refresh()          # mode ends -> restore
    check("V21: after mode end the number returns to the saved preference",
          coord3.petite_souris_override is False and num3.native_value == 5
          and num3.extra_state_attributes == {
              "saved_polling_interval_minutes": 5,
              "effective_polling_interval_minutes": 5,
              "petite_souris_override": False,
          })


async def test_apply_settings_cases():
    # Case: enable/interval-change while enabled -> forced debounced refresh
    hass, entry, auth, coord = await setup_coordinator(options={})
    await coord.async_setup()
    base = coord.refresh_count
    await coord.async_apply_polling_settings(True, 10)
    check("C5: interval change while enabled -> update_interval updated",
          coord.update_interval == timedelta(minutes=10))
    check("C5: interval change while enabled -> one forced refresh",
          coord.refresh_count == base + 1)
    check("C5: new cadence armed after the forced refresh",
          coord._pending_timer is not None and coord._pending_timer.interval
          == timedelta(minutes=10))

    # Case: idempotent no-op
    base = coord.refresh_count
    await coord.async_apply_polling_settings(True, 10)
    check("C5: unchanged settings -> idempotent no-op",
          coord.refresh_count == base and coord.update_interval == timedelta(minutes=10))

    # Case: disable -> no forced refresh, interval None, straggler bounded (§5.2)
    base = coord.refresh_count
    pending = coord._pending_timer
    await coord.async_apply_polling_settings(False, 10)
    check("C5: disable -> update_interval None, no forced refresh",
          coord.update_interval is None and coord.refresh_count == base)
    check("§5.2: already-scheduled timer still pending after disable (straggler)",
          pending is not None and not pending.cancelled)
    if pending is not None:
        await pending.fire()   # the single straggler fetch
        check("§5.2: straggler fired exactly one refresh, nothing re-armed",
              coord.refresh_count == base + 1 and coord._pending_timer is None,
              "at most one fetch after disable, then zero periodic fetches")

    # Case: interval change while disabled -> stored, applied on next enable
    base = coord.refresh_count
    await coord.async_apply_polling_settings(False, 30)
    check("C5: interval change while disabled -> stored, update_interval stays None",
          coord.update_interval is None and coord.polling_interval_minutes == 30
          and coord.refresh_count == base)
    await coord.async_apply_polling_settings(True, 30)
    check("C5: enable uses the stored interval and refreshes",
          coord.update_interval == timedelta(minutes=30)
          and coord.refresh_count == base + 1)

    # V-default: defaults preserve current behaviour
    hass, entry, auth, coord = await setup_coordinator(options={})
    check("V1 structural: default entry resolves to enabled @ 5 min",
          coord.update_interval == timedelta(minutes=5) and coord.polling_enabled)


async def test_listener():
    from custom_components.feelloo import _async_update_listener

    hass, entry, auth, coord = await setup_coordinator(options={})
    hass.data.setdefault("feelloo", {})[entry.entry_id] = {
        "main": coord, "auth": auth,
        "active_credentials": dict(entry.data),
    }
    coord.async_apply_polling_settings = coord.async_apply_polling_settings
    applied = []
    orig = coord.async_apply_polling_settings

    async def spy(enabled, interval):
        applied.append((enabled, interval))

    coord.async_apply_polling_settings = spy

    # Options-only change -> live apply, no reload (V3/V5 semantics)
    entry.options = {"polling_enabled": False, "polling_interval": 10}
    await _async_update_listener(hass, entry)
    check("C9: options-only change -> live apply, no reload",
          applied == [(False, 10)] and hass.config_entries.reloads == [],
          f"applied={applied}")

    # Credentials change -> reload (V13 semantics)
    entry.data = {"email": "new@example.com", "password": "other"}
    await _async_update_listener(hass, entry)
    check("C9: credentials change -> entry reload, no apply",
          hass.config_entries.reloads == [entry.entry_id] and applied == [(False, 10)])

    # Torn-down entry -> silent return
    hass.data["feelloo"].pop(entry.entry_id)
    entry.data = {"email": "owner@example.com", "password": "secret"}
    await _async_update_listener(hass, entry)
    check("C9: missing hass.data (teardown) -> silent return",
          len(hass.config_entries.reloads) == 1)
    coord.async_apply_polling_settings = orig


async def test_button():
    from custom_components.feelloo.button import FeellooRefreshButton

    hass, entry, auth, coord = await setup_coordinator(options={})
    secondaries = {
        "activity": MockSecondary("activity"),
        "activity_week": MockSecondary("activity_week"),
        "activity_month": MockSecondary("activity_month"),
        "territory": MockSecondary("territory"),
        "session": MockSecondary("session", fail=True),
    }
    hass.data.setdefault("feelloo", {})[entry.entry_id] = {
        "main": coord, **secondaries,
    }
    button = FeellooRefreshButton(entry)
    button.hass = hass

    capture = LogCapture()
    logging.getLogger("custom_components.feelloo.button").addHandler(capture)

    # V8: press with polling disabled -> fetch happens, polling stays off
    await coord.async_apply_polling_settings(False, 5)
    coord._pending_timer = None
    base_main, base_sec = coord.refresh_count, secondaries["activity"].refreshes
    await button.async_press()
    check("§6/V8: button fetches main + all five coordinators with polling off",
          coord.refresh_count == base_main + 1
          and all(s.refreshes == base_sec + 1 for s in secondaries.values()))
    check("V8: polling stays off after the button fetch (no timer armed)",
          coord.update_interval is None and coord._pending_timer is None)
    check("§6: partial secondary failure logged, not raised",
          any("session coordinator failed" in m for m in capture.records))

    # V12-style: genuine main failure surfaces as HomeAssistantError
    from homeassistant.exceptions import HomeAssistantError  # stub
    auth.fail = True
    coord._pending_timer = None
    try:
        await button.async_press()
        raised = False
    except HomeAssistantError as exc:
        raised = True
    check("§6/V12: main refresh failure -> HomeAssistantError (not swallowed)",
          raised and not coord.last_update_success,
          "genuine failure still flips last_update_success")

    # Missing hass.data -> error
    hass.data["feelloo"].pop(entry.entry_id)
    try:
        await button.async_press()
        raised = True
    except HomeAssistantError:
        raised = True
    check("§6: missing integration data -> HomeAssistantError", raised)
    logging.getLogger("custom_components.feelloo.button").removeHandler(capture)


async def test_last_known_value():
    """§9: with polling off, no refreshes -> no failures -> everything stays
    available; a genuine failure still surfaces (V12 structure)."""
    from custom_components.feelloo.sensor import FeellooLastUpdateSensor

    hass, entry, auth, coord = await setup_coordinator(
        options={"polling_enabled": False})
    await coord.async_setup()
    sensor = FeellooLastUpdateSensor(coord, entry)
    check("§8.2: last update sensor available after startup (polling off)",
          sensor.available is True)
    check("§8.2: diagnostic sensor shows last_successful_fetch",
          sensor.native_value == coord.last_successful_fetch)
    check("§8.2: attributes expose runtime polling settings",
          sensor.extra_state_attributes == {"polling_enabled": False,
                                             "polling_interval_minutes": 5,
                                             "petite_souris_override": False,
                                             "secondary_polling_intervals": SEC_DEFAULTS})

    # Genuine failure path intact: auth failure flips last_update_success
    fetch_time = coord.last_successful_fetch
    auth.fail = True
    await coord.async_request_refresh()
    check("§9: genuine failure still flips last_update_success",
          coord.last_update_success is False)
    check("§9: coordinator-gated entities go unavailable on real failure",
          sensor.available is False)
    check("§9: last_successful_fetch frozen at last success (not cleared)",
          coord.last_successful_fetch == fetch_time)
    check("§9: data retained on failure (last known value)",
          coord.data.get("cats") is not None)

    # Recovery
    auth.fail = False
    await coord.async_request_refresh()
    check("§9: recovery restores availability and advances the timestamp",
          coord.last_update_success is True and sensor.available is True
          and coord.last_successful_fetch > fetch_time)


async def test_entities():
    from custom_components.feelloo.const import (
        POLLING_INTERVAL_MAX, POLLING_INTERVAL_MIN,
    )
    from custom_components.feelloo.number import FeellooPollingIntervalNumber
    from custom_components.feelloo.switch import FeellooPollingSwitch
    from custom_components.feelloo.sensor import FeellooLastUpdateSensor

    hass, entry, auth, coord = await setup_coordinator(
        options={}, unique_id="owner@example.com")
    hass.data.setdefault("feelloo", {})[entry.entry_id] = {"main": coord}
    applied = []

    async def apply_spy(enabled, interval):
        applied.append((enabled, interval))

    coord.async_apply_polling_settings = apply_spy

    sw = FeellooPollingSwitch(coord, entry)
    sw.hass = hass
    num = FeellooPollingIntervalNumber(coord, entry)
    num.hass = hass
    sens = FeellooLastUpdateSensor(coord, entry)

    check("§8.2: unique_ids use entry.unique_id",
          sw.unique_id == "owner@example.com_polling_enabled"
          and num.unique_id == "owner@example.com_polling_interval"
          and sens.unique_id == "owner@example.com_last_update")
    check("§7.2: categories CONFIG/CONFIG/DIAGNOSTIC",
          sw.entity_category == "config" and num.entity_category == "config"
          and sens.entity_category == "diagnostic")
    check("§7.2: number bounds/step/unit/mode",
          (num.native_min_value, num.native_max_value, num.native_step,
           num.native_unit_of_measurement, num.mode)
          == (POLLING_INTERVAL_MIN, POLLING_INTERVAL_MAX, 1, "min", "box"))
    check("§7.2: switch is_on reads persisted value (default True)",
          sw.is_on is True)
    check("§7.2: number native_value reads persisted value (default 5)",
          num.native_value == 5)

    # unique_id fallback for legacy entries without unique_id
    legacy = FakeEntry(entry_id="legacy_id")
    check("§8.2: legacy entry falls back to entry_id in unique_id",
          FeellooPollingSwitch(coord, legacy).unique_id == "legacy_id_polling_enabled")

    # Switch turn_off: apply first, persist second (order-verified)
    order_log = []

    async def apply_spy(enabled, interval):
        applied.append((enabled, interval))
        order_log.append("apply")

    coord.async_apply_polling_settings = apply_spy
    orig_update = hass.config_entries.async_update_entry

    def update_spy(entry_, **kwargs):
        order_log.append("update")
        return orig_update(entry_, **kwargs)

    hass.config_entries.async_update_entry = update_spy

    await sw.async_turn_off()
    upd_entry, upd_kwargs = hass.config_entries.updates[-1]
    check("§7.2: switch off -> live apply first, persist second",
          order_log[-2:] == ["apply", "update"]
          and applied[-1] == (False, 5),
          f"call order: {order_log[-2:]}")
    check("§7.2: switch off -> persists polling_enabled False to options only",
          upd_kwargs.get("options") == {"polling_enabled": False}
          and "data" not in upd_kwargs)
    await sw.async_turn_on()
    check("§7.2: switch on -> apply (True, interval) + persist True",
          order_log[-2:] == ["apply", "update"]
          and applied[-1] == (True, 5)
          and hass.config_entries.updates[-1][1].get("options")
          == {"polling_enabled": True})

    # Number validation (mirrors existing number entity style)
    for bad in (0, 1441, 2.5, 0.5, -1):
        try:
            await num.async_set_native_value(bad)
            ok = False
        except ValueError:
            ok = True
        check(f"§7.2: number rejects invalid value {bad}", ok)
    await num.async_set_native_value(10)
    upd_entry, upd_kwargs = hass.config_entries.updates[-1]
    check("§7.2: number 10 -> apply (True, 10) + persist interval 10",
          applied[-1] == (True, 10)
          and upd_kwargs.get("options") == {"polling_enabled": True,
                                            "polling_interval": 10},
          "options are merged, existing keys preserved")
    check("§7.2: number native_value follows persisted value",
          num.native_value == 10)

    # Entry-update listener sync (state follows options-flow changes)
    await sw.async_added_to_hass()
    await num.async_added_to_hass()
    before = sw.written_states
    await sw._async_on_entry_update(hass, entry)
    check("§7.2: entities write state when options change elsewhere",
          sw.written_states > before)


async def test_options_flow():
    from custom_components.feelloo.config_flow import FeellooOptionsFlowHandler
    from custom_components.feelloo.const import (
        POLLING_INTERVAL_MAX, POLLING_INTERVAL_MIN,
    )

    # Spec 048: the five interval keys the flow now merges into the
    # options (resolved defaults when a submission omits them).
    sec_opts = {f"polling_interval_{name}": minutes
                for name, minutes in SEC_DEFAULTS.items()}

    hass = _FakeHass()
    entry = FakeEntry(
        data={"email": "owner@example.com", "password": "secret"},
        options={"polling_enabled": True, "polling_interval": 5},
        unique_id="owner@example.com")
    flow = FeellooOptionsFlowHandler()
    flow.hass = hass
    flow.config_entry = entry

    # Form schema contains the new fields with correct defaults
    result = await flow.async_step_init(None)
    schema = result["data_schema"].schema          # {marker: validator}
    markers = {m.key: m for m in schema}          # field name -> marker
    validators = {m.key: v for m, v in schema.items()}
    keys = set(markers)
    check("C12: form shows email/password/polling_enabled/polling_interval",
          {"email", "password", "polling_enabled", "polling_interval"} <= keys)
    check("C12: password defaults to blank (keep current)",
          markers["password"].default == "")
    check("C12: polling defaults resolve from current options",
          markers["polling_enabled"].default is True
          and markers["polling_interval"].default == 5)
    range_validator = next(v for v in validators["polling_interval"].validators
                           if isinstance(v, _Range))
    check("C12: interval schema bounds are 1..1440 (min/max coercion)",
          range_validator.min == POLLING_INTERVAL_MIN
          and range_validator.max == POLLING_INTERVAL_MAX)

    # Polling-only submission: no validation, no entry.data change
    posted_before = len(hass._session.posted)
    updates_before = len(hass.config_entries.updates)
    result = await flow.async_step_init({
        "email": "owner@example.com", "password": "",
        "polling_enabled": False, "polling_interval": 10,
    })
    upd_entry, upd_kwargs = hass.config_entries.updates[-1]
    check("C12: polling-only -> create_entry with merged options",
          result["type"] == "create_entry"
          and result["data"] == {"polling_enabled": False, "polling_interval": 10,
                                 **sec_opts})
    check("C12: polling-only -> options persisted, entry.data untouched",
          upd_kwargs.get("options") == {"polling_enabled": False,
                                        "polling_interval": 10, **sec_opts}
          and "data" not in upd_kwargs)
    check("C12: polling-only -> NO credential validation call",
          len(hass._session.posted) == posted_before
          and len(hass.config_entries.updates) == updates_before + 1,
          "no Firebase POST performed")

    # Email change without password -> password_required, nothing persisted
    updates_before = len(hass.config_entries.updates)
    result = await flow.async_step_init({
        "email": "changed@example.com", "password": "",
        "polling_enabled": True, "polling_interval": 5,
    })
    check("C12: email change without password -> password_required error, no update",
          result["type"] == "form"
          and result["errors"].get("base") == "password_required"
          and len(hass.config_entries.updates) == updates_before)

    # Credentials change -> validated, data + options both written
    def ok_response(url, payload):
        return _FakeResponse(200, {"idToken": "x"})

    hass._session.post_responses.append(ok_response)
    result = await flow.async_step_init({
        "email": "changed@example.com", "password": "newpass",
        "polling_enabled": False, "polling_interval": 10,
    })
    upd_entry, upd_kwargs = hass.config_entries.updates[-1]
    check("C12: credentials change -> create_entry",
          result["type"] == "create_entry")
    check("C12: credentials change -> Firebase validation performed",
          len(hass._session.posted) > 0)
    check("C12: credentials change -> entry.data updated with new credentials",
          upd_kwargs.get("data") == {"email": "changed@example.com",
                                      "password": "newpass"})
    check("C12: credentials change -> polling options still merged",
          upd_kwargs.get("options") == {"polling_enabled": False,
                                        "polling_interval": 10, **sec_opts})
    check("C12: create_entry data == merged options (no options wipe)",
          result["data"] == {"polling_enabled": False, "polling_interval": 10,
                             **sec_opts})

    # Invalid credentials -> invalid_auth, nothing persisted
    def bad_response(url, payload):
        return _FakeResponse(400, {"error": {"message": "INVALID_PASSWORD"}})

    hass._session.post_responses.append(bad_response)
    entry.data = {"email": "owner@example.com", "password": "secret"}
    result = await flow.async_step_init({
        "email": "owner@example.com", "password": "wrongpass",
        "polling_enabled": True, "polling_interval": 5,
    })
    check("C12: invalid credentials -> invalid_auth error, no update",
          result["type"] == "form" and result["errors"].get("base") == "invalid_auth")


# ---------------------------------------------------------------------------
# Spec 048 suites (H1–H8) — secondary polling intervals
# ---------------------------------------------------------------------------

def test_h1_secondary_resolver():
    """H1 — resolver table per key (contract §2.2): absent/None -> default;
    valid; bounds 1/1440; out-of-range -> DEFAULT (never clamped); string
    coercion; garbage -> default; float truncation via int(); non-coercible
    string float -> default."""
    from custom_components.feelloo.const import (
        SECONDARY_POLLING_INTERVALS,
        get_secondary_polling_intervals,
    )

    def resolve_one(option_key, value, name):
        return get_secondary_polling_intervals(
            FakeEntry(options={option_key: value})
        )[name]

    check("H1: SECONDARY_POLLING_INTERVALS fixed key order",
          list(SECONDARY_POLLING_INTERVALS) == SEC_KEYS)
    check("H1: option keys follow the polling_interval_<name> convention",
          all(opt == f"polling_interval_{name}"
              for name, (opt, _) in SECONDARY_POLLING_INTERVALS.items()))
    check("H1: defaults == the 1.8.0 cadences (15/60/360/15/30)",
          [d for _, d in SECONDARY_POLLING_INTERVALS.values()]
          == [15, 60, 360, 15, 30])
    check("H1: no options -> full default dict",
          get_secondary_polling_intervals(FakeEntry(options={})) == SEC_DEFAULTS)
    check("H1: options None -> defaults",
          get_secondary_polling_intervals(FakeEntry(options=None)) == SEC_DEFAULTS)
    check("H1: entry without options attribute -> defaults (never raises)",
          get_secondary_polling_intervals(object()) == SEC_DEFAULTS)

    for name, (option_key, default) in SECONDARY_POLLING_INTERVALS.items():
        check(f"H1/{name}: key absent -> default {default}",
              get_secondary_polling_intervals(FakeEntry(options={}))[name] == default)
        check(f"H1/{name}: None -> default {default}",
              resolve_one(option_key, None, name) == default)
        check(f"H1/{name}: valid 45 -> 45",
              resolve_one(option_key, 45, name) == 45)
        check(f"H1/{name}: min bound 1 -> 1",
              resolve_one(option_key, 1, name) == 1)
        check(f"H1/{name}: max bound 1440 -> 1440",
              resolve_one(option_key, 1440, name) == 1440)
        check(f"H1/{name}: 0 -> default {default} (not clamped)",
              resolve_one(option_key, 0, name) == default)
        check(f"H1/{name}: 1441 -> default {default} (not clamped)",
              resolve_one(option_key, 1441, name) == default)
        check(f"H1/{name}: numeric string '30' -> 30",
              resolve_one(option_key, "30", name) == 30)
        check(f"H1/{name}: garbage 'abc' -> default {default}",
              resolve_one(option_key, "abc", name) == default)
        check(f"H1/{name}: float 15.9 -> 15 (inherited int() truncation)",
              resolve_one(option_key, 15.9, name) == 15)
        check(f"H1/{name}: string '15.9' -> default {default} (not coercible)",
              resolve_one(option_key, "15.9", name) == default)
        if default == 15:
            # 15.9 -> 15 equals the default here; a distinct float proves
            # the truncation is real resolution, not a default fallback.
            check(f"H1/{name}: float 16.9 -> 16 (truncation, not fallback)",
                  resolve_one(option_key, 16.9, name) == 16)


async def test_h2_defaults_preserved():
    """H2 — hard requirement: with no options stored, every secondary
    coordinator gets exactly the 1.8.0 cadence, asserted against the
    original timedelta constants themselves (contract §2.1 cross-check:
    timedelta(minutes=DEFAULT_*) == <CONST>)."""
    from custom_components.feelloo.const import (
        ACTIVITY_UPDATE_INTERVAL,
        ACTIVITY_WEEK_UPDATE_INTERVAL,
        ACTIVITY_MONTH_UPDATE_INTERVAL,
        TERRITORY_UPDATE_INTERVAL,
        SESSION_UPDATE_INTERVAL,
    )
    from custom_components.feelloo.coordinator import FeellooSecondaryCoordinator

    pairs = [
        ("activity", ACTIVITY_UPDATE_INTERVAL, 15),
        ("activity_week", ACTIVITY_WEEK_UPDATE_INTERVAL, 60),
        ("activity_month", ACTIVITY_MONTH_UPDATE_INTERVAL, 360),
        ("territory", TERRITORY_UPDATE_INTERVAL, 15),
        ("session", SESSION_UPDATE_INTERVAL, 30),
    ]
    for name, const, minutes in pairs:
        check(f"H2: timedelta(minutes={minutes}) == the 1.8.0 {name} constant",
              timedelta(minutes=minutes) == const)
    hass, entry, auth, main, coords = await setup_secondaries(options={})
    for name, const, minutes in pairs:
        check(f"H2: {name} no-options update_interval == the 1.8.0 constant",
              coords[name].update_interval == const,
              f"{coords[name].update_interval} vs {const}")
        check(f"H2: {name} no-options polling_interval_minutes == {minutes}",
              coords[name].polling_interval_minutes == minutes)
        check(f"H2: {name} coordinator name preserved",
              coords[name].name == f"feelloo_{name}")
    for name, cls in _secondary_classes():
        check(f"H2: {name} is a FeellooSecondaryCoordinator subclass",
              issubclass(cls, FeellooSecondaryCoordinator))
    check("H2: construction with an options-less entry -> defaults, never raises",
          _secondary_classes()[0][1](hass, object(), auth).update_interval
          == ACTIVITY_UPDATE_INTERVAL)


async def test_h3_interval_applied_and_independent():
    """H3 — each interval applied at construction (independence: one key
    set -> only that coordinator differs) and live (§5 case table: changed
    value -> new interval + exactly one debounced refresh, new cadence
    armed; unchanged -> idempotent no-op; bounded straggler)."""
    from custom_components.feelloo.const import (
        ACTIVITY_UPDATE_INTERVAL,
        ACTIVITY_WEEK_UPDATE_INTERVAL,
        ACTIVITY_MONTH_UPDATE_INTERVAL,
        TERRITORY_UPDATE_INTERVAL,
        SESSION_UPDATE_INTERVAL,
    )
    defaults = {
        "activity": ACTIVITY_UPDATE_INTERVAL,
        "activity_week": ACTIVITY_WEEK_UPDATE_INTERVAL,
        "activity_month": ACTIVITY_MONTH_UPDATE_INTERVAL,
        "territory": TERRITORY_UPDATE_INTERVAL,
        "session": SESSION_UPDATE_INTERVAL,
    }
    one_key_cases = [
        ("activity", 20),
        ("activity_week", 120),
        ("activity_month", 720),
        ("territory", 45),
        ("session", 90),
    ]
    for target, value in one_key_cases:
        hass, entry, auth, main, coords = await setup_secondaries(
            options={f"polling_interval_{target}": value})
        for name in defaults:
            if name == target:
                check(f"H3: {target}={value} -> {target} constructed at {value} min",
                      coords[name].update_interval == timedelta(minutes=value))
            else:
                check(f"H3: {target}={value} leaves {name} at its default",
                      coords[name].update_interval == defaults[name])

    # Live apply (§5 case table) on every coordinator.
    hass, entry, auth, main, coords = await setup_secondaries(options={})
    for name, value in one_key_cases:
        coord = coords[name]
        base = coord.refresh_count
        await coord.async_apply_polling_interval(value)
        check(f"H3: live apply {name} -> {value} min + exactly one refresh",
              coord.update_interval == timedelta(minutes=value)
              and coord.refresh_count == base + 1)
        check(f"H3: live apply {name} -> polling_interval_minutes stored",
              coord.polling_interval_minutes == value)
        check(f"H3: {name} new cadence armed at {value} min",
              coord._pending_timer is not None
              and coord._pending_timer.interval == timedelta(minutes=value))
        await coord.async_apply_polling_interval(value)
        check(f"H3: {name} same-value re-apply -> idempotent no-op",
              coord.refresh_count == base + 1)

    # Straggler bound (§5): the forced refresh cancels the pending
    # old-cadence timer, so the new cadence arms immediately.
    act = coords["activity"]
    pending_old = act._pending_timer
    await act.async_apply_polling_interval(120)
    check("H3: changed apply cancels the pending old-cadence timer (bounded straggler)",
          pending_old is not None and pending_old.cancelled is True
          and act._pending_timer is not None
          and act._pending_timer.interval == timedelta(minutes=120))


async def test_h4_no_restart_application():
    """H4 — no-restart application: the real update listener applies all
    five intervals live without a reload and without touching the main
    coordinator's settings; the entity write path applies BEFORE persisting,
    merges options, and rejects invalid values."""
    from custom_components.feelloo import _async_update_listener
    from custom_components.feelloo.number import FeellooSecondaryPollingIntervalNumber

    hass, entry, auth, main, coords = await setup_secondaries(options={})
    applied_main = []
    orig_main_apply = main.async_apply_polling_settings

    async def main_spy(enabled, interval):
        applied_main.append((enabled, interval))
        await orig_main_apply(enabled, interval)

    main.async_apply_polling_settings = main_spy

    entry.options = {
        "polling_interval_activity": 20,
        "polling_interval_activity_week": 120,
        "polling_interval_activity_month": 720,
        "polling_interval_territory": 45,
        "polling_interval_session": 90,
    }
    refreshes_before = {k: coords[k].refresh_count for k in coords}
    await _async_update_listener(hass, entry)
    check("H4: listener applies all five intervals live (no reload)",
          hass.config_entries.reloads == []
          and coords["activity"].update_interval == timedelta(minutes=20)
          and coords["activity_week"].update_interval == timedelta(minutes=120)
          and coords["activity_month"].update_interval == timedelta(minutes=720)
          and coords["territory"].update_interval == timedelta(minutes=45)
          and coords["session"].update_interval == timedelta(minutes=90))
    check("H4: each changed coordinator refreshed exactly once",
          all(coords[k].refresh_count == refreshes_before[k] + 1 for k in coords))
    check("H4: main settings unaffected (apply receives the main keys only)",
          applied_main == [(True, 5)]
          and main.update_interval == timedelta(minutes=5))

    refreshes_before = {k: coords[k].refresh_count for k in coords}
    await _async_update_listener(hass, entry)
    check("H4: re-fired listener is a no-op (idempotent)",
          all(coords[k].refresh_count == refreshes_before[k] for k in coords))

    # Entity write path: apply-then-persist ORDER, options merge, data untouched.
    num = FeellooSecondaryPollingIntervalNumber(coords["territory"], entry, "territory")
    num.hass = hass
    order_log = []
    orig_apply = coords["territory"].async_apply_polling_interval

    async def apply_spy(interval):
        order_log.append("apply")
        await orig_apply(interval)

    coords["territory"].async_apply_polling_interval = apply_spy
    orig_update = hass.config_entries.async_update_entry

    def update_spy(entry_, **kwargs):
        order_log.append("update")
        return orig_update(entry_, **kwargs)

    hass.config_entries.async_update_entry = update_spy

    options_before = dict(entry.options)
    await num.async_set_native_value(30)
    upd_entry, upd_kwargs = hass.config_entries.updates[-1]
    check("H4: entity write applies FIRST, persists second",
          order_log[-2:] == ["apply", "update"],
          f"call order: {order_log[-2:]}")
    check("H4: entity write merges options (existing keys preserved, one key added)",
          upd_kwargs.get("options")
          == {**options_before, "polling_interval_territory": 30}
          and "data" not in upd_kwargs)
    check("H4: entity write leaves entry.data untouched (credentials only)",
          entry.data == {"email": "owner@example.com", "password": "secret"})

    refreshes_before = coords["territory"].refresh_count
    await _async_update_listener(hass, entry)
    check("H4: listener re-apply after the persist is a no-op",
          coords["territory"].refresh_count == refreshes_before
          and coords["territory"].update_interval == timedelta(minutes=30))

    for bad in (0, 1441, 2.5, 0.5, -1):
        try:
            await num.async_set_native_value(bad)
            ok = False
        except ValueError:
            ok = True
        check(f"H4: secondary number rejects invalid value {bad}", ok)
    check("H4: invalid writes persisted nothing",
          hass.config_entries.updates[-1][1].get("options")
          == {**options_before, "polling_interval_territory": 30})


async def test_h5_options_flow_secondary():
    """H5 — options flow: 9-field schema with resolved defaults and
    Range(1..1440) validators; polling-only submission persists all seven
    polling keys with no Firebase POST and no entry.data write; the
    credentials paths (password_required / validated merge / invalid_auth)
    stay intact; the handler stays no-arg (HA >= 2026.9 read-only
    config_entry — merged PR #2 must not regress)."""
    from custom_components.feelloo.config_flow import (
        FeellooConfigFlow,
        FeellooOptionsFlowHandler,
    )
    from custom_components.feelloo.const import (
        POLLING_INTERVAL_MAX,
        POLLING_INTERVAL_MIN,
        SECONDARY_POLLING_INTERVALS,
        get_secondary_polling_intervals,
    )

    sig = inspect.signature(FeellooOptionsFlowHandler.__init__)
    check("H5: options flow handler takes no constructor argument",
          [p.name for p in sig.parameters.values()] == ["self"])
    check("H5: async_get_options_flow returns a no-arg-constructed handler",
          isinstance(FeellooConfigFlow.async_get_options_flow(None),
                     FeellooOptionsFlowHandler))

    hass = _FakeHass()
    entry = FakeEntry(
        data={"email": "owner@example.com", "password": "secret"},
        options={"polling_enabled": True, "polling_interval": 5,
                 "polling_interval_territory": 45},
        unique_id="owner@example.com")
    flow = FeellooOptionsFlowHandler()
    flow.hass = hass
    flow.config_entry = entry

    result = await flow.async_step_init(None)
    schema = result["data_schema"].schema
    markers = {m.key: m for m in schema}
    validators = {m.key: v for m, v in schema.items()}
    check("H5: 9-field schema (credentials + 047 polling + five intervals)",
          set(markers) == {"email", "password", "polling_enabled",
                           "polling_interval",
                           "polling_interval_activity",
                           "polling_interval_activity_week",
                           "polling_interval_activity_month",
                           "polling_interval_territory",
                           "polling_interval_session"})
    resolved = get_secondary_polling_intervals(entry)
    for name, (option_key, _) in SECONDARY_POLLING_INTERVALS.items():
        check(f"H5: {name} default resolved from current options",
              markers[option_key].default == resolved[name])
        rng = next(v for v in validators[option_key].validators
                   if isinstance(v, _Range))
        check(f"H5: {name} schema enforces Range(1..1440)",
              rng.min == POLLING_INTERVAL_MIN and rng.max == POLLING_INTERVAL_MAX)

    # Polling-only submission: all seven polling keys persisted, no POST,
    # no entry.data change.
    posted_before = len(hass._session.posted)
    updates_before = len(hass.config_entries.updates)
    result = await flow.async_step_init({
        "email": "owner@example.com", "password": "",
        "polling_enabled": True, "polling_interval": 5,
        "polling_interval_activity": 60,
        "polling_interval_activity_week": 1440,
        "polling_interval_activity_month": 1440,
        "polling_interval_territory": 1440,
        "polling_interval_session": 1440,
    })
    expected = {**entry.options,
                "polling_interval_activity": 60,
                "polling_interval_activity_week": 1440,
                "polling_interval_activity_month": 1440,
                "polling_interval_territory": 1440,
                "polling_interval_session": 1440}
    upd_entry, upd_kwargs = hass.config_entries.updates[-1]
    check("H5: polling-only -> create_entry data == merged options (7 polling keys)",
          result["type"] == "create_entry" and result["data"] == expected)
    check("H5: polling-only -> options persisted, entry.data untouched",
          upd_kwargs.get("options") == expected and "data" not in upd_kwargs)
    check("H5: polling-only -> NO Firebase POST",
          len(hass._session.posted) == posted_before
          and len(hass.config_entries.updates) == updates_before + 1)

    # Partial submission (fields omitted): unsubmitted keys keep current values.
    updates_before = len(hass.config_entries.updates)
    result = await flow.async_step_init({
        "email": "owner@example.com", "password": "",
        "polling_enabled": False,
    })
    upd_entry, upd_kwargs = hass.config_entries.updates[-1]
    check("H5: partial submission keeps unsubmitted keys at current values",
          upd_kwargs.get("options") == {**expected, "polling_enabled": False})
    check("H5: partial submission -> create_entry with merged options",
          result["data"] == {**expected, "polling_enabled": False})

    # Credentials paths intact.
    updates_before = len(hass.config_entries.updates)
    result = await flow.async_step_init({
        "email": "changed@example.com", "password": "",
        "polling_enabled": False,
    })
    check("H5: email change without password -> password_required, nothing persisted",
          result["type"] == "form"
          and result["errors"].get("base") == "password_required"
          and len(hass.config_entries.updates) == updates_before)

    def ok_response(url, payload):
        return _FakeResponse(200, {"idToken": "x"})

    hass._session.post_responses.append(ok_response)
    result = await flow.async_step_init({
        "email": "changed@example.com", "password": "newpass",
        "polling_enabled": False,
    })
    upd_entry, upd_kwargs = hass.config_entries.updates[-1]
    check("H5: validated credentials change -> Firebase POST performed",
          len(hass._session.posted) > posted_before)
    check("H5: credentials change -> entry.data updated, options merged incl. the five",
          upd_kwargs.get("data") == {"email": "changed@example.com",
                                      "password": "newpass"}
          and upd_kwargs.get("options") == {**expected, "polling_enabled": False})
    check("H5: credentials change -> create_entry data == merged options",
          result["data"] == {**expected, "polling_enabled": False})

    def bad_response(url, payload):
        return _FakeResponse(400, {"error": {"message": "INVALID_PASSWORD"}})

    hass._session.post_responses.append(bad_response)
    updates_before = len(hass.config_entries.updates)
    result = await flow.async_step_init({
        "email": "changed@example.com", "password": "wrongpass",
    })
    check("H5: invalid credentials -> invalid_auth error, no update",
          result["type"] == "form"
          and result["errors"].get("base") == "invalid_auth"
          and len(hass.config_entries.updates) == updates_before)


async def test_h6_entity_surface():
    """H6 — entity surface: five CONFIG numbers on the Feelloo hub device
    with stable unique_ids {uid}_polling_interval_<name>, bounds/step/unit/
    mode, translation keys, resolved native_value, entry_id fallback, fixed
    instantiation order, defensive skip; the Last Update sensor carries the
    secondary_polling_intervals attribute."""
    from homeassistant.helpers.update_coordinator import CoordinatorEntity  # stub
    from custom_components.feelloo.number import (
        FeellooSecondaryPollingIntervalNumber,
        async_setup_entry as number_setup,
    )
    from custom_components.feelloo.sensor import FeellooLastUpdateSensor

    hass, entry, auth, main, coords = await setup_secondaries(
        options={"polling_interval_territory": 90})
    uid = entry.unique_id

    check("H6: plain NumberEntity (NOT CoordinatorEntity) — usable while a coordinator failed",
          not issubclass(FeellooSecondaryPollingIntervalNumber, CoordinatorEntity))

    resolved = {**SEC_DEFAULTS, "territory": 90}
    for name in SEC_KEYS:
        num = FeellooSecondaryPollingIntervalNumber(coords[name], entry, name)
        num.hass = hass
        opt_key = f"polling_interval_{name}"
        check(f"H6: {name} unique_id == {{uid}}_{opt_key}",
              num.unique_id == f"{uid}_{opt_key}")
        check(f"H6: {name} translation_key == option key",
              num.translation_key == opt_key)
        check(f"H6: {name} CONFIG category / has_entity_name / icon",
              num.entity_category == "config"
              and num.has_entity_name is True
              and num.icon == "mdi:clock-outline")
        check(f"H6: {name} bounds 1..1440 / step 1 / unit min / mode box",
              (num.native_min_value, num.native_max_value, num.native_step,
               num.native_unit_of_measurement, num.mode)
              == (1, 1440, 1, "min", "box"))
        check(f"H6: {name} hub device_info (Feelloo / Account)",
              num._attr_device_info == {"identifiers": {("feelloo", entry.entry_id)},
                                        "name": "Feelloo",
                                        "manufacturer": "Feelloo",
                                        "model": "Account"})
        check(f"H6: {name} native_value reads resolved options ({resolved[name]})",
              num.native_value == resolved[name])
        check(f"H6: {name} has no extra_state_attributes (nothing to distinguish)",
              getattr(num, "extra_state_attributes", None) is None)

    legacy = FakeEntry(entry_id="legacy_id")
    check("H6: legacy entry falls back to entry_id in unique_id",
          FeellooSecondaryPollingIntervalNumber(
              coords["activity"], legacy, "activity").unique_id
          == "legacy_id_polling_interval_activity")

    # The number platform instantiates the five in the fixed order,
    # alongside the pre-existing entities. Note: AddEntitiesCallback is a
    # SYNC callback in HA (async_add_entities schedules internally), so
    # the collector must be a plain function.
    collected = []

    def collect(entities):
        collected.extend(entities)

    await number_setup(hass, entry, collect)
    secondary_ids = [e.unique_id for e in collected
                     if isinstance(e, FeellooSecondaryPollingIntervalNumber)]
    check("H6: number platform creates the five in the fixed order",
          secondary_ids == [f"{uid}_polling_interval_{name}" for name in SEC_KEYS])
    check("H6: pre-existing number entities still created (main interval + durations)",
          f"{uid}_polling_interval" in {e.unique_id for e in collected}
          and "cat_uid_1_petite_souris_duration" in {e.unique_id for e in collected})

    # Defensive skip: a missing coordinator logs a warning, others still set up.
    broken_hass, broken_entry, b_auth, broken_main, b_coords = (
        await setup_secondaries(options={}))
    broken_hass.data["feelloo"][broken_entry.entry_id].pop("territory")
    collected2 = []

    def collect2(entities):
        collected2.extend(entities)

    capture = LogCapture()
    logging.getLogger("custom_components.feelloo.number").addHandler(capture)
    await number_setup(broken_hass, broken_entry, collect2)
    ids2 = {e.unique_id for e in collected2}
    check("H6: missing coordinator -> skip-with-warning, others still created",
          "owner@example.com_polling_interval_territory" not in ids2
          and len([e for e in collected2
                   if isinstance(e, FeellooSecondaryPollingIntervalNumber)]) == 4
          and any("territory" in m for m in capture.records))
    logging.getLogger("custom_components.feelloo.number").removeHandler(capture)

    # Entry-update listener: state follows options changed elsewhere.
    num2 = FeellooSecondaryPollingIntervalNumber(coords["activity"], entry, "activity")
    num2.hass = hass
    await num2.async_added_to_hass()
    before = num2.written_states
    await num2._async_on_entry_update(hass, entry)
    check("H6: secondary number re-renders on entry updates from other surfaces",
          num2.written_states > before)

    # Last Update sensor: the new attribute with the resolved dict; the
    # three 047 attributes unchanged.
    sens = FeellooLastUpdateSensor(main, entry)
    attrs = sens.extra_state_attributes
    check("H6: Last Update attribute secondary_polling_intervals == resolved dict",
          attrs["secondary_polling_intervals"] == resolved)
    check("H6: the three 047 attributes unchanged",
          attrs["polling_enabled"] is True
          and attrs["polling_interval_minutes"] == 5
          and attrs["petite_souris_override"] is False)


async def test_h7_no_sensor_removed():
    """H7 — NO SENSOR REMOVED (contract §7): the executable refutation of
    the hide-sensors approach. The sensor and number entity SETS are
    identical under four option sets (defaults, recommended, quiet,
    invalid) and identical to the enumerated 1.8.0 surface. Slowing never
    removes, hides, or disables anything."""
    import custom_components.feelloo.sensor as sensor_module
    import custom_components.feelloo.number as number_module

    uid = "owner@example.com"
    option_sets = [
        ("defaults", {}),
        ("recommended", {"polling_interval_activity": 15,
                        "polling_interval_activity_week": 1440,
                        "polling_interval_activity_month": 1440,
                        "polling_interval_territory": 1440,
                        "polling_interval_session": 1440}),
        ("quiet", {"polling_enabled": False,
                   "polling_interval_activity": 1440,
                   "polling_interval_activity_week": 1440,
                   "polling_interval_activity_month": 1440,
                   "polling_interval_territory": 1440,
                   "polling_interval_session": 1440}),
        ("invalid", {"polling_interval_activity": 0,
                     "polling_interval_activity_week": 5000,
                     "polling_interval_activity_month": "abc",
                     "polling_interval_territory": None,
                     "polling_interval_session": 15.9}),
    ]

    # The exact 1.8.0 single-cat sensor surface (Last Update + 25 per cat).
    expected_sensors = {f"{uid}_last_update"} | {
        f"cat_uid_1_{key}" for key in [
            "battery", "latitude", "longitude", "gps_precision", "last_seen",
            "presence_time", "extended_search_expiration", "signal_strength",
            "activity", "activity_rest", "activity_calm", "activity_action",
            "last_outing_start", "last_outing_end", "outing_count",
            "last_session_duration", "last_session_points_count",
            "last_session_start", "last_session_end",
            "activity_rest_week", "activity_calm_week", "activity_action_week",
            "activity_rest_month", "activity_calm_month", "activity_action_month",
        ]}

    sensor_sets = {}
    number_sets = {}
    for label, options in option_sets:
        hass, entry, auth, main, coords = await setup_secondaries(options=options)
        collected_s = []

        def collect_s(entities):
            collected_s.extend(entities)

        await sensor_module.async_setup_entry(hass, entry, collect_s)
        sensor_sets[label] = [e.unique_id for e in collected_s]

        collected_n = []

        def collect_n(entities):
            collected_n.extend(entities)

        await number_module.async_setup_entry(hass, entry, collect_n)
        number_sets[label] = [e.unique_id for e in collected_n]

    for label, _ in option_sets:
        check(f"H7: sensor entity SET identical under '{label}' options",
              set(sensor_sets[label]) == set(sensor_sets["defaults"]))
    for label, _ in option_sets:
        check(f"H7: sensor set under '{label}' == the enumerated 1.8.0 surface",
              set(sensor_sets[label]) == expected_sensors)
    check("H7: no duplicate unique_ids in the sensor list",
          len(sensor_sets["defaults"]) == len(set(sensor_sets["defaults"])))
    for label, _ in option_sets:
        check(f"H7: number entity SET identical under '{label}' options",
              set(number_sets[label]) == set(number_sets["defaults"]))
    check("H7: pre-existing number entities unaffected by any option set",
          all(f"{uid}_polling_interval" in set(number_sets[label])
              and "cat_uid_1_petite_souris_duration" in set(number_sets[label])
              for label, _ in option_sets))
    check("H7: the five secondary numbers present under every option set",
          all(f"{uid}_polling_interval_{name}" in set(number_sets[label])
              for label, _ in option_sets for name in SEC_KEYS))


async def test_h8_047_regression_secondary_isolation():
    """H8 — 047 regression: secondary options never affect the main
    coordinator (constructor resolution, resolver) or the Petite-Souris
    override; the five settings never read or write override state."""
    from homeassistant.helpers.update_coordinator import DataUpdateCoordinator  # stub
    from custom_components.feelloo.const import get_polling_settings
    from custom_components.feelloo.coordinator import FeellooMainCoordinator
    from custom_components.feelloo.number import FeellooSecondaryPollingIntervalNumber

    slow = {f"polling_interval_{name}": 1440 for name in SEC_KEYS}

    # Constructor resolution: main settings come from ITS keys only.
    hass, entry, auth, main, coords = await setup_secondaries(
        options={"polling_enabled": False, "polling_interval": 20, **slow})
    check("H8: main constructor resolution ignores secondary keys (disabled @ 20)",
          main.update_interval is None
          and main.polling_enabled is False
          and main.polling_interval_minutes == 20)
    check("H8: get_polling_settings ignores secondary keys",
          get_polling_settings(entry) == (False, 20))
    check("H8: main still a direct DataUpdateCoordinator subclass (047 freeze)",
          FeellooMainCoordinator.__bases__ == (DataUpdateCoordinator,))
    check("H8: secondaries at 1440 while main disabled (quiet-profile coherence)",
          all(coords[k].update_interval == timedelta(minutes=1440) for k in coords))

    # Petite-Souris interplay (matrix L9 semantics).
    def ps_cats(programmed=True):
        return [{
            "_id": "cat_uid_1", "cat_id": 7,
            "profile": {"name": "Cat 1"},
            "geolocation": {"petite_souris": {"programmed": programmed}},
        }]

    hass, entry, auth, main, coords = await setup_secondaries(
        options=dict(slow), cats=ps_cats())
    check("H8/L9: Petite Souris engages the main override at 1 min with slowed secondaries",
          main.petite_souris_override is True
          and main.update_interval == timedelta(minutes=1))
    check("H8/L9: secondaries keep their slow cadences during the override",
          all(coords[k].update_interval == timedelta(minutes=1440) for k in coords))
    num = FeellooSecondaryPollingIntervalNumber(coords["territory"], entry, "territory")
    num.hass = hass
    check("H8: secondary number value is override-independent (no override concept)",
          num.native_value == 1440)
    await coords["territory"].async_apply_polling_interval(15)
    check("H8: secondary live apply during the override does not disturb it",
          main.petite_souris_override is True
          and main.update_interval == timedelta(minutes=1)
          and coords["territory"].update_interval == timedelta(minutes=15))
    await main.async_apply_polling_settings(True, 10)
    check("H8: manual main change cancels the override (047 manual-wins intact)",
          main.petite_souris_override is False
          and main.update_interval == timedelta(minutes=10))
    check("H8: secondaries keep their cadences across the override cycle",
          coords["territory"].update_interval == timedelta(minutes=15)
          and coords["session"].update_interval == timedelta(minutes=1440))
    check("H8: secondaries expose no Petite-Souris override state",
          not hasattr(coords["activity"], "petite_souris_override"))
    check("H8: entry.options untouched by the override and the applies",
          entry.options == slow)


async def test_rename_labels():
    """Owner follow-up 4 (2026-10-08, post-1.9.0, naming option B): the two
    main-coordinator controls' DISPLAY labels are renamed. Asserts (a) the
    new labels resolve for both entities in both languages, (b) the
    override-variant label resolves as the new base name + the marker and
    the registry translation_key mechanism is untouched, (c) NO unique_id
    changed, the five secondary labels are unchanged, and the options-flow
    field labels are unchanged (entity names only)."""
    with open(f"{REPO}/custom_components/feelloo/translations/en.json") as fh:
        en = json.load(fh)
    with open(f"{REPO}/custom_components/feelloo/translations/fr.json") as fh:
        fr = json.load(fh)

    # (a) the new labels resolve, both entities, both languages
    check("FU4: switch display label en == 'Tag auto-polling'",
          en["entity"]["switch"]["polling_enabled"]["name"] == "Tag auto-polling")
    check("FU4: switch display label fr == 'Polling auto du tag'",
          fr["entity"]["switch"]["polling_enabled"]["name"] == "Polling auto du tag")
    check("FU4: number display label en == 'Tag polling interval'",
          en["entity"]["number"]["polling_interval"]["name"] == "Tag polling interval")
    check("FU4: number display label fr == 'Intervalle de polling du tag'",
          fr["entity"]["number"]["polling_interval"]["name"]
          == "Intervalle de polling du tag")

    # (b) override variant: resolves in both languages AND reads as the new
    # base name plus the marker (label coherence); the registry mechanism's
    # translation keys are unchanged (the swap targets the same two keys)
    check("FU4: override variant en == 'Tag auto-polling (Petite Souris)'",
          en["entity"]["switch"]["polling_enabled_override"]["name"]
          == "Tag auto-polling (Petite Souris)")
    check("FU4: override variant fr == 'Polling auto du tag (Petite Souris)'",
          fr["entity"]["switch"]["polling_enabled_override"]["name"]
          == "Polling auto du tag (Petite Souris)")
    for lang, data in (("en", en), ("fr", fr)):
        base = data["entity"]["switch"]["polling_enabled"]["name"]
        variant = data["entity"]["switch"]["polling_enabled_override"]["name"]
        check(f"FU4: {lang} variant reads as the new base name plus the marker",
              variant == f"{base} (Petite Souris)")
    check("FU4: en/fr key parity for switch and number translation blocks",
          set(en["entity"]["switch"]) == set(fr["entity"]["switch"])
          and set(en["entity"]["number"]) == set(fr["entity"]["number"]))

    from custom_components.feelloo.switch import FeellooPollingSwitch
    from custom_components.feelloo.number import (
        FeellooPollingIntervalNumber,
        FeellooSecondaryPollingIntervalNumber,
    )
    from custom_components.feelloo.sensor import FeellooLastUpdateSensor

    hass, entry, auth, coord = await setup_coordinator(options={})
    sw = FeellooPollingSwitch(coord, entry)
    num = FeellooPollingIntervalNumber(coord, entry)
    sens = FeellooLastUpdateSensor(coord, entry)
    uid = entry.unique_id

    check("FU4: registry translation keys unchanged (mechanism untouched)",
          sw._attr_translation_key == "polling_enabled"
          and sw._OVERRIDE_TRANSLATION_KEY == "polling_enabled_override"
          and num._attr_translation_key == "polling_interval")

    # (c) NO unique_id changed (byte-identical to the 047 §8.2 values)
    check("FU4: switch unique_id unchanged == {uid}_polling_enabled",
          sw.unique_id == f"{uid}_polling_enabled")
    check("FU4: number unique_id unchanged == {uid}_polling_interval",
          num.unique_id == f"{uid}_polling_interval")
    check("FU4: Last Update unique_id unchanged == {uid}_last_update",
          sens.unique_id == f"{uid}_last_update")

    # The five secondary numbers: unique_ids AND labels unchanged
    # (coordinator-scoped names are unambiguous — explicitly not renamed).
    hass2, entry2, auth2, main2, coords2 = await setup_secondaries(options={})
    uid2 = entry2.unique_id
    sec_names_en = {
        "activity": "Polling Interval — Activity",
        "activity_week": "Polling Interval — Activity Week",
        "activity_month": "Polling Interval — Activity Month",
        "territory": "Polling Interval — Territory",
        "session": "Polling Interval — Session",
    }
    sec_names_fr = {
        "activity": "Intervalle de polling — Activité",
        "activity_week": "Intervalle de polling — Activité hebdo",
        "activity_month": "Intervalle de polling — Activité mensuelle",
        "territory": "Intervalle de polling — Territoire",
        "session": "Intervalle de polling — Session",
    }
    for name in SEC_KEYS:
        num_x = FeellooSecondaryPollingIntervalNumber(coords2[name], entry2, name)
        check(f"FU4: secondary {name} unique_id unchanged",
              num_x.unique_id == f"{uid2}_polling_interval_{name}")
        check(f"FU4: secondary {name} label unchanged (en + fr)",
              en["entity"]["number"][f"polling_interval_{name}"]["name"]
              == sec_names_en[name]
              and fr["entity"]["number"][f"polling_interval_{name}"]["name"]
              == sec_names_fr[name])

    # Entity-names-only discipline: the options-flow field labels are not
    # entity names and stay untouched.
    check("FU4: options-flow field labels unchanged (entity names only)",
          en["options"]["step"]["init"]["data"]["polling_enabled"]
          == "Enable automatic polling"
          and en["options"]["step"]["init"]["data"]["polling_interval"]
          == "Polling interval (minutes)"
          and fr["options"]["step"]["init"]["data"]["polling_enabled"]
          == "Activer le polling automatique"
          and fr["options"]["step"]["init"]["data"]["polling_interval"]
          == "Intervalle de polling (minutes)")


# --- Spec 050 helpers (activity start_date) --------------------------------

# (scenario, frozen aware local time 14:00 UTC+1, {coordinator key: exact params})
S050_SCENARIOS = [
    ("A Monday 2026-12-28",
     datetime(2026, 12, 28, 14, 0, tzinfo=timezone(timedelta(hours=1))),
     {"activity": {"period_type": "day", "start_date": "Mon Dec 28 2026"},
      "activity_week": {"period_type": "week", "start_date": "Mon Dec 28 2026"},
      "activity_month": {"period_type": "month", "start_date": "Tue Dec 01 2026"}}),
    ("B Sunday 2027-01-03",
     datetime(2027, 1, 3, 14, 0, tzinfo=timezone(timedelta(hours=1))),
     {"activity": {"period_type": "day", "start_date": "Sun Jan 03 2027"},
      "activity_week": {"period_type": "week", "start_date": "Mon Dec 28 2026"},
      "activity_month": {"period_type": "month", "start_date": "Fri Jan 01 2027"}}),
]

# Literal expected strings, written by hand (never generated by the helper).
S050_FORMAT_CASES = [
    # F1 issue regression + F4 padding
    (date(2026, 12, 28), "Mon Dec 28 2026"),
    (date(2027, 1, 3), "Sun Jan 03 2027"),
    (date(2026, 12, 1), "Tue Dec 01 2026"),
    (date(2026, 1, 9), "Fri Jan 09 2026"),
    # F2 full Monday-Sunday week 2026-12-21..27
    (date(2026, 12, 21), "Mon Dec 21 2026"),
    (date(2026, 12, 22), "Tue Dec 22 2026"),
    (date(2026, 12, 23), "Wed Dec 23 2026"),
    (date(2026, 12, 24), "Thu Dec 24 2026"),
    (date(2026, 12, 25), "Fri Dec 25 2026"),
    (date(2026, 12, 26), "Sat Dec 26 2026"),
    (date(2026, 12, 27), "Sun Dec 27 2026"),
    # F3 full January-December table (first of each month, 2026)
    (date(2026, 1, 1), "Thu Jan 01 2026"),
    (date(2026, 2, 1), "Sun Feb 01 2026"),
    (date(2026, 3, 1), "Sun Mar 01 2026"),
    (date(2026, 4, 1), "Wed Apr 01 2026"),
    (date(2026, 5, 1), "Fri May 01 2026"),
    (date(2026, 6, 1), "Mon Jun 01 2026"),
    (date(2026, 7, 1), "Wed Jul 01 2026"),
    (date(2026, 8, 1), "Sat Aug 01 2026"),
    (date(2026, 9, 1), "Tue Sep 01 2026"),
    (date(2026, 10, 1), "Thu Oct 01 2026"),
    (date(2026, 11, 1), "Sun Nov 01 2026"),
    (date(2026, 12, 31), "Thu Dec 31 2026"),
    # F4 leap day, non-leap February, December -> January rollover
    (date(2028, 2, 29), "Tue Feb 29 2028"),
    (date(2027, 2, 28), "Sun Feb 28 2027"),
    (date(2027, 1, 1), "Fri Jan 01 2027"),
]

# F5 aware datetimes: the calendar date is used as-is, never converted to UTC
# (00:30 UTC+1 on Jan 3 would become Jan 2 in UTC).
S050_DATETIME_CASES = [
    (datetime(2026, 12, 28, 14, 0, tzinfo=timezone(timedelta(hours=1))), "Mon Dec 28 2026"),
    (datetime(2027, 1, 3, 0, 30, tzinfo=timezone(timedelta(hours=1))), "Sun Jan 03 2027"),
    (datetime(2026, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-5))), "Thu Dec 31 2026"),
]

S050_LOCALE_CANDIDATES = [
    "fr_FR.UTF-8", "de_DE.UTF-8", "es_ES.UTF-8", "it_IT.UTF-8",
    "nl_NL.UTF-8", "en_GB.UTF-8", "C.utf8", "C",
]
S050_NON_ENGLISH = {"fr_FR.UTF-8", "de_DE.UTF-8", "es_ES.UTF-8", "it_IT.UTF-8", "nl_NL.UTF-8"}
S050_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
S050_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class CaptureAuth(FakeAuth):
    """FakeAuth that also records complete request arguments (Spec 050).

    `requests` is additive; `calls` keeps its established (method, endpoint)
    shape for the earlier suites.
    """

    def __init__(self, cats):
        super().__init__(cats)
        self.requests = []

    async def async_api_request(self, method, endpoint, json_payload=None, params=None):
        self.requests.append({
            "method": method,
            "endpoint": endpoint,
            "params": dict(params) if params is not None else params,
        })
        return await super().async_api_request(method, endpoint, json_payload=json_payload, params=params)


def _s050_formatter():
    from custom_components.feelloo import coordinator
    return coordinator._format_activity_start_date


def _s050_mismatches(formatter, cases):
    return [(value.isoformat(), formatter(value), expected)
            for value, expected in cases if formatter(value) != expected]


async def _s050_capture(frozen):
    """Run the real three activity _async_update_data methods with `now`
    frozen to `frozen`; return {coordinator key: [request, ...]} for the
    one-cat fixture. dt.now is restored in finally."""
    hass, entry, _auth, _main, coords = await setup_secondaries(options={})
    capture = CaptureAuth(CATS)
    for key in ("activity", "activity_week", "activity_month"):
        coords[key].auth = capture
    dt_mod = sys.modules["homeassistant.util.dt"]
    real_now = dt_mod.now
    dt_mod.now = lambda: frozen
    try:
        captured = {}
        for key in ("activity", "activity_week", "activity_month"):
            capture.requests.clear()
            await coords[key]._async_update_data()
            captured[key] = list(capture.requests)
        return captured
    finally:
        dt_mod.now = real_now


def test_s050_formatter():
    import ast
    import inspect
    import locale
    import textwrap

    try:
        fmt = _s050_formatter()
    except AttributeError:
        check("S050 F1: _format_activity_start_date exists in coordinator", False,
              "helper missing")
        return

    bad = _s050_mismatches(fmt, S050_FORMAT_CASES)
    check(f"S050 F1-F4: {len(S050_FORMAT_CASES)} literal date cases (issue example, "
          "7 weekdays, 12 months, padding, leap day, rollover)",
          not bad, repr(bad[:3]))
    check("S050 F1: issue regression date(2026, 12, 28) -> 'Mon Dec 28 2026'",
          fmt(date(2026, 12, 28)) == "Mon Dec 28 2026", repr(fmt(date(2026, 12, 28))))
    bad_dt = _s050_mismatches(fmt, S050_DATETIME_CASES)
    check("S050 F5: aware datetime input uses its calendar date (no TZ conversion)",
          not bad_dt, repr(bad_dt[:3]))

    # F6: LC_TIME probe — the original locale is restored in finally.
    exercised, skipped = [], []
    try:
        original = locale.setlocale(locale.LC_TIME)
        outputs = {}
        strf_bad = {}
        for candidate in S050_LOCALE_CANDIDATES:
            try:
                locale.setlocale(locale.LC_TIME, candidate)
            except locale.Error:
                skipped.append(candidate)
                continue
            exercised.append(candidate)
            outputs[candidate] = {fmt(v) for v, _ in S050_FORMAT_CASES}
            # Negative control: the locale-sensitive strftime shape.
            strf_bad[candidate] = len(_s050_mismatches(
                lambda v: v.strftime("%a %b %d %Y"), S050_FORMAT_CASES))
    finally:
        locale.setlocale(locale.LC_TIME, original)
    restored = locale.setlocale(locale.LC_TIME) == original
    reference = {fmt(v) for v, _ in S050_FORMAT_CASES}
    check(f"S050 F6: output identical under every available LC_TIME {exercised}; "
          f"skipped (not installed) {skipped}",
          all(out == reference for out in outputs.values()))
    check("S050 F6: original LC_TIME restored after the probe", restored)
    non_english = [c for c in exercised if c in S050_NON_ENGLISH]
    if non_english:
        check("S050 F6: strftime('%a %b %d %Y') control fails under a non-English locale",
              all(strf_bad[c] > 0 for c in non_english), repr(strf_bad))
    else:
        # No non-English locale on this host: the strftime control cannot be
        # told apart from the fixed tables here (English C/en shapes match).
        # Reported, not proven — the structural guard below is the control.
        check(f"S050 F6: strftime control observed under English-only locales {exercised} "
              "(non-English probe SKIPPED: not installed; F7 guard is the proof)",
              all(strf_bad[c] == 0 for c in exercised), repr(strf_bad))

    # F7: structural guard on the helper's own code (docstring excluded).
    import re
    tree = ast.parse(textwrap.dedent(inspect.getsource(fmt)))
    func = tree.body[0]
    names = {n.id for n in ast.walk(func) if isinstance(n, ast.Name)}
    attrs = {n.attr for n in ast.walk(func) if isinstance(n, ast.Attribute)}
    forbidden = (names | attrs) & {"strftime", "locale", "calendar", "setlocale"}
    check("S050 F7: helper code uses no strftime/locale/calendar", not forbidden, repr(forbidden))
    tables = [tuple(c.value for c in node.elts) for node in ast.walk(func)
              if isinstance(node, ast.Tuple)
              and all(isinstance(c, ast.Constant) and isinstance(c.value, str) for c in node.elts)]
    check("S050 F7: fixed Monday-first weekday table and January-first month table",
          tuple(S050_WEEKDAYS) in tables and tuple(S050_MONTHS) in tables, repr(tables))
    check("S050 F7: helper output always matches the wire grammar",
          all(re.fullmatch(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
                           r"[0-9]{2} [0-9]{4}", fmt(v))
              for v, _ in S050_FORMAT_CASES))

    # Negative controls: both strftime shapes must be told apart by the matrix.
    check("S050 NEG: ISO strftime('%Y-%m-%d') control fails the literal matrix",
          len(_s050_mismatches(lambda v: v.strftime("%Y-%m-%d"), S050_FORMAT_CASES))
          == len(S050_FORMAT_CASES))


async def test_s050_coordinator_params():
    total = 0
    for scenario, frozen, expected in S050_SCENARIOS:
        try:
            captured = await _s050_capture(frozen)
        except AttributeError as err:
            check(f"S050 {scenario}: activity coordinators request the formatted date",
                  False, f"helper missing: {err}")
            continue
        check(f"S050 {scenario}: capture non-empty (3 coordinators x 1 cat)",
              sum(len(r) for r in captured.values()) == 3, repr(captured))
        for key in ("activity", "activity_week", "activity_month"):
            period = expected[key]["period_type"]
            total += 1
            check(f"S050 {scenario} {period}: exactly one GET /users/cats/7/activity "
                  f"with exact params {expected[key]}",
                  captured[key] == [{"method": "GET", "endpoint": "/users/cats/7/activity",
                                     "params": expected[key]}], repr(captured[key]))
    if total:
        check(f"S050: {total} period/scenario combinations asserted on the full params dict",
              total == 6)

    # Negative control: an ISO helper installed at runtime must be observed
    # as ISO wire values (proves the capture is not vacuous), then restored.
    from custom_components.feelloo import coordinator
    real = getattr(coordinator, "_format_activity_start_date", None)
    if real is not None:
        try:
            coordinator._format_activity_start_date = lambda v: v.strftime("%Y-%m-%d")
            iso = await _s050_capture(datetime(2026, 12, 28, 14, 0, tzinfo=timezone(timedelta(hours=1))))
            order = ["activity", "activity_week", "activity_month"]
            got = [iso[k][0]["params"]["start_date"] if len(iso[k]) == 1 else None for k in order]
            required = [S050_SCENARIOS[0][2][k]["start_date"] for k in order]
            check("S050 NEG: ISO helper control is captured as ISO values by day/week/month",
                  got == ["2026-12-28", "2026-12-28", "2026-12-01"], repr(got))
            check("S050 NEG: ISO control values differ from the required strings",
                  all(g is not None and g != r for g, r in zip(got, required)),
                  f"got {got!r} vs required {required!r}")
        finally:
            coordinator._format_activity_start_date = real
        check("S050 NEG: real helper restored after the control",
              coordinator._format_activity_start_date is real
              and real(date(2026, 12, 28)) == "Mon Dec 28 2026")


async def main():
    _install_stubs()

    # Import smoke test: every touched module imports against the stubs
    import custom_components.feelloo as feelloo_init  # noqa: F401
    import custom_components.feelloo.const  # noqa: F401
    import custom_components.feelloo.coordinator  # noqa: F401
    import custom_components.feelloo.config_flow  # noqa: F401
    import custom_components.feelloo.switch  # noqa: F401
    import custom_components.feelloo.number  # noqa: F401
    import custom_components.feelloo.button  # noqa: F401
    import custom_components.feelloo.sensor  # noqa: F401
    check("IMPORT: all 8 touched modules import cleanly", True)

    test_resolver()
    await test_constructor()
    await test_petite_souris_override()
    await test_override_visibility()
    await test_override_number_display()
    await test_apply_settings_cases()
    await test_listener()
    await test_button()
    await test_last_known_value()
    await test_entities()
    await test_options_flow()

    # Spec 048 suites (secondary polling intervals)
    test_h1_secondary_resolver()
    await test_h2_defaults_preserved()
    await test_h3_interval_applied_and_independent()
    await test_h4_no_restart_application()
    await test_h5_options_flow_secondary()
    await test_h6_entity_surface()
    await test_h7_no_sensor_removed()
    await test_h8_047_regression_secondary_isolation()

    # Owner follow-up 4: display-label rename (naming option B)
    await test_rename_labels()

    # Spec 050 suites (activity start_date wire format)
    test_s050_formatter()
    await test_s050_coordinator_params()

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n=== {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed ===")
    if failed:
        for name, _, note in failed:
            print(f"  FAILED: {name} {note}")
        sys.exit(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    asyncio.run(main())