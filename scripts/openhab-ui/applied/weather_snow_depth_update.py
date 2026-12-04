#!/usr/bin/env python3
"""Snow for the PV optimizers' broadcasts (user, 2026-12-04): the item weather_snow_depth (Number:Length in cm, the snow
lying on the ground now by Open-Meteo's best match, in the weather group and restored after a restart), filled by the
rule weather_forecast, and the scripts beside this script for the rules weather_forecast (weather_forecast_rule.js) and
huawei_optimizers (huawei_optimizers.js), which reports an optimizer without voltage while snow lies as probably under
snow. The rules get their scripts and their descriptions (i18n/de_labels.py) by a rule-only PUT, which keeps the item
states and clears the rules' cache; each is put while idle, huawei_optimizers between two of its runs (every minute
at :30). weather_forecast then runs once, so that the item has its state before huawei_optimizers' next live run.
Usage: weather_snow_depth_update.py check|apply   (on homepi, as pi; the API token from ~/.openhab_token)"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "i18n"))
from de_labels import RULE_DESCRIPTIONS  # noqa: E402

BASE = "http://127.0.0.1:8080/rest"
TOKEN = open(os.path.expanduser("~/.openhab_token")).read().strip()
NAME = "weather_snow_depth"
ITEM = {"name": NAME, "type": "Number:Length", "label": "Schneehöhe (Modell)", "category": "material:ac_unit",
        "tags": [], "groupNames": ["weather", "mapdb_change_restore"]}
METADATA = {"unit": {"value": "cm"},
            "stateDescription": {"value": " ", "config": {"pattern": "%.0f %unit%", "readOnly": True}}}
SCRIPTS = {"weather_forecast": "weather_forecast_rule.js", "huawei_optimizers": "huawei_optimizers.js"}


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


def idle(uid):
    """Wait for the rule to be idle; huawei_optimizers (it starts at :30 and reads for up to half a minute) also from
    second 2 to 20 of a minute, between two runs."""
    for _ in range(60):
        second = time.localtime().tm_sec
        status = call("GET", f"/rules/{uid}")[1]["status"]["status"]
        if status == "IDLE" and (uid != "huawei_optimizers" or 2 <= second <= 20):
            return
        time.sleep(1 if second > 50 or second < 2 else 3)
    raise SystemExit(f"rule {uid} not idle")


apply = sys.argv[1] == "apply"
assert call("GET", "/items/weather")[0] == 200, "group weather missing"
exists = call("GET", f"/items/{NAME}")[0] == 200
print(f"item {NAME}:", "exists" if exists else "missing")
rules = {}
for uid, script in SCRIPTS.items():
    status, rule = call("GET", f"/rules/{uid}")
    assert status == 200 and len(rule["actions"]) == 1, uid
    text = open(os.path.join(HERE, script), encoding="utf-8").read()
    changed = rule["actions"][0]["configuration"]["script"] != text or rule.get("description") != RULE_DESCRIPTIONS[uid]
    print(f"rule {uid}: script {len(text)} chars,", "changed" if changed else "unchanged")
    if changed:
        rule["actions"][0]["configuration"]["script"] = text
        rule["description"] = RULE_DESCRIPTIONS[uid]
        rules[uid] = {k: rule[k] for k in ("uid", "name", "description", "tags", "triggers", "conditions", "actions",
                                           "configuration", "visibility") if k in rule}
if apply:
    # the item first: a PUT of an existing item would reset its state
    if not exists:
        status = call("PUT", f"/items/{NAME}", ITEM)[0]
        meta = [call("PUT", f"/items/{NAME}/metadata/{ns}", m)[0] for ns, m in METADATA.items()]
        print(f"item {NAME}: PUT {status}, metadata {meta}")
    for uid, rule in rules.items():
        idle(uid)
        print(f"rule {uid}: PUT {call('PUT', f'/rules/{uid}', rule)[0]}")
        if uid == "weather_forecast":
            print(f"rule {uid}: run now {call('POST', f'/rules/{uid}/runnow', {})[0]}")
            for _ in range(60):
                time.sleep(1)
                if call("GET", f"/rules/{uid}")[1]["status"]["status"] == "IDLE":
                    break
            print(f"item {NAME}: {call('GET', f'/items/{NAME}')[1]['state']}")
