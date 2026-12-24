import os, re, textwrap
import yaml
EXPORT = os.environ.get("EXPORT", "export")
W = {f[:-4]: yaml.safe_load(open(os.path.join(EXPORT, f))) for f in os.listdir(EXPORT) if f.endswith(".yml")}

OVERVIEW = [
    ("weather-card", "Weather", "A slim bar across the top: the present weather drawn in the style of the energy "
     "flow (`weather-icon`: sun or moon, clear, behind one or two clouds or veil streaks, clouds with rain, snow, a "
     "bolt or fog, the sun peeking out for showers, gently "
     "animated), the outdoor temperature from a local sensor, and today and the next two days, each with its weather "
     "drawn beside its maximum over its minimum. While an official warning of GeoSphere Austria is in effect or begins within 24 hours, it is teased "
     "beside the temperature: a disc in its level's colour (yellow, orange, red) with an exclamation mark and a ring "
     "pulsing out of it, on a wider screen in a pill with the warning's short text (*Thunderstorm until 20:00*). On a "
     "phone the gaps narrow, and below 380 px the chevron goes, so the bar keeps its fit. A tap opens the weather page of "
     "my installation as a popup (see [Weather](#weather)). Its items come from two rules, "
     "`scripts/openhab-ui/applied/weather_forecast_rule.js`, which reads Open-Meteo's GeoSphere AROME Austria model, "
     "and `weather_warnings_rule.js`, which reads GeoSphere Austria's warnings and sends a broadcast notification "
     "when their level rises to orange or red."),
    ("energy-flow-card", "Energy flow", "A regular star around the house: PV, heat pump, air conditioner, E-Car, the "
     "household appliances together, ventilation, battery and grid, each with its power and today's energy; each "
     "consumer's share of the house's power in a pill on its line, and the house's ring as a pie of that power, the "
     "rest no known consumer draws in grey. PV, grid and battery have a pill too: how much of what the three deliver "
     "together comes from each, or, on a feed-in or a charge, how much of it goes there. "
     "Under the star a strip names that rest, the house's power less the star's "
     "consumers as Other consumers with its share of the house's power in a pill, over a row of tiles: first the "
     "house, its node as in the star beside its name, power and today's energy, then the consumers outside the star "
     "that no switch tile shows (network, refrigerator, media) as tiles like the house's, each with its device drawn "
     "as a node of the star that pulses while it draws more than its standby, its name, its power with its share of "
     "the house's power in a pill and today's energy, opening its device's page with a tap, and what no meter counts; "
     "all tiles equally wide in columns, always in the same places. Every node "
     "is one grey ring around its drawing, the ring carrying what the node shows beyond it; a working ring and its "
     "arc swell inwards and outwards at their brightest, about half again as wide as at rest. Dots run "
     "along the lines in the direction of the flow at four speeds and slide under the node rims; while power flows "
     "through a node, its ring pulses in its colour. The icons move with the power (sun rays, dots down the air streams and along the pylon's wires, a pulsing bolt over the middle of the "
     "charging car, sparkles twinkling while the appliances run, the battery filled to its state of charge, the "
     "ventilation unit's fan turning and its air arrows flowing, fresh air in and used air out), the heat pump, "
     "outdoor and indoor unit, its fan with its compressor: while only its electric heaters run it stands and the energy only flows. Badges just "
     "outside the rings tell what the heat pump does (space heating, hot water, defrost, a red bolt while only its "
     "electric heaters run), the air conditioner's mode (heating, cooling, drying, fan, automatic) and the ventilation's level; a badge is filled in its "
     "colour while its device works and grey otherwise. A running timer covers its device's ring with an arc, "
     "full at what it was last set to, the battery's ring is filled with its state of charge, and the heat pump's, "
     "while it charges the tank, towards the charge's expected end; beside such an arc "
     "the rest of the ring pulses softly and, while the node works, the arc pulses in step with it, brightest and "
     "widest with it. A tap on "
     "a node opens its device's page of my installation, on the house and the appliances a popup of their own. "
     "Under the star a tile: the house as its node inside the pie of what the consumers "
     "draw, with its power and today's energy against yesterday's at this time "
     "in a pill (the difference in kWh). PV's energy is the strings' generation: a hybrid "
     "inverter's own day yield counts the battery's discharge and leaves out what charges the battery. The card "
     "places its lines and nodes as "
     "`flow-link` and `flow-node`. The recording and the dark screenshot show it with demo powers; today's energies "
     "and the comparisons are those of the moment shown."),
    ("switches-card", "Switches", "The switchable plugs under the energy flow as `switch-tile`s, five abreast, three "
     "on a phone: icon, a round on/off badge, name, power with its share of the house's power in a pill (filled "
     "while it draws more than 2 W) and today's energy; a tap anywhere switches, and while on a tile is tinted and "
     "outlined in its colour."),
    ("appliances-card", "Appliances", "Washing machines, dryer and dishwasher as small tiles like the energy flow's "
     "other consumers: each drawn inside a ring filled with the program progress, the rest of it pulsing and the arc "
     "in step with it, drums and paddles turning and the spray arm spraying while they run; beside it its name, its "
     "power with its share of the house's power in a pill as the other consumers', and when it will be done "
     "with the time left (the plug machine: since when it runs and for how long), \"done\" once it is, or today's "
     "energy. The plug machine, which reports no progress, fills its ring roughly, over 90 minutes from its start "
     "(the median of its runs), held at 95 % until it is done. The appliances' "
     "popup keeps them as `appliance-tile`s. The screenshot shows it with demo values."),
    ("heating-card", "Heating and hot water", "Two tiles in the appliances' style, the DHW tank and the heat pump: "
     "the tank drawn as in the heat pump card, its water in three layers (the top in its temperature's colour) with "
     "the Effect Heater beside it, lit while it heats, bubbles rising in its water while it charges (by the "
     "compressor, outside a defrost, or by the booster heater), its ring filled by its temperature and a badge for "
     "where its heat comes from (the booster heater's red bolt, else the heat pump while the compressor charges the tank); the "
     "heat pump as the energy flow's node with its mode badge, filled while the heat pump's own measured circuit "
     "draws, its red bolt only for the backup heater in the wall unit (the tank's booster heater shows on the tank), "
     "its ring as in the energy flow, whole while it draws and filling towards the expected end of a hot-water "
     "charge, during which it says so in place of its setpoint. The charge has a strip across both tiles: the time "
     "left, a bar filling towards the end, since when it runs and when it will be done, or that the booster heater "
     "heats; a tap opens the tank's popup. "
     "Each tile's pill holds the temperature, the tank's and the leaving water's, filled in the tile's colour while "
     "hot water or heating is switched on, outlined while off, beside a tinted pill with the setpoint and a small "
     "target icon; a tap opens the heat pump's page of my installation. Below them "
     "the day as a sum in one tile, electricity × COP = heat: electricity and heat as rings of space heating, DHW "
     "and standby with the total inside, the day's COP between them, each over a pill against yesterday (the "
     "energies at this time in kWh, the COP yesterday's whole day), and the same sum in a row for space heating "
     "and for DHW, with the parts' kWh, their shares in per cent and their COPs (hovering a part lifts it "
     "everywhere); a tap on "
     "one opens the item popup with that COP large inside its ring, beside it today's heat and electricity it is "
     "the ratio of and yesterday's whole day, and its course over the day. Under them the day's run phases on a "
     "clock axis (hot water while the heat pump makes hot water, space heating while the heating is switched on "
     "otherwise): each a rectangle from its start to its end, as high as its mean heat, its mean electricity a solid "
     "band at its foot and the heat from the air a light shade above it, so each area is the phase's energy; "
     "yesterday's phases as dashed outlines behind them. The phases come as JSON from the rule in "
     "[`scripts/openhab-ui/applied/hp_run_phases.py`](scripts/openhab-ui/applied/hp_run_phases.py), which works "
     "them out every five minutes from the day counters. A tap opens a popup with today's means and hours over the "
     "means and the hours per day of the month. "
     "While the heating runs, a line under its tile says since when, "
     "on the tank's until the strip shows. A round badge right of "
     "each tile's pills counts today's compressor runs in the tile's mode: every stretch of 2 minutes or more in "
     "which the compressor runs with the three-way valve on that side, so a charge that takes over a running heating "
     "run counts for hot water (the restarts of a defrost do not count), outlined in the tile's colour, grey at "
     "none; while the cycle guard of my installation "
     "holds back the next start after a stop (it lowers the leaving water setpoint until the return water has "
     "cooled well below the heating curve, so that the run after it lasts), a line under the heating tile says "
     "so. The screenshots show it with the heat pump card's demo values."),
    ("electricity-price-card", "Electricity price", "The all-in price now with where it stands among the next 24 "
     "hours (expensive, average, or cheap now), a sentence saying when waiting pays and by how much, and the next 24 "
     "hours as bars from zero: the running hour orange, the cheapest three in a row green with their mean over them, "
     "the dearest with its price and hour. Under them the next surplus window of the renewable energy community the "
     "house belongs to. The hours ahead come from the JSON the rule `applied/tile_history.py` writes into the item "
     "`tileHistory`. A tap on the bars opens the page `epex_spot`."),
    ("heatpump-card", "Heat pump", "A section through the house: the outdoor unit on the roof (the energy flow's "
     "`flow-node`), wall unit, three-way valve, DHW tank (in layers, the Effect Heater beside it, bubbles rising in it "
     "while it charges) and radiators in "
     "the basement, floor heating on the two levels above. Every device is one grey ring like the energy flow's "
     "nodes, pulsing while it works, softly beside the arc that shows its value, which pulses in step with it; the outdoor unit's fan turns while the compressor runs and its ring is filled by the compressor's "
     "frequency, the wall unit's by its own draw, the measured circuit (full and red while the backup heater runs; "
     "the tank's booster heater does not count), the tank's by its temperature, radiators and floor loops by the "
     "leaving water while they carry it. Dots run along the pipes, as many as a pipe is long, one at least, "
     "faster with the water's flow or the compressor's "
     "frequency, and all of them backwards during a defrost. The valve shows its position in its icon. Badges just "
     "outside three rings say what the outdoor unit's ring shows (*Hz*) and the wall unit's (water while it flows, a red "
     "bolt while the backup heater runs) and where the tank's heat comes from; grey while their device rests. Tiles in the "
     "style of the switch tiles hold the figures: the outdoor unit (its power, the compressor, both outdoor sensors "
     "and its heat exchanger), the control (heating, hot water, Smart Grid, day heating on or off and the outdoor "
     "mean its heating curve works with), the refrigerant, the heating circuit (the leaving water setpoint over leaving and "
     "inlet water), the climate of the two floors, the tank with its booster heater and the indoor unit (flow, water "
     "pressure, backup heater), each tinted in its "
     "colour while what it shows is at work. A tap on a tile, the wall unit, the outdoor unit, "
     "the tank, the valve or a floor's loops opens its quick popup (see [Quick popups](#quick-popups)). At the card's top, across its "
     "whole width as the energy flow's tiles, the electrical power, the heat and the COP as a row of value tiles that "
     "open their quick popups too (today's split and COPs are in the heating card). The drawing ends at the house's "
     "walls, and the tiles beside them end flush with the walls; on a phone it takes the card's width inside the same "
     "padding as the value tiles above it, so the house and its outer tiles line up with them. Everywhere else it "
     "stands at its own size, as the energy flow does, so their texts keep the UI's sizes and their rings come out the "
     "same and never shrink, centred and in the middle of the height the card is given. The recordings show it with demo "
     "values (a space heating run)."),
    ("consumption-card", "Consumption today", "On top today's self-consumption (the PV generation less the export, of "
     "the generation) and self-sufficiency (the consumption not taken from the grid) as rings, each with yesterday's "
     "whole day in a pill, green while today's share is higher, orange while lower (the prop selfRow hides them where "
     "the page shows them already). Below, today's consumption as a ring split by source (PV with the battery, "
     "the grid less what charged the battery from it) with the total inside, beside it each source's share and kWh "
     "and the total against yesterday at this time in a pill (the difference in kWh). Under it the consumers as a "
     "ranking, the largest on top, each with its energy today and a bar measured against the largest; how many kWh "
     "more (orange) or fewer (green) it drew than yesterday until this time stands there from 0.5 kWh on, and "
     "consumers that used nothing share one line at the end. The screenshot shows it with demo "
     "values."),
    ("energy-days-card", "Energy per day", "The month's daily home consumption as stacked bars: from PV straight, from "
     "the battery and from the grid (less what charged the battery from it), with the strings' PV generation as a "
     "line."),
    ("pv-days-card", "PV production per day", "The daily PV generation of a year (the strings' energy) in four views "
     "a bar switches: a "
     "calendar heatmap of the year, two half-years, twelve month calendars and the months' sums as bars; a wider "
     "screen gets the year, the month calendars and the bars, a phone the half-years instead of the year."),
    ("peak-days-card", "Peak quarter-hour per day", "Every day's strongest quarter-hour mean of the grid import "
     "(a daily item the rule grid_peaks writes) in the same four views as the PV calendar, white to dark red up to "
     "8000 W; the bars show each month's peak, the strongest day, which the grid operator charges for, the average "
     "daily peak in the tooltip."),
    ("temperatures-card", "Temperatures", "Indoor and outdoor temperature now, each with its change over the last "
     "hour in a pill beside it and under that indoors the room's climate in a word (from the humidity), outdoors "
     "whether airing dries or dampens the rooms (from both airs' absolute humidity); the day's minimum and maximum, "
     "and the last day as a chart from 15-minute means."),
]
PLUG = [("plug-card", "Now: the device's icon large in a ring, pulsing while it works (its energy-flow node or "
                       "appliance icon, else its icon), power, on/off pill, today's energy against yesterday's and the "
                       "7-day mean's whole days (their bars strong up to this time of day), the total on rollers like a "
                       "meter's; with `range` (kWh per 100 km) a road with the car where today's charge would take it"),
        ("plug-power-card", "Power over the day"),
        ("plug-energy-days-card", "Energy per day of the month"), ("plug-electric-card", "Voltage in its band of 230 V "
                                                                                      "± 10 %, current against the "
                                                                                      "socket's 16 A, active, reactive "
                                                                                      "and apparent power as a "
                                                                                      "triangle with the power factor "
                                                                                      "rated; the triangle's tile takes "
                                                                                      "the height a taller card beside "
                                                                                      "it leaves, the triangle in its "
                                                                                      "middle, and keeps its size "
                                                                                      "without load")]
# uid, title, what it holds; all open from the heat pump card: its tiles, wall unit, outdoor unit, tank, valve and floor
# loops and the figures at its top. Values on top in the forms of my device pages, the charts below hold one value each, two only
# where they belong together
QUICK = [
    ("heatpump-control-quick", "Control", "all the heat pump's controls: the Smart Grid, heating, hot water and "
     "automation, the DHW setpoint, the hot-water boost, the leaving water offset and the day heating's, with its "
     "last decision (when, what came of it, the forecast 24-hour mean against the threshold, when the next falls)"),
    ("heatpump-indoor-quick", "Indoor unit", "the circulation pump as a ring with the water's flow and the water "
     "pressure rated in words on top; its power without the backup heater, the flow, the pressure and the backup heater "
     "over the day"),
    ("heatpump-outdoor-quick", "Outdoor unit", "the compressor's frequency as a ring and the outdoor air beside the "
     "heat exchanger on top; its power, the compressor, the outdoor temperature with its heat exchanger's and the "
     "outdoor air sensor over the day"),
    ("heatpump-refrigerant-quick", "Refrigerant", "the hot gas against its target as a setpoint bar on top; hot gas "
     "with its target, liquid, heat exchanger and pressure over the day"),
    ("heatpump-circuit-quick", "Heating circuit", "the leaving water offset, the leaving and inlet water's spread and "
     "the leaving water against its setpoint on top; leaving with inlet water and the heat over the day"),
    ("heatpump-tank-quick", "DHW tank", "the tank in layers with its temperature against the setpoint on top; its "
     "temperature with its setpoint and its booster heater's on and off as a band over the day"),
    ("heatpump-valve-quick", "Three-way valve", "its position over the day as a band, space heating and DHW in turn"),
    ("upper-floor-quick", "Upper floor", "the humidity rated in words on top; temperature and humidity over the day"),
    ("ground-floor-quick", "Ground floor", "humidity and CO₂ rated in words on top; temperature, humidity and "
     "CO₂ over the day"),
    ("heatpump-electric-quick", "Electricity", "the split by purpose now and today as bars on top; the power of space "
     "heating, DHW and standby over the day, their energy per day of the month"),
    ("heatpump-heat-quick", "Heat", "the split by purpose now and today as bars on top; the heat of space heating and "
     "DHW over the day, per day of the month"),
    ("heatpump-cop-quick", "COP", "electricity plus ambient heat becoming heat as flow bands, now while the compressor "
     "runs and for the day, each over a row of rings with the COP in total, of space heating and of DHW; the COP and the outdoor temperature over the day, the daily COPs "
     "of the month as lines that leave out a day without the purpose, where a plain line plunged to 0")]


def fill(text, indent=""):
    """A paragraph wrapped at 120 characters."""
    return textwrap.fill(" ".join(text.split()), 120, subsequent_indent=indent, break_long_words=False,
                         break_on_hyphens=False)


def code(text):
    """Backticks around the placeholders GitHub would read as HTML tags."""
    return text.replace("<prefix>_switch", "`<prefix>_switch`").replace("<prefix>_power", "`<prefix>_power`")


def table(uid):
    params = W[uid]["props"]["parameters"]
    if all(p.get("context") == "item" and p["description"].endswith(" item") for p in params):
        rows = ["| Prop | Item | Item type |", "|---|---|---|"]
        rows += [f"| `{p['name']}` | {p['label']} | {p['description'][:-5]} |" for p in params]
    else:
        rows = ["| Prop | Description | Type | Default |", "|---|---|---|---|"]
        for p in params:
            default = f"`{p['default']}`" if "default" in p else ""
            kind = "Item" if p.get("context") == "item" else p["type"]
            rows.append(f"| `{p['name']}` | {code(p['description'])} | {kind} | {default} |")
    return "\n".join(rows)


def placed(tree):
    """The widgets a widget places itself."""
    return set(re.findall(r"widget:([a-z0-9-]+)", yaml.safe_dump(tree)))


def needs(uid, seen=None):
    """Every widget of this repository a widget needs, through the widgets it places too."""
    seen = set() if seen is None else seen
    for other in sorted(placed(W[uid]) - seen):
        if other in W:
            seen.add(other)
            needs(other, seen)
    return seen


def section(title, uid, text, example=None, shot=None, props=True):
    """A widget's section: text, an example, its screenshot and its props."""
    parts = [f"### {title}: `{uid}`\n\n{fill(text)}"]
    if shot:
        parts.append(shot)
    if example:
        parts.append(f"```yaml\n{example.strip()}\n```")
    deps = needs(uid)
    if deps:
        parts.append("Needs " + ", ".join(f"`{d}`" for d in sorted(deps)) + ".")
    if props:
        parts.append(table(uid))
    return "\n\n".join(parts) + "\n"


def details(uid):
    n = len(W[uid]["props"]["parameters"])
    return f"<details>\n<summary>{n} props</summary>\n\n{table(uid)}\n\n</details>"


def img(name, alt):
    return f"![{alt}](screenshots/{name})"


def gifs(name, alt):
    """An animated screenshot and its dark twin."""
    return img(f"{name}.gif", alt) + "\n\n" + img(f"{name}-dark.gif", f"{alt} in dark mode")


def quick_popups():
    """The quick popups: what each holds, their screenshots three abreast and their props."""
    rows = ["""## Quick popups

Compact popups the heat pump card opens: the heat pump's controls or the values and charts of one of its parts, under
a head with its state and above *All details*, which opens the heat pump's page of my installation. The head shows the
part large in a ring, as the plug card and the appliances' pages do: the popup of a device the card draws (outdoor and
indoor unit, tank, valve, the floors with their loops) that device as the card does, its ring, badges and movement
included, the others their icon. Each is a
widget that takes its items as props; open it from a link with `action: popup`, `actionModal: widget:<uid>` and its
items in `actionModalConfig`, as the card does:

```yaml
action: popup
actionModal: widget:heatpump-tank-quick
actionModalConfig:
  heatpumpDhwTankTemp: espaltherma_dhw_tank_temp
  heatpumpDhwSetpoint: espaltherma_dhw_setpoint
  heatpumpBshMode: espaltherma_bsh_mode
  heatpumpBshPower: espaltherma_electrical_power_bsh
  heatpumpWaterPumpOperation: espaltherma_water_pump_operation
  heatpumpFlowSensor: espaltherma_flow_sensor
  heatpumpValve: espaltherma_3way_valve_mode
  heatpumpInvFrequency: espaltherma_inv_frequency
  heatpumpDefrostOperaton: espaltherma_defrost_operaton
```

It opens at 630 × 630 px like an item popup, on a phone full screen; its values stand at most two abreast on top, its
charts start below their period
buttons, and a closed period menu takes no room. The card's tiles, wall unit, outdoor unit, tank, valve and floor
loops and the three figures at its top open them:
"""]
    rows += [fill(f"- `{u}`, {t if t[:2].isupper() else t[0].lower() + t[1:]}: {w}.", "  ") for u, t, w in QUICK]
    rows += ["", "| | | |", "|---|---|---|"]
    for i in range(0, len(QUICK), 3):
        group = QUICK[i:i + 3] + [None] * (3 - len(QUICK[i:i + 3]))
        rows.append("| " + " | ".join(img(f"{q[0]}.png", q[1]) if q else "" for q in group) + " |")
    rows.append("")
    for u, _, _ in QUICK:
        deps = needs(u)
        if deps:
            rows += [f"`{u}` needs " + ", ".join(f"`{d}`" for d in sorted(deps)) + ".", ""]
        rows += [details(u).replace("<summary>", f"<summary><code>{u}</code>: "), ""]
    return "\n".join(rows)


md = ["""# openHAB Widgets

MainUI widgets from my openHAB 5 installation: the cards of an energy and home dashboard and the parts they are built
from, which work on their own too: the quick popups they open, pills, bars and sliders, the nodes and lines of the
energy flow, appliance icons and tiles, a weather drawing; besides them a set of cards for every metered plug, a popup
for any item and the tile their values stand in. The UI texts are English, numbers use a decimal point; my own
installation runs the same widgets in German, as the generator builds them, and
[`scripts/openhab-ui/i18n/en.py`](scripts/openhab-ui/i18n/en.py) translates them for this repository. No widget
names an item: every item comes in as a prop, so the widgets work with any item names.

![Overview](screenshots/overview-light.png)

| Dark mode | Phone |
|---|---|
| ![Overview in dark mode](screenshots/overview-dark.png) | ![Overview on a phone](screenshots/overview-phone.png) |

## Installing a widget

In MainUI open *Developer Tools → Widgets*, create a widget and replace its code with the content of a `.yml` file from
this repository. Use it on a layout page as a component `widget:<uid>` with its props, for example:

```yaml
- component: widget:plug-card
  config:
    prefix: coffee_machine
    title: Coffee Machine
    icon: material:coffee
    color: "#8d6e63"
```

Many widgets place other widgets of this repository; install those too, under the same uids. Every section below
names the widgets one needs, directly or through the widgets it places.

The widgets rely on MainUI of openHAB 5 (SVG and CSS in card content, `:has()` for hover highlights, `color-mix()`,
aggregate chart series, `oh-context` variables). Values are shown through the items' state descriptions, so units and
number formats come from the items.

| Widget | Needs |
|---|---|
"""]
for uid in sorted(W):
    deps = needs(uid)
    md[-1] += f"| `{uid}` | {', '.join(f'`{d}`' for d in sorted(deps)) if deps else '–'} |\n"

md.append("""## Dashboard cards

The cards of my overview page. Each takes the items it shows as props; the prop names say what an item is. Most
elements open a page of my installation as a popup when tapped: the page of their device (`page:heatpump`,
`page:weather` …), or for the energy flow's house and appliances a popup of its own (`page:flow_home`,
`page:flow_appliances`). The pages are not part of this repository; the quick popups the heat pump card opens are
(see [Quick popups](#quick-popups)).
""")
for uid, title, what in OVERVIEW:
    shots = []
    for name, alt in ((f"{uid}.gif", title), (f"{uid}.png", title), (f"{uid}-dark.gif", f"{title} in dark mode"),
                      (f"{uid}-dark.png", f"{title} in dark mode")):
        if os.path.exists(os.path.join(EXPORT, "screenshots", name)):
            shots.append(img(name, alt))
    deps = needs(uid)
    need = ("\n\n" + fill("Needs " + ", ".join(f"`{d}`" for d in sorted(deps)) + ".")) if deps else ""
    md.append(f"### {title}: `{uid}`\n\n{fill(what)}{need}\n\n" + "\n\n".join(shots) + f"\n\n{details(uid)}\n")

md.append(quick_popups() + "\n")
md.append("""## Controls

The parts of the quick popups and of my device pages' controls.

""")
md.append(section("Segmented bar", "state-bar", """The states of one item as the segments of a bar, the current one
filled in the colour; a tap sends a segment's state. `options` holds `value=label` pairs separated by semicolons.
With `byText` the segments are as wide as their labels, so a long one such as *Recommended* fits on a phone;
Framework7's sliding highlight is sized for equal segments and is hidden then. `color` may be an expression, e.g. grey
while the device is off.""", """
component: widget:state-bar
config:
  item: esplyfterl_level
  options: 1=1;2=2;3=3
  color: "#26a69a"
""", img("state-bars.png", "Segmented bars")))
md.append(section("Switch tile", "switch-tile", """A plug or device as a small tile: its icon, a round on/off badge
with the power symbol (filled in its colour while on, grey while off), the name and a value such as its power; a tap
anywhere switches it. While on it is tinted and outlined in its colour. An optional `share` (e.g. its share of the
house's power, `12 %`) stands in a pill beside the value (under it in a tile narrower than 110 px), filled in a
light shade of the colour while `shareOn` is true, grey otherwise. Put several in a grid, e.g.
`grid-template-columns: repeat(auto-fill, minmax(120px, 1fr))`.""", """
component: widget:switch-tile
config:
  item: coffee_machine_switch
  title: Coffee Machine
  icon: material:coffee
  color: "#8d6e63"
  value: =Math.round(Number(items.coffee_machine_power.numericState) || 0) + ' W'
""", img("switch-tiles.png", "Switch tiles")))
md.append(section("On/off pill", "power-pill", """A device's on and off as a wide pill: a white knob with the power
symbol slides to the right and the pill fills with the device colour while on, with `onText` in it (an expression,
e.g. the mode it runs in); a tap anywhere switches. The plug cards and the device pages switch with it.""", """
component: widget:power-pill
config:
  item: faikout_perfera_switch
  color: "#29b6f6"
  onText: ="On · " + items.faikout_perfera_mode.displayState
""", img("power-pill.png", "On/off pill")))
md.append(section("Boost pill", "boost-pill", """A boost that runs for a while, as a pill: its icon in a tinted circle,
the name, what it does while it runs (`running`, an expression) or *Off*, and *Start* or *Stop*; while it runs
the pill fills with a gradient of the device colour and rings pulse from the icon. A tap anywhere switches the item.
My heat pump's hot-water boost and my air conditioner's boost both carry a rocket.""", """
component: widget:boost-pill
config:
  item: pyaltherma_dhw_powerful
  title: Hot water boost
  icon: material:rocket_launch
  color: "#fb8c00"
  running: ="running · tank " + items.espaltherma_dhw_tank_temp.displayState
""", img("boost-pills.png", "Boost pills")))
md.append("""### Slider: `pill-slider`

A setting as a wide pill slider in the device colour, for setpoints, offsets, powers and timers: a gradient fills the
bar up to the value, the white knob stays inside the bar at both ends, and the value is sent once on release. Only the
knob can be dragged, so scrolling across a slider on a phone leaves it alone. Above the
bar an icon in a tinted circle (for a timer, `ring: true`, a ring around a timer icon that empties as the item runs
down to 0, full at `ringFull`, e.g. the minutes it was last set to, or at `max`), the title with a line of context and the value large on the right; `marks` puts labels below the bar.
`value` and `context` are expressions, evaluated where the slider is placed. The slider is only built once the item
has a numeric state, because MainUI's slider starts at its minimum and a touch ending on it sends its value. It is
built anew whenever that state changes: MainUI 5.3's slider does not send the value it sent last a second time and
on release sends the item's state instead, so a value set again after the item had fallen back went out as the old one.

```yaml
component: widget:pill-slider
config:
  item: faikout_perfera_temperature_setpoint
  color: "#29b6f6"
  min: 18
  max: 30
  step: 0.5
  unit: °C
  title: Target
  icon: material:device_thermostat
  value: =items.faikout_perfera_temperature_setpoint.displayState
  context: ="Room " + items.faikout_perfera_temperature.displayState
  marks: 18=18 °C;22=22;26=26;30=30 °C
```

![Sliders](screenshots/pill-sliders.png)

""" + table("pill-slider") + "\n")
md.append("""### Switch pill: `pill-switch`

A switch for switches that stand side by side: a pill 34 px high in which a white knob with the icon of what it
switches (`icon`; the power symbol without one) slides to the right while the pill fills with the card's colour, the
name in the part the knob leaves free. Every pill has the same sizes and 12 px text. Put several in a grid that places
as many as fit, e.g. `grid-template-columns: repeat(auto-fit, minmax(120px, 1fr))`, which holds a name such as
*Hot water* and lets three pills stand abreast where there is room and two and one on a phone. A tap anywhere on the
pill switches the item.

```yaml
component: widget:pill-switch
config:
  item: pyaltherma_climate_control_power
  title: Heating
  icon: material:local_fire_department
  color: "#fb8c00"
```

![Switch pills](screenshots/pill-switches.png)

""" + table("pill-switch") + "\n")
md.append("""### Switch row: `switch-row`

A switch in a list of switches: its icon in a circle tinted in the card's colour while on, the name, *On* or *Off*, and
a switch drawn in the card's colour, a track that fills while on and a white knob that slides over. A tap anywhere
on the row switches the item.

```yaml
component: widget:switch-row
config:
  item: faikout_perfera_eco_mode
  title: Eco
  icon: material:eco
  color: "#29b6f6"
```

![Switch rows](screenshots/switch-rows.png)

""" + table("switch-row") + "\n")
md.append("""## Energy flow

The energy flow card's lines, nodes and rings, for a flow of your own. They draw SVG, so place them in an `svg`
component, in its `viewBox` coordinates: every node is a circle of radius 30 around `x`, `y`, a line runs best from
rim to rim. Place the lines first, so the nodes cover their ends and the dots slide in under the rims. Powers are
expressions in W, evaluated where the widget stands:

```yaml
component: svg
config:
  viewBox: 0 0 440 110
  width: 100%
slots:
  default:
    - component: widget:flow-link
      config: { x1: 80, y1: 45, x2: 190, y2: 45, color: "#ffb300", forward: true,
                power: "=Number(items.huawei_inverter_input_power.numericState) || 0" }
    - component: widget:flow-link
      config: { x1: 250, y1: 45, x2: 360, y2: 45, color: "#26a69a", forward: true, threshold: 100,
                power: "=Number(items.e_car_power.numericState) || 0" }
    - component: widget:flow-node
      config: { kind: pv, x: 50, y: 45, power: "=Number(items.huawei_inverter_input_power.numericState) || 0" }
    - component: widget:flow-node
      config: { kind: home, x: 220, y: 45, power: "=Number(items.home_active_power.numericState) || 0" }
    - component: widget:flow-node
      config: { kind: e-car, x: 390, y: 45, power: "=Number(items.e_car_power.numericState) || 0" }
```

The recordings show the widgets with fixed demo values.

""")
md.append(section("Node", "flow-node", """A device in a ring, its animation driven by `power`: `pv` (a straight module of
six cells with the sun in front of its corner, both brighter with the power, rays turning faster), `grid` (a pylon, red on import and green on export,
dots running along its wires), `home` (a house whose windows glow and pulse with the consumption), `heat-pump` (an
outdoor unit whose fan turns while `frequency`, the compressor's, is above 0 Hz, faster from 30 and 55 Hz),
`heat-pump-split` (the whole split heat pump: that outdoor unit with the indoor unit standing in front of its right
side),
`air-conditioner` (an indoor unit with dots flowing down its air streams), `e-car` (a car
with a bolt fading in and out while it charges), `battery` (filled to `soc`, red, orange or green), `appliances`
(an appliance's housing with sparkles for a front, the big one breathing and the small ones twinkling while
they run) and `ventilation` (a ventilation unit whose fan turns above 5 W, faster with the power, and whose two
arrows, fresh air in and used air out, flow while it runs). A node is its drawing on a disc tinted in its colour over
an opaque one in the card colour, so dots running under it disappear; the card that places it draws the grey ring
around it, as the energy flow does (`track()` in the generator), and its badges. Its animations are CSS (opacity
and transform only, which the browser runs beside its main thread) and need the generator's animation stylesheet
on a page or widget around it: every generated page and card carries it, a widget with an `svg` root cannot.""",
                   shot=gifs("flow-node", "Flow nodes")))
md.append(section("Line", "flow-link", """A line from (`x1`, `y1`) to (`x2`, `y2`) in `color`. While
|`power`| exceeds `threshold` three dots run along it, towards (`x2`, `y2`) while `forward` holds and back otherwise, at
four speeds by the power; below the threshold the line fades. The dots run a dot radius past both ends, so they slide
out from under one node's rim and back under the other's. `color` and `forward` may be expressions, e.g. the grid's
line green and outward while it exports.""", shot=gifs("flow-link", "Flow lines between three nodes")))
md.append("""## Appliances

The appliances card's icon and the tiles of its popup.

""" + section("Appliance icon", "appliance-icon", """A washer, dryer or dishwasher (`kind`: `washer`, `dryer`,
`dish-washer`) drawn inside a ring: the drum's laundry, the dryer's paddles or the dishwasher's spray arm turn while
`running` holds, droplets rise in the dishwasher. While it runs the ring fills with `progress`, or pulses where there
is none.""", """
component: widget:appliance-icon
config:
  kind: dryer
  running: =items.miele_tumble_dryer_twc560wp_program_progress.state !== 'UNDEF'
  progress: =Number(items.miele_tumble_dryer_twc560wp_program_progress.numericState) || 0
  size: 72
""", gifs("appliance-icon", "Appliance icons")))
md.append(section("Appliance tile", "appliance-tile", """An appliance as a tile of the appliances' popup: its icon, name
and state; a tap opens the page `popup` as a popup. A Miele machine comes with the items of its program (`progress`,
`state`, `program`, `phase`, `finished`, `remaining`, as the Miele binding provides them): the ring shows the
progress, the state chip is blue while it runs, green when it is finished and grey otherwise, beside it the remaining
time, and program, phase and end time below. A machine behind a metered plug comes with its `power` and an optional
`done` switch: it runs above 10 W, is finished while `done` is on, and its ring pulses. Put the tiles in a grid,
e.g. two columns. The overview's appliances card had these tiles until 2 December 2026. The screenshot shows
the appliances' popup with demo values.""", """
- component: widget:appliance-tile
  config:
    kind: washer
    title: Washing Machine 1
    popup: washing_machine_1
    progress: miele_washing_machine_wwg360_program_progress
    state: miele_washing_machine_wwg360_operation_state
    program: miele_washing_machine_wwg360_active_program
    phase: miele_washing_machine_wwg360_program_phase
    finished: miele_washing_machine_wwg360_program_finished_time
    remaining: miele_washing_machine_wwg360_program_remaining_time
- component: widget:appliance-tile
  config:
    kind: washer
    title: Washing Machine 2
    popup: washing_machine_2
    power: washing_machine_2_power
    done: washing_machine_2_finished
""", img("appliance-tile.png", "Appliance tiles")))
md.append("""## Weather

""" + section("Weather icon", "weather-icon", """The weather drawn from a symbol in the style of the energy flow's
nodes: the sun, its rays turning slowly, or the moon while `day` is false. The sky in five levels: `clear` alone,
`fair` with a small cloud, `partly` behind a cloud of its size, `mostly` peeking out behind a large cloud with a darker
one behind it, `overcast` as two clouds; `veil` behind three thin streaks; a raised cloud over `fog`, falling `rain`,
drifting white `snow` or a flickering bolt (`thunder`), with the sun peeking out at its top left for showers
(`rain_sun`, `snow_sun`, `thunder_sun`). Nothing for any other value, as an item is `NULL` after a restart. My rule
works the symbol out from Open-Meteo: a day's sky from the share of its daylight the sun shines, an hour's from the
cloud layers, the high ones counted half. My weather bar shows the present weather with it, and my weather
page each day's, beside its hours of sunshine with their share of the daylight and the strongest wind with an arrow
of its dominant direction and its compass point, above a
chart of the next 60 hours: temperature with the weather drawn above it and over the precipitation of each hour, the
wind below with arrows of its direction, both every three hours; ECharts takes no widget, so the drawings there are
this widget's layers as still SVG images. That page is part of my installation, not a widget of this repository; its rule writes the forecast as JSON
into String items, and the chart reads them through an `oh-data-series` whose `data` is an expression such as
`=JSON.parse(items.weather_hourly.state).map((r) => [r[0] * 1000, r[1]])`, with no persistence involved. The
warnings in the screenshots are demo values.""", """
component: widget:weather-icon
config:
  symbol: =items.weather_symbol.state
  day: =items.weather_is_day.state !== 'OFF'
  size: 36
""", "| Light | Dark |\n|---|---|\n| " + img("weather-forecast.png", "Weather page: warnings, days and chart") + " | "
      + img("weather-forecast-dark.png", "Weather page in dark mode") + " |")
          + "\n" + section("Weather day", "weather-day", """The popup a day of my weather page opens: at the top the day in
quarter hours as the page's chart draws the next hours, from midnight to midnight (MainUI's day chart, `chartType:
day`, its `future` the days from today); below it the day hour by hour in the columns of the page's day rows (the time,
the weather drawn with `weather-icon`, the temperature, the minutes of sunshine, the precipitation with its
probability, the wind with an arrow of its direction and its compass point), the present hour on a grey band and the
hours gone by pale. Both titles name the day. Two chevrons at the right of the popup's navbar step to the day before
or after, within the forecast's five days from today: they set a variable of an `oh-context` around the content, and
they stand fixed in the navbar's place (the popup's transform makes it their containing block; a global rule takes the
popup content's `z-index` away, so the navbar does not cover them). It reads two String items my weather rule writes as JSON for the five days of the forecast: the
hours (`[time, temperature, precipitation, wind, direction, symbol, day, probability, sunshine minutes]`) and the
quarter hours (`[time, temperature, precipitation, wind, direction]`); `date` is the day's midnight in epoch seconds.
Open it from a link:""", """
action: popup
actionModal: widget:weather-day
actionModalConfig:
  date: =loop.day.t
  weatherHourlyDays: weather_hourly_days
  weatherQuarterHours: weather_quarter_hours
""", "| Light | Dark |\n|---|---|\n| " + img("weather-day.png", "A day hour by hour") + " | "
      + img("weather-day-dark.png", "A day hour by hour in dark mode") + " |"))
md.append("""## Plug cards

Four cards for a metered plug, built from one item prefix: `<prefix>_power`, `_switch`, `_energy_today`,
`_energy_total`, `_voltage`, `_current`, `_power_factor`, `_apparent_power` and `_reactive_power`, as a Tasmota plug
provides them. On a device page they stand in the order of every page: the plug card beside the power over the day, below
them the energy per day beside the electrical card, titled after the meter (`Electrical · Nous Plug`,
`Electrical · Shelly EM`); the card between them, the device's share of the house's consumption, is the page's
own and no widget. `plug-card` also covers devices that are not plugs: give it
the device's `title`, hide the switch with `controllable: false`, or take the switch from another item with `switch`.

The comparisons with yesterday and the last 7 days come from one String item, `history`, which the rule in
[`scripts/openhab-ui/applied/tile_history.py`](scripts/openhab-ui/applied/tile_history.py) writes every ten minutes:
for each item its value yesterday and the mean of the last 7 days at this time, and the same ten minutes later, between
which the cards interpolate to the current minute, and both as whole days, which the cards name, their bars strong up
to this time; so no widget queries persistence for a comparison.

![Plug cards](screenshots/plug-cards.png)
""")
for uid, what in PLUG:
    deps = needs(uid)
    need = (" Needs " + ", ".join(f"`{d}`" for d in sorted(deps)) + ".") if deps else ""
    md.append(f"### `{uid}`\n\n{what}.{need}\n\n{table(uid)}\n")
md.append("""## Item popup: `item-popup`

The popup every tile of my device pages opens, in place of the analyzer: the item's value large and its course over
the day with arrows for earlier days, as a line for measurements or as a band of states for switches, texts and
numbers with state options (labelled from the `states` prop), or the value alone for dates. Given a second item
(`item2`, with `name`, `name2` and `color2`), it shows both values side by side and their courses as two lines, as my
tiles of two values (flow and return) open it; `dashed2` draws the second line dashed, for a reference such as the
outdoor mean beside the outdoor temperature. A third and a fourth item (`item3`, `item4` with their names and colours)
join them the same way, four values two by two on a phone (without `color4` the fourth takes a grey of the theme).
`stacked` draws each course in a chart of its own, one under the other on one time axis and one scale, with one
pointer and a tooltip box per chart, as my phase tiles open it with L1 to L3 and the neutral conductor; without it the
lines overlap in one chart (`dashed4` dashes the fourth). `abs` shows the values without their sign and
draws their amounts from 0, for the load of lines whose meter signs the direction; `scale` fits the axis to the
values, for voltages. Given `curve`, a String item holding the heating curve my rule
`heatpump_heating_curve` learns (as JSON), it draws that curve as a chart on top, with the measured bins and the
present point (`item` the outdoor mean, `item2` the setpoint). Given `ring`, the value stands large inside a ring
filled in the colour up to the value / `ring`, `caption` small under it, as the plug card shows a device; beside it the
items `fact1` and `fact2` under their names with one decimal, and given `history` (the item the rule tile_history
writes) the value's whole day yesterday. My heating card's COPs open it so (`ring: 6`, the day's heat and
electricity as the facts), with `positive`, which leaves values of 0 and below out of the course (a day's COP before
the day's first run), and `today`, which shows the calendar day instead of the last 24 hours.
Open it from any link with `action: popup`, `actionModal:
widget:item-popup` and its props in `actionModalConfig`:

```yaml
action: popup
actionModal: widget:item-popup
actionModalConfig:
  item: coffee_machine_energy_today
  title: Energy today
  kind: number
```

![Item popup](screenshots/item-popup.png)

""" + table("item-popup") + "\n")
md.append("""## Value tile: `value-tile`

The plain tile for a value: a title over the value, in the text colour. My
device pages and popups give most values a form of their own now (a scale, a rating, a course); the tile stays for
states, texts and counters, and in the heat pump card. The screenshot shows it with the air conditioner's values.
Pass the value as an expression; it is evaluated where the tile is placed. With `item` a tap opens the item popup.
The tile's lengths are em of its font size, 14 px unless `fontSize` sets another, so `fontSize: 1.1em` makes it a
tenth larger and lets it grow with a card that scales its font. `wrap` lets a long text wrap across the whole row of
a grid.

```yaml
component: widget:value-tile
config:
  title: Flow
  value: =items.espaltherma_leaving_water_temp_after_buh.displayState
  color: "#e57373"
  item: espaltherma_leaving_water_temp_after_buh
```

![Value tiles](screenshots/value-tiles.png)

""" + table("value-tile") + "\n")
md.append("""## E-car page

The page of my Škoda Enyaq iV: the controls in two cards, the climate's over the charging's, and beside them the car
as it last reported itself, with a button that reads the API at once. Its data
come from the official MyŠkoda Public API through the rule in
[`scripts/openhab-ui/applied/skoda_enyaq.py`](scripts/openhab-ui/applied/skoda_enyaq.py) (with `skoda_enyaq.js`),
which reads it every 5 minutes (the API allows 50 requests an hour), and sends the charge target, the charging
current, the start and stop of a charge and the climate with its target temperature as commands; a charging error
shows with its cause. The car's side view carries
what it reports: the charge as a bar along the sill, marked at its target; the lock; open doors, boot and bonnet
coloured along their shut lines; the charge port open with the plug while the cable is in, the cable teal while it
charges, and the closed flap's shut line without it. While it charges, the time left and when it will be done stand
at the end of the charge's line. The cockpit over the climate's controls shows the target temperature, waves while
the climate heats and snowflakes while it cools, and the window heating. Below the car, the locks, where it stands,
the odometer, the climate and two tiles from the trips the rule finds in the reports, the last one and the last 30
days.

The pictures of the car are Škoda's renders of mine and not part of this repository: `dashboard.py` takes them from
`/etc/openhab/html/enyaq/` (or the directory in `ENYAQ_PHOTOS`) and without them draws the car as the energy flow
does. The screenshots show demo values.

| | Charging | Cable out |
|---|---|---|
| Light | """ + img("e-car-charging.png", "The e-car page while charging") + " | "
          + img("e-car-unplugged.png", "The e-car page with the cable out") + """ |
| Dark | """ + img("e-car-charging-dark.png", "The e-car page while charging in dark mode") + " | "
          + img("e-car-unplugged-dark.png", "The e-car page with the cable out in dark mode") + """ |
| Phone | """ + img("e-car-charging-phone.png", "The e-car page while charging on a phone") + " | "
          + img("e-car-unplugged-phone.png", "The e-car page with the cable out on a phone") + """ |
""")
md.append("""## About these widgets

The widgets are generated from Python by the script that builds my whole MainUI, which keeps the cards of the
dashboard and the device pages consistent; that is why their YAML is dense and machine-formatted. The script and its
tools are in [`scripts/openhab-ui/`](scripts/openhab-ui/): `dashboard.py`, the headless-Chrome tools behind the
screenshots, and the one-off JSONDB changes in `applied/`. The cards are
built from the smaller widgets wherever a part stands in more than one place or makes sense on its own, so a fix in
one widget reaches every place it stands. The widgets in this repository are exported from that script unchanged.

## Services

Two services outside openHAB that rules and cards here rely on, each in a repository of its own:

- [`openhab_pv_forecast_ml`](https://github.com/dandjo/openhab_pv_forecast_ml): the PV forecast, gradient boosting
  models per string on Open-Meteo's forecasts of ten weather models, written into openHAB's items and forecast series
  every 30 minutes.
- [`huawei_modbus_proxy`](https://github.com/dandjo/huawei_modbus_proxy): a Modbus TCP proxy in front of the Huawei
  inverter's SDongle, which serves one connection at a time, so that openHAB's Modbus bridge and the rule reading the
  optimizers share it.

Both read their settings from the environment (a `.env` in the service's virtualenv, the systemd unit's
`EnvironmentFile`), so the code holds no hosts, ports or location.
""")
text = "\n".join(md)
for example in re.findall(r"```yaml\n(.*?)```", text, re.S):  # every example must parse
    yaml.safe_load(example)
open(os.path.join(EXPORT, "README.md"), "w").write(text)
print(len("\n".join(md)), "chars")
