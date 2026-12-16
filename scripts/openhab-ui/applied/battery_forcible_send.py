#!/usr/bin/env python3
"""Forcible charge/discharge with everything the inverter needs for it (user 2026-12-16: "beim Setzen des Setpoints
für das Zwangsladen/entladen zukünftig alle notwendigen Werte mitschicken"). On 2026-12-16 the inverter held period
47083 and charge power 47247 at 0 while their write-only items still showed the commands of 07.11.; a "Laden" sent
only 47100 = 1 and nothing started.

Now the control item huawei_inverter_energy_storage_forcible_charge_discharge (the page's Stopp/Laden/Entladen) is no
longer linked to register 47100. The rule energy_storage_forcible_send takes its commands: for Laden/Entladen it sends
the setting mode 0 (by duration, 47246, new data thing and item), the period and the power of that direction again,
and only 10 s later the command through the new item huawei_inverter_energy_storage_forcible_command (linked to
47100). About 75 s later it compares the inverter's status (poller 107) and sends once more; if it still differs, the
control item shows the inverter's real status.
Usage: battery_forcible_send.py check|apply   (on homepi, as pi; the API token from ~/.openhab_token)"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8080/rest"
TOKEN = open(os.path.expanduser("~/.openhab_token")).read().strip()
P = "huawei_inverter_energy_storage_"
CONTROL = P + "forcible_charge_discharge"
COMMAND = P + "forcible_command"
SETTING = P + "forcible_setting_mode"
BRIDGE = "modbus:tcp:huawei_inverter"
THING_47100 = "modbus:data:huawei_inverter:energy_storage_forcible_charge_discharge"
THING_47246 = "modbus:data:huawei_inverter:energy_storage_forcible_setting_mode"
RULE_UID = "energy_storage_forcible_send"

SCRIPT = """// Zwangsladen/-entladen: a command to the control item (0 Stopp, 1 Laden, 2 Entladen) reaches the inverter
// only through this rule, with everything it needs: for Laden/Entladen first the setting mode 0 (by duration, 47246),
// the period (47083) and the power of that direction (47247/47249), and only then the command (47100). The inverter can
// lose period and power (both 0 on 2026-12-16, a start then did nothing), and the items of those write-only
// registers only show the last command. Afterwards the inverter's status (poller 107, every 30 s) is compared: one
// more try if it differs, then the control item shows the real status.
const P = 'huawei_inverter_energy_storage_';
const CONTROL = P + 'forcible_charge_discharge';
const SEND_DELAY_MS = 10000;   // period, power and mode first; the command waits for their writes through the proxy
const CHECK_DELAY_MS = 75000;  // the status poller reads 47100 every 30 s
const MODES = { 0: 'Stopp', 1: 'Laden', 2: 'Entladen' };
const store = cache.private;

// the command of the event that triggered the run, read as openhab-js passes UI rules their event or as openHAB's
// own event object; null for a run without one
function receivedCommand() {
  if (typeof event === 'undefined' || event === null) {
    return null;
  }
  for (const key of ['receivedCommand', 'itemCommand', 'getItemCommand']) {
    try {
      const value = typeof event[key] === 'function' ? event[key]() : event[key];
      if (value !== undefined && value !== null && String(value) !== '') {
        return String(value);
      }
    } catch (e) {
      // not this form
    }
  }
  return null;
}

function stopTimers() {
  for (const key of ['sendTimer', 'checkTimer']) {
    if (store.get(key) !== null && store.get(key) !== undefined) {
      clearTimeout(store.get(key));
      store.remove(key);
    }
  }
}

// the control item shows what the inverter reports, when that is known
function showInverterStatus() {
  const status = items.getItem(P + 'forcible_status').numericState;
  if (status !== null && MODES[status] !== undefined) {
    items.getItem(CONTROL).postUpdate(String(status));
  }
}

// period and power a start in this direction needs, or null when one is missing or out of range
function setpoints(mode) {
  const period = items.getItem(P + 'forced_charging_period');
  const power = items.getItem(P + (mode === 1 ? 'forcible_charge_power' : 'forcible_discharge_power'));
  const minutes = period.quantityState === null ? null : Math.round(period.quantityState.toUnit('min').float);
  const watts = power.quantityState === null ? null : Math.round(power.quantityState.toUnit('W').float);
  if (minutes === null || watts === null || minutes < 1 || minutes > 1440 || watts < 1) {
    return null;
  }
  return { period, power, minutes, watts };
}

function send(mode, attempt) {
  stopTimers();
  let what = MODES[mode];
  if (mode !== 0) {
    const values = setpoints(mode);
    if (values === null) {
      console.warn(`${MODES[mode]} not sent: period or power missing or out of range (` +
        `${items.getItem(P + 'forced_charging_period').state}, ` +
        `${items.getItem(P + (mode === 1 ? 'forcible_charge_power' : 'forcible_discharge_power')).state})`);
      showInverterStatus();
      return;
    }
    items.getItem(P + 'forcible_setting_mode').sendCommand('0');
    values.period.sendCommand(values.minutes + ' min');
    values.power.sendCommand(values.watts + ' W');
    what += ` ${values.minutes} min, ${values.watts} W`;
  }
  store.put('sendTimer', setTimeout(() => {
    store.remove('sendTimer');
    items.getItem(P + 'forcible_command').sendCommand(String(mode));
    console.info(`${what} sent (try ${attempt})`);
    store.put('checkTimer', setTimeout(() => {
      store.remove('checkTimer');
      check(mode, attempt);
    }, CHECK_DELAY_MS));
  }, mode === 0 ? 0 : SEND_DELAY_MS));
}

function check(mode, attempt) {
  const status = items.getItem(P + 'forcible_status').numericState;
  if (status === mode) {
    return;
  }
  if (attempt === 1) {
    console.warn(`inverter reports ${status} instead of ${mode} (${MODES[mode]}), sending once more`);
    send(mode, 2);
    return;
  }
  console.warn(`inverter reports ${status} instead of ${mode} (${MODES[mode]}) after two tries, giving up`);
  showInverterStatus();
}

const command = receivedCommand();
if (command !== null) {
  const mode = Number(command);
  if (Number.isInteger(mode) && MODES[mode] !== undefined) {
    send(mode, 1);
  } else {
    stopTimers();
    console.warn(`unknown command ${command}, nothing sent`);
    showInverterStatus();
  }
}
"""

RULE = {
    "uid": RULE_UID,
    "name": "Batteriespeicher Zwangsladen senden",
    "description": "Schickt die Befehle des Zwangslade-Steuer-Items (Stopp, Laden, Entladen) an den Wechselrichter: "
                   "bei Laden und Entladen zuerst die Vorgabeart Dauer, die Zwangsladedauer und die Leistung dieser "
                   "Richtung noch einmal und erst 10 s später den Befehl, weil der Wechselrichter Dauer und Leistung "
                   "verlieren kann und deren Items nur den letzten Befehl zeigen. Vergleicht gut eine Minute danach "
                   "den Zwangsladestatus, schickt bei Abweichung einmal nach und zeigt sonst den echten Status an.",
    "tags": [],
    "triggers": [{"id": "1", "type": "core.ItemCommandTrigger", "configuration": {"itemName": CONTROL}}],
    "conditions": [],
    "actions": [{"id": "2", "type": "script.ScriptAction",
                 "configuration": {"type": "application/javascript", "script": SCRIPT}}],
}

THING = {
    "UID": THING_47246,
    "thingTypeUID": "modbus:data",
    "bridgeUID": BRIDGE,
    "label": "Batteriespeicher Zwangsladen Vorgabeart",
    # as the 47100 write thing: write-only, no poller
    "configuration": {"readTransform": ["default"], "writeTransform": ["default"], "writeType": "holding",
                      "updateUnchangedValuesEveryMillis": 1000, "writeValueType": "int16",
                      "writeMultipleEvenWithSingleRegisterOrCoil": False, "writeMaxTries": 3, "writeStart": "47246"},
    "channels": [],
}

ITEMS = {
    COMMAND: ("Batteriespeicher Zwangsladen/-entladen Befehl", "0=Stopp,1=Laden,2=Entladen"),
    SETTING: ("Batteriespeicher Zwangsladen Vorgabeart", "0=Dauer,1=Ziel-Ladestand"),
}


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw[:1] in (b"{", b"[") else None
    except urllib.error.HTTPError as e:
        return e.code, None


def check(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)


def links(item):
    status, body = call("GET", "/links?itemName=" + urllib.parse.quote(item))
    check(status == 200, f"links of {item}: HTTP {status}")
    return sorted(link["channelUID"] for link in body)


def link_path(item, channel):
    return f"/links/{item}/{urllib.parse.quote(channel, safe='')}"


apply = sys.argv[1:] == ["apply"]
check(sys.argv[1:] in (["check"], ["apply"]), "usage: battery_forcible_send.py check|apply")

# the state found, all checks before any write
status, t100 = call("GET", "/things/" + THING_47100)
check(status == 200 and t100["configuration"].get("writeStart") == "47100" and t100["bridgeUID"] == BRIDGE,
      "47100 write thing not as expected")
control_links = links(CONTROL)
check(control_links in ([THING_47100 + ":number"], []), f"control item links unexpected: {control_links}")
status, ctl = call("GET", "/items/" + CONTROL)
check(status == 200 and ctl["type"] == "Number", "control item missing or not Number")
for name in ITEMS:
    status, _ = call("GET", "/items/" + name)
    print(f"item {name}:", "exists" if status == 200 else "missing")
status, t246 = call("GET", "/things/" + THING_47246)
print(f"thing {THING_47246}:", "exists" if status == 200 else "missing")
status, _ = call("GET", "/rules/" + RULE_UID)
rule_exists = status == 200
print(f"rule {RULE_UID}:", "exists" if rule_exists else "missing")
print("control item linked to:", control_links or "nothing")
if not apply:
    raise SystemExit(0)

# 1. the data thing for 47246 (setting mode), as the 47100 one
if t246 is None:
    status, _ = call("POST", "/things", THING)
    check(status == 201, f"thing POST: HTTP {status}")
for _ in range(20):
    status, t246 = call("GET", "/things/" + THING_47246)
    if status == 200 and t246["statusInfo"]["status"] == "ONLINE":
        break
    time.sleep(1)
check(t246 is not None and t246["statusInfo"]["status"] == "ONLINE", "47246 thing not ONLINE")
check(any(c["uid"] == THING_47246 + ":number" for c in t246["channels"]), "47246 thing has no number channel")
print("thing 47246 ONLINE")

# 2. the two items (no groups: nothing persisted, not on any page)
for name, (label, options) in ITEMS.items():
    status, _ = call("PUT", "/items/" + name, {"type": "Number", "name": name, "label": label, "category": "",
                                               "tags": [], "groupNames": []})
    check(status in (200, 201), f"item PUT {name}: HTTP {status}")
    status, _ = call("PUT", f"/items/{name}/metadata/stateDescription",
                     {"value": " ", "config": {"options": options, "pattern": "%s"}})
    check(status in (200, 201), f"stateDescription PUT {name}: HTTP {status}")
    print("item", name, "ok")

# 3. setting-mode item to 47246
status, _ = call("PUT", link_path(SETTING, THING_47246 + ":number"),
                 {"itemName": SETTING, "channelUID": THING_47246 + ":number", "configuration": {}})
check(status == 200, f"link {SETTING}: HTTP {status}")

# 4. the rule, before the control item loses its link
if rule_exists:
    status, _ = call("PUT", "/rules/" + RULE_UID, RULE)
else:
    status, _ = call("POST", "/rules", RULE)
check(status in (200, 201), f"rule write: HTTP {status}")
for _ in range(20):
    status, body = call("GET", f"/rules/{RULE_UID}")
    st = (body or {}).get("status", {})
    if status == 200 and st.get("status") == "IDLE":
        break
    time.sleep(1)
check(st.get("status") == "IDLE", f"rule not IDLE: {st}")
print("rule", RULE_UID, "IDLE")

# 5. command item to 47100, then 6. the control item off it
status, _ = call("PUT", link_path(COMMAND, THING_47100 + ":number"),
                 {"itemName": COMMAND, "channelUID": THING_47100 + ":number", "configuration": {}})
check(status == 200, f"link {COMMAND}: HTTP {status}")
if control_links:
    status, _ = call("DELETE", link_path(CONTROL, THING_47100 + ":number"))
    check(status == 200, f"unlink {CONTROL}: HTTP {status}")

# verify
check(links(CONTROL) == [], f"control item still linked: {links(CONTROL)}")
check(links(COMMAND) == [THING_47100 + ":number"], f"command item links: {links(COMMAND)}")
check(links(SETTING) == [THING_47246 + ":number"], f"setting item links: {links(SETTING)}")
print("links ok: control item unlinked, command item -> 47100, setting item -> 47246")
