#!/usr/bin/env python3
"""Let water_meter_error warn only about a lasting reading error, with an all-clear (user, 2026-12-08: the pushes on
every reading error were pointless; chosen: warn after 15 minutes without a valid reading, all-clear included). The rule
sent a push whenever water_meter_error left "no error": 122 in the twelve months to 2026-12-08, 116 of them a single
three-minute round ("Rate too high" or "Neg. Rate") that the next round corrected. The six lasting ones were all
"Neg. Rate" runs of 30 minutes to 46 hours: one reading too high, held as the meter's previous value until real use
passed it, with the consumption missing meanwhile. Now the rule runs every minute and warns once when the meter is
online (water_meter_status updated within 15 minutes) and in error while its last valid reading, which is what the
meter publishes as water_meter_timestamp, is older than 15 minutes; once a newer valid reading arrives it reports the
gap. The age needs no timer and survives restarts; a restart during a warning only sends it once more (cache.private
starts empty). Offline stays water_meter_watchdog's. apply also sets the German description from i18n/de_labels.py.
Usage: water_meter_error_lasting.py check|apply   (on homepi; the REST token from ~/.openhab_token, never printed)"""
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "i18n"))
from de_labels import RULE_DESCRIPTIONS  # noqa: E402

TOKEN = open(os.path.expanduser("~/.openhab_token")).read().strip()
BASE = "http://127.0.0.1:8080/rest"
UID = "water_meter_error"
APPLY = sys.argv[1:2] == ["apply"]

OLD_TRIGGERS = [("core.ItemStateChangeTrigger", {"itemName": "water_meter_error", "previousState": "no error"})]
NEW_TRIGGERS = [{"id": "1", "type": "timer.GenericCronTrigger", "configuration": {"cronExpression": "0 * * * * ? *"}}]
OLD = """const error = items.getItem('water_meter_error').state;

// NULL or UNDEF is no error, only a missing report
if (error && error !== 'no error' && error !== 'NULL' && error !== 'UNDEF') {
  actions.NotificationAction.sendBroadcastNotification(
    'Wasserzähler meldet einen Fehler!\\n' + error
  );
}"""
NEW = """// Warns once when the water meter, while online, has produced no valid reading for 15 minutes, and gives the
// all-clear with the gap once a valid reading arrives. Almost every reading error is a single three-minute round
// ("Rate too high" or "Neg. Rate") that the next round corrects (116 of 122 in the twelve months to 2026-12-08);
// only a lasting "Neg. Rate" run (one reading too high, held until real use passes it) is worth a push.
// water_meter_timestamp is the time of the last valid reading, so its age is the length of the disturbance and
// survives restarts; a meter that sends nothing at all is water_meter_watchdog's to report.
const threshold_minutes = 15;

const error = items.getItem('water_meter_error').state;
const timestamp_item = items.getItem('water_meter_timestamp');
const last_report = items.getItem('water_meter_status').lastStateUpdateInstant;
const now = time.ZonedDateTime.now();
const since = now.minusMinutes(threshold_minutes).toInstant();
const is_alive = last_report !== null && last_report.isAfter(since);
// NULL, UNDEF or an empty text is no error, only a missing report
const is_error = !['no error', '', 'NULL', 'UNDEF'].includes(error);

function duration_text(minutes) {
  return minutes < 120 ? minutes + ' Minuten' : Math.round(minutes / 60) + ' Stunden';
}

if (!timestamp_item.isUninitialized) {
  const last_valid = timestamp_item.rawState.getInstant();
  // epoch ms of the last valid reading before the warning, while one is out
  const warned_at_valid = cache.private.get('warned_at_valid');
  if (warned_at_valid === null) {
    if (is_alive && is_error && last_valid.isBefore(since)) {
      actions.NotificationAction.sendBroadcastNotification(
        'Wasserzähler liest seit ' + threshold_minutes + ' Minuten keinen gültigen Wert ('
          + error.split(' - ')[0].trim() + ').'
      );
      cache.private.put('warned_at_valid', last_valid.toEpochMilli());
    }
  } else if (last_valid.toEpochMilli() > warned_at_valid) {
    const minutes = Math.round((last_valid.toEpochMilli() - warned_at_valid) / 60000);
    actions.NotificationAction.sendBroadcastNotification(
      'Wasserzähler liest wieder korrekt (' + duration_text(minutes) + ' ohne gültigen Wert).'
    );
    cache.private.remove('warned_at_valid');
  }
}"""


def triggers(rule):
    return [(t["type"], t.get("configuration", {})) for t in rule["triggers"]]


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        return e.code, None


if __name__ == "__main__":
    st, rule = call("GET", f"/rules/{UID}")
    assert st == 200, (UID, st)
    scripts = [a for a in rule["actions"] if a["configuration"].get("script")]
    assert len(scripts) == 1, f"{len(scripts)} script actions"
    script = scripts[0]["configuration"]["script"].strip()
    new_triggers = [(t["type"], t["configuration"]) for t in NEW_TRIGGERS]
    if script == NEW and triggers(rule) == new_triggers and rule.get("description") == RULE_DESCRIPTIONS[UID]:
        print(f"{UID}: already warns only about lasting errors")
        sys.exit(0)
    assert script in (OLD, NEW), "script differs from the expected one"
    assert triggers(rule) in (OLD_TRIGGERS, new_triggers), f"unexpected triggers {triggers(rule)}"
    print(f"{UID}: script {'unchanged' if script == NEW else 'replaced'}, triggers -> every minute, description set")
    scripts[0]["configuration"]["script"] = NEW + "\n"
    keys = ("uid", "name", "description", "tags", "triggers", "conditions", "actions", "configuration",
            "configDescriptions", "visibility", "templateUID")
    put = {k: rule[k] for k in keys if k in rule}
    put["triggers"] = NEW_TRIGGERS
    put["description"] = RULE_DESCRIPTIONS[UID]
    print(f"{UID}: PUT", call("PUT", f"/rules/{UID}", put)[0] if APPLY else "(check)")
    if APPLY:
        st, back = call("GET", f"/rules/{UID}")
        back_scripts = [a["configuration"]["script"].strip() for a in (back or {}).get("actions", [])
                        if a["configuration"].get("script")]
        ok = (st == 200 and triggers(back) == new_triggers and back.get("description") == RULE_DESCRIPTIONS[UID]
              and back_scripts == [NEW])
        print(f"{UID}: read back", "ok" if ok else "DIFFERS", "| status", (back or {}).get("status", {}).get("status"))
