#!/usr/bin/env python3
"""The Škoda Enyaq's own data from the official MyŠkoda Public API (user, 2026-10-25): charge, range, charging,
odometer, locks and openings, parking position and climate as items in the equipment skoda_enyaq (part of e_car),
which the rule skoda_enyaq_status (skoda_enyaq.js next to this file) fills every 5 minutes (user,
2026-12-06; 50 requests an hour since December 2026, 20 before). A read does not wake the car: the values are what it
last reported, skoda_enyaq_updated says when. Five items take commands to the car (user, same day): the charge target
skoda_enyaq_charge_target (Ladeziel, the value set in the car that it charges to, 50 to 100 % in steps of 10; the
target holds with battery care on too; the read-only skoda_enyaq_battery_care_target is that mode's value as the API
reports it),
skoda_enyaq_charge_current (the charging current a charge uses, MAXIMUM or REDUCED; user, 2026-12-07),
skoda_enyaq_charging (ON starts, OFF stops a charge),
skoda_enyaq_climate (ON starts, OFF stops the air conditioning) and its target temperature skoda_enyaq_climate_target
(LO = 15.5 °C, 16 to 29.5 °C in steps of 0.5, HI = 30 °C as the app offers them, sent with the start); the same rule sends them, without autoupdate, so their state
changes once Škoda accepted the command, and reports in skoda_enyaq_command_result. The values the E-Auto page charts go into InfluxDB (the position too, the
user wanted its history); everything is restored after a restart.
The API key and the VIN are not in this file nor in the rule but in /var/lib/openhab/credentials/skoda-api.json on
homepi, {"apiKey": "...", "vin": "..."} (owner pi, group openhab, mode 640); a new key goes there.
apply creates or updates the equipment, its items, their metadata and the rule, and runs the rule once.
Usage: skoda_enyaq.py check|apply   (on homepi, as pi; the API token from ~/.openhab_token)"""
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "i18n"))
from de_labels import RULE_DESCRIPTIONS  # noqa: E402

BASE = "http://127.0.0.1:8080/rest"
TOKEN = open(os.path.expanduser("~/.openhab_token")).read().strip()
SCRIPT = open(os.path.join(HERE, "skoda_enyaq.js"), encoding="utf-8").read()
UID = "skoda_enyaq_status"
GROUP = "skoda_enyaq"
P = GROUP + "_"

# where the values go: their course into InfluxDB (and every quarter hour for continuous charts), states on change;
# everything back after a restart, as the rule asks the API only every 5 minutes
COURSE = ["influxdb_change", "influxdb_periodic", "mapdb_change_restore"]
CHANGE = ["influxdb_change", "mapdb_change_restore"]
RESTORE = ["mapdb_change_restore"]

CHARGING_STATES = ("CHARGING=Lädt,READY_FOR_CHARGING=Ladebereit,CONSERVING=Ladeerhaltung,"
                   "CONNECT_CABLE=Nicht eingesteckt,CHARGING_INTERRUPTED=Unterbrochen,DISCHARGING=Entlädt,"
                   "CHARGING_ERROR=Ladefehler")
# the cause of a charging error as the API names it (chargingErrorReason, while the state is CHARGING_ERROR), the
# same German texts as the rule's push (skoda_enyaq.js, CHARGING_ERROR_REASONS); OFF names none and is left out
CHARGING_ERROR_TEXTS = {
    "CHARGING_TO_DEPARTURE_TIME_FINISHED": "Laden zur Abfahrtszeit beendet",
    "IMMEDIATELY_CHARGING_FINISHED": "Sofortladen beendet",
    "OPTIMISED_CHARGING_FINISHED": "optimiertes Laden beendet",
    "CHARGING_TO_DEPARTURE_TIME_ACTIVE": "Laden zur Abfahrtszeit aktiv",
    "IMMEDIATELY_CHARGING_ACTIVE": "Sofortladen aktiv",
    "OPTIMISED_CHARGING_ACTIVE": "optimiertes Laden aktiv",
    "CHARGING_TO_DEPARTURE_TIME_WAITING": "wartet auf die Abfahrtszeit",
    "OPTIMISED_CHARGING_WAITING": "optimiertes Laden wartet",
    "NO_GRID_VOLTAGE": "keine Netzspannung",
    "ERROR_LOCK": "Steckerverriegelung",
    "ERROR_CHARGING_SYSTEM": "Ladesystem",
    "INITIALIZATION_CHARGING_COMMUNICATION": "Ladekommunikation startet",
    "IMMEDIATELY_OPTIMISED_CHARGING_ACTIVE": "sofort optimiertes Laden aktiv",
    "IMMEDIATELY_OPTIMISED_CHARGING_FINISHED": "sofort optimiertes Laden beendet",
    "EMERGENCY_CHARGING": "Notladung",
    "CHARGING_INTERRUPT_BY_USER": "vom Nutzer unterbrochen",
    "PLUG_RELEASABLE": "Stecker kann abgezogen werden",
}
CHARGING_ERRORS = ",".join(f"{k}={v}" for k, v in CHARGING_ERROR_TEXTS.items())
CLIMATE_STATES = ("OFF=Aus,COOLING=Kühlt,HEATING=Heizt,HEATING_AUXILIARY=Heizt mit Zusatzheizung,VENTILATION=Lüftet,"
                  "COMPLETED=Fertig,UNKNOWN=Unbekannt,UNSUPPORTED=Nicht unterstützt")
API_STATES = ("OK=OK,KEY_EXPIRED=Schlüssel abgelaufen,NOT_AUTHORIZED=Nicht berechtigt,RATE_LIMITED=Limit erreicht,"
              "ERROR=Fehler,NO_CREDENTIALS=Keine Zugangsdaten")
OPEN_CLOSED = "OPEN=Offen,CLOSED=Geschlossen"


def state(pattern, **cfg):
    return {"stateDescription": {"value": " ", "config": {"pattern": pattern, "readOnly": True, **cfg}}}


def command(pattern, **cfg):
    """A state description for an item that takes commands; openHAB does not set its state from the command itself
    (autoupdate off), the rule does once the car's API accepted it."""
    return {"stateDescription": {"value": " ", "config": {"pattern": pattern, "readOnly": False, **cfg}},
            "autoupdate": {"value": "false"}}


def quantity(unit, pattern):
    return {"unit": {"value": unit}, **state(pattern)}


# suffix: (type, label after "Škoda Enyaq ", icon, tags, persistence groups, metadata)
POINTS = {
    "soc": ("Number:Dimensionless", "Ladestand", "battery_charging_full", ["Measurement", "Energy"], COURSE,
            quantity("%", "%.0f %unit%")),
    "range": ("Number:Length", "Reichweite", "route", ["Measurement"], COURSE, quantity("km", "%.0f %unit%")),
    # the charge while the car charges, between its reports, from its last reported charge power (user, 2026-11-02);
    # the rule works it out every run, so it needs no history
    "soc_estimate": ("Number:Dimensionless", "Ladestand geschätzt", "battery_charging_full", ["Point"], [],
                     quantity("%", "%.0f %unit%")),
    "charging_state": ("String", "Ladestatus", "ev_station", ["Status"], CHANGE, state("%s", options=CHARGING_STATES)),
    # the cause of a charging error while the car reports one (user, 2026-12-07); the rule pushes it too
    "charging_error": ("String", "Ladefehler", "warning", ["Status"], CHANGE, state("%s", options=CHARGING_ERRORS)),
    "charge_power": ("Number:Power", "Ladeleistung", "bolt", ["Measurement", "Power"], COURSE,
                     quantity("kW", "%.1f %unit%")),
    # the range a charging hour adds, as the car works it out (user, 2026-10-26: the API's value, the app's)
    "charge_rate": ("Number:Speed", "Ladegeschwindigkeit", "speed", ["Measurement", "Speed"], COURSE,
                    quantity("km/h", "%.0f %unit%")),
    "charge_type": ("String", "Ladeart", "electrical_services", ["Status"], CHANGE,
                    state("%s", options="AC=AC,DC=DC,OFF=Aus")),
    "target_reached_at": ("DateTime", "Ladeziel erreicht um", "schedule", ["Timestamp", "Point"], RESTORE,
                          state("%1$ta %1$tR")),
    "charge_target": ("Number:Dimensionless", "Ladeziel", "battery_charging_full", ["Setpoint"], CHANGE,
                      {"unit": {"value": "%"}, **command("%.0f %unit%", min=50, max=100, step=10)}),
    # the charging current a charge uses, set in the car (user, 2026-12-07: Maximal or Reduziert from the Laden card)
    "charge_current": ("String", "Ladestrom", "bolt", ["Setpoint"], CHANGE,
                       command("%s", options="MAXIMUM=Maximal,REDUCED=Reduziert")),
    "charging": ("Switch", "Laden", "ev_station", ["Switch"], CHANGE, command("%s", options="ON=An,OFF=Aus")),
    "command_result": ("String", "letzter Befehl", "send", ["Status"], RESTORE, state("%s")),
    "battery_care": ("Switch", "Akkuschonung", "battery_saver", ["Status"], CHANGE,
                     state("%s", options="ON=An,OFF=Aus")),
    "battery_care_target": ("Number:Dimensionless", "Akkuschonung Zielwert", "battery_saver", ["Point"], CHANGE,
                            quantity("%", "%.0f %unit%")),
    "plug": ("Switch", "Ladekabel", "power", ["Status"], CHANGE, state("%s", options="ON=Eingesteckt,OFF=Ausgesteckt")),
    "plug_locked": ("Switch", "Ladestecker verriegelt", "lock", ["Status"], CHANGE,
                    state("%s", options="ON=Verriegelt,OFF=Entriegelt")),
    "odometer": ("Number:Length", "Kilometerstand", "speed", ["Measurement"], CHANGE, quantity("km", "%.0f %unit%")),
    # the km driven today, from the odometer (rule: kmPerDay; user, 2026-11-09); its InfluxDB points, one per day at
    # 23:59:59, the rule writes itself, as the daily totals are written: a persistence group would add a point at every
    # change, and a month's sum would count them all
    "km_today": ("Number:Length", "Kilometer heute", "route", ["Measurement"], RESTORE, quantity("km", "%.0f %unit%")),
    "locked": ("Switch", "Verriegelt", "lock", ["Status"], CHANGE, state("%s", options="ON=Verriegelt,OFF=Entriegelt")),
    "doors": ("Contact", "Türen", "sensor_door", ["Status", "Opening"], CHANGE, state("%s", options=OPEN_CLOSED)),
    "windows": ("Contact", "Fenster", "window", ["Status", "Opening"], CHANGE, state("%s", options=OPEN_CLOSED)),
    "trunk": ("Contact", "Kofferraum", "luggage", ["Status", "Opening"], CHANGE, state("%s", options=OPEN_CLOSED)),
    "bonnet": ("Contact", "Motorhaube", "directions_car", ["Status", "Opening"], CHANGE,
               state("%s", options=OPEN_CLOSED)),
    "lights": ("Switch", "Licht", "light", ["Status"], CHANGE, state("%s", options="ON=An,OFF=Aus")),
    "parking_state": ("String", "Parkstatus", "local_parking", ["Status"], CHANGE,
                      state("%s", options="PARKED=Geparkt,IN_MOTION=Fährt")),
    "parking_position": ("Location", "Parkposition", "place", ["Point"], CHANGE, {}),
    # in InfluxDB too, so the trips' stops have their address (user, 2026-10-26)
    "parking_address": ("String", "Parkadresse", "signpost", ["Status"], CHANGE, state("%s")),
    # the last 30 days' trips by day as JSON for the location popup and each trip's popup (user, 2026-10-26); the rule
    # rebuilds it from InfluxDB's skoda_trips, so it needs no history of its own
    "trips": ("String", "Fahrten", "route", ["Status"], RESTORE, state("%s")),
    # what the finding of trips needs between reads: since when the car stands, an open session (no history)
    "trip_state": ("String", "Fahrterkennung", "pending_actions", ["Status"], RESTORE, state("%s")),
    # where the charge estimate starts: the charge, its capture time and the predicted end of the last real report,
    # restored after a restart (user, 2026-11-02)
    "soc_base": ("String", "Ladestand-Schätzung Ausgangspunkt", "pending_actions", ["Status"], RESTORE, state("%s")),
    "at_home": ("Switch", "zu Hause", "home", ["Status", "Presence"], CHANGE,
                state("%s", options="ON=Zu Hause,OFF=Unterwegs")),
    "climate_state": ("String", "Klimatisierung", "thermostat", ["Status"], CHANGE, state("%s", options=CLIMATE_STATES)),
    "climate": ("Switch", "Klimatisierung Ein/Aus", "air", ["Switch"], CHANGE,
                command("%s", options="ON=An,OFF=Aus")),
    "climate_target": ("Number:Temperature", "Klimatisierung Zieltemperatur", "device_thermostat",
                       ["Setpoint", "Temperature"], CHANGE,
                       {"unit": {"value": "°C"}, **command("%.1f %unit%", min=15.5, max=30, step=0.5)}),
    # when the cabin reaches the target temperature, as the car estimates it, while the air conditioning runs (user,
    # 2026-12-07)
    "climate_reached_at": ("DateTime", "Zieltemperatur erreicht um", "schedule", ["Timestamp", "Point"], RESTORE,
                           state("%1$ta %1$tR")),
    # the windscreen's and the rear window's heating as the API reports them with the climate (user, 2026-11-14);
    # read-only, the API has no command for them
    "window_heating_front": ("Switch", "Frontscheibenheizung", "waves", ["Status"], CHANGE,
                             state("%s", options="ON=An,OFF=Aus")),
    "window_heating_rear": ("Switch", "Heckscheibenheizung", "waves", ["Status"], CHANGE,
                            state("%s", options="ON=An,OFF=Aus")),
    # a command to it makes the rule read the API at once (user, 2026-11-14: a button on the E-Auto's page); it keeps
    # no state and no history
    "refresh": ("Switch", "Jetzt abfragen", "refresh", ["Switch"], [], command("%s", options="ON=Abfragen")),
    "updated": ("DateTime", "zuletzt gemeldet", "update", ["Timestamp", "Point"], RESTORE,
                state("%1$td.%1$tm. %1$tR")),
    "api_status": ("String", "API-Status", "cloud", ["Status"], RESTORE, state("%s", options=API_STATES)),
    "api_requests_left": ("Number", "API-Anfragen übrig", "data_usage", ["Point"], RESTORE, state("%.0f")),
    # the hour's limit as the API's answers tell it (RateLimit-Limit: 20 an hour until December 2026, 50 since; user,
    # 2026-12-06: the page counted against 20 and showed none used)
    "api_requests_limit": ("Number", "API-Anfragen je Stunde", "data_usage", ["Point"], RESTORE, state("%.0f")),
    # when the API was last read with success, by the rule's turn or at once, for the page (user, 2026-11-14)
    "last_read": ("DateTime", "zuletzt abgefragt", "history", ["Timestamp", "Point"], RESTORE, state("%1$tR")),
    # when the rule's next regular read goes out, for the page (user, 2026-11-14)
    "next_read": ("DateTime", "nächster Abruf", "schedule", ["Timestamp", "Point"], RESTORE, state("%1$tR")),
    "api_quota_reset_at": ("DateTime", "API-Kontingent wieder voll um", "update", ["Timestamp", "Point"], RESTORE,
                           state("%1$tR")),
    "api_key_expiry": ("DateTime", "API-Schlüssel gültig bis", "key", ["Timestamp", "Point"], RESTORE,
                       state("%1$td.%1$tm.%1$tY")),
}

ITEMS = {GROUP: {"name": GROUP, "type": "Group", "label": "Škoda Enyaq", "category": "material:electric_car",
                 "tags": ["Car"], "groupNames": ["e_car"]}}
METADATA = {GROUP: {}}
for suffix, (type_, label, icon, tags, groups, meta) in POINTS.items():
    ITEMS[P + suffix] = {"name": P + suffix, "type": type_, "label": f"Škoda Enyaq {label}",
                         "category": f"material:{icon}", "tags": tags, "groupNames": [GROUP, *groups]}
    METADATA[P + suffix] = meta

RULE = {
    "uid": UID,
    "name": "Škoda Enyaq Status",
    "description": RULE_DESCRIPTIONS[UID],
    "tags": [],
    # every 5 minutes, 20 s past, the script itself decides whether a read is due; once at startup; and on a command
    # to the charge limit, the charging current, the charging switch, the air conditioning's switch or its target
    # temperature, or to skoda_enyaq_refresh, which asks for a read at once
    "triggers": [{"id": "1", "type": "timer.GenericCronTrigger", "configuration": {"cronExpression": "20 0/5 * * * ? *"}},
                 {"id": "2", "type": "core.SystemStartlevelTrigger", "configuration": {"startlevel": 100}},
                 {"id": "4", "type": "core.ItemCommandTrigger", "configuration": {"itemName": P + "charge_target"}},
                 {"id": "5", "type": "core.ItemCommandTrigger", "configuration": {"itemName": P + "charging"}},
                 {"id": "6", "type": "core.ItemCommandTrigger", "configuration": {"itemName": P + "climate"}},
                 {"id": "7", "type": "core.ItemCommandTrigger", "configuration": {"itemName": P + "climate_target"}},
                 {"id": "9", "type": "core.ItemCommandTrigger", "configuration": {"itemName": P + "charge_current"}},
                 {"id": "8", "type": "core.ItemCommandTrigger", "configuration": {"itemName": P + "refresh"}}],
    "conditions": [],
    "actions": [{"id": "3", "type": "script.ScriptAction",
                 "configuration": {"type": "application/javascript", "script": SCRIPT}}],
}


def call(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, method=method, data=data,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            text = r.read().decode()
            return r.status, json.loads(text) if text.startswith(("{", "[")) else text
    except urllib.error.HTTPError as e:
        return e.code, None


# what earlier versions had and this one no longer has: the charge limit, the same value as the charge target (user,
# 2026-10-25; its InfluxDB series is dropped by skoda_enyaq_history.py), and full_at, renamed target_reached_at as the
# car charges to the target, not to full (user, same day; it was restored by MapDB only, with no InfluxDB series)
OBSOLETE_ITEMS = [P + "charge_limit", P + "full_at"]
OBSOLETE_METADATA = {}

apply = sys.argv[1] == "apply"
for group in ("e_car", "influxdb_change", "influxdb_periodic", "mapdb_change_restore"):
    assert call("GET", f"/items/{group}")[0] == 200, f"group {group} missing"
for name in ITEMS:
    status, item = call("GET", f"/items/{name}")
    print(f"item {name}:", f"exists, state {item['state']}" if status == 200 else "missing")
print(f"rule {UID}:", "exists" if call("GET", f"/rules/{UID}")[0] == 200 else "missing",
      f"(script {len(SCRIPT)} chars)")
for name in OBSOLETE_ITEMS:
    print(f"obsolete item {name}:", "exists" if call("GET", f"/items/{name}")[0] == 200 else "gone")
if apply:
    for name in OBSOLETE_ITEMS:
        if call("GET", f"/items/{name}")[0] == 200:
            print(f"item {name} DELETE", call("DELETE", f"/items/{name}")[0])
    for name, namespaces in OBSOLETE_METADATA.items():
        for namespace in namespaces:
            print(f"  metadata {name} {namespace} DELETE", call("DELETE", f"/items/{name}/metadata/{namespace}")[0])
    for name, item in ITEMS.items():
        print(f"item {name} PUT", call("PUT", f"/items/{name}", item)[0])
        for namespace, meta in METADATA[name].items():
            print(f"  metadata {namespace} PUT", call("PUT", f"/items/{name}/metadata/{namespace}", meta)[0])
    exists = call("GET", f"/rules/{UID}")[0] == 200
    print(f"rule {UID}", f"PUT {call('PUT', f'/rules/{UID}', RULE)[0]}" if exists else
          f"POST {call('POST', '/rules', RULE)[0]}")
    print(f"rule {UID} runnow", call("POST", f"/rules/{UID}/runnow", {})[0])
