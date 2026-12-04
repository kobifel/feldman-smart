"""Maintain Feldman-owned Scheduler entries from Jewish Calendar."""

from asyncio import Lock
from datetime import datetime, timedelta, timezone
import logging
from zoneinfo import ZoneInfo

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started

from .const import DOMAIN
from .shabbat_calendar import calendar_events, civil_time, event_details, occurrences
from .storage import SettingsStore, settings_revision

KEY = f"{DOMAIN}.shabbat"
PREFIX = "feldman_shabbat_"
SERVICE = "run_shabbat_occurrence"
LOG = logging.getLogger(__name__)
RULE_ID = vol.Match(r"^[a-f0-9]{32}\Z")
INSTANT = vol.All(str, vol.Length(max=40))
EVENTS = ("shabbat", "holy", "combined", "specific", "fast")
TIMINGS = ("fixed", "before_entry", "after_entry", "before_exit", "after_exit")
SERVICES = {
    "light": {"turn_on", "turn_off"}, "switch": {"turn_on", "turn_off"},
    "climate": {"turn_on", "turn_off", "set_temperature", "set_hvac_mode"},
    "script": {"turn_on"}, "scene": {"turn_on"},
    "cover": {"open_cover", "close_cover", "stop_cover"}, "fan": {"turn_on", "turn_off"},
}
ACTION = {
    vol.Required("entity_id"): vol.Match(r"^[a-z0-9_]+\.[a-z0-9_]+\Z"),
    vol.Required("service"): vol.Match(r"^[a-z0-9_]+\.[a-z0-9_]+\Z"),
    vol.Optional("service_data", default=dict): {
        vol.Optional("brightness_pct"): vol.All(int, vol.Range(min=1, max=100)),
        vol.Optional("rgb_color"): vol.All([vol.All(int, vol.Range(min=0, max=255))], vol.Length(min=3, max=3)),
        vol.Optional("temperature"): vol.All(vol.Any(int, float), vol.Range(min=-100, max=150)),
        vol.Optional("hvac_mode"): vol.All(str, vol.Length(min=1, max=50)),
    },
}
RULE = {
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Required("enabled"): bool,
    vol.Required("event"): vol.In(EVENTS),
    vol.Optional("holiday", default=""): vol.All(str, vol.Length(max=120)),
    vol.Required("timing"): vol.In(TIMINGS),
    vol.Required("time"): vol.Match(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z"),
    vol.Required("minutes"): vol.All(int, vol.Range(min=0, max=1440)),
    vol.Required("day"): vol.All(int, vol.Range(min=1, max=14)),
    vol.Required("actions"): vol.All([ACTION], vol.Length(min=1, max=100)),
}


class ShabbatRules:
    """Keep rules and dispatch receipts durable independently of Scheduler."""

    def __init__(self, hass):
        self.hass = hass
        self.rules = SettingsStore(hass, KEY)
        self.modules = SettingsStore(hass, DOMAIN + ".optional_modules")
        self.receipts = SettingsStore(hass, KEY + ".receipts")
        self.approvals = SettingsStore(hass, DOMAIN + ".approvals")
        self.display = SettingsStore(hass, DOMAIN + ".display")
        self.lock = Lock()
        self.plan = {}
        self.status = {}
        self.holidays = []
        self.preview = []
        self.details = []
        self.error = None

    def coordinator(self):
        # This adapter uses the coordinator/storage interface verified against 3.3.9.
        import importlib

        try:
            version = importlib.import_module("custom_components.scheduler.const").VERSION
        except (ImportError, AttributeError):
            return None
        if version != "3.3.9":
            return None
        return self.hass.data.get("scheduler", {}).get("coordinator")

    async def approved(self, actions):
        approvals = (await self.approvals.async_load()).get("ids") or []
        scripts = (await self.display.async_load()).get("actions") or {}
        registry = er.async_get(self.hass)
        for action in actions:
            entity = action["entity_id"]
            domain, _, service = action["service"].partition(".")
            if entity.partition(".")[0] != domain or service not in SERVICES.get(domain, ()):
                return False
            entry = registry.async_get(entity)
            if entry and (entry.disabled_by or entry.platform == "scheduler"):
                return False
            if domain == "script":
                script = scripts.get(entity, {})
                if not script.get("approved") or script.get("hidden"):
                    return False
            elif entity not in approvals:
                return False
            fields = set(action.get("service_data", {}))
            permitted = {("light", "turn_on"): {"brightness_pct", "rgb_color"},
                         ("climate", "set_temperature"): {"temperature"},
                         ("climate", "set_hvac_mode"): {"hvac_mode"}}.get((domain, service), set())
            if not fields <= permitted or domain == "climate" and fields != permitted:
                return False
        return True

    async def read_calendar(self, start, end, key="yearly_events"):
        registry = er.async_get(self.hass)
        candidates = [entry.entity_id for entry in registry.entities.values()
                      if entry.platform == "jewish_calendar" and entry.domain == "calendar"
                      and (entry.translation_key == key or entry.unique_id.endswith(f"-{key}"))
                      and entry.disabled_by is None]
        if len(candidates) != 1 or not self.hass.services.has_service("calendar", "get_events"):
            raise ValueError("calendar_unavailable")
        entity = candidates[0]
        reply = await self.hass.services.async_call(
            "calendar", "get_events", {"entity_id": entity, "start_date_time": start.isoformat(),
                                       "end_date_time": end.isoformat()},
            blocking=True, return_response=True,
        )
        events = reply.get(entity, {}).get("events")
        if not events:
            raise ValueError("calendar_events_missing")
        return events

    async def refresh(self):
        async with self.lock:
            await self.reconcile(await self.rules.async_load())

    async def reconcile(self, saved):
        self.plan = {}
        self.status = {}
        self.error = None
        self.preview = []
        self.details = []
        coordinator = self.coordinator()
        zone = ZoneInfo(self.hass.config.time_zone)
        now = datetime.now(timezone.utc)
        today = now.astimezone(zone).date()
        start, end = today - timedelta(days=8), today + timedelta(days=370)
        desired = {}
        try:
            events = await self.read_calendar(civil_time(start, datetime.min.time(), zone),
                                              civil_time(end, datetime.min.time(), zone))
            try:
                daily = await self.read_calendar(civil_time(today, datetime.min.time(), zone),
                                                 civil_time(end, datetime.min.time(), zone), "daily_events")
            except (ValueError, HomeAssistantError):
                daily = []
            self.details = event_details(events, daily, zone, today, now)
            self.preview = [
                {"title": event["summary"], "start": event["start"]}
                for event in events
                if event.get("summary") and event.get("start", "")[:10] >= today.isoformat()
            ][:12]
            holidays, boundaries = calendar_events(events, zone)
            if not holidays or not boundaries:
                raise ValueError("calendar_events_missing")
            self.holidays = [{"name": name, "relative": kind == "holy"}
                             for name, kind in sorted({value for items in holidays.values() for value in items})]
            for key, rule in saved.items():
                errors = []
                if rule["enabled"]:
                    if not await self.approved(rule["actions"]):
                        errors = ["control_approval_required"]
                    else:
                        times, errors = occurrences(rule, events, zone, start, end, daily)
                        for instant in (t for t in times if t > now - timedelta(seconds=90)):
                            local = instant.astimezone(zone)
                            try:
                                if civil_time(local.date(), local.time(), zone) != instant:
                                    raise ValueError("ambiguous_local_time")
                            except ValueError:
                                errors.append("ambiguous_local_time")
                                continue
                            occurrence = instant.isoformat()
                            if instant > now and "next" not in self.status.get(key, {}):
                                self.status.setdefault(key, {})["next"] = local.isoformat()
                            # Maintain a rolling window, while previewing a whole year.
                            if instant > now + timedelta(days=45):
                                continue
                            revision = settings_revision(rule)
                            token = settings_revision(dict(rule=key, at=occurrence, revision=revision))
                            desired[PREFIX + token[:32]] = (key, occurrence, revision, local)
                self.status.setdefault(key, {})["errors"] = sorted(set(errors))
        except (ValueError, HomeAssistantError, KeyError, TypeError) as error:
            self.error = str(error) if isinstance(error, ValueError) else "calendar_unavailable"
            self.holidays = []
            desired.clear()
        if coordinator is None:
            self.error = self.error or "scheduler_unavailable"
            return
        existing = coordinator.store.async_get_schedules()
        for schedule_id, schedule in existing.items():
            if (schedule_id.startswith(PREFIX) and schedule_id not in desired
                    and self.is_owned(schedule_id, schedule, coordinator)
                    and coordinator.async_get_schedule(schedule_id) is not None):
                coordinator.async_delete_schedule(schedule_id)
        for schedule_id, (key, occurrence, revision, local) in desired.items():
            entry = existing.get(schedule_id)
            if entry is not None and not self.is_owned(schedule_id, entry, coordinator):
                self.status[key]["errors"].append("schedule_conflict")
                continue
            when = local.date().isoformat()
            if entry is None:
                if local <= now + timedelta(seconds=5):
                    continue
                coordinator.async_create_schedule({
                    "schedule_id": schedule_id, "tags": [schedule_id], "name": schedule_id,
                    "start_date": when, "end_date": when, "weekdays": ["daily"], "repeat_type": "single",
                    "timeslots": [{"start": local.strftime("%H:%M:%S"), "actions": [{
                        "service": f"{DOMAIN}.{SERVICE}", "service_data": {
                            "rule": key, "at": occurrence, "revision": revision,
                        },
                    }]}],
                })
            self.plan[(key, occurrence)] = revision

    @staticmethod
    def is_owned(schedule_id, schedule, coordinator):
        slots = schedule.get("timeslots", [])
        actions = slots[0].get("actions", []) if len(slots) == 1 else []
        if len(actions) != 1 or actions[0].get("service") != f"{DOMAIN}.{SERVICE}":
            return False
        return schedule_id in coordinator.async_get_tags_for_schedule(schedule_id)

    async def dispatch(self, call):
        async with self.lock:
            key, occurrence, revision = (call.data[name] for name in ("rule", "at", "revision"))
            try:
                instant = datetime.fromisoformat(occurrence)
            except ValueError:
                return
            if instant.tzinfo is None or not timedelta() <= datetime.now(timezone.utc) - instant < timedelta(seconds=90):
                return
            rule = (await self.rules.async_load()).get(key)
            if (self.plan.get((key, occurrence)) != revision or not rule or not rule["enabled"]
                    or settings_revision(rule) != revision or not await self.approved(rule["actions"])):
                return
            receipts = await self.receipts.async_load()
            if receipts.get(key, "") >= occurrence:
                return
            if not await self.receipts.async_replace({**receipts, key: occurrence}, settings_revision(receipts)):
                return
            for action in rule["actions"]:
                entity = action["entity_id"]
                state = self.hass.states.get(entity)
                if state is None or state.state == "unavailable" or (
                    state.state == "unknown" and not entity.startswith("scene.")
                ):
                    LOG.warning("Skipped unavailable Shabbat target %s", entity)
                    continue
                domain, service = action["service"].split(".")
                try:
                    await self.hass.services.async_call(domain, service,
                        {"entity_id": entity, **action.get("service_data", {})}, blocking=True)
                except HomeAssistantError:
                    LOG.exception("Shabbat action failed for %s", entity)

    def response(self, saved):
        return {"rules": saved, "revision": settings_revision(saved), "holidays": self.holidays,
                "status": self.status, "error": self.error, "events": self.preview,
                "event_details": self.details}

    async def module_status(self):
        modules = await self.modules.async_load()
        rules = await self.rules.async_load()
        return {
            "show_shabbat": modules.get("show_shabbat", True),
            "active_rules": sum(rule["enabled"] for rule in rules.values()),
            "revision": settings_revision(modules),
        }


def register_shabbat_api(hass):
    websocket_api.async_register_command(hass, get_rules)
    websocket_api.async_register_command(hass, set_rule)
    websocket_api.async_register_command(hass, get_modules)
    websocket_api.async_register_command(hass, set_modules)

    async def dispatch(call):
        if runtime := hass.data.get(KEY):
            await runtime.dispatch(call)

    hass.services.async_register(DOMAIN, SERVICE, dispatch, schema=vol.Schema({
        vol.Required("rule"): RULE_ID, vol.Required("at"): INSTANT,
        vol.Required("revision"): vol.Match(r"^[a-f0-9]{64}\Z"),
    }))


def start_shabbat(hass, entry):
    runtime = ShabbatRules(hass)
    hass.data[KEY] = runtime

    async def refresh(_):
        try:
            await runtime.refresh()
        except Exception:
            runtime.error = "refresh_failed"
            LOG.exception("Could not refresh Feldman Shabbat schedules")

    def unload():
        hass.data.pop(KEY, None)

    entry.async_on_unload(unload)
    entry.async_on_unload(async_at_started(hass, refresh))
    entry.async_on_unload(async_track_time_interval(hass, refresh, timedelta(minutes=15)))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/v1/shabbat/modules/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def get_modules(hass, connection, msg):
    if runtime := hass.data.get(KEY):
        connection.send_result(msg["id"], await runtime.module_status())
    else:
        connection.send_error(msg["id"], "not_loaded", "Module settings unavailable")


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/v1/shabbat/modules/set",
    vol.Required("revision"): vol.Match(r"^[a-f0-9]{64}\Z"),
    vol.Required("show_shabbat"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_modules(hass, connection, msg):
    runtime = hass.data.get(KEY)
    if runtime is None:
        connection.send_error(msg["id"], "not_loaded", "Module settings unavailable")
        return
    settings = await runtime.modules.async_load()
    if not await runtime.modules.async_replace({**settings, "show_shabbat": msg["show_shabbat"]}, msg["revision"]):
        connection.send_error(msg["id"], "conflict", "Reload module settings")
        return
    connection.send_result(msg["id"], await runtime.module_status())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/v1/shabbat/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def get_rules(hass, connection, msg):
    runtime = hass.data.get(KEY)
    if runtime is None:
        connection.send_error(msg["id"], "not_loaded", "Shabbat settings unavailable")
        return
    async with runtime.lock:
        saved = await runtime.rules.async_load()
        if not runtime.holidays and not runtime.plan:
            await runtime.reconcile(saved)
        connection.send_result(msg["id"], runtime.response(saved))


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/v1/shabbat/set",
    vol.Required("revision"): vol.Match(r"^[a-f0-9]{64}\Z"),
    vol.Required("id"): RULE_ID,
    vol.Required("rule"): vol.Any(None, RULE),
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_rule(hass, connection, msg):
    runtime = hass.data.get(KEY)
    if runtime is None:
        connection.send_error(msg["id"], "not_loaded", "Shabbat settings unavailable")
        return
    rule = msg["rule"]
    async with runtime.lock:
        saved = dict(await runtime.rules.async_load())
        if rule is not None:
            previous = saved.get(msg["id"])
            disabling = previous is not None and rule == {**previous, "enabled": False}
            if len(saved) >= 60 and previous is None:
                connection.send_error(msg["id"], "too_many_rules", "Shabbat rule limit reached")
                return
            if not disabling and not await runtime.approved(rule["actions"]):
                connection.send_error(msg["id"], "control_approval_required", "Control approval required")
                return
            boundary = "entry" if rule["timing"].endswith("entry") else "exit"
            if not disabling and (rule["event"] == "specific" and not rule["holiday"] or (
                rule["timing"] != "fixed" and rule["event"] in {"fast", "specific"} and not any(
                    item[boundary] and (item["kind"] == "fast" if rule["event"] == "fast"
                                        else item["title"] == rule["holiday"])
                    for item in runtime.details
                )
            )):
                connection.send_error(msg["id"], "invalid_event", "Selected boundary is unavailable")
                return
            saved[msg["id"]] = rule
        else:
            saved.pop(msg["id"], None)
        if not await runtime.rules.async_replace(saved, msg["revision"]):
            connection.send_error(msg["id"], "conflict", "Reload Shabbat rules")
            return
        try:
            await runtime.reconcile(saved)
        except Exception:
            runtime.error = "refresh_failed"
            LOG.exception("Shabbat rule saved but schedules could not be refreshed")
        connection.send_result(msg["id"], runtime.response(saved))
