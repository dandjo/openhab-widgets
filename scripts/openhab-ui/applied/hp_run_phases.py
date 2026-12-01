#!/usr/bin/env python3
"""The heat pump's run phases of today and yesterday for the heating card's chart of the mean powers (user,
2026-12-01: the x axis the real time of the modes, "Ø je Laufphase"): the rule hp_run_phases writes them every 5
minutes and right after openHAB starts as JSON into the String item heatpump_run_phases, which is not persisted.

A phase is a stretch of one purpose, by the states applied/hp_day_means.py takes the hours of the day's means from:
hot water while the three-way valve is on DHW or the tank's booster heater is on, space heating while the heating is
switched on otherwise. A phase under 6 minutes (a valve's blip) goes to the one before it, neighbours of one purpose
join, and the stretches of neither are left out. A phase's mean powers are its purpose's day counters' rise over its
hours: from its start to the start of that purpose's next phase, or to the day's last reading (now, today), as a
counter grows only in its purpose and its readings lag up to a minute behind the phase's end; so the phases of a day
add up to its totals, and their means over the hours weigh up to the day's means. The JSON: {"n": minutes since
midnight at the run, "t": today's phases, "y": yesterday's}, a phase [purpose "s" or "d", start, end (minutes since
its midnight), kW electricity, kW heat]. Yesterday's are worked out once a day and kept in the rule's private cache.

Usage: hp_run_phases.py check|apply   (on homepi, as pi; the API token from ~/.openhab_token, never printed)"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8080/rest"
TOKEN = open(os.path.expanduser("~/.openhab_token")).read().strip()
ITEM, RULE_UID = "heatpump_run_phases", "hp_run_phases"
LABEL = "Wärmepumpe Laufphasen heute und gestern"
SCRIPT = """// the heat pump's run phases of today and yesterday as JSON in """ + ITEM + """ for the heating card's
// chart (applied/hp_run_phases.py, which says how they are found); a phase [purpose 's' or 'd', start, end in
// minutes since its midnight, kW electricity, kW heat]
const VALVE = 'espaltherma_3way_valve_mode';
const BSH = 'espaltherma_bsh_mode';
const HEATING = 'pyaltherma_climate_control_power';
// a purpose's day counters of electricity and heat, which begin anew at midnight with a zero in InfluxDB
const COUNTERS = {s: ['espaltherma_energy_space_today', 'espaltherma_heating_energy_space_today'],
                  d: ['espaltherma_energy_dhw_today', 'espaltherma_heating_energy_dhw_today']};
const MIN_MS = 6 * 60000;
const ms = (zdt) => zdt.toInstant().toEpochMilli();

// the phases between two times: [purpose, start, end] in milliseconds
const phases = (from, to) => {
  const states = {};
  const changes = [];
  [['valve', VALVE], ['bsh', BSH], ['heating', HEATING]].forEach(([key, name]) => {
    const p = items.getItem(name).persistence;
    const before = p.persistedState(from, 'influxdb');
    states[key] = before === null ? null : String(before.state);
    p.getAllStatesBetween(from, to, 'influxdb').forEach((s) => {
      changes.push([ms(s.timestamp), key, String(s.state)]);
    });
  });
  changes.sort((a, b) => a[0] - b[0]);
  const raw = [];
  let since = ms(from);
  const add = (until) => {
    if (until > since) {
      const purpose = states.valve === 'DHW' || states.bsh === 'ON' ? 'd' : (states.heating === 'ON' ? 's' : 'o');
      const last = raw[raw.length - 1];
      if (last && last[0] === purpose) {
        last[2] = until;
      } else {
        raw.push([purpose, since, until]);
      }
    }
    since = Math.max(since, until);
  };
  changes.forEach(([t, key, state]) => {
    add(t);
    states[key] = state;
  });
  add(ms(to));
  // a phase under 6 minutes goes to the one before it, then neighbours of one purpose join
  const joined = [];
  raw.forEach((p) => {
    const last = joined[joined.length - 1];
    if (last && (p[2] - p[1] < MIN_MS || last[0] === p[0])) {
      last[2] = p[2];
    } else {
      joined.push(p.slice());
    }
  });
  return joined.filter((p) => p[0] !== 'o' && p[2] - p[1] >= MIN_MS);
};

// a day counter's reading at a time in kWh: 0 up to its day's start, else its last reading before
const counter = (name, t, dayStart) => {
  if (t <= dayStart) {
    return 0;
  }
  const s = items.getItem(name).persistence.persistedState(time.toZDT(new Date(t)), 'influxdb');
  if (s === null || ms(s.timestamp) < dayStart) {
    return 0;
  }
  const q = s.quantityState;
  return q === null ? (Number(s.numericState) || 0) : q.toUnit('kWh').float;
};

// a day's phases with their mean powers; end: the time a purpose's last phase takes its energy up to
const day = (from, to, end) => {
  const start = ms(from);
  const list = phases(from, to);
  return list.map((p, i) => {
    const next = list.slice(i + 1).find((x) => x[0] === p[0]);
    const until = next ? next[1] : end;
    const hours = (p[2] - p[1]) / 3600000;
    const [el, heat] = COUNTERS[p[0]].map((c) =>
      Math.max(0, counter(c, until, start) - counter(c, p[1], start)) / hours);
    return [p[0], Math.round((p[1] - start) / 60000), Math.min(1440, Math.round((p[2] - start) / 60000)),
            Number(el.toFixed(3)), Number(heat.toFixed(3))];
  });
};

const now = time.toZDT();
const today = time.toZDT('00:00');
const key = today.toLocalDate().toString();
let yesterday = cache.private.get('yesterday');
if (!yesterday || yesterday.day !== key) {
  // up to the last reading before midnight, where the counters begin anew
  yesterday = {day: key, phases: day(today.minusDays(1), today, ms(today) - 1)};
  cache.private.put('yesterday', yesterday);
}
items.getItem('""" + ITEM + """').postUpdate(JSON.stringify({
  n: Math.round((ms(now) - ms(today)) / 60000), t: day(today, now, ms(now)), y: yesterday.phases}));
"""
DESCRIPTION = ("Schreibt alle 5 Minuten und nach dem Start die Laufphasen der Wärmepumpe von heute und gestern in "
               "heatpump_run_phases: je Phase Zweck (Heizung oder Warmwasser), Beginn, Ende und die mittlere Strom- "
               "und Wärmeleistung aus den Tageszählern, für die Grafik der mittleren Leistungen auf der "
               "Heizungskarte (applied/hp_run_phases.py). Warmwasser: Ventil auf Warmwasser oder Zusatzheizung an; "
               "Heizung: sonst bei eingeschalteter Heizung; Phasen unter 6 Minuten zählen zur vorigen.")


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode()
            return r.status, (json.loads(text) if text.startswith(("{", "[")) else text)
    except urllib.error.HTTPError as e:
        return e.code, None


def main():
    if sys.argv[1:2] not in (["check"], ["apply"]):
        sys.exit(__doc__)
    rule = {
        "uid": RULE_UID,
        "name": "Wärmepumpe Laufphasen",
        "description": DESCRIPTION,
        "tags": [],
        "triggers": [{"id": "1", "type": "timer.GenericCronTrigger",
                      "configuration": {"cronExpression": "20 0/5 * * * ? *"}},
                     # right after a start too: the item is not persisted and would stay NULL until the next run
                     {"id": "3", "type": "core.SystemStartlevelTrigger", "configuration": {"startlevel": 100}}],
        "conditions": [],
        "actions": [{"id": "2", "type": "script.ScriptAction",
                     "configuration": {"type": "application/javascript", "script": SCRIPT}}],
    }
    item = {"type": "String", "name": ITEM, "label": LABEL, "category": "", "tags": [], "groupNames": []}
    status, live = call("GET", f"/items/{ITEM}")
    print(f"item {ITEM}:", "exists" if status == 200 else "missing")
    status, live_rule = call("GET", f"/rules/{RULE_UID}")
    exists = status == 200
    same = exists and live_rule["actions"][0]["configuration"].get("script") == SCRIPT
    print(f"rule {RULE_UID}:", ("exists, script " + ("unchanged" if same else "differs")) if exists else "missing")
    if sys.argv[1] == "apply":
        print("item PUT", call("PUT", f"/items/{ITEM}", item)[0])
        print("rule", ("PUT " + str(call("PUT", f"/rules/{RULE_UID}", rule)[0])) if exists else
              ("POST " + str(call("POST", "/rules", rule)[0])))
        print("run now:", call("POST", f"/rules/{RULE_UID}/runnow", {})[0])


main()
