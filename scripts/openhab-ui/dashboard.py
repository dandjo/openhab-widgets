#!/usr/bin/env python3
"""Generate homepi's MainUI pages and widgets: the overview with its popups, the device pages, and the widgets
they are built from; on first use also the daily energy total items and their rule.

Usage: dashboard.py update|update-apply   (update-apply as root with openHAB stopped)
"""
import base64
import copy
import hashlib
import datetime
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(globals().get("__file__", "dashboard.py")))
src = open(os.path.join(HERE, "awattar_migrate.py")).read().replace("\nmain()\n", "\n")
m = type(sys)("m")
exec(compile(src, "awattar_migrate", "exec"), m.__dict__)

PAGE_UID = "overview"
DAILY = [
    # item, label, source counter
    ("energy_daily_pv", "Energy Daily PV", "huawei_inverter_e_day"),
    ("energy_daily_home", "Energy Daily Home", "home_ec_day"),
    ("energy_daily_grid_import", "Energy Daily Grid Import", "huawei_inverter_power_meter_ec_day"),
    ("energy_daily_grid_export", "Energy Daily Grid Export", "huawei_inverter_power_meter_ep_day"),
    ("energy_daily_self_use", "Energy Daily Self Use", "photovoltaics_own_ec_day"),
]
RULE_UID = "energy_daily_totals"
RULE_SCRIPT = """// One point per day at 23:59:59, overwritten every run, so charts over days and years load 365 points, not 700 000
const pairs = [
""" + "".join(f"  ['{src_}', '{item}'],\n" for item, _, src_ in DAILY) + """];

// the day counters glitch and reset during the first seconds after midnight
if (time.Duration.between(time.toZDT('00:00'), time.toZDT()).toMinutes() >= 2) {
  const endOfDay = time.toZDT('23:59:59');
  pairs.forEach(([source, target]) => {
    const value = items.getItem(source).numericState;
    if (value !== null) {
      const state = Quantity(value.toFixed(3) + ' kWh');
      items.getItem(target).postUpdate(state);
      items.getItem(target).persistence.persist(endOfDay, state, 'influxdb');
    }
  });
  // the day's shares in per cent, as Grafana's panel "PV-Eigenverbrauch pro Tag" computed them: of the yield used in
  // the house (self-consumption ratio) and of the house's consumption that PV covered (self-sufficiency)
  const own = items.getItem('photovoltaics_own_ec_day').numericState;
  [['huawei_inverter_e_day', 'energy_daily_self_use_share'], ['home_ec_day', 'energy_daily_self_sufficiency']]
    .forEach(([whole, target]) => {
      const w = items.getItem(whole).numericState;
      if (own !== null && w !== null && w > 0) {
        const state = Quantity(Math.min(100, Math.max(0, own / w * 100)).toFixed(1) + ' %');
        items.getItem(target).postUpdate(state);
        items.getItem(target).persistence.persist(endOfDay, state, 'influxdb');
      }
    });
}"""
# the day's shares the rule writes beside the totals: item, label, numerator over denominator
DAILY_SHARES = [
    ("energy_daily_self_use_share", "Energie täglich Eigenverbrauchsquote", "photovoltaics_own_ec_day",
     "huawei_inverter_e_day"),
    ("energy_daily_self_sufficiency", "Energie täglich Autarkiegrad", "photovoltaics_own_ec_day", "home_ec_day"),
]


# ---------------------------------------------------------------- helpers

def num(item):
    return f"(Number(items.{item}.numericState) || 0)"


def fixed(expr, digits):
    """A number as text with a German decimal comma, as openHAB formats states; CSS and SVG values keep the dot."""
    return f"({expr}).toFixed({digits}).replace('.', ',')"


def power_fmt(watts):
    """A power (an expression in W) as text in whole watts, whatever its size; every power on every page and popup reads
    so (user, 2026-12-23: always W, never kW; for a day kW to one decimal from 1 kW on, to three decimals before)."""
    return f"((w) => Math.round(w) + ' W')({watts})"


def price_fmt(expr, unit=" ct/kWh"):
    """A price (an expression in EUR/kWh) as text in ct to one decimal (user, 2026-12-22)."""
    return f"{fixed(f'100 * ({expr})', 1)} + '{unit}'"


def unit_text(value, unit, other=None):
    """A number with its unit as text where only the browser knows the unit (value, unit: JS expressions): a power, an
    energy, and a price in the page's own formats, any other as other, by default with at most three decimals."""
    other = other or "v.toLocaleString('de-AT') + ' ' + u"
    return (f"((v, u) => u === 'W' ? {power_fmt('v')} : u === 'kW' ? {power_fmt('1000 * v')} : "
            f"u === 'kWh' ? {fixed('v', 1)} + ' kWh' : u === 'EUR/kWh' ? {price_fmt('v')} : {other})({value}, {unit})")


def item_units():
    """Every item's (type, unit), the unit None where no metadata names it, from the JSONDB; read once, empty where it
    cannot be read."""
    if not ITEM_UNITS:
        try:
            meta = m.json.load(open(m.DB + "org.openhab.core.items.Metadata.json"))
            items = m.json.load(open(m.DB + "org.openhab.core.items.Item.json"))
        except OSError:
            return {}
        units = {k[5:]: v["value"]["value"] for k, v in meta.items() if k.startswith("unit:")}
        ITEM_UNITS.update({k: (v["value"]["itemType"], units.get(k)) for k, v in items.items()})
    return ITEM_UNITS


ITEM_UNITS = {}


def disp(item):
    """An item's state as text: a power, an energy, and a price in the page's own formats (power_fmt(), one decimal,
    price_fmt()), whatever its pattern says, any other as openHAB formats it."""
    kind, unit = item_units().get(item, (None, None))
    text = {("Number:Power", "W"): power_fmt(num(item)), ("Number:Power", None): power_fmt(num(item)),
            ("Number:Power", "kW"): power_fmt(f"1000 * {num(item)}"),
            ("Number:Power", "VA"): f"{fixed(num(item), 0)} + ' VA'",
            ("Number:Power", "var"): f"{fixed(num(item), 0)} + ' var'",
            ("Number:Energy", "kWh"): f"{fixed(num(item), 1)} + ' kWh'",
            ("Number:Energy", None): f"{fixed(num(item), 1)} + ' kWh'",
            ("Number:EnergyPrice", "EUR/kWh"): price_fmt(num(item))}.get((kind, unit))
    if text:
        return f"(['NULL', 'UNDEF'].includes(items.{item}.state) ? '–' : {text})"
    text = f"(items.{item}.displayState || items.{item}.state)"
    if kind is None:  # a popup's item, known only in the browser: by the unit of its state
        text = unit_text(num(item), f"items.{item}.unit", text)
    # after a restart some items are NULL for a while; show a dash instead of the raw word
    return f"(['NULL', 'UNDEF'].includes(items.{item}.state) ? '–' : {text})"


def kw(item):
    return power_fmt(f"Math.abs({num(item)})")


def kw2(item, *plus):
    """A power item's state as power_fmt() writes it, a dash while it has none; plus: further power items added to
    it."""
    watts = num(item) if not plus else "(" + " + ".join(num(i) for i in (item, *plus)) + ")"
    return f"(['NULL', 'UNDEF'].includes(items.{item}.state) ? '–' : {power_fmt(watts)})"


def comp(component, config=None, **slots):
    config = config or {}
    if component == "oh-label-cell":
        # an expanded label cell is empty; without this its ⋮ button only opens a black backdrop
        config = {**config, "expandable": False}
    c = {"component": component, "config": config}
    if slots:
        c["slots"] = slots
    return c


def label(text, visible=None, **style):
    cfg = {"text": text, "style": style} if style else {"text": text}
    if visible:
        cfg["visible"] = visible
    return comp("Label", cfg)


def div(children, visible=None, **style):
    cfg = {"style": style}
    if visible:
        cfg["visible"] = visible
    return comp("div", cfg, default=children)


def col(children, medium="100", large="50", xlarge="50"):
    return comp("oh-grid-col", {"width": "100", "xsmall": "100", "small": "100",
                                "medium": medium, "large": large, "xlarge": xlarge}, default=children)


def row(*cols):
    # stretch the columns so the cards of one row can share its height
    return comp("oh-grid-row", {"stylesheet": ".row { align-items: stretch; }"}, default=list(cols))


def block(*children, title=None):
    return comp("oh-block", {"title": title} if title else {}, default=list(children))


def stack(*cards):
    """Cards one above the other in a column: a flex column, so their margins do not collapse into one and they keep
    a card's gap, as in two rows. It fills the column, the last card takes the height the row leaves over."""
    cards = copy.deepcopy(list(cards))
    for c in cards:
        c["config"]["style"]["height"] = "auto"
    cards[-1]["config"]["style"]["flex"] = "1 1 auto"
    return div(cards, **{"display": "flex", "flex-direction": "column", "height": "100%"})


CONTROLS_PAD = " 16px 12px"  # a box of controls, after its padding above: its rows bring their own room there


def level_top(content):
    """As much room above a card's content as at its sides (user, 2026-11-15). Framework7 pads a card's content by
    16 px all round and what stands in it brings a padding of its own: 16 or 12 px at the sides, but 0 to 12 px above,
    from when the title followed without a line. Under the title's band the first part's padding above becomes that
    of its sides, so a tile is as far from the band's line as from the card's edges. A box of controls keeps its
    few px: its rows have room of their own above, and the box says how much is missing (controls_box)."""
    first = content[0] if isinstance(content, list) and content and isinstance(content[0], dict) else {}
    style = first.get("config", {}).get("style")
    padding = style.get("padding") if isinstance(style, dict) else None
    if not isinstance(padding, str) or padding.endswith(CONTROLS_PAD):
        return
    sides = padding.split()
    if 2 <= len(sides) <= 4 and all(re.fullmatch(r"0|\d+px", x) for x in sides):
        if int(sides[0].rstrip("px")) < int(sides[1].rstrip("px")):
            # above as at the sides; below as it was, which two values give as the first
            style["padding"] = " ".join([sides[1], sides[1], *(sides[2:] or sides[:1])])


def card(title, content, fill=False):
    if title:
        level_top(content)
    cfg = {"title": title, "style": {"height": "calc(100% - 2 * var(--f7-card-margin-vertical))"}}
    if fill:
        # the content grows into the height the row gives the card
        cfg["style"].update({"display": "flex", "flex-direction": "column"})
        cfg["contentStyle"] = {"flex": "1 1 auto", "display": "flex", "flex-direction": "column"}
    return comp("oh-card", cfg, content=content)


def widget_ref(uid, **props):
    """A card that is a widget of its own, placed with its props."""
    return comp(f"widget:{uid}", props)


def fill_chart(chart_, min_height):
    """A chart taking the rest of a filled card's height, at least min_height; the chart itself gets height 100%."""
    return div([div([chart_], **{"position": "absolute", "inset": "0"})],
               **{"position": "relative", "flex": "1 1 auto", "min-height": min_height})


# a value axis name right-aligned with the axis labels below it
AXIS_NAME = {"align": "right", "padding": [0, 8, 0, 0]}
RIGHT_AXIS_NAME = {"align": "left", "padding": [0, 0, 0, 8]}  # over the labels of an axis on the right, mirrored


def chart(config, **slots):
    base = {"chartType": "", "periodVisible": False}
    base.update(config)
    # no background of its own: MainUI's dark theme gives charts a darker one than the card, the chart takes the
    # card's (user, 2026-10-05)
    base["options"] = {"backgroundColor": "transparent", **config.get("options", {})}
    return comp("oh-chart", base, **slots)


def titled(chart_, text):
    """A chart named in its top left corner, level with its period buttons on the right, where no card title names it:
    a card that stacks several charts. ECharts' dark theme lightens the text in dark mode."""
    chart_["slots"]["title"] = [comp("oh-chart-title", {"show": True, "text": text, "left": 10, "top": 15,
                                                         "textStyle": {"fontSize": 13, "fontWeight": 600}})]
    return chart_


def tooltip(**cfg):
    return [comp("oh-chart-tooltip", {"show": True, "confine": True, **cfg})]


def legend(**cfg):
    return [comp("oh-chart-legend", {"show": True, "bottom": "0", "type": "scroll", **cfg})]


def time_series(name, item, **cfg):
    return comp("oh-time-series", {"name": name, "gridIndex": 0, "xAxisIndex": 0, "yAxisIndex": 0,
                                   "type": "line", "item": item, **cfg})


def rgba(hex_, alpha):
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r}, {g}, {b}, {alpha})"


def keyed(cls, children, **cfg):
    """A div that takes part in the hover highlight of its group: class 'k k-<key>' plus a role (seg or item)."""
    return comp("div", {"class": cls, **cfg}, default=children)


def hover_group(children, keys, **style):
    """Hovering a segment or a row lifts it and its partner with the same key; everything else in the group fades."""
    css = [".k { transition: opacity 0.15s, transform 0.15s, background-color 0.15s; }",
           ".item { border-radius: 6px; padding: 3px 6px; margin: 0 -6px; }",
           ":host:has(.k:hover) .k { opacity: 0.3; }"]
    for key, color in keys:
        css += [f":host:has(.k-{key}:hover) .k-{key} {{ opacity: 1; }}",
                f":host:has(.k-{key}:hover) .item.k-{key} {{ background-color: {rgba(color, 0.4)}; font-weight: 700; }}",
                f":host:has(.k-{key}:hover) .seg.k-{key} {{ transform: scaleY(1.5); }}",
                f":host:has(.k-{key}:hover) .wedge.k-{key} {{ transform: scale(1.06); }}"]
    return comp("div", {"stylesheet": "\n".join(css), "style": style}, default=children)


# No widget names an item: the overview's cards are built with their items, then every item they read becomes a
# prop named after its role, which the overview passes in. Vendor prefixes give the device, a few names are set.
ITEM_PROP_PREFIXES = [("huawei_inverter_power_meter_", "grid_"), ("huawei_inverter_energy_storage_", "battery_"),
                      ("huawei_inverter_", "pv_"), ("espaltherma_", "heatpump_"), ("pyaltherma_", "heatpump_"),
                      ("faikout_perfera_", "ac_"), ("esplyfterl_", "ventilation_"),
                      ("miele_washing_machine_wwg360_", "washer1_"), ("miele_tumble_dryer_twc560wp_", "dryer_"),
                      ("miele_dishwasher_g7465_", "dishwasher_"), ("epex_spot_awattar", "price"),
                      ("air_conditioning_unit_", "ac_unit_"), ("air_conditioning_", "ac_meter_"), ("e_car_", "ecar_"), ("skoda_enyaq_", "ecar_"),
                      ("energy_daily_", "daily_"), ("energy_community_", "community_")]
ITEM_PROP_NAMES = {
    "huawei_inverter_input_power": "pvPower", "huawei_inverter_e_day": "pvEnergyToday",
    "huawei_inverter_power_meter_active_power": "gridPower", "huawei_inverter_power_meter_ec_day": "gridImportToday",
    "huawei_inverter_power_meter_ep_day": "gridExportToday", "huawei_inverter_energy_storage_power": "batteryPower",
    "huawei_inverter_energy_storage_soc": "batterySoc", "huawei_inverter_energy_storage_day_charge": "batteryChargeToday",
    "huawei_inverter_energy_storage_day_discharge": "batteryDischargeToday", "home_active_power": "homePower",
    "home_ec_day": "homeEnergyToday", "photovoltaics_own_ec_day": "pvSelfUseToday", "epex_spot_awattar": "priceMarketNet",
    "photovoltaics_generation_day": "pvGenerationToday", "photovoltaics_peak_day": "pvPeakToday",
    "home_from_pv_day": "homeFromPvToday", "home_from_battery_day": "homeFromBatteryToday",
    "home_from_grid_day": "homeFromGridToday",
    "espaltherma_electrical_power": "heatpumpPower", "espaltherma_heating_power": "heatpumpHeatPower",
    "heatpump_power": "heatpumpCircuitPower", "espaltherma_electrical_power_buh": "heatpumpBuhPower",
    "espaltherma_electrical_power_bsh": "heatpumpBshPower",
    "espaltherma_3way_valve_mode": "heatpumpValve", "pyaltherma_dhw_powerful": "heatpumpDhwBoost",
    "air_conditioning_timer": "acTimer", "air_conditioning_timer_set": "acTimerSet",
    "espaltherma_refrig_temp_liquid_side": "heatpumpRefrigerantTemp",
    "espaltherma_refrigerant_pressure_sensor": "heatpumpRefrigerantPressure",
}
ITEM_REF = re.compile(r"items\.([a-z][a-z0-9_]*)")
HISTORY_KEY = re.compile(r"\)\['([a-z][a-z0-9_]*)'\] \|\| \{\}\)")  # vt_hv()'s lookup of an item's history
ITEM_KEYS = ("item", "actionItem")  # config keys that take an item's name


def item_prop(name):
    if name in ITEM_PROP_NAMES:
        return ITEM_PROP_NAMES[name]
    for prefix, role in ITEM_PROP_PREFIXES:
        if name.startswith(prefix):
            name = role + name[len(prefix):]
            break
    parts = [p for p in name.split("_") if p]
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


def items_in(tree):
    """The items a component tree reads, in order of appearance."""
    found = []

    def walk(v, key=None):
        if isinstance(v, dict):
            if isinstance(v.get("config"), dict):
                keys = item_keys_of(v)
                for k, x in v["config"].items():
                    if k in keys and isinstance(x, str) and not x.startswith("=") and x not in found:
                        found.append(x)
                modal = v["config"].get("actionModalConfig")
                if isinstance(modal, dict):  # the items a popup widget is opened with
                    found.extend(x for k, x in modal.items() if k in modal_item_keys(v["config"])
                                 and isinstance(x, str) and not x.startswith("=") and x not in found)
            for k, x in v.items():
                walk(x, k)
        elif isinstance(v, list):
            for x in v:
                walk(x, key)
        elif isinstance(v, str):
            names = ITEM_REF.findall(v) if v.startswith("=") else ([v] if key in ITEM_KEYS else [])
            found.extend(n for n in names if n not in found)
    walk(tree)
    return found


def modal_item_keys(cfg):
    """The keys of a config's actionModalConfig that take an item: the item params of the widget it opens."""
    modal = cfg.get("actionModal", "")
    return ITEM_PARAMS.get(modal[len("widget:"):], set()) if isinstance(modal, str) and modal.startswith("widget:") \
        else set()


def item_keys_of(node):
    """The config keys of a component that take an item: item and actionItem, and the declared item params of a
    widget it places."""
    uid = node.get("component", "")
    return set(ITEM_KEYS) | (ITEM_PARAMS.get(uid[len("widget:"):], set()) if uid.startswith("widget:") else set())


def itemized(tree, props, keys=ITEM_KEYS):
    """The tree with every item read from the widget's props; props maps item name to prop name."""
    if isinstance(tree, dict):
        inner = item_keys_of(tree) if isinstance(tree.get("config"), dict) else set(ITEM_KEYS)
        if isinstance(tree.get("actionModalConfig"), dict):  # a config opening a popup widget with items
            tree = {**tree, "actionModalConfig": {k: ("=props." + props[x]) if k in modal_item_keys(tree) and
                                                  isinstance(x, str) and x in props else x
                                                  for k, x in tree["actionModalConfig"].items()}}
        return {k: (("=props." + props[x]) if k in keys and isinstance(x, str) and x in props
                    else itemized(x, props, inner) if k == "config" else itemized(x, props))
                for k, x in tree.items()}
    if isinstance(tree, list):
        return [itemized(x, props) for x in tree]
    if isinstance(tree, str) and tree.startswith("="):
        expr = ITEM_REF.sub(lambda m: f"items[props.{props[m.group(1)]}]", tree[1:])
        # the tiles' history (vt_hv) is keyed by item name: inside a widget that name comes from the item's prop
        expr = HISTORY_KEY.sub(lambda m: f")[props.{props[m.group(1)]}] || {{}})" if m.group(1) in props
                               else m.group(0), expr)
        return "=" + expr
    return tree



# ---------------------------------------------------------------- 1. key figures

GRID = "huawei_inverter_power_meter_active_power"
BATT = "huawei_inverter_energy_storage_power"
SOC = "huawei_inverter_energy_storage_soc"
PRICE = "epex_spot_awattar_total_gross"

price_color = (f"={num(PRICE)} < 0.2 ? '#43a047' : {num(PRICE)} < 0.3 ? '#fb8c00' : '#e53935'")

# ---------------------------------------------------------------- 2. energy flow


def svg(component, children=None, visible=None, **attrs):
    cfg = dict(attrs)
    if visible:
        cfg["visible"] = visible
    return comp(component, cfg, default=children) if children else comp(component, cfg)


def svg_text(x, y, content, size, weight="normal", anchor="middle", opacity="1"):
    return svg("text", x=x, y=y, content=content, fill="currentColor", **{
        "font-size": size, "font-weight": weight, "text-anchor": anchor, "opacity": opacity})


def ring(cx, cy, color):
    """A node's disc inside its grey ring, the only circle a node has (track(), with its dots, arcs and badges): an
    opaque disc in the card colour under a tint of the node's colour, ending where the ring's stroke begins."""
    r = ORBIT - RING_MAX / 2
    return svg("g", [svg("circle", cx=cx, cy=cy, r=r, style={"fill": "var(--f7-card-bg-color, #fff)"}),
                     svg("circle", cx=cx, cy=cy, r=r, fill=color, **{"fill-opacity": "0.12"})])


def track(cx, cy):
    """A node's grey ring at rest (RING_R, RING_W), over an opaque disc in the card colour out to the ring's widest
    edge, so the dots of a link or pipe running in under the node never show through the translucent ring."""
    return svg("g", [svg("circle", cx=cx, cy=cy, r=ORBIT + RING_MAX / 2, style={"fill": "var(--f7-card-bg-color, #fff)"}),
                     svg("circle", cx=cx, cy=cy, r=RING_R, fill="none", stroke="rgba(127, 127, 127, 0.28)",
                         **{"stroke-width": RING_W})])


def stroke(width=1.6, color="currentColor", **extra):
    return {"stroke": color, "stroke-width": width, "stroke-linecap": "round", "fill": "none", **extra}


def steps(power, bins, values):
    """Expression picking a value from a few power bins: a duration ('1.4s') or, for a number, seconds as a number,
    which a delay can be computed from."""
    p = f"Math.abs({power})"
    lit = lambda v: f"'{v}'" if isinstance(v, str) else f"{v}"
    expr = lit(values[-1])
    for limit, value in reversed(list(zip(bins, values))):
        expr = f"{p} < {limit} ? {lit(value)} : ({expr})"
    return "=" + expr


# ------------------------------------------------------------------ animations: CSS, not SMIL (user, 2026-10-25)
# Every animation of the drawings is a CSS animation of an opacity or a transform, which Chrome runs on its compositor
# beside the main thread. The SMIL animations before had the main thread repaint the drawings 60 times a second
# whatever their number: the overview took 48 % of a desktop core, 7 % with them paused, and 12 pulses or spins cost
# 32 % as SMIL against 5 % as CSS (measured 2026-10-25). A geometry is no cheaper as CSS (a radius, a dash offset, a
# motion path cost the same), so dots and dashes move by translate keyframes: along a straight line by the two
# custom properties of a-run, along a bent path by keyframes of its own (route_class()). Keyframes and classes are one
# stylesheet, ANIM_CSS, on every page's root and every widget's with a root that takes one; MainUI scopes it to the
# root's descendants and leaves the keyframes' names global (its stylesheet goes only on div and oh-* components, not
# on an svg). An element animates while its class is set (an expression, as the SMIL `visible` was); a changed
# duration no longer restarts it, so the dots keep their spacing. The pulses no longer start with the document: a
# ring that appears later is out of step with the others (the user took that, 2026-10-25). A pulse's or spin's
# turning point is the box of what it is on (transform-box fill-box), so a turning group holds an unseen circle
# around its axis that keeps its box symmetric (spinning()).
ANIM_PLACEHOLDER = "@@ANIM_CSS@@"  # in the stylesheets while the drawings are built, ANIM_CSS when they are written
ROUTES = {}  # keyframes of the bent paths dots run along: name -> css


def bubble_keyframes(sway):
    """A bubble's rise in the tank as keyframes: the SMIL path M0,0 C sway,-8 -sway,-15 0,-23 sampled at quarters,
    growing from r 0.9 to 2.1 (scale 2.33), fading in by 15 % of the rise and out from 70 % on (BUBBLE_OPACITY)."""
    def at(t):
        x = 3 * (1 - t) ** 2 * t * sway + 3 * (1 - t) * t ** 2 * -sway
        y = 3 * (1 - t) ** 2 * t * -8 + 3 * (1 - t) * t ** 2 * -15 + t ** 3 * -23
        return f"transform: translate({x:.2f}px, {y:.2f}px) scale({1 + 1.333 * t:.2f});"
    return (f"0% {{ {at(0)} opacity: 0; }} 15% {{ opacity: 0.9; }} 25% {{ {at(0.25)} }} 50% {{ {at(0.5)} }} "
            f"70% {{ opacity: 0.9; }} 75% {{ {at(0.75)} }} 100% {{ {at(1)} opacity: 0; }}")


ANIM_KEYFRAMES = f"""@keyframes a-soft {{ 0%, 100% {{ opacity: 0.3; }} 50% {{ opacity: 0.06; }} }}
@keyframes a-full {{ 0%, 100% {{ opacity: 0.3; }} 50% {{ opacity: 1; }} }}
@keyframes a-arc {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.55; }} }}
@keyframes a-halo {{ 0%, 100% {{ opacity: 0; }} 50% {{ opacity: 1; }} }}
@keyframes a-halo-arc {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0; }} }}
@keyframes a-fade {{ 0%, 100% {{ opacity: 0; }} 50% {{ opacity: 1; }} }}
@keyframes a-glow {{ 0%, 100% {{ opacity: 0.35; }} 50% {{ opacity: 1; }} }}
@keyframes a-blink-up {{ 0%, 100% {{ opacity: 0.2; }} 50% {{ opacity: 1; }} }}
@keyframes a-blink-down {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.2; }} }}
@keyframes a-flicker-a {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.25; }} }}
@keyframes a-flicker-b {{ 0%, 100% {{ opacity: 0.25; }} 50% {{ opacity: 1; }} }}
@keyframes a-flicker-c {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.4; }} }}
@keyframes a-bolt {{ 0%, 66.7%, 100% {{ opacity: 1; }} 33.3% {{ opacity: 0.35; }} }}
@keyframes a-breathe {{ 0%, 100% {{ transform: scale(0.82); }} 50% {{ transform: scale(1.05); }} }}
@keyframes a-spin {{ to {{ transform: rotate(360deg); }} }}
@keyframes a-wobble {{ 0%, 100% {{ transform: translateY(0); }} 50% {{ transform: translateY(3px); }} }}
@keyframes a-rise {{ 0%, 100% {{ transform: translateY(0); }} 50% {{ transform: translateY(-8px); }} }}
@keyframes a-fill {{ from {{ transform: scaleX(0); }} to {{ transform: scaleX(1); }} }}
@keyframes a-ripple {{ from {{ transform: scale(1); opacity: 0.7; }} to {{ transform: scale(var(--grow)); opacity: 0; }} }}
@keyframes a-run {{ from {{ transform: translate(var(--ax), var(--ay)); }} to {{ transform: translate(var(--bx), var(--by)); }} }}
@keyframes a-drop {{ 0% {{ transform: translate(0, 0); opacity: 0; }} 25% {{ opacity: 1; }} 75% {{ opacity: 1; }} 100% {{ transform: translate(-2px, 6px); opacity: 0; }} }}
@keyframes a-bubble-l {{ {bubble_keyframes(1.5)} }}
@keyframes a-bubble-r {{ {bubble_keyframes(-1.5)} }}
.a-soft {{ animation: a-soft 2s linear infinite; }}
.a-full {{ animation: a-full 2s linear infinite; }}
.a-arc {{ animation: a-arc 2s linear infinite; }}
.a-halo {{ animation: a-halo 2s linear infinite; }}
.a-halo-arc {{ animation: a-halo-arc 2s linear infinite; }}
.a-fade {{ animation: a-fade 2.4s linear infinite; }}
.a-glow {{ animation: a-glow 2.4s linear infinite; }}
.a-blink-up {{ animation: a-blink-up 1.8s ease-in-out infinite; }}
.a-blink-down {{ animation: a-blink-down 1.8s ease-in-out infinite; }}
.a-flicker-a {{ animation: a-flicker-a 0.9s linear infinite; }}
.a-flicker-b {{ animation: a-flicker-b 1.3s linear infinite; }}
.a-flicker-c {{ animation: a-flicker-c 2s linear infinite; }}
.a-bolt {{ animation: a-bolt 1.8s linear infinite; }}
.a-breathe {{ transform-box: fill-box; transform-origin: center; animation: a-breathe 2.4s ease-in-out infinite; }}
.a-spin {{ transform-box: fill-box; transform-origin: center; animation: a-spin 1s linear infinite; }}
.a-wobble {{ animation: a-wobble 2s linear infinite; }}
.a-rise {{ animation: a-rise 1s linear infinite; }}
.a-fill {{ transform-box: fill-box; transform-origin: left center; animation: a-fill 2.4s linear infinite; }}
.a-ripple {{ transform-box: fill-box; transform-origin: center; animation: a-ripple 1.6s linear infinite; }}
.a-run {{ animation: a-run 2.5s linear infinite; }}
.a-drop {{ animation: a-drop 0.9s linear infinite; }}
.a-bubble-l {{ transform-box: fill-box; transform-origin: center; animation: a-bubble-l 2.6s linear infinite; }}
.a-bubble-r {{ transform-box: fill-box; transform-origin: center; animation: a-bubble-r 2.6s linear infinite; }}
"""


def anim_css(used):
    """The stylesheet of every animation, with the keyframes of the bent paths named in used (a text), known once
    the drawings are built."""
    return ANIM_KEYFRAMES + "".join(f"@keyframes {n} {{ {css} }}\n.{n} {{ animation: {n} 10s linear infinite; }}\n"
                                   for n, css in ROUTES.items() if n in used)


def with_anim_css(tree):
    """The stylesheet's placeholder on the tree's root, which must be a div or an oh-* component to take one."""
    cfg = tree.setdefault("config", {})
    if not cfg.get("stylesheet", "").startswith(ANIM_PLACEHOLDER):
        cfg["stylesheet"] = "\n".join(filter(None, [ANIM_PLACEHOLDER, cfg.get("stylesheet")]))
    return tree


def seconds(expr):
    """A number of seconds (an expression, with or without its =) as a CSS time expression."""
    return f"=({expr[1:] if expr.startswith('=') else expr}) + 's'"


def animated(el, cls, active=None, **style):
    """el, an svg() component, runs the animation of the class cls, while active (an expression) holds or always,
    with these style properties on top (animation-duration, animation-delay, custom properties; expressions too)."""
    cfg = el["config"]
    cfg["class"] = cls if active in (None, "true") else f"=({active}) ? '{cls}' : ''"
    if style:
        cfg["style"] = {**cfg.get("style", {}), **style}
    return el


def spinning(parts, x, y, r, dur, active):
    """parts in a group turning around (x, y) once per dur (a duration or its expression) while active holds; an
    unseen circle of r around the axis keeps the group's box symmetric, as the turn is about the box's middle."""
    group = svg("g", [svg("circle", cx=x, cy=y, r=r, fill="none", stroke="none"), *parts])
    return animated(group, "a-spin", active, **{"animation-duration": dur})


def sample_path(d, per=8):
    """Points along a path of M, L, H, V, Q and C commands, absolute or relative: each line as it is, each curve as
    per points."""
    points, x, y = [], 0.0, 0.0
    for cmd, args in re.findall(r"([MLHVQCmlhvqc])\s*([-\d.,\s]*)", d):
        nums = [float(v) for v in re.split(r"[\s,]+", args.strip()) if v]
        rel = cmd.islower()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if cmd in "MmLl":
            x, y = ox + nums[0], oy + nums[1]
            points.append((x, y))
        elif cmd in "Hh":
            x = ox + nums[0]
            points.append((x, y))
        elif cmd in "Vv":
            y = oy + nums[0]
            points.append((x, y))
        else:
            ctrl = [(ox + nums[i], oy + nums[i + 1]) for i in range(0, len(nums), 2)]
            x0, y0 = x, y
            for k in range(1, per + 1):
                t = k / per
                if cmd in "Qq":
                    (cx_, cy_), (ex, ey) = ctrl
                    px = (1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx_ + t ** 2 * ex
                    py = (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy_ + t ** 2 * ey
                else:
                    (ax, ay), (bx, by), (ex, ey) = ctrl
                    px = (1 - t) ** 3 * x0 + 3 * (1 - t) ** 2 * t * ax + 3 * (1 - t) * t ** 2 * bx + t ** 3 * ex
                    py = (1 - t) ** 3 * y0 + 3 * (1 - t) ** 2 * t * ay + 3 * (1 - t) * t ** 2 * by + t ** 3 * ey
                points.append((px, py))
            x, y = ctrl[-1]
    return points


def route_class(points, fade=False):
    """The class of the keyframes that carry a dot along points, stop by stop at one speed (the stops' shares of the
    length); with fade in over the first tenth and out over the last, for a path whose ends lie in the open."""
    lengths = [math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in zip(points, points[1:])]
    total = sum(lengths) or 1
    stops, run = [], 0.0
    for k, (px, py) in enumerate(points):
        run += lengths[k - 1] if k else 0
        stops.append(f"{100 * run / total:.2f}% {{ transform: translate({px:.2f}px, {py:.2f}px); }}")
    if fade:
        stops += ["0% { opacity: 0; }", "10% { opacity: 1; }", "90% { opacity: 1; }", "100% { opacity: 0; }"]
    css = " ".join(stops)
    name = "a-route-" + hashlib.sha1(css.encode()).hexdigest()[:8]
    ROUTES[name] = css
    return name


def runners(points, color, dur, active, count, r=4.5, reverse=None, fade=False):
    """count dots running along points (user units) at one speed, dur seconds (a number or its expression) for the
    whole way, spaced evenly by their delays, the other way while reverse holds; see route_class for fade."""
    cls = route_class(points, fade)
    body = dur[1:] if isinstance(dur, str) and dur.startswith("=") else dur
    dots = []
    for i in range(count):
        style = {"animation-duration": seconds(f"{body}"), "animation-delay": f"=(-{i} / {count} * ({body})) + 's'"}
        if reverse:
            style["animation-direction"] = f"=({reverse}) ? 'reverse' : 'normal'"
        dots.append(animated(svg("circle", visible=f"={active}", r=r, fill=color, cx=0, cy=0), cls, active, **style))
    return dots


def pylon_node(cx, cy, color, power):
    """High-voltage pylon; dots run along its wires from left to right on import, the other way on export (user,
    2026-11-02; dashes until 2026-10-25, which no cheap animation moves)."""
    def leg_x(y, side):  # the legs run from (cx±10, cy+16) up to (cx±3, cy-16)
        return round(cx + side * (10 + (y - cy - 16) * 0.21875), 2)
    lines = [(leg_x(cy + 16, -1), cy + 16, leg_x(cy - 16, -1), cy - 16),
             (leg_x(cy + 16, 1), cy + 16, leg_x(cy - 16, 1), cy - 16),
             (cx - 15, cy - 10, cx + 15, cy - 10), (cx - 11, cy - 3, cx + 11, cy - 3),
             (leg_x(cy + 10, -1), cy + 10, leg_x(cy - 3, 1), cy - 3),
             (leg_x(cy + 10, 1), cy + 10, leg_x(cy - 3, -1), cy - 3),
             (leg_x(cy - 3, -1), cy - 3, leg_x(cy - 10, 1), cy - 10),
             (leg_x(cy - 3, 1), cy - 3, leg_x(cy - 10, -1), cy - 10),
             (cx - 15, cy - 10, cx - 15, cy - 7), (cx + 15, cy - 10, cx + 15, cy - 7),
             (cx - 11, cy - 3, cx - 11, cy), (cx + 11, cy - 3, cx + 11, cy)]
    active = f"Math.abs({power}) > 10"
    # seconds across a wire, by the steps of the house's real grid power (user, 2026-10-31: too fast at 2.6 kW, when the
    # top step began at 2 kW; import over 30 days: median 0.4 kW, 90 % below 2.3 kW, 99 % below 4.3 kW, top 9.5 kW)
    dur = steps(power, [1000, 3000, 6000], [2, 1.4, 1.0, 0.7])
    wires = []
    for y_ins, sag in ((cy - 7, 4), (cy, 4)):
        d = (f"M{cx - 27},{y_ins + 2} Q{cx - 21},{y_ins + sag} {cx - 15 if y_ins == cy - 7 else cx - 11},{y_ins} "
             f"Q{cx},{y_ins + sag + 1} {cx + 15 if y_ins == cy - 7 else cx + 11},{y_ins} "
             f"Q{cx + 21},{y_ins + sag} {cx + 27},{y_ins + 2}")
        wires.append(svg("path", d=d, **stroke(1.4, color, opacity=f"={active} ? '0.7' : '0.45'")))
        # the wire is drawn from the left: on import the dots run along it, left to right, towards the house that stands
        # right of the pylon in the energy flow; on export back
        wires += runners(sample_path(d), color, dur, active, 4, r=1.3, reverse=f"{power} < 0", fade=True)
    return [ring(cx, cy, color), *[svg("line", x1=a, y1=b, x2=c, y2=e, **stroke(1.5)) for a, b, c, e in lines],
            *wires]


def pv_node(cx, cy, power):
    """A straight module of six cells with the sun in front of its upper right corner (user, 2026-10-04: module large
    and level in the middle, the sun overlapping it, in front, standing clear of it); both brighten with the power,
    the rays turn faster the more it produces. Sun and rays are edged in the colour of the node's tinted disc, so
    over the module they stand off it by a gap and elsewhere the edge does not show; the sun stays strong (nine
    tenths at least), the module from a quarter."""
    glow = f"=(0.25 + 0.75 * Math.min(1, Math.abs({power}) / 8000)).toFixed(2)"
    sun_glow = f"=(0.9 + 0.1 * Math.min(1, Math.abs({power}) / 8000)).toFixed(2)"
    active = f"Math.abs({power}) > 10"
    disc = {"fill": "color-mix(in srgb, #ffb300 12%, var(--f7-card-bg-color, #fff))"}  # ring()'s tinted disc
    # the module's farthest corner as far from the middle as the battery's (user, 2026-10-04): x -21..19, y -10..10,
    # rx 3, stroke 2 reach 23.3; the module of 36 x 20 with the sun beside it, scaled to that
    k = 0.9391
    x0, x1, y0, y1 = cx - round(19 * k, 2), cx + round(17 * k, 2), cy - round(4 * k, 2), cy + round(16 * k, 2)
    sx, sy = cx + round(11 * k, 2), cy - round(9 * k, 2)
    ends = [(round(sx + r0 * math.cos(a), 2), round(sy + r0 * math.sin(a), 2), round(sx + r1 * math.cos(a), 2),
             round(sy + r1 * math.sin(a), 2)) for a in (math.radians(k * 45 + 22.5) for k in range(8))
            for r0, r1 in [(6.8, 9.3)]]
    edges = [svg("line", x1=a, y1=b, x2=c, y2=d, style={"stroke": disc["fill"]},
                 **{"stroke-width": 4, "stroke-linecap": "round"}) for a, b, c, d in ends]
    rays = [svg("line", x1=a, y1=b, x2=c, y2=d, **stroke(1.8, "#ffb300", **{"stroke-linecap": "round"}))
            for a, b, c, d in ends]
    cells = [svg("line", x1=round(x0 + (x1 - x0) * f, 2), y1=y0, x2=round(x0 + (x1 - x0) * f, 2), y2=y1,
                 **stroke(0.9, "#e3f2fd")) for f in (1 / 3, 2 / 3)]
    cells.append(svg("line", x1=x0, y1=(y0 + y1) / 2, x2=x1, y2=(y0 + y1) / 2, **stroke(0.9, "#e3f2fd")))
    return [ring(cx, cy, "#ffb300"),
            svg("rect", x=x0, y=y0, width=x1 - x0, height=y1 - y0, rx=1.5, **{"fill-opacity": glow},
                **stroke(1.2, "currentColor", fill="#1e88e5")),
            *cells,
            spinning([*edges, svg("g", rays, opacity=sun_glow)], sx, sy, 14.5,
                     steps(power, [1000, 4000], ["12s", "7s", "4s"]), active),
            svg("circle", cx=sx, cy=sy, r=6.6, style=disc),
            svg("circle", cx=sx, cy=sy, r=5, fill="#ffb300", opacity=sun_glow)]


def heatpump_node(cx, cy, hz):
    """Outdoor unit whose fan turns while its compressor runs (frequency above 0 Hz), faster the higher it runs; the
    heaters alone leave it still, their energy only flows."""
    fx, fy = cx - 5, cy
    active = f"{hz} > 0"
    blades = [svg("path", d=f"M{fx},{fy} q3.5,-3 0,-7.5 q-3.5,3 0,7.5", fill="#fb8c00",
                  transform=f"rotate({angle} {fx} {fy})") for angle in (0, 120, 240)]
    grille = [svg("line", x1=cx + 7, y1=cy + dy, x2=cx + 14, y2=cy + dy, **stroke(1, opacity="0.7"))
              for dy in (-7, -3.5, 0, 3.5, 7)]
    return [ring(cx, cy, "#fb8c00"),
            svg("rect", x=cx - 17, y=cy - 12, width=34, height=24, rx=3, **stroke(1.6)),
            svg("circle", cx=fx, cy=fy, r=9, **stroke(1.2)),
            spinning(blades, fx, fy, 8, steps(hz, [30, 55], ["1.4s", "0.9s", "0.5s"]), active),
            svg("circle", cx=fx, cy=fy, r=1.5, fill="currentColor"),
            *grille,
            svg("line", x1=cx - 12, y1=cy + 12, x2=cx - 12, y2=cy + 15, **stroke(1.6)),
            svg("line", x1=cx + 12, y1=cy + 12, x2=cx + 12, y2=cy + 15, **stroke(1.6))]


def heatpump_split_node(cx, cy, hz):
    """The whole split heat pump where one symbol stands for the heating (energy flow, heating card; user,
    2026-10-04): the outdoor unit of heatpump_node, a little smaller and up to the left, its fan turning while the
    compressor runs, and in front of its right side the indoor unit, the heat pump card's wall unit in small (display,
    backup heater, pump), on an opaque face so it covers the outdoor unit behind it. Static, as a node knows no pump or
    heater state; it fits the ring's disc (its farthest corner 25 units out)."""
    fx, fy = cx - 11, cy - 3
    active = f"{hz} > 0"
    blades = [svg("path", d=f"M{fx},{fy} q3.5,-3 0,-7.5 q-3.5,3 0,7.5", fill="#fb8c00",
                  transform=f"rotate({angle} {fx} {fy})") for angle in (0, 120, 240)]
    grille = [svg("line", x1=cx + 1, y1=cy + dy, x2=cx + 8, y2=cy + dy, **stroke(1, opacity="0.7"))
              for dy in (-10, -6.5, -3, 0.5, 4)]
    face = {"x": cx + 3, "y": cy - 8, "width": 16, "height": 24, "rx": 2.5}
    return [ring(cx, cy, "#fb8c00"),
            svg("rect", x=cx - 21, y=cy - 14, width=32, height=22, rx=3, **stroke(1.6)),
            svg("circle", cx=fx, cy=fy, r=8.5, **stroke(1.2)),
            spinning(blades, fx, fy, 8, steps(hz, [30, 55], ["1.4s", "0.9s", "0.5s"]), active),
            svg("circle", cx=fx, cy=fy, r=1.5, fill="currentColor"),
            *grille,
            svg("line", x1=cx - 16, y1=cy + 8, x2=cx - 16, y2=cy + 11, **stroke(1.6)),
            svg("rect", **face, style={"fill": "var(--f7-card-bg-color, #fff)"}),
            svg("rect", **face, fill="#64b5f6", **{"fill-opacity": "0.12"}),
            svg("rect", **face, **stroke(1.6)),
            svg("rect", x=cx + 6, y=cy - 5, width=10, height=4, rx=1, fill="#37474f"),
            svg("path", d=f"M{cx + 5.5},{cy + 4} l1.8,-2 l1.8,4 l1.8,-4 l1.8,4 l1.8,-4 l1.8,2",
                **stroke(1.2, "#9e9e9e")),
            svg("circle", cx=cx + 11, cy=cy + 11, r=2.3, **stroke(1.2, "#9e9e9e"))]


def ac_node(cx, cy, power):
    """Indoor split unit; its air streams flow (dots down three wavy lines; dashes until 2026-10-25) and its LED
    lights while it draws more than AC_ON watts."""
    active = f"Math.abs({power}) > {AC_ON}"
    dur = steps(power, [300, 800], [1.6, 1, 0.6])
    streams = []
    for x in (cx - 9, cx, cx + 9):
        d = f"M{x},{cy + 3} q3,3.5 0,7 q-3,3.5 0,7"
        streams.append(svg("path", d=d, opacity=f"={active} ? '0.5' : '0.25'", **stroke(1.4, "#29b6f6")))
        streams += runners(sample_path(d), "#29b6f6", dur, active, 2, r=1.2, fade=True)
    return [ring(cx, cy, "#29b6f6"),
            svg("rect", x=cx - 18, y=cy - 14, width=36, height=14, rx=4, **stroke(1.6)),
            svg("line", x1=cx - 13, y1=cy - 4, x2=cx + 13, y2=cy - 4, **stroke(1.2)),
            svg("circle", cx=cx + 13, cy=cy - 10, r=1.4, fill=f"={active} ? '#29b6f6' : '#9e9e9e'"),
            *streams]


def home_node(cx, cy, power):
    """House whose windows glow brighter with the consumption and pulse, faster the more it draws. It stands 2 units
    above the ring's middle, as its pointed roof leaves room above it, so it looks centred; the chimney rises out of
    the right slope, without a line of its own along the roof (user, 2026-10-04)."""
    glow = f"(0.3 + 0.7 * Math.min(1, Math.abs({power}) / 3000)).toFixed(2)"
    active = f"Math.abs({power}) > 50"
    y = cy - 2  # the house's own middle
    apex, eave = y - 16, y - 2
    slope = lambda x: round(apex + (eave - apex) * (x - cx) / 17, 2)  # the right slope's height at x
    # while the house draws, the windows' glow is the pulse's alone
    windows = [animated(svg("rect", x=x, y=y + 1, width=6, height=6, rx=1, fill="#ffd54f",
                            **{"fill-opacity": f"=({active}) ? '1' : {glow}"}),
                        "a-glow", active, **{"animation-duration": steps(power, [500, 1500], ["2.4s", "1.6s", "1s"])})
               for x in (cx - 10, cx + 4)]
    return [ring(cx, cy, "#1e88e5"),
            svg("path", d=f"M{cx + 6.5},{slope(cx + 6.5)} V{y - 14} H{cx + 10.5} V{slope(cx + 10.5)}",
                **stroke(1.8, **{"stroke-linejoin": "round"})),
            svg("polygon", points=f"{cx - 17},{eave} {cx},{apex} {cx + 17},{eave}",
                **stroke(1.8, **{"stroke-linejoin": "round"})),
            svg("rect", x=cx - 13, y=eave, width=26, height=19, **stroke(1.8)),
            svg("rect", x=cx - 3, y=y + 7, width=6, height=10, **stroke(1.4)),
            *windows]


def soc_color(soc):
    """The battery's colour by its state of charge: red below 20 %, orange below 50 %, green above."""
    return f"={soc} < 20 ? '#e53935' : {soc} < 50 ? '#fb8c00' : '#43a047'"


def battery_node(cx, cy, soc=None):
    soc = f"Math.max(0, Math.min(100, {soc or num(SOC)}))"
    fill = soc_color(soc)
    return [ring(cx, cy, "#7cb342"),
            svg("rect", x=cx - 21, y=cy - 10, width=40, height=20, rx=3, fill="none", stroke="currentColor",
                **{"stroke-width": 2}),
            svg("rect", x=cx + 19, y=cy - 4.5, width=3, height=9, rx=1, fill="currentColor"),
            svg("rect", x=cx - 18, y=cy - 7, width=f"=(34 * {soc} / 100).toFixed(1)", height=14, rx=1, fill=fill),
            # the state of charge on the bar, outlined in the card colour so it reads on red, orange and green
            svg("text", x=cx - 1, y=cy + 4, content=f"=Math.round({soc}) + ' %'", fill="currentColor",
                **{"font-size": 11, "font-weight": "700", "text-anchor": "middle", "paint-order": "stroke",
                   "stroke": "var(--f7-card-bg-color, #fff)", "stroke-width": 3, "stroke-linejoin": "round"})]


def ecar_node(cx, cy, power, plugged="false"):
    """The Enyaq from the side, facing right, after a side photo: long flat bonnet, raked windscreen, long
    arched roof ending in a spoiler, short sloping tailgate, a narrow window band rising to a point at the
    rear, big wheels at the corners, centred in the ring. While it charges, a large bolt over the car's middle
    fades in and out, slowly, edged in the card colour so it stands out from the car's lines (user, 2026-10-04).
    While its charging cable is plugged in (plugged, an expression), a plug sticks out of the charging port on the
    rear right quarter panel, above the rear wheel, and the cable runs down behind the wheel to the bottom middle of
    the disc (user, 2026-10-25)."""
    charging = f"Math.abs({power}) > {ECAR_CHARGING}"
    # drawn in car units (36 long, roof at y -4.9, wheels down to 9.6), scaled, the middle of that span on the ring's
    k, ox, oy = 1.25, cx, cy - 2.9

    def p(x, y):
        return f"{round(ox + k * x, 2)},{round(oy + k * y, 2)}"

    body = (f"M{p(17.9, 6)} L{p(18, 3.6)} Q{p(18, 1.2)} {p(17.2, 0.9)} Q{p(13.8, 0.1)} {p(8.9, -0.8)} "
            f"L{p(3, -4)} Q{p(-4.5, -4.9)} {p(-13.4, -4.2)} L{p(-16.5, -3.7)} L{p(-17.6, -0.8)} L{p(-18.1, 3.8)} "
            f"Q{p(-18.1, 5.6)} {p(-16.8, 6)} Z")
    window = (f"M{p(7.6, -0.8)} L{p(3.3, -3.4)} Q{p(-4.5, -4.2)} {p(-12.4, -3.4)} L{p(-13.6, -2)} "
              f"Q{p(-13, -1.3)} {p(-10, -1.2)} Z")
    wheels = []
    for wx in (11.9, -11.2):
        x, y = round(ox + k * wx, 2), round(oy + k * 5.3, 2)
        wheels += [svg("circle", cx=x, cy=y, r=round(k * 4.3, 2), style={"fill": "var(--f7-card-bg-color, #fff)"}),
                   svg("circle", cx=x, cy=y, r=round(k * 3.1, 2), **stroke(1.6)),
                   svg("circle", cx=x, cy=y, r=1, fill="currentColor")]
    points = " ".join(f"{round(cx + 1.5 * px, 2)},{round(cy + 1.5 * py, 2)}" for px, py in
                      ((1.5, -8), (-4.5, 1.2), (-0.6, 1.2), (-1.8, 8), (4.5, -1.2), (0.6, -1.2)))
    bolt = svg("g", [svg("polygon", points=points, style={"fill": "var(--f7-card-bg-color, #fff)",
                                                          "stroke": "var(--f7-card-bg-color, #fff)"},
                         **{"stroke-width": 3.5, "stroke-linejoin": "round"}),
                     svg("polygon", points=points, fill=ECAR_COLOR,
                         **{"stroke": ECAR_COLOR, "stroke-width": 0.8, "stroke-linejoin": "round"})],
               opacity="0", visible=f"={charging}")
    animated(bolt, "a-fade")
    # the port in car units at (-14.3, -0.2), ahead of the tail light over the wheel arch; a slim plug points down and
    # back below the tail light (user, 2026-10-25: the first one was a thick knob), the cable leaves it behind the
    # rear wheel and ends where the disc does
    port = (round(ox + k * -14.3, 2), round(oy + k * -0.2, 2))
    plug_end = (round(cx - 19.8, 2), round(cy - 0.2, 2))
    plug_start = (round(port[0] + (plug_end[0] - port[0]) * 0.35, 2), round(port[1] + (plug_end[1] - port[1]) * 0.35, 2))
    end = ORBIT - RING_MAX / 2

    def rel(dx, dy):
        return f"{round(cx + dx, 2)},{round(cy + dy, 2)}"
    cable = svg("g", [
        svg("path", d=f"M{plug_end[0]},{plug_end[1]} C{rel(-23.2, 4.2)} {rel(-25.2, 10.8)} {rel(-19.6, 14.6)} "
                      f"C{rel(-13.2, 18.4)} {rel(-2, 19.5)} {rel(0, end)}", **stroke(1.4)),
        svg("line", x1=plug_start[0], y1=plug_start[1], x2=plug_end[0], y2=plug_end[1], **stroke(2))],
        visible=f"={plugged}")
    return [ring(cx, cy, ECAR_COLOR),
            svg("path", d=body, **stroke(1.6, fill="#78909c", **{"fill-opacity": "0.3", "stroke-linejoin": "round"})),
            svg("path", d=window, **stroke(1.2, **{"stroke-linejoin": "round"})),
            *[svg("line", x1=round(ox + k * x, 2), y1=round(oy + k * y1, 2), x2=round(ox + k * x, 2),
                  y2=round(oy + k * y2, 2), **stroke(1.2)) for x, y1, y2 in ((-2.1, -4.1, -1.1), (-7.9, -3.9, -1.2))],
            svg("line", x1=round(ox + k * 8.2, 2), y1=round(oy + k * 4.8, 2), x2=round(ox + k * -7.4, 2),
                y2=round(oy + k * 4.8, 2), **stroke(1, opacity="0.5")),  # the dark sill between the wheels
            svg("line", x1=round(ox + k * 17.6, 2), y1=round(oy + k * 1.6, 2), x2=round(ox + k * 15.2, 2),
                y2=round(oy + k * 1.2, 2), **stroke(1.2, "#ffd54f")),  # LED headlight
            svg("line", x1=round(ox + k * -17.9, 2), y1=round(oy + k * 0.4, 2), x2=round(ox + k * -16.3, 2),
                y2=round(oy + k * 0.7, 2), **stroke(1.2, "#ef5350")),  # tail light
            cable, *wheels, bolt]


def sparkle(x, y, size):
    """A four-pointed sparkle around (x, y), its points size away, its sides curved in."""
    k = size * 0.16
    p = [f"{round(x + dx, 2):g},{round(y + dy, 2):g}"
         for dx, dy in ((0, -size), (k, -k), (size, 0), (k, k), (0, size), (-k, k), (-size, 0), (-k, -k))]
    return f"M{p[0]} Q{p[1]} {p[2]} Q{p[3]} {p[4]} Q{p[5]} {p[6]} Q{p[7]} {p[0]} Z"


def appliances_node(cx, cy, power):
    """The household appliances together: the housing of the appliance tiles with sparkles for a front, as all of
    them clean something; while they draw more than APPL_ON watts together, the sparkles light up, the big one
    breathes and the small ones twinkle by turns, faster the more they draw."""
    active = f"Math.abs({power}) > {APPL_ON}"
    # the big one drawn around (0, 0), then moved to (31, 36) of the tiles' 64 × 64 icon, which in turn is moved onto
    # the node; it breathes about its own middle
    breathe = {"animation-duration": steps(power, [500, 1500], ["2.4s", "1.6s", "1s"])}
    blink = {"animation-duration": steps(power, [500, 1500], ["1.8s", "1.2s", "0.75s"])}
    small = [animated(svg("path", d=sparkle(x, y, size), fill=APPL_COLOR), cls, active, **blink)
             for x, y, size, cls in ((38.6, 28, 2.9, "a-blink-up"), (25.2, 43.2, 2.1, "a-blink-down"))]
    big = svg("g", [animated(svg("path", d=sparkle(0, 0, 8), fill=APPL_COLOR), "a-breathe", active, **breathe)],
              transform="translate(31 36)")
    return [ring(cx, cy, APPL_COLOR),
            svg("g", machine_body([svg("g", [big, *small], opacity=f"={active} ? '1' : '0.45'")]),
                transform=f"translate({cx - 32} {cy - 32})")]


def ventilation_node(cx, cy, power):
    """The ventilation unit: a box with its fan, which turns while it draws more than 5 W, faster the more it draws,
    and two arrows on its top, fresh air coming in (teal) and used air going out (grey), flowing while it runs (the
    user's pick of the variants, 2026-10-03). The arrows stand 7 units off the middle, clear of the level's badge."""
    active = f"Math.abs({power}) > 5"
    fx, fy = cx, cy + 4.5
    blade = (f"M{fx},{fy} C{fx + 2.5},{fy - 1.5} {fx + 4.5},{fy - 5.5} {fx + 1.5},{fy - 8.5} "
             f"C{fx - 0.5},{fy - 6} {fx - 2},{fy - 3} {fx},{fy} Z")
    blades = [svg("path", d=blade, fill=VENT_TEAL, transform=f"rotate({72 * k} {fx} {fy})", **{"fill-opacity": "0.85"})
              for k in range(5)]
    fan = spinning(blades, fx, fy, 9, steps(power, [30, 60], ["2.4s", "1.5s", "0.9s"]), active)
    dur = steps(power, [30, 60], [1.6, 1, 0.6])

    def air(d, color):
        """An air line with two dots running along it towards its head (dashes until 2026-10-25)."""
        return [svg("path", d=d, opacity=f"={active} ? '0.5' : '0.3'", **stroke(1.6, color)),
                *runners(sample_path(d), color, dur, active, 2, r=1.2, fade=True)]

    def head(x, y, down, color):
        return svg("path", d=f"M{x - 3.5},{y - 3.5 * down} L{x},{y} L{x + 3.5},{y - 3.5 * down} Z", fill=color)
    return [ring(cx, cy, VENT_TEAL),
            svg("rect", x=cx - 16, y=cy - 6, width=32, height=21, rx=3, **stroke(1.6)),
            fan,
            # the hub over the blades' roots, in the card colour
            svg("circle", cx=fx, cy=fy, r=2, style={"fill": "var(--f7-card-bg-color, #fff)"}, stroke=VENT_TEAL,
                **{"stroke-width": 1.4}),
            *air(f"M{cx - 7},{cy - 21} V{cy - 10}", VENT_TEAL), head(cx - 7, cy - 8, 1, VENT_TEAL),
            *air(f"M{cx + 7},{cy - 7} V{cy - 18}", VENT_EXHAUST), head(cx + 7, cy - 21, -1, VENT_EXHAUST)]


# ---- devices the energy flow does not draw, for the icons at the heads of their pages (user, 2026-10-05: drawn after the
# real devices, as the energy flow's nodes are)


STEEL = "#b0bec5"  # brushed aluminium and stainless steel, as the E-Car's body is tinted
STEEL_FILL = {"fill": STEEL, "fill-opacity": "0.35"}
CARD_BG = {"fill": "var(--f7-card-bg-color, #fff)"}


def co2_color(co2):
    """The CO₂ graded as the Umweltbundesamt does: green up to 1000 ppm, orange up to 2000, red above."""
    return f"={co2} > 2000 ? '#e53935' : {co2} > 1000 ? '#fb8c00' : '#43a047'"


def netatmo_module(cx, bottom, width, height, top=None):
    """A Netatmo module from the front, a little from above: an aluminium tube standing on bottom, its plastic cap on
    top (filled with top, the indoor module's light), the joints of cap and foot, a highlight down the tube."""
    w2, ry = width / 2, round(width * 0.2, 2)
    x0, x1, y0 = round(cx - w2, 2), round(cx + w2, 2), round(bottom - height, 2)

    def joint(y):
        return svg("path", d=f"M{x0},{y} A{w2},{ry} 0 0 0 {x1},{y}", **stroke(1, opacity="0.6"))
    return [svg("path", d=f"M{x0},{y0} V{bottom} A{w2},{ry} 0 0 0 {x1},{bottom} V{y0} A{w2},{ry} 0 0 0 {x0},{y0} Z",
                **stroke(1.6, **STEEL_FILL, **{"stroke-linejoin": "round"})),
            svg("ellipse", cx=cx, cy=y0, rx=w2, ry=ry, **stroke(1.2, fill=top or "#eceff1")),
            joint(round(y0 + 4.5, 2)), joint(round(bottom - 2.5, 2)),
            svg("line", x1=round(cx - w2 * 0.45, 2), y1=round(y0 + 7, 2), x2=round(cx - w2 * 0.45, 2),
                y2=round(bottom - 4.5, 2), **stroke(1.3, "#ffffff", opacity="0.6"))]


def netatmo_parts(color, own, co2):
    """The Netatmo station as it stands: the tall indoor module, its top lit in the CO₂'s colour, beside the short
    outdoor module; the page's own module (own: 'indoor' or 'outdoor') drawn fully, the other faint behind it."""
    indoor = netatmo_module(-6.5, 17, 11, 36, top=co2_color(co2))
    outdoor = netatmo_module(7.5, 17, 11, 25.6)
    faint = lambda parts: svg("g", parts, opacity="0.3")
    return [ring(0, 0, color), *((indoor + [faint(outdoor)]) if own == "indoor" else ([faint(indoor)] + outdoor))]


def air1_led(co2):
    """The AIR-1's LED as it shows the CO₂ (Apollo's firmware, LED source CO2): green up to 800 ppm, yellow to 1000,
    orange to 1500, red to 2000, purple to 2500, dark red above."""
    return (f"={co2} > 2500 ? '#880e4f' : {co2} > 2000 ? '#8e24aa' : {co2} > 1500 ? '#e53935' : {co2} > 1000 ? "
            f"'#fb8c00' : {co2} > 800 ? '#fdd835' : '#43a047'")


def air1_parts(color, co2):
    """The Apollo AIR-1 as it lies on a shelf (user, 2026-11-10): a flat white box with rounded corners, 61 × 61 ×
    30 mm, from the front a little from above; its lid's top, the white posts and lid band round the black perforated
    window of its side, through which its LED shines in the CO₂'s colour (air1_led()), and the light spilt under it."""
    led = air1_led(co2)
    white = {"fill": "#eceff1", "stroke-linejoin": "round"}
    rows = [svg("line", x1=-15.6, y1=y, x2=15.6, y2=y,
                **stroke(1, "#cfd8dc", opacity="0.5", **{"stroke-dasharray": "0.01 2.2"})) for y in (-1.6, 1, 3.6, 6.2)]
    return [ring(0, 0, color),
            svg("ellipse", cx=0, cy=14.2, rx=17, ry=2.4, fill=led, **{"fill-opacity": "0.4"}),
            svg("rect", x=-20, y=-14.6, width=40, height=9, rx=4, **stroke(1.6, **white)),
            svg("rect", x=-22, y=-9.6, width=44, height=21.6, rx=4.5, **stroke(1.6, **white)),
            svg("rect", x=-17.7, y=-3.8, width=35.4, height=13.6, rx=1, fill="#263238"),
            svg("rect", x=-17.7, y=-3.8, width=35.4, height=13.6, rx=1, fill=led, **{"fill-opacity": "0.3"}),
            svg("rect", x=-17.7, y=3.4, width=35.4, height=6.4, rx=1, fill=led, **{"fill-opacity": "0.3"}),
            *rows]


def tado_parts(color, temperature):
    """The tado° Smart AC Control V3+ as it hangs on the wall beside the air conditioner (user, 2026-11-11: its page):
    a matte white square of 100 × 100 × 15 mm with rounded corners, its edge showing a little to the right and below;
    the LED matrix behind the white front (10 × 19 dots) lit with the room's temperature in whole degrees, in the
    colour, as dots (white lines between its rows and columns), and the gloss black line below it."""
    white = {"fill": "#eceff1", "stroke-linejoin": "round"}
    shown = (f"=['NULL', 'UNDEF'].includes(items.tado_temperature.state) ? '' : "
             f"Math.round({temperature}) + '°'")
    # the matrix 19 dots wide and 10 high, 1.15 apart, round the digits; the lines between the dots in the front's
    # white cut the digits into dots
    x0, y0, pitch = -11.5, -6.6, 1.15
    grid = [svg("line", x1=x0, y1=round(y0 + k * pitch, 2), x2=round(x0 + 19 * pitch, 2), y2=round(y0 + k * pitch, 2),
                stroke="#eceff1", **{"stroke-width": 0.3}) for k in range(11)]
    grid += [svg("line", x1=round(x0 + k * pitch, 2), y1=y0, x2=round(x0 + k * pitch, 2), y2=round(y0 + 10 * pitch, 2),
                 stroke="#eceff1", **{"stroke-width": 0.3}) for k in range(20)]
    return [ring(0, 0, color),
            svg("rect", x=-15.5, y=-16, width=34, height=34, rx=4.5, **stroke(1.6, "#90a4ae", fill="#cfd8dc")),
            svg("rect", x=-17.5, y=-18, width=34, height=34, rx=4.5, **stroke(1.6, **white)),
            svg("text", x=-0.5, y=4.6, content=shown, fill=color, **{
                "font-size": 15, "font-weight": "800", "text-anchor": "middle"}),
            *grid,
            svg("line", x1=-6, y1=10.5, x2=5, y2=10.5, **stroke(1.6, "#263238"))]


def water_meter_parts(color, rate, value, digits=True):
    """A classic dial water meter from above: brass connections left and right, the blue cover ring round the dial,
    the roller counter (cubic metres black, tenths and hundredths red; the meter's own reading), and the red pointer
    under it, which turns while water flows, faster the more flows, its star wheel faster still."""
    lpm = f"({rate} * 1000)"
    active = f"{rate} > 0"
    parts = [ring(0, 0, color)]
    # pipe and nut end to end (overlapping, their lines crossed); the pipe runs under the body, which an opaque disc
    # hides, as its translucent fill let the pipe's lines show through (user, 2026-10-07)
    for side in (-1, 1):
        parts += [svg("rect", x=-20.5 if side < 0 else 15, y=-3, width=5.5, height=6, rx=1,
                      **stroke(1.4, fill="#ffb300", **{"fill-opacity": "0.35"})),
                  svg("rect", x=-24.5 if side < 0 else 20.5, y=-4.5, width=4, height=9, rx=1,
                      **stroke(1.4, fill="#ffb300", **{"fill-opacity": "0.35"}))]
    parts += [svg("circle", cx=0, cy=0, r=17.3, style=CARD_BG),
              svg("circle", cx=0, cy=0, r=16.5, **stroke(1.6, fill=color, **{"fill-opacity": "0.35"})),
              svg("circle", cx=0, cy=0, r=12.5, style=CARD_BG),
              svg("circle", cx=0, cy=0, r=12.5, **stroke(1.1, fill="#e3f2fd", **{"fill-opacity": "0.5"}))]
    cells = []
    # narrower and lower than before, its corners clear of the dial's edge (user, 2026-10-07)
    for k in range(5):
        x = round(-7 + k * 2.8, 2)
        cells.append(svg("rect", x=x, y=-7.5, width=2.8, height=4.5, fill="#37474f" if k < 3 else "#e53935"))
        if digits:
            ch = f"=('00000' + Math.floor({value} * 100)).slice(-5).slice({k}, {k + 1})"
            cells.append(svg("text", x=round(x + 1.4, 2), y=-4, content=ch, fill="#ffffff",
                             **{"font-size": 4, "font-weight": "700", "text-anchor": "middle"}))
    parts += [svg("g", cells), svg("rect", x=-7, y=-7.5, width=14, height=4.5, rx=0.6, **stroke(0.9))]
    dial = (-2.5, 4.6)
    ticks = [svg("line", x1=round(dial[0] + 4.4 * math.cos(a), 2), y1=round(dial[1] + 4.4 * math.sin(a), 2),
                 x2=round(dial[0] + 5.4 * math.cos(a), 2), y2=round(dial[1] + 5.4 * math.sin(a), 2),
                 **stroke(0.7, opacity="0.7")) for a in (math.radians(36 * k) for k in range(10))]
    pointer = spinning([svg("path", d=f"M{dial[0] - 1},{dial[1]} L{dial[0]},{dial[1] - 4.6} L{dial[0] + 1},{dial[1]} Z",
                            fill="#e53935")], *dial, 4.6, steps(lpm, [3, 10], ["4s", "2s", "1s"]), active)
    star_c = (6.5, 4.2)
    star = spinning([svg("path", d=sparkle(*star_c, 2.6), fill="#e53935")], *star_c, 2.6,
                    steps(lpm, [3, 10], ["1.2s", "0.6s", "0.3s"]), active)
    parts += [svg("circle", cx=dial[0], cy=dial[1], r=5.4, **stroke(0.9)), *ticks, pointer,
              svg("circle", cx=dial[0], cy=dial[1], r=1, fill="currentColor"), star]
    return parts


def coffee_node(cx, cy, power):
    """A heat exchanger espresso machine as the Profitec in the kitchen (user, 2026-10-05) beside its grinder: the
    stainless box with the cup rail on top, the manometer, the E61 group with its lever, the portafilter and a cup
    on the drip tray, the steam wand at its side; the grinder with its bean hopper and spout. Its lamp lights while
    the boiler heats (more than 300 W)."""
    heating = f"Math.abs({power}) > 300"
    m = lambda x: round(cx + 3 + x, 2)  # the pair centred on the ring
    machine = [
        svg("path", d=f"M{m(-21)},{cy - 10} V{cy - 13.5} H{m(-1)} V{cy - 10}", **stroke(1.2)),  # cup rail
        svg("path", d=f"M{m(-22)},{cy - 7} H{m(-23.5)} V{cy + 4}", **stroke(1.4)),  # steam wand
        svg("rect", x=m(-22), y=cy - 10, width=22, height=19, rx=2, **stroke(1.6, **STEEL_FILL)),
        svg("rect", x=m(-21), y=cy + 9, width=20, height=2.5, rx=0.8, **stroke(1.2, **STEEL_FILL)),  # drip tray
        svg("circle", cx=m(-17.5), cy=cy - 5.5, r=2.6, **stroke(1.1, fill="#ffffff")),
        svg("line", x1=m(-17.5), y1=cy - 5.5, x2=m(-18.7), y2=cy - 7.1, **stroke(0.9, "#e53935")),  # manometer
        svg("circle", cx=m(-3.2), cy=cy - 6.8, r=1.3, fill=f"={heating} ? '#fb8c00' : '#9e9e9e'"),  # heating lamp
        # the E61 group with its lever up to the right, the portafilter's handle to the right
        svg("line", x1=m(-10), y1=cy - 4, x2=m(-6.5), y2=cy - 7.5, **stroke(1.4)),
        svg("circle", cx=m(-6.5), cy=cy - 7.5, r=1.3, fill="currentColor"),
        svg("path", d=f"M{m(-13)},{cy + 0.5} V{cy - 1.5} Q{m(-13)},{cy - 4.5} {m(-10)},{cy - 4.5} "
                      f"Q{m(-7)},{cy - 4.5} {m(-7)},{cy - 1.5} V{cy + 0.5} Z", **stroke(1.3, fill="#eceff1")),
        svg("rect", x=m(-13.5), y=cy + 0.5, width=7, height=2, rx=0.8, fill="currentColor"),
        svg("line", x1=m(-7), y1=cy + 1.5, x2=m(-2.5), y2=cy + 3.5, **stroke(2.4, "#5d4037")),
        svg("path", d=f"M{m(-12.5)},{cy + 4.5} H{m(-7.5)} L{m(-8)},{cy + 8.2} H{m(-12)} Z", **stroke(1.1, fill="#ffffff")),
    ]
    grinder = [
        svg("path", d=f"M{m(6)},{cy - 17} H{m(15)} L{m(13)},{cy - 10} H{m(8)} Z",
            **stroke(1.3, fill="#8d6e63", **{"fill-opacity": "0.5", "stroke-linejoin": "round"})),  # bean hopper
        svg("rect", x=m(7), y=cy - 10, width=7, height=21.5, rx=1, **stroke(1.6, **STEEL_FILL)),
        svg("rect", x=m(9), y=cy - 0.5, width=3, height=2.4, rx=0.6, fill="currentColor"),  # spout
        svg("line", x1=m(6), y1=cy + 11.5, x2=m(15), y2=cy + 11.5, **stroke(1.6)),
    ]
    return [ring(cx, cy, "#8d6e63"), *machine, *grinder]


def fridge_node(cx, cy, power):
    """A free-standing stainless steel fridge-freezer as the Liebherr in the kitchen (user, 2026-10-05): the fridge
    door above with its bar handle, three freezer drawers below; a snowflake on the door brightens while the
    compressor runs."""
    running = f"Math.abs({power}) > 10"
    x0, x1, y0, y1 = cx - 9, cx + 9, cy - 22, cy + 21
    split = cy + 3
    drawers = [round(split + (y1 - split) * k / 3, 2) for k in (1, 2)]
    flake = [svg("line", x1=round(cx - 1.5 + 4.2 * math.cos(a), 2), y1=round(cy - 10 + 4.2 * math.sin(a), 2),
                 x2=round(cx - 1.5 - 4.2 * math.cos(a), 2), y2=round(cy - 10 - 4.2 * math.sin(a), 2),
                 **stroke(1.2, "#29b6f6")) for a in (math.radians(90 + 60 * k) for k in range(3))]
    return [ring(cx, cy, "#78909c"),
            svg("rect", x=x0, y=y0, width=x1 - x0, height=y1 - y0, rx=2.2, **stroke(1.6, **STEEL_FILL)),
            svg("line", x1=x0, y1=split, x2=x1, y2=split, **stroke(1.4)),
            *[svg("line", x1=x0, y1=y, x2=x1, y2=y, **stroke(1.2)) for y in drawers],
            svg("line", x1=x1 - 3, y1=y0 + 4, x2=x1 - 3, y2=split - 6, **stroke(1.8)),  # the door's bar handle
            *[svg("line", x1=cx - 4, y1=round(y + 2.3, 2), x2=cx + 4, y2=round(y + 2.3, 2), **stroke(1.6))
              for y in (split, *drawers)],  # the drawers' handles
            svg("line", x1=x0 + 2.5, y1=y0 + 3, x2=x0 + 2.5, y2=y1 - 3, **stroke(1.3, "#ffffff", opacity="0.6")),
            svg("g", flake, opacity=f"={running} ? '1' : '0.35'")]


def media_node(cx, cy, power, tv_on=None, receiver_on=None):
    """The living room's media as they stand: the Panasonic TV on its square pedestal, the Vu+ Uno 4K below it; the
    screen lights while the TV is on, the receiver's display while it is."""
    tv_on = tv_on or f"Math.abs({power}) > 50"
    receiver_on = receiver_on or tv_on
    x0, x1, y0, y1 = cx - 17, cx + 17, cy - 17, cy + 2
    return [ring(cx, cy, "#ec407a"),
            svg("rect", x=x0, y=y0, width=x1 - x0, height=y1 - y0, rx=1.5, **stroke(1.6, fill="#37474f",
                                                                                   **{"fill-opacity": "0.85"})),
            svg("rect", x=x0 + 1.6, y=y0 + 1.6, width=x1 - x0 - 3.2, height=y1 - y0 - 3.2, rx=0.6, fill="#4fc3f7",
                opacity=f"={tv_on} ? '0.75' : '0'"),
            svg("path", d=f"M{x0 + 1.6},{y1 - 1.6} L{cx - 6},{cy - 8} L{cx - 1},{cy - 3} L{cx + 5},{cy - 10} "
                          f"L{x1 - 1.6},{y1 - 1.6} Z", fill="#ffffff", opacity=f"={tv_on} ? '0.55' : '0'"),
            svg("circle", cx=cx + 9, cy=cy - 11, r=2, fill="#fff59d", opacity=f"={tv_on} ? '0.9' : '0'"),
            svg("rect", x=cx - 2, y=y1, width=4, height=4, **stroke(1.2, **STEEL_FILL)),  # the pedestal's neck
            svg("rect", x=cx - 9, y=y1 + 4, width=18, height=2, rx=0.8, **stroke(1.2, **STEEL_FILL)),
            # the receiver, its display at the right of its front
            svg("rect", x=cx - 11, y=cy + 10, width=22, height=6, rx=1.2, **stroke(1.4, fill="#263238")),
            svg("rect", x=cx + 2, y=cy + 11.8, width=6, height=2.4, rx=0.5,
                fill=f"={receiver_on} ? '#4fc3f7' : '#546e7a'")]


SCREEN_OFF = {"fill": "#37474f", "fill-opacity": "0.85"}  # a screen while it is off


def bent(x0, x1, top, bottom, sag, inset=0.0):
    """The outline of a wide screen bent towards the viewer, seen a little from above: its ends come forward and so
    sit lower, both edges arch up by sag in the middle; inset shrinks it to the picture inside its frame."""
    a, b, t, u = round(x0 + inset, 2), round(x1 - inset, 2), round(top + inset, 2), round(bottom - inset, 2)
    mid = round((x0 + x1) / 2, 2)
    return (f"M{a},{t + sag} Q{mid},{round(t - sag, 2)} {b},{t + sag} L{b},{u + sag} Q{mid},{round(u - sag, 2)} "
            f"{a},{u + sag} Z")


def desktop(on, x0, x1, top, bottom, sag=0.0, outline=None):
    """What a screen shows while on (an expression): a light desktop with two windows, in the box or the outline
    given; nothing while off."""
    w, h = x1 - x0, bottom - top
    ground = {"fill": "#90caf9", "fill-opacity": "0.6"}
    windows = [svg("rect", x=round(x0 + w * f, 2), y=round(top + h * 0.2 + sag, 2), width=round(w * width, 2),
                   height=round(h * 0.55, 2), rx=0.5, fill="#ffffff", **{"fill-opacity": opacity})
               for f, width, opacity in ((0.08, 0.38, "0.85"), (0.52, 0.4, "0.6"))]
    return svg("g", [svg("path", d=outline, **ground) if outline else
                     svg("rect", x=x0, y=top, width=w, height=h, rx=0.4, **ground), *windows], visible=f"={on}")


def laptop_front(x0, x1, top, bottom, on, deck=2.6, flare=1.6):
    """An open laptop from the front, a little from above: the lid with its screen, the keyboard deck below it, both
    on the card colour so they cover what stands behind."""
    base = f"M{x0 - flare},{bottom + deck} L{x0},{bottom} H{x1} L{x1 + flare},{bottom + deck} Z"
    return [svg("rect", x=x0, y=top, width=x1 - x0, height=bottom - top, rx=1, style=CARD_BG),
            svg("rect", x=x0, y=top, width=x1 - x0, height=bottom - top, rx=1, **stroke(1.5, **SCREEN_OFF)),
            desktop(on, x0 + 1.4, x1 - 1.4, top + 1.4, bottom - 1.4),
            svg("path", d=base, style=CARD_BG),
            svg("path", d=base, **stroke(1.4, **STEEL_FILL, **{"stroke-linejoin": "round"})),
            svg("line", x1=round(x0 + 1.2, 2), y1=round(bottom + deck * 0.5, 2), x2=round(x1 - 1.2, 2),
                y2=round(bottom + deck * 0.5, 2), **stroke(0.7, opacity="0.5"))]


def wide_screen(x0, x1, top, bottom, sag, on, neck_x, foot_y, foot_w):
    """The curved wide screen on its stand: the neck at neck_x down to its curved foot at foot_y, foot_w to each
    side."""
    return [svg("rect", x=neck_x - 1.5, y=bottom + sag - 0.5, width=3, height=round(foot_y - bottom - sag + 0.5, 2),
                **stroke(1.2, **STEEL_FILL)),
            svg("path", d=f"M{neck_x - foot_w},{foot_y + 1.6} Q{neck_x},{foot_y - 1} {neck_x + foot_w},{foot_y + 1.6}",
                **stroke(1.8)),
            svg("path", d=bent(x0, x1, top, bottom, sag), **stroke(1.6, **SCREEN_OFF, **{"stroke-linejoin": "round"})),
            desktop(on, x0 + 1.6, x1 - 1.6, top + 1.6, bottom - 1.6, sag=sag * 0.3,
                    outline=bent(x0, x1, top, bottom, sag, inset=1.6))]


def office_node(cx, cy, power):
    """An office desk (the user's pick C of four, 2026-10-05): the slightly curved wide screen centred above on its
    foot, the laptop open in front of it; both screens show a light desktop while the office draws."""
    on = f"Math.abs({power}) > 10"
    return [ring(cx, cy, "#ab47bc"),
            *wide_screen(cx - 19, cx + 19, cy - 17, cy - 1.5, 1.8, on, cx, cy + 4, 5),
            *laptop_front(cx - 8, cx + 8, cy + 4.5, cy + 14, on, deck=3, flare=2)]


WOOD = "#a1887f"


def wood(width=1.3):
    return stroke(width, fill=WOOD, **{"fill-opacity": "0.6", "stroke-linejoin": "round"})


def bulb_string(points, on, sag, per):
    """A string of lights along the polyline points, sagging by sag between them, per bulbs on each span and one on
    every inner joint; they glow while on."""
    d, bulbs = f"M{points[0][0]},{points[0][1]}", []
    for i, ((x0, y0), (x1, y1)) in enumerate(zip(points, points[1:])):
        d += f" Q{round((x0 + x1) / 2, 2)},{round((y0 + y1) / 2 + sag, 2)} {x1},{y1}"
        for k in range(1, per + 1):
            t = k / (per + 1)
            bulbs.append((round(x0 + (x1 - x0) * t, 2), round(y0 + (y1 - y0) * t + 2 * sag * t * (1 - t), 2)))
        if i + 2 < len(points):
            bulbs.append((x1, y1))
    return [svg("path", d=d, **stroke(0.8, opacity="0.7")),
            *[svg("circle", cx=x, cy=y, r=2.5, fill="#fbc02d", opacity=f"={on} ? '0.3' : '0'") for x, y in bulbs],
            *[svg("circle", cx=x, cy=y, r=1.25, fill=f"={on} ? '#fbc02d' : '#9e9e9e'") for x, y in bulbs]]


def pergola_node(cx, cy, power):
    """The terrace's wooden pergola from a corner, a little from above (the user's pick C of four, 2026-10-05): the
    frame as a rhombus with the white shade on it, the three posts in sight, the lights sagging along its two front
    sides from corner to corner; the bulbs glow while the light is on."""
    on = f"Math.abs({power}) > 2"
    left, back, right, front = (cx - 20, cy - 8), (cx, cy - 17), (cx + 20, cy - 8), (cx, cy + 1)
    top = f"M{left[0]},{left[1]} L{back[0]},{back[1]} L{right[0]},{right[1]} L{front[0]},{front[1]} Z"
    folds = [svg("line", x1=round(left[0] + 20 * t, 2), y1=round(left[1] + 9 * t, 2), x2=round(back[0] + 20 * t, 2),
                 y2=round(back[1] + 9 * t, 2), **stroke(0.8, opacity="0.35")) for t in (0.25, 0.5, 0.75)]
    return [ring(cx, cy, "#fbc02d"),
            *[svg("rect", x=x - 1.4, y=y, width=2.8, height=16 if (x, y) == front else 17, **wood())
              for x, y in (left, front, right)],
            svg("path", d=top, **stroke(1.2, fill="#ffffff", **{"stroke-linejoin": "round"})),
            *folds,
            svg("path", d=top, **stroke(2.2, WOOD, fill="none", **{"stroke-linejoin": "round"})),
            *bulb_string([(left[0], left[1] + 1.5), (front[0], front[1] + 1.5), (right[0], right[1] + 1.5)], on, 3.2, 3)]


def ebike_node(cx, cy, power):
    """A classic men's trekking E-Bike from the side (the user's pick A of four, 2026-10-05): diamond frame, mudguards,
    rack, upright bar, the motor at the crank and the battery outside on the down tube, grey at rest, green while it
    charges, its level rising again and again; centred upright in the ring (user, 2026-10-05: its drawing spans
    -10.9 to 15 around its own middle, measured by getBBox, so that sits 2.04 above the ring's)."""
    charging = f"Math.abs({power}) > 10"
    oy = cy - 2.04
    rear, front_ = (cx - 12.5, oy + 6.5), (cx + 12.5, oy + 6.5)
    crank, seat, head, head_low = (cx - 1.5, oy + 7.5), (cx - 5.5, oy - 6.5), (cx + 7.5, oy - 7), (cx + 9, oy - 2.5)
    wheel, guard = 8.5, 10.1
    parts = [ring(cx, cy, "#7cb342")]
    for x, y in (rear, front_):
        parts += [svg("circle", cx=x, cy=y, r=wheel, **stroke(1.6)), svg("circle", cx=x, cy=y, r=1, fill="currentColor")]
    # the mudguards over the wheels' tops, the rack over the rear wheel with its strut to the axle
    parts += [svg("path", d=f"M{round(rear[0] - guard, 2)},{rear[1]} A{guard},{guard} 0 0 1 {round(rear[0] + guard * 0.5, 2)},"
                            f"{round(rear[1] - guard * 0.866, 2)}", **stroke(1.2, opacity="0.75")),
              svg("path", d=f"M{round(front_[0] - guard * 0.5, 2)},{round(front_[1] - guard * 0.866, 2)} A{guard},{guard} 0 0 1 "
                            f"{round(front_[0] + guard, 2)},{front_[1]}", **stroke(1.2, opacity="0.75")),
              svg("path", d=f"M{rear[0] - 5},{round(oy - 4, 2)} H{seat[0] - 1} M{rear[0] - 3},{round(oy - 4, 2)} "
                            f"L{rear[0]},{rear[1]}", **stroke(1.3))]
    frame = (f"M{rear[0]},{rear[1]} L{seat[0]},{seat[1]} L{head[0]},{head[1]} L{head_low[0]},{head_low[1]} "
             f"L{crank[0]},{crank[1]} Z M{seat[0]},{seat[1]} L{crank[0]},{crank[1]} M{head_low[0]},{head_low[1]} "
             f"L{front_[0]},{front_[1]}")
    parts += [svg("path", d=frame, **stroke(1.6, **{"stroke-linejoin": "round"})),
              svg("line", x1=seat[0], y1=seat[1], x2=seat[0] - 0.8, y2=round(seat[1] - 3, 2), **stroke(1.4)),
              svg("path", d=f"M{seat[0] - 4.5},{round(seat[1] - 3.4, 2)} H{seat[0] + 2.5}", **stroke(2.2)),  # saddle
              svg("path", d=f"M{head[0]},{head[1]} L{head[0] - 0.4},{round(head[1] - 3.2, 2)} Q{head[0] - 1},"
                            f"{round(head[1] - 4.4, 2)} {head[0] - 4.5},{round(head[1] - 3.6, 2)}", **stroke(1.4)),  # bar
              svg("circle", cx=crank[0], cy=crank[1], r=2.6, **stroke(1.3, fill="#78909c", **{"fill-opacity": "0.5"})),
              svg("line", x1=crank[0], y1=crank[1], x2=crank[0] + 2, y2=round(crank[1] + 3.5, 2), **stroke(1.3))]
    # the battery standing on the down tube, 3 off its axis
    dx, dy = head_low[0] - crank[0], head_low[1] - crank[1]
    angle = math.degrees(math.atan2(dy, dx))
    mx, my = crank[0] + dx * 0.52, crank[1] + dy * 0.52
    bx, by = round(mx + 3 * math.sin(math.radians(angle)), 2), round(my - 3 * math.cos(math.radians(angle)), 2)
    w, h = 14, 5
    level = animated(svg("rect", x=-w / 2 + 1, y=-h / 2 + 1, width=w - 2, height=h - 2, rx=0.8,
                         fill=f"={charging} ? '#7cb342' : '#546e7a'", **{"fill-opacity": "0.9"}), "a-fill", charging)
    parts.append(svg("g", [svg("rect", x=-w / 2, y=-h / 2, width=w, height=h, rx=1.6, style=CARD_BG), level,
                           svg("rect", x=-w / 2, y=-h / 2, width=w, height=h, rx=1.6, **stroke(1.2))],
                     transform=f"translate({bx} {by}) rotate({round(angle, 2)})"))
    return parts

def price_coin(color):
    """The electricity price as a euro coin with a bolt stamped beside the sign, its face in the price's colour (an
    expression; the user's pick D of four, 2026-10-05)."""
    bolt = " ".join(f"{round(4 + px, 2)},{py}" for px, py in
                    ((1.5, -8), (-4.5, 1.2), (-0.6, 1.2), (-1.8, 8), (4.5, -1.2), (0.6, -1.2)))
    return [ring(0, 0, "#fb8c00"),
            svg("circle", cx=0, cy=0, r=19, **stroke(1.6, fill=color, **{"fill-opacity": "0.3"})),
            svg("circle", cx=0, cy=0, r=15.5, **stroke(1, opacity="0.6")),
            svg("text", x=-4, y=6, content="€", fill="currentColor",
                **{"font-size": 17, "font-weight": "700", "text-anchor": "middle"}),
            svg("polygon", points=bolt, fill=color, **{"stroke": "var(--f7-card-bg-color, #fff)", "stroke-width": 1.2,
                                                       "stroke-linejoin": "round", "paint-order": "stroke"})]


def rack_node(cx, cy, power):
    """The network's wall rack, schematic (user, 2026-10-07: the 6U rack with every port was too detailed): the
    cabinet with three large units, a switch with four ports and two link lights, the router with two ports and one
    light, a power strip with three sockets; the lights flicker while the network draws."""
    on = f"Math.abs({power}) > 10"
    h = 5.4  # a unit's height, 6.8 apart
    top = lambda k: round(cy - 9.5 + k * 6.8, 2)
    mid = lambda k: round(top(k) + h / 2, 2)
    light = {"fill": "#cfd8dc", "fill-opacity": "0.9"}
    unit = lambda k: svg("rect", x=cx - 13.5, y=top(k), width=27, height=h, rx=0.8, **stroke(1, **light))
    ports = lambda k, n: [svg("rect", x=round(cx - 10.5 + i * 3.6, 2), y=round(mid(k) - 1, 2), width=2.4, height=2,
                              rx=0.3, fill="#263238") for i in range(n)]

    def lights(k, xs, cls):
        return animated(svg("g", [svg("circle", cx=round(cx + x, 2), cy=mid(k), r=1.1, fill="#69f0ae") for x in xs],
                            opacity=f"={on} ? '1' : '0.3'"), cls, on)
    return [ring(cx, cy, "#5c6bc0"),
            svg("rect", x=cx - 17, y=cy - 13, width=34, height=26, rx=2, **stroke(1.6, fill="#37474f",
                                                                                 **{"fill-opacity": "0.85"})),
            unit(0), *ports(0, 4), lights(0, [7], "a-flicker-a"), lights(0, [10.5], "a-flicker-b"),
            unit(1), *ports(1, 2), lights(1, [10.5], "a-flicker-c"),
            unit(2), *[svg("circle", cx=cx + x, cy=mid(2), r=1.2, fill="#263238") for x in (-6, 0, 6)]]


PV = "huawei_inverter_input_power"
HP = "espaltherma_electrical_power"
ECAR = "e_car_power"
# the air conditioner's own power, the plug minus the car, split by the rule e_car_power (nothing while it is off)
AC_NET = num("air_conditioning_unit_power")
AC_ON_STATE = "items.faikout_perfera_switch.state === 'ON'"
# what flows to the A/C: only while Faikin reports it on, so its standby of about 10 W stays still; in fan mode
# it draws about 20 W
AC_FLOW = f"({AC_ON_STATE} ? {AC_NET} : 0)"
AC_ON = 5  # watts
ECAR_ON = 100  # watts; standby and an LED light behind the same plug draw a few watts
ECAR_CHARGING = 500  # it charges with 1.4 to 2.2 kW
ECAR_COLOR = "#26a69a"
ECAR_PLUG = "skoda_enyaq_plug"  # the car's own report through the MyŠkoda Public API (rule skoda_enyaq_status)


def ecar_plugged(power):
    """Whether the car's charging cable is plugged in: as the car reports it, or while it charges (power, an
    expression in W), as the car's report can lag behind a charge that started."""
    return f"(items.{ECAR_PLUG}.state === 'ON' || {flowing(power, ECAR_CHARGING)})"


VENT_TEAL = "#26a69a"
VENT_EXHAUST = "#90a4ae"  # the used air the ventilation unit blows out
# how the car's figures come about, under them on its page
ECAR_CALC = ("Berechnet aus der Messung der Klimaanlage (Shelly EM) abzüglich der Leistung laut Faikin und der "
             "Grundlast der Klimaanlage (Standby, Innengerät); unter 300 W lädt das Auto nicht.")
# watts; above it the heat pump counts as running, its badge filled; its circulation pump alone draws 30-40 W
HP_ON = 50
# watts; from here power flows to the heat pump in the energy flow and wherever its node is drawn: it idles at
# 15-25 W, its circulation pump alone draws 30-40 W (measured 2026-10-03 to 10-13; user, 2026-10-13: a flow while
# the circulation pump runs)
HP_FLOW = 28
HP_ORANGE = "#fb8c00"
HEATER_RED = "#e53935"  # the heat pump's electric heaters at work, as the wall unit's ring in the heat pump card
HOME = "home_active_power"
# the household appliances with a plug of their own, as on the appliance tiles; the fridge, running most of the day,
# and the coffee machine, a switch among the controls, stay out
FLOW_APPLIANCES = [("washing_machine_1", "Washing Machine 1", "#5c6bc0"),
                   ("washing_machine_2", "Washing Machine 2", "#9575cd"),
                   ("tumble_dryer", "Tumble Dryer", "#ffb74d"), ("dishwasher", "Dishwasher", "#4fc3f7")]
APPL_POWER = "(" + " + ".join(num(p + "_power") for p, _, _ in FLOW_APPLIANCES) + ")"
APPL_DAY = "(" + " + ".join(num(p + "_energy_today") for p, _, _ in FLOW_APPLIANCES) + ")"
APPL_ON = 10  # watts; together they idle at a few watts
APPL_COLOR = "#5c6bc0"
GRID_COLOR = f"={num(GRID)} < 0 ? '#43a047' : '#e53935'"
signed_kw = power_fmt(num(GRID))

NARROW = "screen.width < 600"

# ---- the look (user, 2026-10-08: proposal B2 of the overview, on every page and popup): cards with a hairline
# instead of a shadow and quiet titles without a divider, tiles filled grey without an outline, every pill with the
# same squarer corners and the controls a touch rounder, no watermark icons, one size for a card's large figures
TILE_BG = "color-mix(in srgb, var(--f7-text-color) 6%, transparent)"  # a tile, in either theme
PILL_R = "6px"  # chips and pills, the charts' period buttons
# the controls a touch rounder, nearer the cards' 14 px (user, 2026-10-08): switch pills, the An/Aus and boost
# pills, sliders and segmented bars; what sits inside them (knob, segment) concentric with their corners
SWITCH_R, KNOB_R = "10px", "6px"
TOGGLE_R = "8px"  # the small toggle of a switch row, 24 px high; its knob KNOB_R
SVG_PILL_RX = {18: 6, 14: 4, 13: 4}  # the same corners for pills drawn in SVG, by their height
HERO = {"font-size": f"={NARROW} ? '26px' : '28px'", "font-weight": "700",
        "line-height": f"={NARROW} ? '32px' : '34px'", "letter-spacing": "-0.01em"}
def tone(percent):
    """The text's colour thinned: a grey that stands out on a light ground and on a dark one."""
    return f"color-mix(in srgb, var(--f7-text-color) {percent}%, transparent)"


# A quiet frame of one line around the cards and around what is a ground of its own within them (user, 2026-11-15,
# after six looks: the look as it was, "mit dezentem Rahmen für Karten, Widgets usw."): the tiles, the segmented bars,
# the charts' period buttons, the sliders' tracks and the grey blocks that hold a row (the off half of a switch
# pill, the boost's row; not the thin tracks of the same grey).
CARD_RING = f"0 0 0 1px {tone(16)}"  # a card's edge
FRAME = f"inset 0 0 0 1px {tone(11)}"  # a tile's and a track's
CONTROL_FRAME = f"inset 0 0 0 1px {tone(13)}"  # a segmented bar's, a period button's
# the cards' shell, every page's and popup's stylesheet; before PHONE_EDGES, whose title padding wins on a phone
CARD_STYLE = "\n".join([
    f".card {{ border-radius: 14px; box-shadow: {CARD_RING}; }}",
    # a card within a card (the water meter's picture) has no frame of its own (user, 2026-11-15)
    ".card .card { box-shadow: none; }",
    # the title in a band across the card's top, on a ground of its own over a line (user, 2026-11-15): 35 px high
    # where the title's line took 40
    ".card-header { justify-content: flex-start; min-height: 0; font-size: 13px; font-weight: 700; line-height: 18px;",
    f"  padding: 8px 16px; opacity: 1; letter-spacing: 0.01em; border-radius: 14px 14px 0 0; background: {tone(8)};",
    f"  border-bottom: 1px solid {tone(16)}; }}",
    ".card-header::after { display: none !important; }",
    ".oh-chart-container > .menu .menu-item { background: color-mix(in srgb, var(--f7-text-color) 8%, transparent);",
    f"  color: inherit; border-radius: {PILL_R}; min-width: 32px; box-shadow: {CONTROL_FRAME}; }}",
    ".oh-chart-container > .menu .menu-item + .menu-item { margin-left: 6px; }",
    f".segmented-strong {{ border-radius: {SWITCH_R}; background: color-mix(in srgb, var(--f7-text-color) 8%, transparent);",
    f"  box-shadow: {CONTROL_FRAME}; }}",
    ".segmented-strong .button, .segmented-strong .segmented-highlight { border-radius: 8px !important; }",
    # the tiles carry no class: found by their ground (TILE_BG), as the browser writes an inline style back
    f'[style*="var(--f7-text-color) 6%"] {{ box-shadow: {FRAME}; }}',
    f".card .range-bar {{ box-shadow: {FRAME}; }}",
    f'.card [style*="align-items: center"][style*="background: rgba(127, 127, 127, 0.1"] {{ box-shadow: {FRAME}; }}'])


def share_ring(cx, cy, title, part, whole, r=22, visible=None, lift=0):
    """Ring filled to part / whole of today, with the percentage inside and the title beside it; lift raises the
    title's two lines, so a pill under them leaves the block of texts in the ring's vertical middle."""
    pct = f"({whole} > 0 ? Math.min(100, Math.round(100 * {part} / {whole})) : 0)"
    length = round(2 * math.pi * r, 2)
    return [svg("g", [svg("circle", cx=cx, cy=cy, r=r, **stroke(5, "#9e9e9e", **{"stroke-opacity": "0.25"})),
            svg("circle", cx=cx, cy=cy, r=r, transform=f"rotate(-90 {cx} {cy})",
                **stroke(5, "#43a047", **{"stroke-dasharray": f"=({length} * {pct} / 100).toFixed(1) + ' {length}'"})),
            svg_text(cx, cy + 5, f"={pct} + '%'", 13, "700"),
            svg_text(cx + 32, cy - 2 - lift, title, 12, anchor="start", opacity="0.7"),
            svg_text(cx + 32, cy + 14 - lift, "today", 11, anchor="start", opacity="0.5")], visible=visible)]


# on the strings' generation since 2026-10-19 (the inverter's yield counts the battery's discharge): self-consumption is
# the generation less the export (in the house or into the battery) of the generation, self-sufficiency the house's
# consumption not taken from the grid
SELF_CONSUMPTION = ("Self-consumption", num("photovoltaics_own_ec_day"), num("photovoltaics_generation_day"))
SELF_SUFFICIENCY = ("Self-sufficiency", f"Math.max(0, {num('home_ec_day')} - {num('huawei_inverter_power_meter_ec_day')})",
                    num("home_ec_day"))
HOME_XY = (241.9, 210.2)
SPOKE = 170  # distance of every node from the house
FLOW_W, FLOW_H = 461, 461
STEP, TURN = 45, 8  # degrees between two nodes, and the star's turn clockwise from straight up
ORBIT = 30  # every node's one ring, around its drawing; its dots, arcs and badges say what the node does
# the ring's stroke at its widest, while a working ring or arc swells at its brightest: as thick as the appliance
# icons' rings were (4 of 64 units at 72 px); at rest it is SWELL times thinner (user, 2026-10-04) and swells around
# its middle, inwards and outwards alike (user, 2026-10-24; outwards only before, its inner edge fixed)
RING_MAX, SWELL = 4.5, 1.55
RING_W = round(RING_MAX / SWELL, 2)  # 2.9, the ring at rest, its arcs and the soft pulse beside them
RING_R = ORBIT - (RING_MAX - RING_W) / 2  # the middle of the ring, at rest and at its widest
# a working node's ring pulses beside an arc that shows a value (user, 2026-10-03: running dots, then dashes, were
# tried and replaced by this pulse), never stronger than half the arc's opacity, so the arc reads at the pulse's
# peak too: the class a-soft (opacity 0.3 to 0.06, 2 s). A working ring without an arc pulses as a whole and
# strongly, as the appliance icon of a machine without progress does (user, 2026-10-04), a-full (0.3 to 1), and
# swells as an arc does (halo()): brightest and widest at once. An arc that shows a value pulses in step with the
# soft pulse of the ring beside it, a-arc (1 to 0.55), brightest and widest while the ring is brightest (user,
# 2026-10-04: first against it, then in step, which tells them apart better; 0.7 to 1 alone was hardly seen); only
# while its node works. The ring stays at about half the arc's opacity at most at every moment, so the value reads in
# each phase.


def halo(circle, max_w, visible, arc=False):
    """The ring or arc (circle) at its widest, max_w around its own middle, so it swells inwards and outwards alike,
    as a circle of its own to stand right after it, in its radius, stroke, dashes and caps, fading in as the ring
    brightens and out again: a whole ring's with a-full (a-halo), an arc's (arc) with a-arc (a-halo-arc), half a
    period apart. So a ring swells by an opacity alone (user, 2026-10-24): animating its radius and width cost the
    browser a style recalculation per ring and frame, which kept a phone's main thread busy on the overview (32 to 37
    frames a second, 56 without), an opacity animation hardly anything."""
    keep = ("cx", "cy", "r", "stroke", "transform", "pathLength", "stroke-dasharray", "stroke-dashoffset",
            "stroke-linecap")
    shape = {k: v for k, v in circle["config"].items() if k in keep}
    return animated(svg("circle", visible=visible, **shape, fill="none", **{"stroke-width": max_w}),
                    "a-halo-arc" if arc else "a-halo")


def at(angle):
    """Position on the star around the house; 0° points right, angles grow clockwise."""
    a = math.radians(angle)
    return round(HOME_XY[0] + SPOKE * math.cos(a), 1), round(HOME_XY[1] + SPOKE * math.sin(a), 1)


# A regular star of eight nodes, 45° apart and turned by 8°: the ventilation at the top, then clockwise heat pump, air
# conditioner, E-Car, appliances, battery, grid, and PV at the top left. Every node has one ring (ORBIT); the texts
# stand below the rings, the ventilation's and PV's beside them, where the line to the house leaves them free. The
# radius is as small as the texts allow: at 170 the closest calls (the air conditioner's second line to the E-Car's
# ring, the heat pump's spoke to its value) keep about 9 units, as the star with two rings each kept at 196; the
# viewBox keeps the margins that star had around its rings, badges and texts (measured in the browser).
VENT_XY, HP_XY, AC_XY, ECAR_XY, APPL_XY, BATT_XY, GRID_XY, PV_XY = (at(-90 + TURN + k * STEP) for k in range(8))
TEXT_GAP = 10  # between a ring and the texts beside it (user, 2026-10-04)
# the page each node opens as a popup: the device's page; house and appliances, which have none, a popup of their own
# (user, 2026-10-05: no small quick popups any more, heat pump, air conditioner and ventilation open their pages too)
NODE_POPUPS = [(*PV_XY, "photovoltaics"), (*GRID_XY, "power_meter"), (*HOME_XY, "flow_home"),
               (*BATT_XY, "energy_storage"), (*ECAR_XY, "e_car"), (*APPL_XY, "flow_appliances"),
               (*HP_XY, "heatpump"), (*AC_XY, "air_conditioning"), (*VENT_XY, "ventilation")]


def node_box(cx, cy, size=2 * ORBIT + 8):
    """A node's box over the drawing, in percent of the FLOW_W × FLOW_H viewBox, ring included."""
    return {"position": "absolute", "display": "block", "border-radius": "50%",
            "left": f"{(cx - size / 2) / FLOW_W * 100:.2f}%", "top": f"{(cy - size / 2) / FLOW_H * 100:.2f}%",
            "width": f"{size / FLOW_W * 100:.2f}%", "height": f"{size / FLOW_H * 100:.2f}%"}


def page_link(style, page):
    """Transparent link that opens the page named by page in a popup (a device page the large one)."""
    return comp("oh-link", {"action": "popup", "actionModal": f"page:{page}", "style": style})


def node_link(cx, cy, popup):
    """Transparent link over a node that opens the page named by popup in a popup."""
    return page_link(node_box(cx, cy), popup)


def spoke(node, color, power, inward, threshold=10):
    """Link between the house and a node, rim to rim; the dots run towards the house while `inward` holds."""
    (hx, hy), (nx, ny) = HOME_XY, node
    d = math.hypot(nx - hx, ny - hy)
    ux, uy = (nx - hx) / d, (ny - hy) / d
    return [flow_link(round(nx - 30 * ux, 1), round(ny - 30 * uy, 1), round(hx + 30 * ux, 1), round(hy + 30 * uy, 1),
                      color, power, inward, threshold)]


def below(node, value, *lines):
    """Value and today's energy in one or two small lines under a node."""
    # 4 units nearer the ring than before it grew thinner at rest (user, 2026-10-04)
    return [svg_text(node[0], node[1] + ORBIT + 24, value, 18, "700"),
            *[svg_text(node[0], node[1] + ORBIT + 40 + 15 * i, text, 12, opacity="0.7") for i, text in enumerate(lines)]]


def beside(node, value, line, side):
    """Value and one small line beside a node's ring, to its right (side 1) or left (side -1), the two lines' box
    centred on the node's middle (user, 2026-10-04)."""
    x, anchor = node[0] + side * (ORBIT + TEXT_GAP), "start" if side > 0 else "end"
    return [svg_text(x, node[1] + BESIDE_BASELINES[0], value, 18, "700", anchor=anchor),
            svg_text(x, node[1] + BESIDE_BASELINES[1], line, 12, anchor=anchor, opacity="0.7")]


BESIDE_BASELINES = (-1, 16)  # the value's and the small line's baselines from the node's middle (centred by getBBox)


def kwh(expr, suffix=" kWh heute", prefix=""):
    return f"='{prefix}' + {fixed(expr, 1)} + '{suffix}'"


def into_out_of(into, out_of):
    """Today's energy into the house and out of it as one line, each amount after its name, what came in first; into
    and out_of are (name, expression[, short name]). An amount that rounds to 0,0 is left out (user, 2026-12-22); with
    both amounts the short names stand, where the full ones ran into the next node."""
    known = [f"{one[1]} >= 0.05" for one in (into, out_of)]
    part = lambda k, one: (f"({known[k]} ? "
                           + (f"({known[1 - k]} ? '{one[2]} ' : '{one[0]} ')" if len(one) > 2 else f"'{one[0]} '")
                           + f" + {fixed(one[1], 1)} : '')")
    return f"=((a, b) => a || b ? a + (a && b ? ' · ' : '') + b + ' kWh' : '')({part(0, into)}, {part(1, out_of)})"


def flow_link_widget():
    """The widget every link of the energy flow is an instance of: a line from (x1, y1) to (x2, y2), and three dots
    that run along it while |power| exceeds threshold, towards (x2, y2) while forward holds, back otherwise, at four
    speeds. The dots run a dot radius past both ends, so they slide out from under one node's rim and back under the
    other's; the nodes are drawn after the links. The dots are spaced by their delays, a third of the way each."""
    x1, y1, x2, y2 = (f"Number(props.{k})" for k in ("x1", "y1", "x2", "y2"))
    length = f"Math.hypot({x2} - {x1}, {y2} - {y1})"
    a = [f"({x1} - ({x2} - {x1}) / {length} * 5).toFixed(1)", f"({y1} - ({y2} - {y1}) / {length} * 5).toFixed(1)"]
    b = [f"({x2} + ({x2} - {x1}) / {length} * 5).toFixed(1)", f"({y2} + ({y2} - {y1}) / {length} * 5).toFixed(1)"]
    p = "Math.abs(Number(props.power))"
    active = f"{p} > Number(props.threshold !== undefined ? props.threshold : 10)"
    dur = f"({p} < 300 ? 3.5 : {p} < 1000 ? 2.5 : {p} < 2500 ? 1.8 : 1.2)"
    # the dots run from a to b (a-run's custom properties), the other way while forward does not hold, a third of the
    # way apart by their delays
    ends = {"--ax": f"={a[0]} + 'px'", "--ay": f"={a[1]} + 'px'", "--bx": f"={b[0]} + 'px'", "--by": f"={b[1]} + 'px'",
            "animation-direction": "=props.forward ? 'normal' : 'reverse'"}
    dots = [animated(svg("circle", visible=f"={active}", r=4.5, fill="=props.color", cx=0, cy=0), "a-run", active,
                     **ends, **{"animation-duration": seconds(dur), "animation-delay": f"=(-{i} / 3 * {dur}) + 's'"})
            for i in range(3)]
    return svg("g", [svg("line", x1="=props.x1", y1="=props.y1", x2="=props.x2", y2="=props.y2", stroke="=props.color",
                         **{"stroke-width": 3, "stroke-linecap": "round", "opacity": f"={active} ? '0.45' : '0.15'"}),
                     *dots])


def flow_link(x1, y1, x2, y2, color, power, forward, threshold=10):
    """An instance of the link widget; power and forward are expressions, evaluated where the link stands."""
    return comp("widget:flow-link", {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "color": color, "power": f"={power}",
                                     "forward": f"={forward}", "threshold": threshold})


FLOW_KINDS = {  # kind: (builder of the drawing around (0, 0) from the power expression, what it shows)
    "pv": (lambda p: pv_node(0, 0, p), "PV: a tilted module under a sun, both brighter with the power, rays turning"),
    "grid": (lambda p: pylon_node(0, 0, f"={p} < 0 ? '#43a047' : '#e53935'", p),
             "grid: a pylon, red on import, green on export, dashes along its wires"),
    "home": (lambda p: home_node(0, 0, p), "home: a house whose windows glow and pulse with the consumption"),
    "heat-pump": (lambda p: heatpump_node(0, 0, "Number(props.frequency)"),
                  "heat pump: an outdoor unit whose fan turns while its compressor runs (frequency)"),
    "heat-pump-split": (lambda p: heatpump_split_node(0, 0, "Number(props.frequency)"),
                        "split heat pump: the outdoor unit as heat-pump, the indoor unit standing in front of it"),
    "air-conditioner": (lambda p: ac_node(0, 0, p), "air conditioner: an indoor unit whose air streams flow"),
    "e-car": (lambda p: ecar_node(0, 0, p, "(props.plugged === true || props.plugged === 'true')"),
              "E-Car: a car whose bolt fades in and out while it charges, its cable drawn while plugged in"),
    "battery": (lambda p: battery_node(0, 0, "Number(props.soc)"), "battery: filled to its state of charge"),
    "appliances": (lambda p: appliances_node(0, 0, p),
                   "appliances: an appliance with sparkles that breathe and twinkle while they run"),
    "ventilation": (lambda p: ventilation_node(0, 0, p),
                    "ventilation: a ventilation unit whose fan turns and whose air streams flow while it runs"),
    # devices outside the energy flow, drawn by plug cards (kind)
    "coffee-machine": (lambda p: coffee_node(0, 0, p),
                       "coffee machine: an espresso machine beside its grinder, its lamp lit while the boiler heats"),
    "refrigerator": (lambda p: fridge_node(0, 0, p),
                     "refrigerator: a fridge-freezer with three drawers, its snowflake bright while the compressor runs"),
    "media": (lambda p: media_node(0, 0, p), "media: a TV on its pedestal over a receiver, both lit while the TV is on"),
    "office": (lambda p: office_node(0, 0, p),
               "office: a laptop before a curved wide screen, both showing a desktop while they draw"),
    "terrace-light": (lambda p: pergola_node(0, 0, p),
                      "terrace light: a pergola seen from a corner, the lights along its front sides glowing while on"),
    "e-bike": (lambda p: ebike_node(0, 0, p), "E-Bike: a trekking bike whose battery fills up green while it charges"),
    "network-rack": (lambda p: rack_node(0, 0, p), "network rack: a rack with switch, router and power strip whose link lights flicker while it draws"),
}


def flow_node_widget():
    """The widget every node of the energy flow is an instance of: a device drawn in a ring of 30 around (x, y), its
    animations driven by power (the battery by soc, the heat pump's fan by frequency). kind: pv, grid, home, heat-pump,
    heat-pump-split, air-conditioner, e-car, battery, appliances or ventilation; for the plug cards of devices outside
    the flow also coffee-machine, refrigerator, media, office, terrace-light, e-bike and network-rack.
    The ring has an opaque disc in the card colour under its tint, so link dots slide under it."""
    power = "Number(props.power)"
    drawings = [svg("g", build(power), visible=f"=props.kind === '{kind}'") for kind, (build, _) in FLOW_KINDS.items()]
    return svg("g", drawings, transform="='translate(' + props.x + ' ' + props.y + ')'")


def flow_node(kind, xy, power=None, soc=None, frequency=None, plugged=None):
    cfg = {"kind": kind, "x": xy[0], "y": xy[1]}
    if plugged is not None:
        cfg["plugged"] = f"={plugged}"
    if power is not None:
        cfg["power"] = f"={power}"
    if soc is not None:
        cfg["soc"] = f"={soc}"
    if frequency is not None:
        cfg["frequency"] = f"={frequency}"
    return comp("widget:flow-node", cfg)


def hm(m):
    """Minutes as 1:30 h, or 45 min below an hour; MainUI's expressions know no String()."""
    return (f"({m} >= 60 ? Math.floor({m} / 60) + ':' + (Math.floor({m} % 60) < 10 ? '0' : '') + "
            f"Math.floor({m} % 60) + ' h' : Math.round({m}) + ' min')")


def h_mm(m):
    """Whole minutes as 1:05, or 0:25 below an hour, without a unit; MainUI's expressions know no String()."""
    return f"(Math.floor({m} / 60) + ':' + ('0' + Math.floor({m} % 60)).slice(-2))"


def glyph(x, y, name, size, fill):
    """A Material Icons glyph in an svg, by its ligature; name may be an expression."""
    return svg("text", x=x, y=y, content=name, fill=fill, **{
        "font-size": size, "text-anchor": "middle", "dominant-baseline": "central",
        "style": {"font-family": "'Material Icons'", "font-feature-settings": "'liga'"}})


def shown(component, visible):
    """The component, shown only while visible (an expression) holds."""
    component["config"]["visible"] = visible
    return component


BADGE_OFF = "#9e9e9e"  # an inactive badge, grey like an idle ring (user, 2026-10-03)


def ring_badge(x, y, name, color, on, r=12, text=False):
    """A small round badge on a node's ring, with a glyph (or with name as a short bold text, text set): filled in
    the colour while on, grey while off (outline and glyph grey on a faint grey), as colour means that something is
    at work; an opaque disc below keeps the ring it sits on from showing through."""
    fill = f"={on} ? '#ffffff' : '{BADGE_OFF}'"
    mark = (svg("text", x=x, y=y + 0.5, content=name, fill=fill, **{
                "font-size": round(r * 0.9, 1), "font-weight": "700", "text-anchor": "middle",
                "dominant-baseline": "central"}) if text else glyph(x, y + 0.5, name, round(r * 1.25), fill))
    return svg("g", [svg("circle", cx=x, cy=y, r=r, style={"fill": "var(--f7-card-bg-color, #fff)"}),
                     svg("circle", cx=x, cy=y, r=r, fill=f"={on} ? '{color}' : '{rgba(BADGE_OFF, 0.14)}'",
                         stroke=f"={on} ? '{color}' : '{BADGE_OFF}'", **{"stroke-width": 2}),
                     mark])


def power_badge(on, color):
    """A round on/off badge with the power symbol in a tile, as ring_badge() draws one on the star's ring: 20 px,
    filled in color with a white symbol while on (an expression without '='), grey while off (outline and symbol grey
    on a faint grey); color a CSS colour, e.g. var(--tile-color). In the switch tiles instead of An or Aus (user,
    2026-12-04)."""
    return div([comp("oh-icon", {"icon": "material:power_settings_new", "width": 14, "height": 14})],
               **{"width": "20px", "height": "20px", "flex": "0 0 auto", "box-sizing": "border-box",
                  "border-radius": "50%", "display": "flex", "align-items": "center", "justify-content": "center",
                  "border": f"={on} ? '1.5px solid {color}' : '1.5px solid {BADGE_OFF}'",
                  "background": f"={on} ? '{color}' : '{rgba(BADGE_OFF, 0.14)}'",
                  "color": f"={on} ? '#ffffff' : '{BADGE_OFF}'",
                  "transition": "background 0.2s ease, border-color 0.2s ease, color 0.2s ease"})


def active_ring(xy, color, active, arc):
    """What a working node shows on its ring: the whole ring pulsing strongly in its colour (a-full), swelling at
    its brightest; where an arc
    on the ring shows a value (arc, an expression: a timer, the battery's charge, a frequency, power or temperature),
    a soft pulse (a-soft) instead, the arc standing still over it, so the value reads and the rest of the ring shows
    that the node works. Nothing while it rests."""
    whole = f"=({active}) && !({arc})"
    ring_ = animated(svg("circle", visible=whole, cx=xy[0], cy=xy[1], r=RING_R, fill="none", stroke=color,
                         **{"stroke-width": RING_W}), "a-full")
    pulse = animated(svg("circle", visible=f"=({active}) && ({arc})", cx=xy[0], cy=xy[1], r=RING_R, fill="none",
                         stroke=color, **{"stroke-width": RING_W}), "a-soft")
    return svg("g", [ring_, halo(ring_, RING_MAX, whole), pulse])


def vent_level_badge(cx, cy):
    """The ventilation's level as a badge upper left on the ring of its node at (cx, cy), where its timer's arc ends."""
    x, y = round(cx - ON_RING, 1), round(cy - ON_RING, 1)
    return svg("g", [svg("circle", cx=x, cy=y, r=12, fill=VENT_TEAL),
                     svg("text", x=x, y=y, content="=items.esplyfterl_level.state", fill="#ffffff",
                         **{"font-size": 13, "font-weight": "700", "text-anchor": "middle",
                            "dominant-baseline": "central"})])


def flowing(power, threshold):
    """Whether power flows through a node: its amount above threshold."""
    return f"Math.abs({power}) > {threshold}"


def flow_orbit(xy, color, power, threshold, share=None, least=0):
    """A node's ring while power flows through it (above threshold): pulsing in its colour, softly where a share
    stands on it (share, an expression, above least)."""
    return active_ring(xy, color, flowing(power, threshold), f"({share}) > {least}" if share else "false")


def share_orbit(xy, share, color, least=0, active=None):
    """A share as an arc on a node's ring, from the top clockwise, full at 1 (share an expression; shown above least):
    a timer's time left, the battery's charge, the heat pump's frequency, power or tank temperature; while `active`
    (the node works) pulsing in step with the ring beside it (a-arc). An underlay in the card colour hides the grey
    ring and the running dots under the arc, so they run on only where it leaves the ring free; it is a little wider
    and longer than the arc, so no dot peeps out at its edges. The circles' length counts as 100 (pathLength), so the
    share holds on the arc at its widest (halo()) as well."""
    dash = f"=(Math.min(1, {share}) * 100).toFixed(2) + ' 100'"
    arc = {"cx": xy[0], "cy": xy[1], "r": RING_R, "fill": "none", "transform": f"rotate(-90 {xy[0]} {xy[1]})",
           "stroke-linecap": "round", "stroke-dasharray": dash, "pathLength": 100}
    line = svg("circle", stroke=color, **arc, **{"stroke-width": RING_W, "opacity": "0.9"})
    if active:
        animated(line, "a-arc", active)
    return svg("g", [svg("circle", style={"stroke": "var(--f7-card-bg-color, #fff)"}, **arc,
                         **{"stroke-width": RING_W + 2}),
                     line, *([halo(line, RING_MAX, f"={active}", arc=True)] if active else [])],
               visible=f"={share} > {least}")


M_AC, M_VENT = num("air_conditioning_timer"), num("ventilation_timer")


def timer_full(item, high):
    """The minutes a full timer ring stands for: what the timer was last set to, by hand or by its automatic start
    (<item>_set, kept by the rule timer_set_value), high until it has been set once; never less than the time left."""
    return f"Math.max({num(item)}, {num(item + '_set')} || {high})"
VENT_POWER = num("ventilation_power")
# a badge's offset at 45°: a little outside its node's ring, where the second ring was, so it covers no drawing
ON_RING = round((ORBIT + 8) / math.sqrt(2), 1)


def timer_line(m, color, otherwise):
    """A node's second line: the time left while its timer runs, in the device's colour, otherwise as it was."""
    return {"content": f"={m} > 0 ? 'Timer ' + {hm(m)} : ({otherwise[1:]})", "fill": f"={m} > 0 ? '{color}' : 'currentColor'",
            "opacity": f"={m} > 0 ? '1' : '0.7'"}


def hp_mode_badges(cx, cy, heaters=None, running=None):
    """The heat pump's badge, upper right on the ring of its node at (cx, cy): defrosting, else what its valve serves,
    a flame for space heating, a shower for hot water; filled while `running`, by default while it draws more than
    HP_ON watts. While only its heaters run (`heaters`, by default the backup heater or the tank's booster heater),
    the compressor standing, a bolt in the backup heater's red instead; while only its circulation pump runs, neither
    compressor nor heaters, the water's flow as the wall unit's badge in the heat pump card shows it, filled (user,
    2026-10-13)."""
    defrost = f"items.{HPX['defrost']}.state === 'ON'"
    operation = f"={defrost} ? 'ac_unit' : {DHW_MODE} ? 'shower' : 'local_fire_department'"
    heaters_on = f"({heaters or f'{BUH_ON} || {BSH_ON}'})"
    heaters_only = f"({heaters_on} && !({COMPRESSOR}))"
    circulating = f"({PUMP_ON} && !{heaters_on} && !({COMPRESSOR}))"
    xy = round(cx + ON_RING, 1), round(cy - ON_RING, 1)
    mode = ring_badge(*xy, operation, HP_ORANGE, running or HP_RUNNING)
    mode["config"]["visible"] = f"=!{heaters_only} && !{circulating}"
    heater = ring_badge(*xy, "electric_bolt", HEATER_RED, "true")
    heater["config"]["visible"] = f"={heaters_only}"
    flow = ring_badge(*xy, "water", HP_ORANGE, "true")
    flow["config"]["visible"] = f"={circulating}"
    return [mode, heater, flow]


# what each consumer draws of the house's power now (user, 2026-10-05, proposals B and D): its share in a pill in the
# middle of its line to the house, filled in its colour while it works (at its line's threshold), grey at rest; and
# the house's ring as a pie of its power
def consumers():
    """The consumers clockwise from the top: node, power, threshold, colour (some colours are defined further down)."""
    return [(VENT_XY, VENT_POWER, 5, VENT_TEAL), (HP_XY, num(HP), HP_FLOW, HP_ORANGE), (AC_XY, AC_FLOW, AC_ON, AC_BLUE),
            (ECAR_XY, num(ECAR), ECAR_ON, ECAR_COLOR), (APPL_XY, APPL_POWER, APPL_ON, APPL_COLOR)]


def house_share(power):
    """A consumer's share of the house's power now, in per cent (0 to 100)."""
    return f"Math.min(100, Math.max(0, {power}) / Math.max(1, {num(HOME)}) * 100)"


def share_text(power, share=house_share):
    """A consumer's share of the house's power now as text in whole per cent, '<1 %' for a trace (the star's pills,
    the strip's brackets); share: another share of a power, in per cent."""
    return f"((v) => v > 0 && v < 1 ? '<1 %' : Math.round(v) + ' %')({share(power)})"


# what PV, the grid and the battery deliver now, together: the import while power is drawn, the discharge likewise
SUPPLY_NOW = "(" + " + ".join(f"Math.max(0, {num(i)})" for i in (PV, GRID, BATT)) + ")"


def supply_share(power):
    """PV's, the grid's or the battery's share of what all three deliver now (SUPPLY_NOW), in per cent (user,
    2026-12-23): while it delivers, how much of it comes from there; of a feed-in or a charge, how much of it goes
    there, the rest being the house's."""
    return f"Math.min(100, Math.abs({power}) / Math.max(1, {SUPPLY_NOW}) * 100)"


def sources():
    """The star's other three nodes, as consumers() with the ink of their pills and how much nearer to the house these
    stand: PV's amber and the battery's green are too light for white; the battery's keeps clear of the grid's second
    line. The grid's colour is its direction's."""
    return [(PV_XY, num(PV), 10, "#ffb300", SHARE_INK, 0), (GRID_XY, num(GRID), 10, GRID_COLOR, "#ffffff", 0),
            (BATT_XY, num(BATT), 10, "#7cb342", SHARE_INK, 8)]


def share_pill(node, power, threshold, color, ink="#ffffff", nearer=0, share=house_share):
    """The consumer's share in a pill in the middle of its line to the house, on an opaque face that the line's dots
    run under: filled in its colour (an expression with '=') with its text in ink while it works, grey tinted at rest;
    '<1 %' for a trace. With supply_share PV's, the grid's or the battery's; nearer: units from the line's middle
    towards the house."""
    (hx, hy), (nx, ny) = HOME_XY, node
    d = math.hypot(nx - hx, ny - hy)
    r = d / 2 - nearer  # from halfway between the two rims, 30 units from each end
    cx, cy = round(hx + r * (nx - hx) / d, 1), round(hy + r * (ny - hy) / d, 1)
    on = flowing(power, threshold)
    w, h = 40, 18
    box = {"x": round(cx - w / 2, 1), "y": round(cy - h / 2, 1), "width": w, "height": h, "rx": SVG_PILL_RX[h]}
    text = f"={share_text(power, share)}"
    fill = f"({color[1:]})" if color.startswith("=") else f"'{color}'"
    return svg("g", [svg("rect", **box, style={"fill": "var(--f7-card-bg-color, #fff)"}),
                     svg("rect", **box, fill=f"={on} ? {fill} : 'rgba(158, 158, 158, 0.18)'",
                         stroke=f"={on} ? {fill} : '{BADGE_OFF}'", **{"stroke-width": 1}),
                     svg("text", x=cx, y=round(cy + 4, 1), content=text, fill=f"={on} ? '{ink}' : '{BADGE_OFF}'",
                         **{"font-size": 11, "font-weight": "700", "text-anchor": "middle"})])


def house_pie(xy=HOME_XY, r=RING_R, w=RING_W, max_w=RING_MAX, underlay=True):
    """The house's ring around xy (r and w at rest, max_w at its widest) as a pie of its power, pulsing as the
    battery's ring does beside its charge (user, 2026-10-05): each consumer's share as an arc in its colour, clockwise
    from the top in the order of the nodes, clamped so they never add up beyond the ring, opaque, drawn while it has a
    length (a share of 0 would swell for nothing),
    swelling while the house draws power as the battery's arc does (only in size); the rest, which no known consumer
    draws, is the ring itself, pulsing grey only in its opacity, as the battery's ring beside its arc (a-soft). An
    underlay in the card colour under the arcs hides that pulse, the grey ring and the dots running in under them. Where
    two arcs meet they join straight; the band of them ends round at both sides, as the battery's arc does (user,
    2026-10-05), by a dot of the band's width in the colour of its first and of its last arc. The arcs' length counts as
    100 (pathLength), so the shares hold while they swell. Without underlay where nothing runs in under it (a tile,
    whose face is not the card colour)."""
    (hx, hy), working = xy, flowing(num(HOME), 10)
    parts, before = [], "0"
    for _, power, _, color in consumers():
        own = f"Math.max(0, Math.min({house_share(power)}, 100 - ({before})))"
        parts.append((before, own, color))
        before = f"({before} + {own})"
    ring_ = {"cx": hx, "cy": hy, "r": r, "fill": "none"}
    arc = {**ring_, "pathLength": 100, "transform": f"rotate(-90 {hx} {hy})"}
    rest = animated(svg("circle", visible=f"={working}", stroke=BADGE_OFF, **ring_, **{"stroke-width": w}), "a-soft")
    known = f"({before}) > 0.05"
    under = [svg("circle", style={"stroke": "var(--f7-card-bg-color, #fff)"}, visible=f"={known}", **arc,
                 **{"stroke-width": w + 2, "stroke-linecap": "round",
                    "stroke-dasharray": f"=({before}).toFixed(2) + ' 100'"})] if underlay else []
    arcs = []
    for start, own, color in parts:
        one = svg("circle", visible=f"=({own}) > 0.05", stroke=color, **arc,
                  **{"stroke-width": w, "stroke-dasharray": f"=({own}).toFixed(2) + ' 100'",
                     "stroke-dashoffset": f"=(-({start})).toFixed(2)"})
        arcs += [one, halo(one, max_w, f"=({working}) && ({own}) > 0.05", arc=True)]

    def end(at, order):
        """A round end of the band at the share at, in the colour of the first arc in order that has a length."""
        color = "=" + " : ".join(f"({own}) > 0.05 ? '{c}'" for _, own, c in order) + f" : '{order[-1][2]}'"
        dot = svg("circle", visible=f"={known}", stroke=color, **arc,
                  **{"stroke-width": w, "stroke-linecap": "round", "stroke-dasharray": "0.001 100",
                     "stroke-dashoffset": at})
        return [dot, halo(dot, max_w, f"=({working}) && {known}", arc=True)]
    return [rest, *under, *arcs, *end("0", parts), *end(f"=(-({before})).toFixed(2)", parts[::-1])]


def energy_flow():
    """The energy flow's card content: the star of eight nodes with their rings, timers, badges and links, under it
    the house's figures and the strip of the other consumers (others_strip()); the switches have a card of their own
    below it (switches-card)."""
    ac_texts = below(AC_XY, f"={power_fmt(AC_NET)}", kwh(num("air_conditioning_unit_energy_today")))
    ac_texts[1]["config"].update(timer_line(M_AC, AC_BLUE, ac_texts[1]["config"]["content"]))
    # its energy today as the other nodes' second line; the level stands in its badge (user, 2026-10-06)
    vent_texts = beside(VENT_XY, f"={power_fmt(VENT_POWER)}",
                        kwh(num("ventilation_energy_today")), 1)
    vent_texts[1]["config"].update(timer_line(M_VENT, VENT_TEAL, vent_texts[1]["config"]["content"]))
    nodes = [VENT_XY, HP_XY, AC_XY, ECAR_XY, APPL_XY, BATT_XY, GRID_XY, PV_XY, HOME_XY]
    drawing = svg("svg", [
        # connections first, so the nodes sit on top of the line ends
        *spoke(PV_XY, "#ffb300", num(PV), "true"),
        *spoke(GRID_XY, GRID_COLOR, num(GRID), f"{num(GRID)} > 0"),
        *spoke(HP_XY, "#fb8c00", num(HP), "false", threshold=HP_FLOW),
        *spoke(AC_XY, "#29b6f6", AC_FLOW, "false", threshold=AC_ON),
        *spoke(ECAR_XY, ECAR_COLOR, num(ECAR), "false", threshold=ECAR_ON),
        *spoke(APPL_XY, APPL_COLOR, APPL_POWER, "false", threshold=APPL_ON),
        *spoke(BATT_XY, "#7cb342", num(BATT), f"{num(BATT)} > 0"),
        *spoke(VENT_XY, VENT_TEAL, VENT_POWER, "false", threshold=5),
        # every circle's grey ring; while power flows it pulses in the node's colour, softly where an arc stands on
        # it: a running timer's time left on the air conditioner's and the ventilation's ring, the battery's charge
        # on its own, the tank's charge on the heat pump's, filling towards its expected end
        *[track(x, y) for x, y in nodes],
        flow_orbit(PV_XY, "#ffb300", num(PV), 10),
        flow_orbit(GRID_XY, GRID_COLOR, num(GRID), 10),
        flow_orbit(BATT_XY, "#7cb342", num(BATT), 10, share=f"{num(SOC)} / 100"),
        flow_orbit(HP_XY, HP_ORANGE, num(HP), HP_FLOW, share=DHW_PROGRESS),
        flow_orbit(ECAR_XY, ECAR_COLOR, num(ECAR), ECAR_ON),
        flow_orbit(APPL_XY, APPL_COLOR, APPL_POWER, APPL_ON),
        *house_pie(),
        flow_orbit(AC_XY, AC_BLUE, AC_FLOW, AC_ON,
                   share=f"{M_AC} / {timer_full('air_conditioning_timer', 720)}"),
        flow_orbit(VENT_XY, VENT_TEAL, VENT_POWER, 5,
                   share=f"{M_VENT} / {timer_full('ventilation_timer', 360)}"),
        share_orbit(AC_XY, f"{M_AC} / {timer_full('air_conditioning_timer', 720)}", AC_BLUE,
                    active=flowing(AC_FLOW, AC_ON)),
        share_orbit(VENT_XY, f"{M_VENT} / {timer_full('ventilation_timer', 360)}", VENT_TEAL,
                    active=flowing(VENT_POWER, 5)),
        share_orbit(BATT_XY, f"{num(SOC)} / 100", "#7cb342", active=flowing(num(BATT), 10)),
        share_orbit(HP_XY, DHW_PROGRESS, HP_ORANGE, active=flowing(num(HP), HP_FLOW)),
        *[share_pill(*c) for c in consumers()],
        *[share_pill(*c, share=supply_share) for c in sources()],
        flow_node("pv", PV_XY, num(PV)),
        flow_node("grid", GRID_XY, num(GRID)),
        flow_node("home", HOME_XY, num(HOME)),
        flow_node("heat-pump-split", HP_XY, num(HP), frequency=num(HPX["hz"])),
        flow_node("air-conditioner", AC_XY, AC_FLOW),
        flow_node("e-car", ECAR_XY, num(ECAR), plugged=ecar_plugged(num(ECAR))),
        flow_node("appliances", APPL_XY, APPL_POWER),
        flow_node("battery", BATT_XY, soc=num(SOC)),
        flow_node("ventilation", VENT_XY, VENT_POWER),
        # badges on the rings: the heat pump's operation upper right; on/off and the level upper left, where a timer's
        # arc ends
        *hp_mode_badges(*HP_XY),
        # the air conditioner's mode (user, 2026-10-04: instead of the power symbol), filled while it is on
        ring_badge(round(AC_XY[0] - ON_RING, 1), round(AC_XY[1] - ON_RING, 1), AC_MODE_ICON, AC_BLUE, AC_ON_STATE),
        vent_level_badge(*VENT_XY),
        *beside(PV_XY, f"={kw(PV)}", f"={disp('photovoltaics_generation_day')} + ' heute'", -1),
        *vent_texts,
        *below(GRID_XY, f"={signed_kw}", into_out_of(("Bezug", num("huawei_inverter_power_meter_ec_day")),
                                                   ("Einspeisung", num("huawei_inverter_power_meter_ep_day"),
                                                    "Einsp."))),
        # the heat pump's texts 5 units right of its middle, so its spoke, coming in from the lower left, clears them
        *below((HP_XY[0] + 5, HP_XY[1]), f"={kw(HP)}", kwh(num("espaltherma_energy_today"))),
        *ac_texts,
        *below(ECAR_XY, f"={kw(ECAR)}", kwh(num("e_car_energy_today"))),
        *below(APPL_XY, f"={power_fmt(APPL_POWER)}", kwh(APPL_DAY)),
        *below(BATT_XY, f"={power_fmt(num(BATT))}",  # negative while charging
               into_out_of(("Entladen", num("huawei_inverter_energy_storage_day_discharge"), "Entl."),
                           ("Geladen", num("huawei_inverter_energy_storage_day_charge"), "Gel."))),
    ], viewBox=f"0 0 {FLOW_W} {FLOW_H}", width="100%", style={"display": "block", "overflow": "visible"})
    links = [node_link(cx, cy, popup) for cx, cy, popup in NODE_POPUPS]
    inner = div([drawing, *links],
                # at its own size, one unit a pixel, so its texts keep the UI's sizes on a wide screen and its circles
                # never shrink outside a phone (user, 2026-10-05); centred, reaching into the card's padding where the
                # card is narrower; on a phone as wide as the card allows
                **{"position": "relative", "max-width": f"{FLOW_W}px",
                   "width": f"={NARROW} ? '100%' : '{FLOW_W}px'",
                   "margin": f"={NARROW} ? '0 auto' : '0 calc((100% - {FLOW_W}px) / 2)'"})
    star = div([inner],
               # it centres itself in the height the row leaves, the cards below stay at the card's bottom
               **{"padding": f"={NARROW} ? '4px' : '12px'", "flex": "1 1 auto", "display": "flex",
                  "flex-direction": "column", "justify-content": "center"})
    # the house first among the other consumers' tiles (others_strip())
    return [star, others_strip()]


# the consumers outside the star that no card under it shows (user, 2026-11-08, proposal C; the switches' devices stand
# in the switches card below it): a strip under the star with what the house's ring leaves grey, these consumers as
# tiles like the house's sorted by their power (user, 2026-11-09: circles as large as the house's; 2026-12-01: all tiles
# equally wide, in columns that fill the row, as wide as their content before), lit in the consumption card's colour
# while they draw more than their standby, and what no meter counts last; a tap on a tile opens its device's page as a
# popup, as a node's does (user, 2026-11-08); its circle the device's node as the star draws its nodes (user,
# 2026-11-09); beside each power its share of the house's power now in a pill, the head's too (user, 2026-12-02);
# consumption card group, the tile's name, its node's kind (flow_node()), the standby in W, the device's page
STRIP_CONSUMERS = [("Netzwerk", "Netzwerk", "network-rack", 5, "network"),
                   ("Kühlschrank", "Kühlschrank", "refrigerator", 20, "refrigerator"),
                   ("Wohnzimmer Medien", "Medien", "media", 25, "living_room_entertainment")]
# the consumption card's groups that are nodes of the star
STAR_GROUPS = {"Wärmepumpe", "E-Auto", "Klimaanlage", "Lüftung", "Wäsche & Geschirr"}
OTHERS_REST_C = "#bdbdbd"


def power_text(expr):
    """A power as text, as the star writes its nodes' (power_fmt()), never below 0."""
    return power_fmt(f"Math.max(0, {expr})")


TILE_NODE = 54  # px, a node of the star in a tile under it (the star draws one about 68 px wide)
# px, the narrowest column of the strip's tiles: two fit a 412-px phone (352 px), the widest content (a power with
# its share's pill, about 99 px beside the node, user 2026-12-02; 168 before) overflows at most into the tile's padding
STRIP_TILE_MIN = 170


def tile_node(parts):
    """A node drawn as the star draws it, around (0, 0) with its ring at ORBIT, small in a tile."""
    box = ORBIT + RING_MAX / 2 + 1.75  # the ring's widest edge and a little room, as device_icon()'s
    return svg("svg", parts, viewBox=f"{-box:g} {-box:g} {2 * box:g} {2 * box:g}", width=TILE_NODE, height=TILE_NODE,
               style={"display": "block", "flex": "0 0 auto", "overflow": "visible"})


def strip_tile(node, lines, link=None, order=None):
    """A small card of the house or another consumer under the star (and of an appliance in the overview's appliances
    card, appliance_small_tile()): its node, beside it its lines of text; as wide
    as a column of others_strip()'s grid, so all tiles are equally wide (user, 2026-12-01; as wide as their content
    before). link: an oh-link over the whole card."""
    texts = div(lines, **{"display": "flex", "flex-direction": "column", "gap": "1px", "min-width": "0"})
    # node and text 8 px apart in 8 px of padding (10 px each before), so a power with a share of two digits fits
    # the narrowest column (user, 2026-12-02)
    return div([node, texts, *([link] if link else [])],
               **{"position": "relative", "display": "flex", "align-items": "center", "gap": "8px",
                  "padding": "8px", "border-radius": "12px", "background": TILE_BG, "min-width": "0",
                  **({"order": order} if order else {})})


SHARE_INK = "#212121"  # a filled share pill's text: white would not read on the strip's pastel colours


def with_share(value, power, color=None, threshold=None, gap="8px"):
    """A power's label and beside it the consumer's share of the house's power now in a pill as on the star's lines
    (share_pill(); user, 2026-12-02, in brackets before the same day): filled in color with dark text while it draws
    more than threshold, grey tinted at rest; always at rest without color. gap apart (user, 2026-12-02: 4 px, then
    6 px, then a touch more) and raised 1 px: centred on its box, it stood about 0.7 px below the middle of the
    power's digits, which the space a line keeps for descenders pushes up (user: "vertikal mittig zum Text")."""
    share = share_badge(f"={share_text(power)}", flowing(power, threshold) if color else None, color)
    return div([value, share], **{"display": "flex", "align-items": "center", "gap": gap, "white-space": "nowrap"})


def share_badge(text, on=None, fill=None, visible=None, **style):
    """The pill of a share beside a power (with_share(), switch_tile_widget()): text 10 px bold; filled in fill with
    dark text while on (an expression), grey tinted with grey text at rest; always at rest without on. Raised 1 px,
    so it stands in the middle of the power's digits; style: more CSS after its own."""
    pick = (lambda lit, rest: f"={on} ? '{lit}' : '{rest}'") if on else (lambda lit, rest: rest)
    return label(text, visible,
                 **{"font-size": "10px", "font-weight": "700", "line-height": "14px", "padding": "0 4px",
                    "border-radius": PILL_R, "white-space": "nowrap", "position": "relative", "top": "-1px",
                    "border": pick(f"1px solid {fill}", f"1px solid {BADGE_OFF}"),
                    "background": pick(fill, "rgba(158, 158, 158, 0.18)"), "color": pick(SHARE_INK, BADGE_OFF),
                    **style})


# a small tile's name on top and the plain lines under it (strip_lines(), appliance_small_tile()); user, 2026-12-04:
# the name bold, the power under it as the line under that (the power in 13 px bold on top, the name in 11 px at 70 %
# under it before); the name stays 11 px: in 13 px Waschmaschine 1 would stand 21 px over a tile of 172 px
TILE_NAME = {"font-size": "11px", "font-weight": "700", "white-space": "nowrap"}
TILE_TEXT = {"font-size": "11px", "opacity": "0.5", "white-space": "nowrap"}


def strip_lines(power, name, energy, share=True, color=None, threshold=None):
    """A tile's lines: its name in bold (TILE_NAME), under it its power with its share of the house's power in a
    pill (with_share(); not for the house itself, share False) and today's energy in plain text (TILE_TEXT)."""
    value = label(f"={power_text(power)}", **TILE_TEXT)
    return [label(name, **TILE_NAME), with_share(value, power, color, threshold) if share else value,
            label(kwh(energy), **TILE_TEXT)]


def others_tile(name, kind, power, energy, color, standby, page=None):
    """A tile of the strip as the house's beside it: the device's node as the star draws a consumer's (its grey ring
    pulsing in color while it draws more than standby, the device's drawing inside); beside it the name, the power
    with its share of the house's power and today's energy. Tiles of more power stand first (CSS order). kind None:
    what no meter counts, a question mark in the node, never pulsing, always last. With page, a tap anywhere on it
    opens that page as a popup."""
    if kind:
        node = [track(0, 0), flow_orbit((0, 0), color, power, standby), flow_node(kind, (0, 0), power)]
    else:
        node = [track(0, 0), *glyph_parts("help_outline", BADGE_OFF)]
    link = page_link({"position": "absolute", "inset": "0", "display": "block", "border-radius": "12px"}, page) \
        if page else None
    lines = strip_lines(power, name, energy, color=color if kind else None, threshold=standby)
    return strip_tile(tile_node(node), lines, link, f"=-Math.round(Math.max(0, {power}))" if kind else "1")


def others_strip():
    """The strip under the star: the house's power less the star's consumers (the air conditioner by its node's value,
    its standby too, which the star's pie counts only while it is on) over tiles in equal columns (user, 2026-11-10;
    equally wide since 2026-12-01): the house first, then STRIP_CONSUMERS and what no meter counts (the house less
    the star and every metered group outside it)."""
    groups = {name: (items_, color) for name, items_, color in PEAK_GROUPS}
    star = " + ".join(f"Math.max(0, {AC_NET if xy == AC_XY else power})" for xy, power, _, _ in consumers())
    metered = " + ".join(f"Math.max(0, {num(i)})" for name, (items_, _) in groups.items() if name not in STAR_GROUPS
                         for i in items_)
    beyond = f"Math.max(0, {num(HOME)} - ({star}))"
    rest = f"Math.max(0, {num(HOME)} - ({star}) - ({metered}))"
    head = div([label("Weitere Verbraucher", **{"opacity": "0.7"}),
                with_share(label(f"={power_text(beyond)}", **{"font-weight": "700"}), beyond, gap="10px")],
               **{"display": "flex", "gap": "6px", "font-size": "12px", "margin-bottom": "6px"})
    energy = {name: value for name, value, _ in values}  # today's energy of the consumption card's groups
    tiles = [house_tiles()]
    tiles += [others_tile(name, kind, "(" + " + ".join(num(i) for i in groups[group][0]) + ")", energy[group],
                          groups[group][1], standby, page) for group, name, kind, standby, page in STRIP_CONSUMERS]
    tiles.append(others_tile("Nicht gemessen", None, rest, energy["Nicht gemessen"], OTHERS_REST_C, None))
    # as many equal columns as fit, filling the row (user, 2026-12-01: all tiles equally wide; CSS order sorts them)
    grid = {"display": "grid", "grid-template-columns": f"repeat(auto-fill, minmax({STRIP_TILE_MIN}px, 1fr))",
            "gap": "8px"}
    return div([head, div(tiles, **grid)], **{"padding": "12px 16px 14px"})



def flow_tile(child, popup, **extra):
    """A small card that opens its popup with a tap anywhere on it: today's self-consumption and self-sufficiency on
    top of the consumption card."""
    link = comp("oh-link", {"action": "popup", "actionModal": f"page:{popup}",
                            "style": {"position": "absolute", "inset": "0", "display": "block",
                                      "border-radius": "12px"}})
    return div([div([child], **{"position": "relative", "min-width": "0", "flex": "1 1 auto"}), link],
               **{"position": "relative", "overflow": "hidden", "padding": "8px 10px", "border-radius": "12px",
                  "background": TILE_BG, "min-width": "0", "display": "flex", "align-items": "center", **extra})


def tile_ring_svg(parts):
    return svg("svg", parts, viewBox="0 0 150 50", width="100%",
               style={"display": "block", "overflow": "visible", "max-width": "170px"})


def house_tiles():
    """The house's power and energy today as a small card under the star, the first of the strip's tiles and as wide
    as theirs (user, 2026-12-01; as its content before), opening its popup with a tap anywhere on it; today's
    self-consumption and self-sufficiency stand on top of the consumption card (self_share_tiles(); user,
    2026-11-08)."""
    # the house's node as the star draws it (user, 2026-11-09): its ring the pie of what the consumers draw; beside it
    # its power, name and today's energy, without today against yesterday (user, 2026-11-10: so it flows with the
    # other consumers' tiles; Verbrauch heute has it)
    node = tile_node([track(0, 0), *house_pie((0, 0), underlay=False), flow_node("home", (0, 0), num(HOME))])
    link = comp("oh-link", {"action": "popup", "actionModal": "page:flow_home",
                            "style": {"position": "absolute", "inset": "0", "display": "block",
                                      "border-radius": "12px"}})
    return strip_tile(node, strip_lines(num(HOME), "Haus", num("home_ec_day"), share=False), link, "-1000000")


def self_share_tiles():
    """Today's self-consumption and self-sufficiency as two small cards side by side, each with its ring, its share
    and today's against yesterday's whole day, opening its popup with a tap anywhere on it."""
    share = lambda ring, pill: tile_ring_svg([*share_ring(24, 25, *ring, lift=10), pill])
    return div([flow_tile(share(SELF_CONSUMPTION, svg_pill(56, 34, *points_change("photovoltaics_own_ec_day",
                                                                                   "photovoltaics_generation_day"))),
                          "flow_self_consumption"),
                flow_tile(share(SELF_SUFFICIENCY, svg_pill(56, 34, *points_change(
                    "home_ec_day", "home_ec_day", minus="huawei_inverter_power_meter_ec_day"))),
                          "flow_self_sufficiency")],
               **{"display": "grid", "gap": "8px", "grid-template-columns": "repeat(2, minmax(0, 1fr))"})


# ---------------------------------------------------------------- 2a. weather, a slim bar at the top

# the rule weather_forecast fills these from Open-Meteo every 30 minutes, with GeoSphere's AROME Austria model: the
# present weather as a WMO code with day or night, today's and the next two days' minimum and maximum, and for the
# weather page the next 61 hours and five days as JSON; the rule weather_warnings fills the warning items from GeoSphere
# Austria every 15 minutes. The bar takes the present temperature from the heat pump's sensor, as the temperatures
# card does
WX_NOW, WX_DAY = "weather_symbol", "weather_is_day"
WX_HOURLY, WX_DAILY = "weather_hourly", "weather_daily"
WX_LEVEL, WX_WARNINGS = "weather_warning_level", "weather_warning_list"
WX_WARNING_TEXT = "weather_warning_text"
WX_DAYS = 3
WX_WEEKDAYS = "['So', 'Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa']"
# the warning levels 0 to 3: none, yellow, orange, red, in GeoSphere's colours as Material shades
WX_LEVEL_COLORS = "['#9e9e9e', '#fdd835', '#fb8c00', '#e53935']"


def wx_item(day, key):
    return f"weather_day{day}_{key}"


def wx_json(item):
    """A String item holding a JSON list, parsed; an empty list while it holds none (NULL after a restart)."""
    return f"(('' + items.{item}.state).startsWith('[') ? JSON.parse(items.{item}.state) : [])"


WX_SYMBOLS = [("clear", "wolkenlos"), ("fair", "heiter"), ("partly", "wolkig"), ("mostly", "stark bewölkt"),
              ("overcast", "bedeckt"), ("veil", "Schleierwolken"), ("fog", "Nebel"), ("rain", "Regen"),
              ("snow", "Schnee"), ("thunder", "Gewitter"), ("rain_sun", "Regenschauer"),
              ("snow_sun", "Schneeschauer"), ("thunder_sun", "Gewitterschauer")]



WX_CLOUD = "M14,38 H34 A6,6 0 0,0 35.5,26.2 A9,9 0 0,0 18.6,24.4 A7,7 0 0,0 14,38 Z"
# a crescent: a circle of 10 around (24, 24) less one of 8.5 around (29.5, 18.5)
WX_MOON = "M22.19,14.17 A10,10 0 1,0 33.83,25.81 A8.5,8.5 0 1,1 22.19,14.17 Z"


def wx_sun():
    rays = [svg("line", x1=round(24 + 10.5 * math.cos(math.radians(k * 45)), 2),
                y1=round(24 + 10.5 * math.sin(math.radians(k * 45)), 2),
                x2=round(24 + 14.5 * math.cos(math.radians(k * 45)), 2),
                y2=round(24 + 14.5 * math.sin(math.radians(k * 45)), 2), **stroke(2.2, "#ffb300"))
            for k in range(8)]
    return [spinning(rays, 24, 24, 14.5, "24s", "true"), svg("circle", cx=24, cy=24, r=7, fill="#ffb300")]


def wx_cloud(x, y, scale=1.0, fill="#cfd8dc", line="#90a4ae"):
    """The cloud, scaled about (27, 31) and moved so that point lands on (x, y); (27, 29) is where it stands alone."""
    return svg("path", d=WX_CLOUD, transform=f"translate({x} {y}) scale({scale}) translate(-27 -31)",
               **stroke(1.6, line, fill=fill, **{"stroke-linejoin": "round"}))


def wx_layers():
    """The weather drawing's layers in a box of 48, back to front, each with the symbols it belongs to and when: only
    by day (False), only by night (True) or both (None). The sky in five levels, the sun (moon) giving way to the cloud
    from fair to mostly, a darker second cloud behind from mostly on; veil as the sun behind three thin streaks; fog,
    rain, snow and thunder under a raised cloud, the showers with the sun (moon) peeking out at its top left."""
    back = {"fill": "#b0bec5", "line": "#78909c"}
    # a drop falls a dash's length (3) down its line and fades, the three a third of a fall apart
    drops = [animated(svg("line", x1=x, y1=36, x2=round(x - 0.95, 2), y2=round(36 + 2.85, 2),
                          **stroke(2.2, "#42a5f5")), "a-drop", **{"animation-delay": f"{-0.3 * i:.1f}s"})
             for i, x in enumerate((18, 25, 32))]
    # white flakes with a thin outline, so they stay visible on a white card
    flakes = [animated(svg("circle", cx=x, cy=y, r=2.6, fill="#ffffff", **{"stroke": "#90a4ae", "stroke-width": 1}),
                       "a-wobble", **{"animation-duration": f"{2 + i * 0.4:.1f}s"})
              for i, (x, y) in enumerate(((18, 38.5), (25.5, 42), (33, 38.5)))]
    bolt = animated(svg("polygon", points="26,31 20,40 24.5,40 22,47 30,37 25.5,37 28,31", fill="#ffca28",
                        **{"stroke": "#f9a825", "stroke-width": 0.8, "stroke-linejoin": "round"}), "a-bolt")
    fog = [svg("line", x1=a, y1=y, x2=b, y2=y, **stroke(2.2, "#90a4ae")) for a, b, y in ((12, 36, 37), (15, 33, 42))]
    streaks = [svg("line", x1=a, y1=y, x2=b, y2=y, opacity=0.95, **stroke(2, "#b0bec5"))
               for a, b, y in ((8, 30, 27), (16, 40, 32), (10, 32, 37))]
    layers = []

    def add(symbols, parts, night=None):
        layers.append((tuple(symbols.split()), night, svg("g", parts)))

    def lum(symbols, day_at, night_at):
        """The sun by day and the moon by night, each at (x, y, scale)."""
        at = lambda x, y, k: f"translate({x} {y}) scale({k}) translate(-24 -24)"
        add(symbols, [svg("g", wx_sun(), transform=at(*day_at))], False)
        add(symbols, [svg("path", d=WX_MOON, fill="#9fa8da", transform=at(*night_at))], True)
    lum("clear", (24, 24, 1), (24, 24, 1))
    lum("fair", (21, 21, 0.85), (21, 20, 0.82))
    add("fair", [wx_cloud(34, 37, 0.55)])
    lum("partly", (17, 17, 0.72), (17, 16, 0.7))
    add("partly", [wx_cloud(27, 34, 0.9)])
    lum("mostly", (14, 13, 0.58), (14, 12, 0.55))
    add("mostly", [wx_cloud(33, 26, 0.72, **back), wx_cloud(24, 35, 0.95)])
    add("overcast", [wx_cloud(32, 25, 0.78, **back), wx_cloud(22, 35, 0.95)])
    lum("veil", (24, 21, 0.95), (24, 21, 0.95))
    add("veil", streaks)
    add("fog", [svg("path", d=WX_CLOUD, transform="translate(24 23) scale(0.9) translate(-24 -31)",
                    **stroke(1.6, "#90a4ae", fill="#cfd8dc", **{"stroke-linejoin": "round"})), *fog])
    lum("rain_sun snow_sun thunder_sun", (14, 12, 0.6), (14, 11, 0.58))
    add("rain rain_sun", [wx_cloud(27, 25), *drops])
    add("snow snow_sun", [wx_cloud(27, 25), *flakes])
    add("thunder thunder_sun", [wx_cloud(27, 23), bolt])
    return layers


def weather_icon_widget():
    """The widget the weather is drawn with, in the style of the energy flow's nodes: symbol is one of WX_SYMBOLS, day
    whether the sun is up (the moon while it is false). The sky in five levels from clear to overcast, the sun (its
    rays turning slowly) or the moon giving way to the cloud; veil clouds as three streaks through the sun; a cloud
    raised over fog, falling rain, drifting snow or a flickering bolt, with the sun peeking out for showers. Nothing
    while symbol is none of them."""
    symbol, night = "props.symbol", "props.day === false"
    layers = []
    for symbols, by_night, layer in wx_layers():
        which = " || ".join(f"{symbol} === '{k}'" for k in symbols)
        when = "" if by_night is None else f" && {night}" if by_night else f" && !({night})"
        layer["config"]["visible"] = f"=({which}){when}"
        layers.append(layer)
    size = "=props.size || 36"
    return svg("svg", layers, viewBox="0 0 48 48", width=size, height=size,
               style={"display": "block", "flex": "0 0 auto"})


def svg_markup(node):
    """svg() components as SVG markup, without their animations."""
    tag = node["component"]
    if tag.startswith("animate"):
        return ""
    attrs = "".join(f' {k}="{v}"' for k, v in node["config"].items() if k != "visible")
    inner = "".join(svg_markup(child) for child in node.get("slots", {}).get("default", []))
    return f"<{tag}{attrs}>{inner}</{tag}>"


def wx_symbols():
    """The weather drawings as images for a chart, standing still, by symbol; those drawn otherwise by night once more
    as <symbol>_night."""
    layers = wx_layers()
    symbols = {}
    for night in (False, True):
        for k, _ in WX_SYMBOLS:
            if night and all(by_night is None for keys, by_night, _ in layers if k in keys):
                continue
            drawn = "".join(svg_markup(layer) for keys, by_night, layer in layers
                            if k in keys and by_night in (None, night))
            markup = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" width="48" height="48">{drawn}</svg>'
            symbols[f"{k}_night" if night else k] = ("image://data:image/svg+xml;base64,"
                                                     + base64.b64encode(markup.encode()).decode())
    return symbols


def weather_icon(symbol, day, size):
    """An instance of the weather drawing; symbol and day are expressions, evaluated where it stands."""
    return comp("widget:weather-icon", {"symbol": f"={symbol}", "day": f"={day}", "size": size})


def wx_alert_parts(level):
    """A warning sign in a 28 box: a disc in the level's colour with an exclamation mark, white on orange and red and
    dark on yellow; level is an expression."""
    color = f"={WX_LEVEL_COLORS}[Number({level})] || '#9e9e9e'"
    mark = f"=Number({level}) === 1 ? '#3e2723' : '#ffffff'"
    return [svg("circle", cx=14, cy=14, r=9, fill=color),
            svg("rect", x=12.7, y=8.6, width=2.6, height=6.6, rx=1.3, fill=mark),
            svg("circle", cx=14, cy=18.17, r=1.35, fill=mark)]


def wx_alert(level, size, **style):
    """The warning sign on its own."""
    return svg("svg", wx_alert_parts(level), viewBox="0 0 28 28", width=size, height=size,
               style={"display": "block", "flex": "0 0 auto", **style})


def wx_teaser():
    """The warning teased beside the temperature while one is in effect or near: the sign with a ring pulsing out
    of it in the level's colour; on a wider screen in a pill tinted the same way, with the warning's short text
    (Gewitter bis 20:00)."""
    level = f"items.{WX_LEVEL}.state"
    color = f"({WX_LEVEL_COLORS}[Number({level})] || '#9e9e9e')"
    wide = "screen.width >= 600"
    pulse = animated(svg("circle", cx=14, cy=14, r=9, fill="none", stroke=f"={color}", **{"stroke-width": 1.6}),
                     "a-ripple", **{"--grow": "1.5", "animation-duration": "2.2s"})
    size = f"={wide} ? 28 : 24"
    badge = svg("svg", [pulse, *wx_alert_parts(level)], viewBox="0 0 28 28", width=size, height=size,
                style={"display": "block", "flex": "0 0 auto"})
    text = label(f"=items.{WX_WARNING_TEXT}.state", visible=f"={wide}",
                 **{"font-size": "12px", "font-weight": "600", "white-space": "nowrap"})
    return div([badge, text], visible=f"=Number({level}) > 0",
               **{"display": "flex", "align-items": "center", "gap": "4px", "border-radius": PILL_R,
                  "padding": f"={wide} ? '0 10px 0 0' : '0'",
                  "background": f"={wide} ? 'color-mix(in srgb, ' + {color} + ' 16%, transparent)' : 'transparent'"})


def wx_degrees(item):
    return f"({ok(item)} ? Math.round(Number(items.{item}.numericState)) + '°' : '–')"


def wx_day(day):
    """A day of the bar: its name above the day's weather drawn beside its maximum bold over its minimum pale, as in
    the forecast's day rows; the drawing is the day's symbol from the forecast's days (weather_daily), by its date,
    and nothing while the forecast has no such day."""
    name = "'Heute'" if day == 0 else f"{WX_WEEKDAYS}[dayjs().add({day}, 'day').day()]"
    symbol = (f"({wx_json(WX_DAILY)}.find((d) => dayjs(d.t * 1000).isSame(dayjs().add({day}, 'day'), 'day')) "
              f"|| {{}}).sym")
    temps = div([label(f"={wx_degrees(wx_item(day, 'max'))}", **{"font-weight": "700", "line-height": "15px"}),
                 label(f"={wx_degrees(wx_item(day, 'min'))}",
                       **{"font-size": "11px", "opacity": "0.65", "line-height": "13px"})],
                **{"display": "flex", "flex-direction": "column", "font-size": "13px", "white-space": "nowrap"})
    return div([label(f"={name}", **{"font-size": "11px", "opacity": "0.65", "line-height": "14px"}),
                div([weather_icon(symbol, "true", 24), temps], **{"display": "flex", "align-items": "center", "gap": "3px"})],
               **{"display": "flex", "flex-direction": "column", "align-items": "center"})


# the weather page's sources: Meteoblue's widget as in the sitemap, in the theme's colours; ORF only allows frames on its own
# pages (Content-Security-Policy frame-ancestors), so it opens in a tab of its own
METEOBLUE = ("https://www.meteoblue.com/de/wetter/widget/daily/wien_%c3%96sterreich_2761369?geoloc=fixed&days=5"
             "&tempunit=CELSIUS&windunit=KILOMETER_PER_HOUR&precipunit=MILLIMETER&coloured=monochrome&pictoicon=0"
             "&pictoicon=1&maxtemperature=0&maxtemperature=1&mintemperature=0&mintemperature=1&windspeed=0"
             "&windspeed=1&windgust=0&windgust=1&winddirection=0&winddirection=1&uv=0&uv=1&humidity=0&humidity=1"
             "&precipitation=0&precipitation=1&precipitationprobability=0&precipitationprobability=1&spot=0&spot=1"
             "&pressure=0&pressure=1&layout=")
ORF_WEATHER = "https://wetter.orf.at/wien/prognose"
WEATHER_PAGE = "weather"


def weather_card():
    """The weather as a slim bar across the overview: the present weather drawn, the outdoor temperature with a
    warning teased beside it while one is in effect or near, and the minimum and maximum of today and the next two
    days, each with its weather drawn; a tap opens the weather page in a popup. On a phone the gaps narrow, and below 380 px
    the chevron goes, so the teaser fits beside the days."""
    narrow = "screen.width < 600"
    now = div([weather_icon(f"items.{WX_NOW}.state", f"items.{WX_DAY}.state !== 'OFF'", 36),
               div([label(f"={disp(OUTDOOR)}", **{"font-size": "18px", "font-weight": "700", "line-height": "22px",
                                                  "white-space": "nowrap"}),
                    label("Außen", **{"font-size": "11px", "opacity": "0.65", "line-height": "14px"})],
                   **{"display": "flex", "flex-direction": "column"}),
               wx_teaser()],
              **{"display": "flex", "align-items": "center", "gap": f"={narrow} ? '6px' : '8px'"})
    days = div([wx_day(d) for d in range(WX_DAYS)],
               **{"display": "flex", "align-items": "center", "gap": f"={narrow} ? '8px' : '14px'",
                  "margin-left": "auto"})
    chevron = comp("oh-icon", {"icon": "f7:chevron_right", "width": 14, "height": 14, "visible": "=screen.width >= 380",
                               "style": {"opacity": "0.45"}})
    link = comp("oh-link", {"action": "popup", "actionModal": f"page:{WEATHER_PAGE}", "style": {
        "position": "absolute", "inset": "0", "display": "block", "border-radius": "12px"}})
    bar = div([now, days, chevron, link], **{"position": "relative", "display": "flex", "align-items": "center",
                                             "gap": f"={narrow} ? '8px' : '12px'", "padding": "2px 4px"})
    return comp("oh-card", {"contentStyle": {"padding": "8px 14px"}}, content=[bar])


def wx_day_name(t):
    """Heute, morgen or the weekday of a time in epoch seconds."""
    d = f"dayjs({t} * 1000)"
    return (f"({d}.isSame(dayjs(), 'day') ? 'heute' : {d}.isSame(dayjs().add(1, 'day'), 'day') ? 'morgen' : "
            f"{WX_WEEKDAYS}[{d}.day()])")


def wx_when(t):
    return f"{wx_day_name(t)} + ' ' + dayjs({t} * 1000).format('HH:mm')"


def weather_warnings_card():
    """GeoSphere's warnings that have not ended, each in its level's colour: type and level, period and text."""
    w = "loop.warning"
    color = f"({WX_LEVEL_COLORS}[{w}.level] || '#9e9e9e')"
    chip = label(f"='Warnstufe ' + {w}.level + ' von 3'", **{
        "background": f"={color}", "color": f"={w}.level === 1 ? '#212121' : '#ffffff'", "border-radius": PILL_R,
        "padding": "1px 9px", "font-size": "12px", "font-weight": "600", "white-space": "nowrap"})
    head = div([wx_alert(f"{w}.level", 20), label(f"={w}.type", **{"font-size": "15px", "font-weight": "700"}), chip],
               **{"display": "flex", "align-items": "center", "gap": "8px"})
    period = label(f"={wx_when(w + '.start')} + ' – ' + {wx_when(w + '.end')}",
                   **{"font-size": "13px", "opacity": "0.7", "margin-top": "2px"})
    text = label(f"={w}.text", visible=f"=!!{w}.text",
                 **{"font-size": "13px", "line-height": "1.4", "margin-top": "6px", "overflow-wrap": "anywhere"})
    one = div([head, period, text], **{
        "border-left": f"=('2px solid ' + {color})", "background": f"='color-mix(in srgb, ' + {color} + ' 14%, transparent)'",
        "border-radius": "8px", "padding": "8px 12px", "margin": "0 12px 8px"})
    listed = div([comp("oh-repeater", {"for": "warning", "sourceType": "array", "in": f"={wx_json(WX_WARNINGS)}",
                                       "fragment": True}, default=[one])], **{"padding-top": "4px", "padding-bottom": "4px"})
    return card("Warnungen", [listed])


# the forecast chart's three series: temperature over precipitation in the upper grid, wind in the lower
WX_TEMP_COLOR, WX_RAIN_COLOR, WX_WIND_COLOR = "#f4511e", "#42a5f5", "#78909c"
WX_SUN_COLOR = "#ffb300"  # the sun's of the weather drawings
# the wind's direction as the forecast gives it, the degrees it comes from (0 north, 90 east), drawn as an arrow the way
# it blows, pointing up at 0 before it is turned; the 16 points of the compass in German, O for east
WX_ARROW = "M12,3 L18.5,19.5 L12,15.5 L5.5,19.5 Z"
WX_POINTS = "['N', 'NNO', 'NO', 'ONO', 'O', 'OSO', 'SO', 'SSO', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']"
WX_ARROW_COLOR = "=themeOptions.dark === 'dark' ? '#b0bec5' : '#546e7a'"  # lighter on the dark theme


def wx_compass(deg):
    """The compass point of a direction in degrees, NNW for 337.5."""
    return f"{WX_POINTS}[Math.round({deg} / 22.5) % 16]"


def wx_wind_arrow(deg, size, visible):
    return svg("svg", [svg("path", d=WX_ARROW, fill=WX_ARROW_COLOR, transform=f"='rotate(' + ({deg} + 180) + ' 12 12)'")],
               viewBox="0 0 24 24", width=size, height=size, visible=visible, style={"display": "block", "flex": "0 0 auto"})


def wx_wind_arrows(rows=None, every=None, near=2):
    """The wind's direction along its line, every three hours, every four on a phone: arrows a little above it. Each
    stands over the strongest wind from two hours before to two after, as wide as an arrow is on the time axis, so
    a steep line beside it never touches it. rows: an expression of the rows ([time, …, wind, direction]), the next
    hours by default; every: the hours between arrows; near: the rows on each side that count as two hours."""
    rows = rows or wx_json(WX_HOURLY)
    every = every or f"({NARROW} ? 4 : 3)"
    shown = (f"r[3] != null && r[4] != null && dayjs(r[0] * 1000).minute() === 0 && dayjs(r[0] * 1000).hour() % "
             f"{every} === 0") if near != 2 else f"r[3] != null && r[4] != null && dayjs(r[0] * 1000).hour() % {every} === 0"
    peak = f"a.slice(Math.max(0, i - {near}), i + {near + 1}).reduce((m, x) => Math.max(m, x[3] || 0), 0)"
    return {"symbol": f"path://{WX_ARROW}", "symbolSize": 11, "symbolKeepAspect": True, "symbolOffset": [0, -13],
            "silent": True, "label": {"show": False}, "itemStyle": {"color": WX_ARROW_COLOR},
            # ECharts turns a symbol counter-clockwise
            "data": f"={rows}.map((r, i, a) => {shown} ? ({{coord: [r[0] * 1000, {peak}], "
                    f"symbolRotate: -(r[4] + 180)}}) : null).filter((p) => p)"}


# the weather's drawings over the temperature, in a box of 24: the drawing fills about two thirds of it, so three
# hours apart they keep a gap in the weather page's column
WX_SYMBOL = 24
WX_SYMBOL_NARROW = 20


def wx_weather_symbols(rows=None, every=None):
    """The weather along the temperature's line, as the wind's arrows along the wind's: every three hours, every four
    on a phone, a little above the warmest hour from two hours before to two after, drawn as the widget weather-icon
    draws it, standing still. rows: an expression of hourly rows, the next hours by default; every: the hours
    between drawings."""
    rows = rows or wx_json(WX_HOURLY)
    every = every or f"({NARROW} ? 4 : 3)"
    shown = f"r[1] != null && S[r[5]] && dayjs(r[0] * 1000).hour() % {every} === 0"
    peak = "a.slice(Math.max(0, i - 2), i + 3).reduce((m, x) => (x[1] == null ? m : Math.max(m, x[1])), r[1])"
    symbols = "{" + ", ".join(f"{k}: '{v}'" for k, v in wx_symbols().items()) + "}"
    symbol = "(r[6] === 0 && S[r[5] + '_night']) || S[r[5]]"
    # smaller on a phone, where four hours are 15 to 17 px
    return {"symbolSize": f"={NARROW} ? {WX_SYMBOL_NARROW} : {WX_SYMBOL}",
            "symbolOffset": f"={NARROW} ? [0, -10] : [0, -12]", "silent": True, "label": {"show": False},
            "data": f"=((S) => {rows}.map((r, i, a) => {shown} ? ({{coord: [r[0] * 1000, {peak}], "
                    f"symbol: {symbol}}}) : null).filter((p) => p))({symbols})"}


def wx_hourly(index, rows=None):
    """One column of the hourly forecast (or of rows, an expression) as chart data, [time in ms, value]."""
    return f"={rows or wx_json(WX_HOURLY)}.map((r) => [r[0] * 1000, r[{index}]])"


def wx_series(name, unit, index, color, x, y, rows=None, **cfg):
    # the id carries the unit, which the chart's tooltip appends to the value, as for an item's series
    return comp("oh-data-series", {"id": f"oh-data-series#{index}#{unit}", "name": name, "xAxisIndex": x,
                                   "yAxisIndex": y, "data": wx_hourly(index, rows),
                                   "itemStyle": {"color": color}, **cfg})


def wx_midnights():
    """Dashed lines at the next three midnights."""
    return {"symbol": ["none", "none"], "silent": True, "label": {"show": False},
            "lineStyle": {"color": "#888", "type": "dashed", "opacity": 0.5},
            "data": [{"xAxis": f"=dayjs().add({d}, 'day').startOf('day').valueOf()"} for d in (1, 2, 3)]}


# the time axis' labels: the weekday in bold at midnight, the hours between, on a phone only noon
WX_TIME_LABEL = (f"=(v) => dayjs(v).hour() === 0 && dayjs(v).minute() === 0 ? '{{day|' + {WX_WEEKDAYS}[dayjs(v).day()] "
                 f"+ '}}' : {NARROW} && dayjs(v).hour() % 12 !== 0 ? '' : dayjs(v).format('HH:mm')")


# a precipitation bar as a bar series of barMaxWidth 6 draws it: centred on its hour, 6 px wide at most and about
# two thirds of an hour where hours are narrower (a phone), its top corners rounded
WX_RAIN_BAR = ("=(params, api) => api.value(1) > 0 ? ((w, top, base) => ({type: 'rect', shape: {x: top[0] - w / 2, "
               "y: top[1], width: w, height: base[1] - top[1], r: [2, 2, 0, 0]}, style: {fill: '" + WX_RAIN_COLOR
               + "'}}))(Math.min(6, api.size([3600000, 0])[0] * 0.68), api.coord([api.value(0), api.value(1)]), "
               "api.coord([api.value(0), 0])) : null")


def weather_forecast_chart():
    """The next 60 hours, one value per grid (user, 2026-10-04): temperature as a line with the weather drawn above
    it, the precipitation of each hour as bars, the wind with arrows of its direction; their data share the hours,
    so the tooltip gives all three, a box per grid (grid_boxes())."""
    # 55 px between the grids, room for the next one's axis name and the wind's arrows above its line; 20 px on the
    # right as the other stacked charts', since no axis stands there (user, 2026-10-05: it ended too early)
    grids = [comp("oh-chart-grid", {"top": "35", "height": "140", "left": "45", "right": "20"}),
             comp("oh-chart-grid", {"top": "230", "height": "60", "left": "45", "right": "20"}),
             comp("oh-chart-grid", {"top": "345", "bottom": "60", "left": "45", "right": "20"})]
    x_axes = [comp("oh-time-axis", {"gridIndex": 0, "axisLabel": {"show": False}}),
              comp("oh-time-axis", {"gridIndex": 1, "axisLabel": {"show": False}}),
              comp("oh-time-axis", {"gridIndex": 2, "axisLabel": {"formatter": WX_TIME_LABEL,
                                                                   "rich": {"day": {"fontWeight": "bold"}}}})]
    dashed = {"splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}}
    # a quarter of the temperature's span above its maximum, at least a degree, for the weather's drawings; the label
    # at that odd top would crowd the one below it
    y_axes = [value_axis("°C", scale=True, minInterval=1,
                         max="=(v) => Math.ceil(v.max + Math.max(1, (v.max - v.min) * 0.25))",
                         axisLabel={"showMaxLabel": False}),
              # up to 2 mm at least so a drizzle stays small, else up to the next whole millimetre, halved by
              # splitNumber like the wind's
              comp("oh-value-axis", {"gridIndex": 1, "name": "mm", "nameGap": 10, "nameTextStyle": AXIS_NAME, "min": 0,
                                     "max": "=(v) => Math.max(2, Math.ceil(v.max))", "splitNumber": 2, **dashed}),
              comp("oh-value-axis", {"gridIndex": 2, "name": "km/h", "nameGap": 10, "nameTextStyle": AXIS_NAME,
                                     # up to the next 20, halved by splitNumber: the peak gets no label of its own
                                     "min": 0, "max": "=(v) => Math.max(20, Math.ceil(v.max / 20) * 20)", "splitNumber": 2,
                                     **dashed})]
    series = [wx_series("Temperatur", "°C", 1, WX_TEMP_COLOR, 0, 0, type="line", smooth=0.5, symbol="none",
                        lineStyle={"width": 2.5, "color": WX_TEMP_COLOR}, markLine=wx_midnights(),
                        markPoint=wx_weather_symbols(), z=3),
              # precipitation is the sum of the hour before its time; the bar stands on that time all the same, as
              # the axis tooltip lists only the series with a point at the time it snaps to. Drawn by a custom
              # series, not a bar series: a bar series widens its time axis by half an hour on each side for its
              # outer bars, so its grid would map time to x otherwise than the others
              wx_series("Niederschlag", "mm", 2, WX_RAIN_COLOR, 1, 1, type="custom", renderItem=WX_RAIN_BAR,
                        encode={"x": 0, "y": 1}, clip=True, itemStyle={"color": WX_RAIN_COLOR},
                        markLine=wx_midnights()),
              wx_series("Wind", "km/h", 3, WX_WIND_COLOR, 2, 2, type="line", smooth=0.5, symbol="none",
                        lineStyle={"width": 2, "color": WX_WIND_COLOR}, areaStyle={"color": gradient(rgb_of(WX_WIND_COLOR))},
                        markLine=wx_midnights(), markPoint=wx_wind_arrows())]
    return chart({"period": "60h", "future": 1, "height": "480px",
                  # one pointer through all grids
                  "options": {"axisPointer": {"link": [{"xAxisIndex": "all"}]}}},
                 grid=grids, xAxis=x_axes, yAxis=y_axes, series=series,
                 tooltip=tooltip(trigger="axis", smartFormatter=True), legend=legend())


def wx_day_row():
    """A day of the forecast: its name, the weather drawn, minimum and maximum, the hours of sunshine with their share
    of the daylight under it, precipitation with its probability under it, and the strongest wind with an arrow of the
    day's main direction and its compass point under it. The maximum stands over the minimum, as every other cell
    stands its second value under its first; on a phone icons, type and gaps are a little smaller, so a day keeps its
    line down to 360 px."""
    d = "loop.day"
    n = NARROW
    name = f"(dayjs({d}.t * 1000).isSame(dayjs(), 'day') ? 'Heute' : {WX_WEEKDAYS}[dayjs({d}.t * 1000).day()])"
    degrees = lambda v: f"({v} == null ? '–' : Math.round({v}) + '°')"
    rain = f"({d}.p == null ? '–' : {d}.p < 0.05 ? '0 mm' : {fixed(d + '.p', 1)} + ' mm')"
    sun = f"({d}.s == null ? '–' : {fixed(d + '.s', 1)} + ' h')"
    icon_size = f"={n} ? 13 : 15"
    small_icon = lambda icon, color: comp("oh-icon", {"icon": icon, "width": icon_size, "height": icon_size,
                                                      "style": {"color": color, "flex": "0 0 auto"}})
    cell = {"display": "flex", "align-items": "center", "gap": f"={n} ? '4px' : '5px'",
            "font-size": f"={n} ? '12px' : '13px'", "white-space": "nowrap"}
    sub = {"font-size": "11px", "opacity": "0.65", "line-height": "13px"}

    def pair(first, second, second_visible):
        return div([label(f"={first}", **{"line-height": "16px"}), label(f"={second}", visible=second_visible, **sub)],
                   **{"display": "flex", "flex-direction": "column"})
    temps = div([label(f"={degrees(d + '.lo')}", **{"opacity": "0.65", "font-size": "11px", "line-height": "13px"}),
                 label(f"={degrees(d + '.hi')}", **{"font-weight": "700", "line-height": "16px"})],
                **{"display": "flex", "flex-direction": "column-reverse", "font-size": "14px", "white-space": "nowrap"})
    return div([
        label(f"={name}", **{"font-size": f"={n} ? '13px' : '14px'", "font-weight": "600"}),
        weather_icon(f"{d}.sym", "true", f"={n} ? 28 : 32"),
        temps,
        # the share of the daylight, from sunrise to sunset, the most the sun could shine
        div([small_icon("material:wb_sunny", WX_SUN_COLOR), pair(sun, f"{d}.sp + ' %'", f"={d}.sp != null")],
            **cell),
        div([small_icon("material:water_drop", WX_RAIN_COLOR), pair(rain, f"{d}.pp + ' %'", f"={d}.pp != null")],
            **{**cell, "opacity": f"=({d}.p || 0) < 0.05 ? '0.55' : '1'"}),
        # the plain wind icon until the forecast brings a direction
        div([wx_wind_arrow(f"{d}.wd", icon_size, f"={d}.wd != null"),
             comp("oh-icon", {"icon": "material:air", "width": icon_size, "height": icon_size,
                              "visible": f"={d}.wd == null", "style": {"color": WX_WIND_COLOR, "flex": "0 0 auto"}}),
             pair(f"({d}.w == null ? '–' : {d}.w) + ' km/h'", wx_compass(d + '.wd'), f"={d}.wd != null")],
            **{**cell, "justify-content": "flex-end"}),
        # a tap opens the day hour by hour (user, 2026-10-08)
        comp("oh-link", {"action": "popup", "actionModal": WX_DAY_WIDGET,
                         "actionModalConfig": {**weather_day_ref()["config"], "date": f"={d}.t"},
                         "style": {"position": "absolute", "inset": "0", "display": "block"}}),
    ], **{**WX_ROW, "position": "relative"})


# a row of the day table and of a day's hours: fixed columns but the precipitation's, so the cells stand under each
# other
WX_ROW = {"display": "grid", "align-items": "center",
          "grid-template-columns": f"={NARROW} ? '38px 28px 30px 52px 1fr auto' : '40px 32px 30px 58px 1fr auto'",
          "column-gap": f"={NARROW} ? '5px' : '8px'", "min-height": "40px",
          "padding": f"={NARROW} ? '4px 12px' : '4px 16px'", "border-top": "1px solid rgba(127, 127, 127, 0.15)"}


def weather_forecast_card():
    # the days first, the chart of the next hours below them, a gap between the last day and the chart
    # from today on: after midnight a run that failed would leave yesterday first
    upcoming = (f"{wx_json(WX_DAILY)}.filter((d) => d.t * 1000 >= dayjs().startOf('day').valueOf())"
                f".slice(0, {WX_FORECAST_DAYS})")
    days = div([comp("oh-repeater", {"for": "day", "sourceType": "array", "in": f"={upcoming}",
                                     "fragment": True}, default=[wx_day_row()])],
               **{"padding-top": "7px", "margin-bottom": "12px"})  # the first day's row 32 px under the title's line
    return card("Vorhersage", [days, div([weather_forecast_chart()], **{"padding": "0 4px 6px"})])


# ---- a day hour by hour: the popup a day of the forecast opens (user, 2026-10-08), every hour in the day table's
# columns, the quarter hours in a chart below; the rule weather_forecast fills both items for the five days
WX_HOURS, WX_QUARTERS = "weather_hourly_days", "weather_quarter_hours"
WX_DAY_WIDGET = "widget:weather-day"
WX_WEEKDAYS_LONG = "['Sonntag', 'Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag']"
WX_MONTHS = ("['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', "
             "'November', 'Dezember']")
# the day shown: the midnight the popup opened with (props.date, epoch seconds, as weather_daily gives it), moved
# by the days its arrows have stepped (wxShift, in its oh-context); and that day counted from today
WX_DATE = "dayjs(Number(props.date) * 1000).add(vars.wxShift || 0, 'day').unix()"
WX_DAY_INDEX = f"Math.round(({WX_DATE} * 1000 - dayjs().startOf('day').valueOf()) / 86400000)"
WX_FORECAST_DAYS = 5  # the forecast's days from today, the ones its popup steps through
# the popup a little wider than Framework7's 630 px and nearly as tall as the window, for the 24 hours and the chart;
# its content without a stacking context of its own (Framework7 gives it z-index 1), so the day arrows, fixed in the
# navbar's place, stand above the navbar (z-index 500) and not under it; ":root" keeps the rules unscoped while the
# popup is open
WX_DAY_POPUP = (':root .popup:has(> .oh-popup[style*="--day-popup"]) { --f7-popup-tablet-width: min(760px, '
                'calc(100vw - 64px)); --f7-popup-tablet-height: calc(100vh - 64px); }\n'
                ':root .oh-popup[style*="--day-popup"] > .page-content { z-index: auto; }')


def wx_of_day(item):
    """The rows of a JSON list item that fall on the popup's day, from its midnight to the next (25 hours when the
    clocks go back)."""
    return (f"{wx_json(item)}.filter((r) => r[0] >= {WX_DATE} && r[0] < "
            f"dayjs({WX_DATE} * 1000).add(1, 'day').unix())")


def wx_hour_row():
    """An hour of the day in the day table's columns: the time, the weather drawn, the temperature, the minutes of
    sunshine (a dash by night), precipitation with its probability under it, the wind with an arrow of its direction
    and its compass point under it. The present hour stands on a grey band, the hours gone by are pale."""
    h = "loop.hour"
    n = NARROW
    hour = "dayjs().startOf('hour').unix()"
    icon_size = f"={n} ? 13 : 15"
    small_icon = lambda icon, color: comp("oh-icon", {"icon": icon, "width": icon_size, "height": icon_size,
                                                      "style": {"color": color, "flex": "0 0 auto"}})
    cell = {"display": "flex", "align-items": "center", "gap": f"={n} ? '4px' : '5px'",
            "font-size": f"={n} ? '12px' : '13px'", "white-space": "nowrap"}
    sub = {"font-size": "11px", "opacity": "0.65", "line-height": "13px"}

    def pair(first, second, second_visible):
        return div([label(f"={first}", **{"line-height": "16px"}), label(f"={second}", visible=second_visible, **sub)],
                   **{"display": "flex", "flex-direction": "column"})
    night = f"{h}[6] === 0"
    sun = f"({night} || {h}[8] == null ? '–' : {h}[8] + ' min')"
    rain = f"({h}[2] == null ? '–' : {h}[2] < 0.05 ? '0 mm' : {fixed(h + '[2]', 1)} + ' mm')"
    return div([
        label(f"=dayjs({h}[0] * 1000).format('HH:mm')", **{"font-size": f"={n} ? '12px' : '13px'", "font-weight": "600"}),
        weather_icon(f"{h}[5]", f"{h}[6] !== 0", f"={n} ? 28 : 32"),
        label(f"={h}[1] == null ? '–' : Math.round({h}[1]) + '°'", **{"font-size": "14px", "font-weight": "700",
                                                                      "white-space": "nowrap"}),
        div([small_icon("material:wb_sunny", WX_SUN_COLOR), pair(sun, "''", "=false")],
            **{**cell, "opacity": f"=({night} || !{h}[8]) ? '0.55' : '1'"}),
        div([small_icon("material:water_drop", WX_RAIN_COLOR), pair(rain, f"{h}[7] + ' %'", f"={h}[7] != null")],
            **{**cell, "opacity": f"=({h}[2] || 0) < 0.05 ? '0.55' : '1'"}),
        div([wx_wind_arrow(f"{h}[4]", icon_size, f"={h}[4] != null"),
             comp("oh-icon", {"icon": "material:air", "width": icon_size, "height": icon_size,
                              "visible": f"={h}[4] == null", "style": {"color": WX_WIND_COLOR, "flex": "0 0 auto"}}),
             pair(f"({h}[3] == null ? '–' : {h}[3]) + ' km/h'", wx_compass(h + '[4]'), f"={h}[4] != null")],
            **{**cell, "justify-content": "flex-end"}),
    ], **{**WX_ROW, "opacity": f"={h}[0] < {hour} ? '0.55' : '1'",
          "background": f"={h}[0] === {hour} ? 'color-mix(in srgb, var(--f7-text-color) 6%, transparent)' : 'transparent'"})


# the day chart's time labels every sixth hour; ECharts ticks a day every second hour
WX_DAY_TIME_LABEL = "=(v) => dayjs(v).minute() === 0 && dayjs(v).hour() % 6 === 0 ? dayjs(v).format('HH:mm') : ''"
# a quarter hour's precipitation as WX_RAIN_BAR draws an hour's: two thirds of a quarter hour wide, 4 px at most
WX_QUARTER_BAR = WX_RAIN_BAR.replace("Math.min(6, api.size([3600000, 0])[0] * 0.68)",
                                     "Math.min(4, api.size([900000, 0])[0] * 0.68)")


def weather_day_chart():
    """The popup's day in quarter hours, as the weather page's chart draws the next hours: temperature with the weather
    drawn above it every two hours (three on a phone), the precipitation of each quarter hour as bars, the wind with
    arrows of its direction; from the day's midnight to the next, the present marked on a day that has one."""
    quarters, hours = wx_of_day(WX_QUARTERS), wx_of_day(WX_HOURS)
    every = f"({NARROW} ? 3 : 2)"
    now_line = {"symbol": ["none", "none"], "silent": True, "label": {"show": False},
                "lineStyle": {"color": "#888", "type": "dashed", "opacity": 0.6},
                "data": [{"xAxis": "=dayjs().valueOf()"}]}
    grids = [comp("oh-chart-grid", {"top": "35", "height": "140", "left": "45", "right": "20"}),
             comp("oh-chart-grid", {"top": "230", "height": "60", "left": "45", "right": "20"}),
             comp("oh-chart-grid", {"top": "345", "bottom": "60", "left": "45", "right": "20"})]
    x_axes = [comp("oh-time-axis", {"gridIndex": 0, "axisLabel": {"show": False}}),
              comp("oh-time-axis", {"gridIndex": 1, "axisLabel": {"show": False}}),
              comp("oh-time-axis", {"gridIndex": 2, "axisLabel": {"formatter": WX_DAY_TIME_LABEL}})]
    dashed = {"splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}}
    y_axes = [value_axis("°C", scale=True, minInterval=1,
                         max="=(v) => Math.ceil(v.max + Math.max(1, (v.max - v.min) * 0.25))",
                         axisLabel={"showMaxLabel": False}),
              # a quarter hour's precipitation is a quarter of an hour's: up to half a millimetre at least
              comp("oh-value-axis", {"gridIndex": 1, "name": "mm", "nameGap": 10, "nameTextStyle": AXIS_NAME, "min": 0,
                                     "max": "=(v) => Math.max(0.5, Math.ceil(v.max * 2) / 2)", "splitNumber": 2,
                                     **dashed}),
              comp("oh-value-axis", {"gridIndex": 2, "name": "km/h", "nameGap": 10, "nameTextStyle": AXIS_NAME,
                                     "min": 0, "max": "=(v) => Math.max(20, Math.ceil(v.max / 20) * 20)", "splitNumber": 2,
                                     **dashed})]
    series = [wx_series("Temperatur", "°C", 1, WX_TEMP_COLOR, 0, 0, rows=quarters, type="line", smooth=0.5,
                        symbol="none", lineStyle={"width": 2.5, "color": WX_TEMP_COLOR}, markLine=now_line,
                        markPoint=wx_weather_symbols(hours, every), z=3),
              wx_series("Niederschlag", "mm", 2, WX_RAIN_COLOR, 1, 1, rows=quarters, type="custom",
                        renderItem=WX_QUARTER_BAR, encode={"x": 0, "y": 1}, clip=True,
                        itemStyle={"color": WX_RAIN_COLOR}, markLine=now_line),
              wx_series("Wind", "km/h", 3, WX_WIND_COLOR, 2, 2, rows=quarters, type="line", smooth=0.5, symbol="none",
                        lineStyle={"width": 2, "color": WX_WIND_COLOR},
                        areaStyle={"color": gradient(rgb_of(WX_WIND_COLOR))}, markLine=now_line,
                        markPoint=wx_wind_arrows(quarters, every, near=8))]
    # MainUI's day chart shows a whole day: today with future 0, each day after with one more
    return chart({"chartType": "day", "period": "D", "height": "480px",
                  "future": f"={WX_DAY_INDEX}",
                  "options": {"axisPointer": {"link": [{"xAxisIndex": "all"}]}}},
                 grid=grids, xAxis=x_axes, yAxis=y_axes, series=series,
                 tooltip=tooltip(trigger="axis", smartFormatter=True), legend=legend())


def wx_day_arrows():
    """The day before and the day after, as two chevrons at the right of the popup's navbar (user, 2026-10-08; no
    words, as Zurück at its left closes the popup): fixed, so the popup, whose transform makes it their containing
    block, holds them in its navbar's place while the day scrolls below; each pale and inert where the forecast's days
    end. A step moves wxShift in the popup's oh-context, which starts at 0 whenever the popup opens."""
    def arrow(icon, step, enabled):
        return comp("oh-link", {"iconF7": icon, "iconSize": 22, "action": "variable", "actionVariable": "wxShift",
                                "actionVariableValue": f"=(vars.wxShift || 0) + ({step})",
                                "style": {"display": "flex", "align-items": "center", "height": "100%",
                                          "padding": "0 10px", "opacity": f"=({enabled}) ? 1 : 0.3",
                                          "pointer-events": f"=({enabled}) ? 'auto' : 'none'"}})
    return div([arrow("chevron_left", -1, f"{WX_DAY_INDEX} > 0"),
                arrow("chevron_right", 1, f"{WX_DAY_INDEX} < {WX_FORECAST_DAYS - 1}")],
               **{"position": "fixed", "top": "var(--f7-safe-area-top, 0px)", "right": "4px",
                  "height": "var(--f7-navbar-height)", "display": "flex", "z-index": "600"})


def weather_day_popup():
    """The day a tap on a forecast day opens (prop date: its midnight in epoch seconds): its quarter hours in a chart
    at the top, its hours below (user, 2026-10-08), both titled with the day; a note while the rule has not written
    the day yet. Arrows at the top right step to the day before or after."""
    d = f"dayjs({WX_DATE} * 1000)"
    name = (f"({d}.isSame(dayjs(), 'day') ? 'Heute' : {WX_WEEKDAYS_LONG}[{d}.day()]) + ', ' + {d}.date() + '. ' + "
            f"{WX_MONTHS}[{d}.month()]")
    hours = div([comp("oh-repeater", {"for": "hour", "sourceType": "array", "in": f"={wx_of_day(WX_HOURS)}",
                                      "fragment": True}, default=[wx_hour_row()])],
                **{"padding-top": "2px", "padding-bottom": "6px"})
    empty = label("Für diesen Tag liegen noch keine Stunden vor.", f"={wx_of_day(WX_HOURS)}.length === 0",
                  **{"font-size": "13px", "opacity": "0.7", "padding": "4px 16px 14px"})
    table = card(f"='Stunden · ' + {name}", [hours, empty])
    course = card(f"='Verlauf in Viertelstunden · ' + {name}",
                  [div([weather_day_chart()], **{"padding": "0 4px 6px"})])
    note = label("Viertelstunden von GeoSphere AROME Austria für etwa zweieinhalb Tage, danach aus dem Best Match von "
                 "Open-Meteo, aus seinen Stunden gemittelt; die Regenwahrscheinlichkeit aus dem Best Match.",
                 **{"font-size": "12px", "opacity": "0.6", "padding": "0 16px 10px"})
    root = div([comp("oh-context", {"variables": {"wxShift": 0}}, default=[wx_day_arrows(), course, table, note])],
               **{"padding": "8px 6px"})
    root["config"].update({"label": "Wetter", "style": {"--day-popup": "wide"},
                           "stylesheet": "\n".join([WX_DAY_POPUP, CARD_STYLE, PERIOD_MENU])})
    return root


_WX_DAY = {}


def weather_day_ref():
    """The day popup widget as a role widget with its items (built once); a day row's link opens it with them."""
    if not _WX_DAY:
        _WX_DAY["ref"] = role_widget("weather-day", weather_day_popup)
    return _WX_DAY["ref"]


def weather_cards():
    """The weather page's cards: warnings, forecast, Meteoblue and the other sources."""
    # the widget's height follows its width, 434 px at 293 px wide and 0.36 px more per pixel (measured); the frame
    # is the card's width less 52 px on a phone and 507 px at most, in the middle of a wider card on a wider screen.
    # A page cannot read the height of a frame from another site, so it is worked out from the width
    width = "Math.min(507, screen.width - 52)"
    # the widget's document declares no color-scheme: in MainUI's dark theme Chrome would paint an opaque white
    # canvas behind it, and the dark layout's white text would vanish; a light scheme keeps the canvas transparent
    frame = comp("oh-webframe", {"src": f"='{METEOBLUE}' + (themeOptions.dark === 'dark' ? 'dark' : 'light')",
                                 "height": f"=Math.ceil(434 + ({width} - 293) * 0.36) + 8 + 'px'", "frameborder": "0",
                                 "scrolling": "no", "style": {"width": "100%", "max-width": "507px", "margin": "0 auto",
                                                              "border": "0", "display": "block",
                                                              "color-scheme": "light"}})
    orf = div([comp("oh-icon", {"icon": "material:open_in_new", "width": 22, "height": 22}),
               label("Prognose für Wien bei wetter.orf.at", **{"flex": "1", "font-size": "14px"}),
               comp("oh-button", {"text": "Öffnen", "action": "url", "actionUrl": ORF_WEATHER,
                                  "actionUrlSameWindow": False, "outline": True, "small": True})],
              **{"display": "flex", "align-items": "center", "gap": "10px", "padding": "6px 16px"})
    note = label("Die Außentemperatur der Leiste misst der Sensor der Wärmepumpe. Vorhersage von Open-Meteo.com "
                 "(CC BY 4.0), Modell GeoSphere AROME Austria, spätere Stunden und Tage sowie die "
                 "Regenwahrscheinlichkeit aus dem Best Match; Warnungen von GeoSphere Austria (warnungen.zamg.at).",
                 **{"font-size": "12px", "opacity": "0.6", "padding": "4px 16px 14px"})
    return (weather_warnings_card(), weather_forecast_card(),
            card("Meteoblue · 5 Tage", [div([frame], **{"padding": "4px 12px 12px"})]), card("Weitere Quellen", [orf, note]))


def wx_warnings_row(warnings):
    """The warnings across the page, only while there are any; without them the forecast stands at the top."""
    out = row(full(warnings))
    out["config"]["visible"] = f"={wx_json(WX_WARNINGS)}.length > 0"
    return out


def weather_blocks():
    """The weather's page, in the sidebar and the weather bar's popup: on a wider screen the forecast beside
    Meteoblue and the other sources, the warnings across both."""
    warnings, forecast, meteoblue, sources = weather_cards()
    return [block(wx_warnings_row(warnings), row(col([forecast]), col([stack(meteoblue, sources)])))]


# ---------------------------------------------------------------- 2b. heat pump, in the style of the energy flow

HPX = {  # heat pump items
    "valve": "espaltherma_3way_valve_mode", "pump": "espaltherma_water_pump_operation",
    "flow": "espaltherma_flow_sensor", "hz": "espaltherma_inv_frequency", "buh1": "espaltherma_buh_step1_mode",
    "buh2": "espaltherma_buh_step2_mode", "bsh": "espaltherma_bsh_mode", "tank": "espaltherma_dhw_tank_temp",
    "tank_set": "espaltherma_dhw_setpoint", "water_pressure": "espaltherma_water_pressure", "supply": "espaltherma_leaving_water_temp_after_buh",
    "return": "espaltherma_inlet_water_temp", "outdoor": "espaltherma_ext_ambient_temp",
    # the outdoor temperature the heating curve works with: the sensor smoothed as the controller does it (rule
    # heatpump_outdoor_average, averaging time in the item's metadata 'averaging')
    "outdoor_avg": "espaltherma_ext_ambient_temp_avg",
    # the outdoor unit's second outdoor sensor, at its air intake
    "outdoor_air": "espaltherma_outdoor_air_temp",
    "indoor": "espaltherma_indoor_ambient_temp", "power": "espaltherma_electrical_power",
    "heat": "espaltherma_heating_power", "cop": "espaltherma_cop", "defrost": "espaltherma_defrost_operaton",
    "refrigerant": "espaltherma_refrig_temp_liquid_side", "pressure": "espaltherma_refrigerant_pressure_sensor",
    "hot_gas": "espaltherma_discharge_pipe_temp",
    # the middle of the outdoor unit's heat exchanger, which the refrigerant evaporates in
    "exchanger": "espaltherma_heat_exchanger_mid_temp",
    # each device's own draw: the measured circuit of the outdoor unit, the nominal powers of the backup heater in the
    # wall unit and of the booster heater in the tank; "power" is their sum
    "circuit": "heatpump_power", "buh_power": "espaltherma_electrical_power_buh",
    "bsh_power": "espaltherma_electrical_power_bsh",
    # the water's heat after the backup heater, what the pipe from the wall unit carries to the valve
    "water_heat": "espaltherma_heating_power_after_buh",
}


def averaging_hours(item, default=24.0):
    """The hours an item's 'averaging' metadata names (the rule writing the item reads the same), from the JSONDB;
    default where it cannot be read."""
    try:
        meta = m.json.load(open(m.DB + "org.openhab.core.items.Metadata.json"))
        return float(meta[f"averaging:{item}"]["value"]["value"])
    except (OSError, KeyError, ValueError):
        return default


# the smoothed outdoor temperature's name in the UI: the controller's averaging time, as its setting names it
HP_AVG_HOURS = averaging_hours(HPX["outdoor_avg"])
HP_AVG_NAME = f"Ø {HP_AVG_HOURS:g} h" if HP_AVG_HOURS > 0 else "Regelwert"
PUMP_ON =f"(items.{HPX['pump']}.state === 'ON' || {num(HPX['flow'])} > 0)"
# what fills a ring of the heat pump card: the compressor's top frequency, the water's flow (the pump delivers about
# 24.5 l/min at its top; user, 2026-10-04), a hot tank, the highest leaving water the one heating circuit, floor
# heating, is set to ([9-00] 40 °C; its heating curve reaches 35 °C at the coldest, [1-02]). The rings stay in the
# nodes' colours, graded nowhere. The tank's ring is empty at TANK_EMPTY, not at 0 °C (user, 2026-10-24).
HZ_FULL, FLOW_FULL, TANK_FULL, SUPPLY_FULL = 74, 25, 60, 40
TANK_EMPTY = 20
DHW_MODE = f"items.{HPX['valve']}.state === 'DHW'"
# the tank's charge: since when (rule heatpump_run_since) and when it will end (rule heatpump_dhw_eta, from the charge's
# 10th minute on, else UNDEF); the heat pump's ring in the energy flow and in the heating card fills towards that end
# (user, 2026-10-04), the minutes left stand in the heating card's strip (dhw_strip())
DHW_SINCE, DHW_ETA = "heatpump_dhw_since", "heatpump_dhw_eta"
DHW_ETA_OK = (f"(items.{DHW_ETA}.state !== 'UNDEF' && items.{DHW_ETA}.state !== 'NULL' && "
              f"items.{DHW_SINCE}.state !== 'UNDEF' && items.{DHW_SINCE}.state !== 'NULL')")
DHW_LEFT = f"Math.max(0, dayjs(items.{DHW_ETA}.state).diff(dayjs(), 'minute', true))"
DHW_DONE = f"dayjs(items.{DHW_ETA}.state).format('HH:mm')"
DHW_PROGRESS = (f"({DHW_ETA_OK} ? Math.max(0, dayjs().diff(dayjs(items.{DHW_SINCE}.state))) / "
                f"Math.max(1, dayjs(items.{DHW_ETA}.state).diff(dayjs(items.{DHW_SINCE}.state))) : 0)")
HEATING_FLOW = f"({PUMP_ON} && !({DHW_MODE}))"
# the heating circuits' rings: the leaving water against its highest setting, while they carry it
CIRCUIT_SHARE = f"({HEATING_FLOW} ? {num(HPX['supply'])} / {SUPPLY_FULL} : 0)"
TANK_FLOW = f"({PUMP_ON} && ({DHW_MODE}))"
COMPRESSOR = f"{num(HPX['hz'])} > 0"
# a defrost turns the refrigerant cycle round: heat goes from the water back to the outdoor unit
DEFROSTING = f"items.{HPX['defrost']}.state === 'ON'"
BUH_ON = f"(items.{HPX['buh1']}.state === 'ON' || items.{HPX['buh2']}.state === 'ON')"
BSH_ON = f"items.{HPX['bsh']}.state === 'ON'"
SUPPLY, RETURN, REFRIGERANT = "#e57373", "#64b5f6", "#ba68c8"
SPACE_C, DHW_C, STANDBY_C = "#ffb74d", "#e57373", "#b0bec5"
ELECTRIC_C, COP_C = "#ffa726", "#66bb6a"  # the heat pump card's electricity and COP


def grad(id_, stops, vertical=True):
    return svg("linearGradient", [svg("stop", offset=o, **{"stop-color": c, "stop-opacity": op}) for o, c, op in stops],
               id=id_, x1="0", y1="0", x2="0" if vertical else "1", y2="1" if vertical else "0")


def wall_unit_node(cx, cy):
    """Indoor unit: display, backup heater (lit on BUH step 1 or 2) and pump (lit while it runs)."""
    return [ring(cx, cy, "#64b5f6"),
            svg("rect", x=cx - 11, y=cy - 17, width=22, height=34, rx=3, **stroke(1.6)),
            svg("rect", x=cx - 7, y=cy - 13, width=14, height=6, rx=1, fill="#37474f"),
            svg("path", d=f"M{cx - 8},{cy + 1} l2.7,-3 l2.7,6 l2.7,-6 l2.7,6 l2.7,-6 l2.7,6 l1.1,-3",
                **stroke(1.6, f"={BUH_ON} ? '#ff8a65' : '#9e9e9e'")),
            svg("circle", cx=cx, cy=cy + 10, r=3.5, **stroke(1.4, f"={PUMP_ON} ? '#64b5f6' : '#9e9e9e'"))]


def valve_node(cx, cy):
    """The three-way valve: the inlet from the wall unit at the right, the port to the tank at the left, the port to
    the heating riser at the top. The open outlet is filled orange, the closed one hollow and faint, so its position
    shows: up to the heating circuits, or left to the tank for hot water."""
    to_tank, to_heating = f"={DHW_MODE} ? '#fb8c00' : 'none'", f"={DHW_MODE} ? 'none' : '#fb8c00'"
    faint = lambda tank: f"={DHW_MODE} ? '{1 if tank else 0.4}' : '{0.4 if tank else 1}'"
    return [ring(cx, cy, "#ffb74d"),
            svg("polygon", points=f"{cx - 12},{cy - 6} {cx},{cy} {cx - 12},{cy + 6}",
                **stroke(1.4, fill=to_tank, **{"stroke-opacity": faint(True)})),
            svg("polygon", points=f"{cx + 12},{cy - 6} {cx},{cy} {cx + 12},{cy + 6}", **stroke(1.4, fill="#ffe0b2")),
            # the third port points up to the heating riser, the actuator hangs below
            svg("polygon", points=f"{cx - 6},{cy - 12} {cx},{cy} {cx + 6},{cy - 12}",
                **stroke(1.4, fill=to_heating, **{"stroke-opacity": faint(False)})),
            svg("line", x1=cx, y1=cy, x2=cx, y2=cy + 11, **stroke(1.6)),
            svg("rect", x=cx - 5, y=cy + 11, width=10, height=5, rx=1, **stroke(1.4))]


tank_top = (f"={num(HPX['tank'])} >= 50 ? '#ef9a9a' : {num(HPX['tank'])} >= 40 ? '#ffab91' : "
            f"{num(HPX['tank'])} >= 30 ? '#ffe0b2' : '#bbdefb'")
# the tank's temperature below it: reddish above 50 °C, orange from 40, yellow from 35, bluish below
tank_text = (f"=['NULL', 'UNDEF'].includes(items.{HPX['tank']}.state) ? 'currentColor' : {num(HPX['tank'])} > 50 ? "
             f"'#e57373' : {num(HPX['tank'])} >= 40 ? '#fb8c00' : {num(HPX['tank'])} >= 35 ? '#fbc02d' : '#64b5f6'")


def tank_layers(id_):
    """The tank's water in three layers, as hot water stratifies: the top in its temperature's colour, a warm middle,
    cool blue below; hard steps, the svg's gradient of that id."""
    return grad(id_, [(o, c, "0.9") for o, c in [("0%", tank_top), ("33%", tank_top), ("33%", "#ffcc80"),
                                                   ("66%", "#ffcc80"), ("66%", "#bbdefb"), ("100%", "#bbdefb")]])


# the tank charges while the compressor heats it (water flowing with the valve on hot water, outside a defrost, which
# takes heat back out of the tank) or while its booster heater heats
TANK_CHARGING = f"(({TANK_FLOW} && {COMPRESSOR} && !({DEFROSTING})) || {BSH_ON})"
# bubbles rising in the tank while it charges (user, 2026-10-14): x from the tank's middle, phase, seconds per rise;
# differing durations, so the bubbles never rise in step, and phases by their delays as the pipes' dots. Along its
# rise a bubble fades in, then out under the tank's top, and grows from BUBBLE_R to 2.1 (bubble_keyframes)
TANK_BUBBLES = [(-4, 0, 2.6), (2, 0.5, 3.1), (-1, 0.25, 2.3), (4, 0.75, 2.9)]
BUBBLE_R = 0.9


def tank_bubbles(cx, cy):
    """Bubbles rising in the tank at (cx, cy) while it charges, by its compressor or its booster heater: each from
    just above the bottom to just under the top, swaying a little, fading in and out and growing as it rises."""
    mid, bottom, top = cx - 7, cy + 11, cy - 12
    bubbles = []
    for dx, o, dur in TANK_BUBBLES:
        # the rise is the keyframes' (bubble_keyframes, swaying to the right first from the left half), from the
        # bottom, o of it on at the start
        bubbles.append(animated(svg("circle", cx=mid + dx, cy=bottom, r=BUBBLE_R, fill="#ffffff", opacity=0,
                                    stroke="rgba(0, 0, 0, 0.35)", **{"stroke-width": 0.6}),
                                "a-bubble-l" if dx < 0 else "a-bubble-r",
                                **{"animation-duration": f"{dur}s", "animation-delay": f"{-o * dur:.2f}s"}))
    return svg("g", bubbles, visible=f"={TANK_CHARGING}")


def tank_node(cx, cy, gradient="hpTank"):
    """TWL tank in layers (tank_layers, the svg's gradient of that id; the user's pick of the variants, 2026-10-03),
    faint lines between them, bubbles rising in it while it charges (tank_bubbles); the Effect Heater stands beside it,
    as it is mounted, joined by its two pipes: cold water from the tank's bottom into its foot, hot water from its head
    back into the tank's top. While it heats it is lit and its pipes run blue and red."""
    on = BSH_ON
    return [ring(cx, cy, "#e57373"),
            svg("rect", x=cx - 15, y=cy - 17, width=16, height=34, rx=8, **stroke(1.5, fill=f"url(#{gradient})")),
            *[svg("line", x1=cx - 13, y1=cy + y, x2=cx - 1, y2=cy + y, **stroke(0.8, opacity="0.5")) for y in (-6, 5)],
            tank_bubbles(cx, cy),
            svg("path", d=f"M{cx + 1},{cy + 9} H{cx + 8}", **stroke(1.4, f"={on} ? '{RETURN}' : 'currentColor'")),
            svg("path", d=f"M{cx + 11.5},{cy - 6} V{cy - 12} H{cx + 0.5}",
                **stroke(1.4, f"={on} ? '{SUPPLY}' : 'currentColor'", **{"stroke-linejoin": "round"})),
            svg("rect", x=cx + 8, y=cy - 6, width=7, height=18, rx=3.5, **stroke(1.2, fill=f"={on} ? '#ff8a65' : 'none'"))]


def tank_source_badge(cx, cy):
    """The tank's badge, upper right on the ring of its node at (cx, cy): where its heat comes from, a bolt in the
    heater red while its booster heater heats, else the heat pump in the tank ring's own colour, filled while the
    compressor charges the tank, only tinted while neither does."""
    xy = round(cx + ON_RING, 1), round(cy - ON_RING, 1)
    pump = ring_badge(*xy, "heat_pump", "#e57373", f"({TANK_FLOW} && {COMPRESSOR})")
    pump["config"]["visible"] = f"=!({BSH_ON})"
    heater = ring_badge(*xy, "electric_bolt", HEATER_RED, "true")
    heater["config"]["visible"] = f"={BSH_ON}"
    return [pump, heater]


# the floor loops' pipe, from the leaving water's red to the return's blue
LOOP_STOPS = [("0%", SUPPLY, "1"), ("100%", RETURN, "1")]


def floor_node(cx, cy, gradient="hpLoopV"):
    """Floor heating loops, the pipe in the svg's gradient of that id (LOOP_STOPS)."""
    return [ring(cx, cy, "#f48fb1"),
            svg("path", d=f"M{cx - 15},{cy - 10} H{cx + 15} V{cy - 3} H{cx - 15} V{cy + 4} H{cx + 15} V{cy + 11} H{cx - 15}",
                **stroke(2, f"url(#{gradient})", **{"stroke-linejoin": "round"}))]


def radiator_node(cx, cy):
    fins = [svg("line", x1=cx - 9 + 6 * i, y1=cy - 7, x2=cx - 9 + 6 * i, y2=cy + 7, **stroke(1.6)) for i in range(4)]
    return [ring(cx, cy, "#ffab91"),
            svg("rect", x=cx - 14, y=cy - 11, width=28, height=22, rx=4, **stroke(1.6)), *fins]


def hp_text(x, y, content, size, weight="normal", anchor="middle", opacity="1", color="currentColor"):
    return svg("text", x=x, y=y, content=content, fill=color,
               **{"font-size": size, "font-weight": weight, "text-anchor": anchor, "opacity": opacity})


def path_points(d):
    """The corners of a polyline of absolute M, L, H and V commands."""
    points, x, y = [], 0, 0
    for cmd, args in re.findall(r"([MLHV])\s*([-\d.,\s]+)", d):
        nums = [float(v) for v in re.split(r"[\s,]+", args.strip()) if v]
        if cmd in "ML":
            x, y = nums[0], nums[1]
        elif cmd == "H":
            x = nums[0]
        else:
            y = nums[0]
        points.append((x, y))
    return points


def reversed_path(d):
    """A polyline of absolute M, L, H and V commands, drawn from its other end."""
    return "M" + " L".join(f"{px:g},{py:g}" for px, py in reversed(path_points(d)))


# every pipe's dots keep the same spacing, so a long pipe has more of them, not further apart ones, a short one at
# least one (user, 2026-10-08: the basement's short pipes no longer carry two). They all run at the same speed, which
# follows the water's flow on the water pipes and the compressor's frequency on the refrigerant's, in steps, as a
# changed duration restarts the animation
DOT_SPACING = 40  # units between two dots
HP_ORBIT = ORBIT  # the ring round every device, as in the energy flow
DOT_SPEEDS = [20, 35, 50, 65, 80]  # units per second, one per step
FLOW_STEPS = [6, 12, 18, 24]  # l/min
# the compressor's range, from its lowest frequency to its highest (HZ_FULL), in as many equal steps as there are speeds
# (user, 2026-10-25: 8 to 74 Hz)
HZ_MIN = 8
FREQUENCY_STEPS = [round(HZ_MIN + (HZ_FULL - HZ_MIN) * k / len(DOT_SPEEDS)) for k in range(1, len(DOT_SPEEDS))]  # Hz


def hp_route(d, color, active, reverse=None, pace=None, least=1):
    """Pipe along a polyline with dots running in its drawing direction while `active`, the other way while `reverse`
    holds; one dot per DOT_SPACING of its length, `least` at least, at a speed from DOT_SPEEDS by `pace`, a (value,
    steps) pair. The dots are spaced by their delays, as on the energy flow's links."""
    points = path_points(d)
    length = sum(math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in zip(points, points[1:]))
    count = max(least, round(length / DOT_SPACING))
    value, bins = pace
    dur = steps(value, bins, [round(length / speed, 2) for speed in DOT_SPEEDS])
    return [svg("path", d=d, **stroke(3, color, opacity=f"={active} ? '0.55' : '0.18'",
                                      **{"stroke-linejoin": "round"})),
            *runners(points, color, dur, active, count, reverse=reverse)]


def rounded_polygon(points, r):
    """Closed path through `points` with every corner rounded by a quadratic curve of about radius r."""
    n = len(points)
    parts = []
    for i in range(n):
        (px, py), (cx, cy), (nx, ny) = points[i - 1], points[i], points[(i + 1) % n]
        def toward(ax, ay):
            dx, dy = ax - cx, ay - cy
            length = math.hypot(dx, dy)
            return round(cx + dx / length * r, 2), round(cy + dy / length * r, 2)
        a, b = toward(px, py), toward(nx, ny)
        parts.append(f"{'M' if i == 0 else 'L'}{a[0]},{a[1]} Q{cx},{cy} {b[0]},{b[1]}")
    return " ".join(parts) + " Z"


# vertical layout: eaves 162 (ridge 137, a flat pitch), upper/ground floor at 270, ground level at 386; the floors'
# nodes sit in the middle of their level, the basement's below the radiators' branch that runs across its top.
# The house runs from 100 to 550 and bounds the drawing: the outdoor unit sits on the right slope of the roof
# with its values to its left, the refrigerant runs down inside the right wall to the wall unit. 450 units wide, as
# narrow as the floors' tiles and nodes allow, so a phone shows it larger (user, 2026-10-08).
EAVE, RIDGE, FLOOR_1, GROUND_LEVEL = 162, 137, 270, 386
UPPER_Y, GROUND_Y = (EAVE + FLOOR_1) // 2, (FLOOR_1 + GROUND_LEVEL) // 2
# the basement from the top: the radiators' branch with its dots (4.5) 10 units under the ground level's line, the
# devices' badges (39 units above their middle) 10 under those dots, the floor 18.5 under their rings
BRANCH_Y = GROUND_LEVEL + 16
BASEMENT_Y = BRANCH_Y + 54
BOTTOM = BASEMENT_Y + 50
LEFT, RIGHT = 100, 550
# the house's outer edges, its outline 2 wide: the drawing's edges, and the outer edges of the tiles flush with its
# walls (user, 2026-10-08: they line up with the figures' tiles above it on a phone)
OUTER_LEFT, OUTER_RIGHT = LEFT - 1, RIGHT + 1
TILE_ROW = 17  # from one row of a tile to the next
# the floors' tiles stand as far from the outer wall as the ground floor's (three rows) from its floor and ceiling
# lines, about 14, and reach to 14 units before their floor loops' rings: 153 wide, room for Luftfeuchtigkeit 100 %
FLOOR_TILE_X = round(LEFT + 1 + ((GROUND_LEVEL - 1.5) - (FLOOR_1 + 0.7) - (35 + 3 * TILE_ROW)) / 2)
# the outdoor unit on the right slope of the roof, its ring at rest flush with the house's outer edge, to half a unit
# (user, 2026-10-09; its badge stands out over the edge); the refrigerant down inside the right wall from the unit's
# ring, its pipe (3 wide) as far from the wall's inner edge as the floors' tiles from the left one's (user,
# 2026-10-09), so the room's tiles beside it grow
OUT = (round(2 * (OUTER_RIGHT - RING_R - RING_W / 2)) / 2, 102)
REFRIGERANT_X = RIGHT - 1 - (FLOOR_TILE_X - (LEFT + 1)) - 3 / 2
REFRIGERANT_START = round(math.sqrt(ORBIT ** 2 - (REFRIGERANT_X - OUT[0]) ** 2))  # below the unit, on its ring
# the basement's four devices evenly spaced from the radiators to the wall unit, the radiators' ring as far from the
# left wall as the wall unit's from the right one, 78 units in from it (where it stood beside the refrigerant line
# before that moved out); the floor loops above, left of the riser, 28 units of pipe from it
WALL_X = RIGHT - 78
RADIATORS_X = LEFT + RIGHT - WALL_X
RADIATORS, TANK, VALVE, WALL = ((round(RADIATORS_X + (WALL_X - RADIATORS_X) * k / 3), BASEMENT_Y) for k in range(4))
GROUND_FH, UPPER_FH = (VALVE[0] - 60, GROUND_Y), (VALVE[0] - 60, UPPER_Y)
HOUSE = 0.4  # outline opacity

# the heating water's pressure outside the range of 1 to 2,5 bar (no value is not out of range)
WATER_PRESSURE_BAD = (f"(!['NULL', 'UNDEF'].includes(items.{HPX['water_pressure']}.state) && "
                      f"({num(HPX['water_pressure'])} < 1 || {num(HPX['water_pressure'])} > 2.5))")
ROOM_X = (VALVE[0] + REFRIGERANT_X) / 2  # the middle of the room right of the riser, where its tiles sit
ROOM_TILE_W = REFRIGERANT_X - VALVE[0] - 2 * 13  # those tiles 13 from the riser and from the refrigerant line
# the ground floor's free middle, between the lower edge of its floor line (1.4 wide) and the upper edge of the
# green ground level (3 wide)
GROUND_MID = (FLOOR_1 + 0.7 + GROUND_LEVEL - 1.5) / 2
# the floors' tiles up to 14 units before their floor loops' rings
FLOOR_TILE_W = round(UPPER_FH[0] - ORBIT - RING_MAX / 2 - 14 - FLOOR_TILE_X)


def percent(item):
    """A humidity in whole per cent, as the Netatmo reports it; Tado's has two decimals, the AIR-1's one."""
    return f"(['NULL', 'UNDEF'].includes(items.{item}.state) ? '–' : {fixed(num(item), 0)} + ' %')"


# the tiles' places (centre x, top, width): the outdoor unit's tile beside the unit, as far above the roof as the
# indoor unit's below the basement floor, the control's level with it, flush with the left wall; the refrigerant's and the heating circuit's between riser and refrigerant line; the
# floors' left of their loops; the tank's and the indoor unit's below the house, flush with its walls
TILE_GAP = 12  # between a tile and the house's outline next to it, as below the basement floor
OUTDOOR_RIGHT = OUT[0] - HP_ORBIT - TILE_GAP  # the outdoor unit's tile ends that far from the unit's grey ring


def roof_y(x):
    """The roof's outline at x."""
    return RIDGE + abs(x - (LEFT + RIGHT) / 2) / ((RIGHT - LEFT) / 2) * (EAVE - RIDGE)


OUTDOOR_TILE = (OUTDOOR_RIGHT - 176 / 2,
                round(roof_y(OUTDOOR_RIGHT - 176) - TILE_GAP - (35 + 5 * TILE_ROW)), 176)
CONTROL_TILE = (OUTER_LEFT + 176 / 2, OUTDOOR_TILE[1], 176)
REFRIGERANT_TILE = (ROOM_X, 170, ROOM_TILE_W)
CIRCUIT_TILE = (ROOM_X, round(GROUND_MID - (35 + 3 * TILE_ROW) / 2), ROOM_TILE_W)
UPPER_TILE = (FLOOR_TILE_X + FLOOR_TILE_W / 2, round(UPPER_Y - (35 + 2 * TILE_ROW) / 2), FLOOR_TILE_W)
GROUND_TILE = (FLOOR_TILE_X + FLOOR_TILE_W / 2, round(GROUND_MID - (35 + 3 * TILE_ROW) / 2), FLOOR_TILE_W)
TANK_TILE = (OUTER_LEFT + 214 / 2, BOTTOM + 12, 214)
INDOOR_TILE = (OUTER_RIGHT - 156 / 2, BOTTOM + 12, 156)
# viewBox: x, y, width, height; from the house's outer edge on the left to the one on the right, 7 units above the
# upper tiles, 6 below the lower (three rows each)
HP_VB = (OUTER_LEFT, OUTDOOR_TILE[1] - 7, OUTER_RIGHT - OUTER_LEFT,
         BOTTOM + 12 + 35 + 3 * TILE_ROW + 6 - (OUTDOOR_TILE[1] - 7))


DAY_HEATING_SEASON = 8  # °C 24-hour mean from which a decision gives day mode, SEASON_AVG there
# whether the day heating regulates, from the state its rule sets (heatpump_day_heating_state): An in day mode, by
# day and at night, Aus in normal mode, while paused and with the whole automation off, a dash while the state is
# not known yet (NULL after a restart); user, 2026-12-18: only An or Aus instead of the phase with its offset
DAY_HEATING_ON = ("(['day', 'night'].includes(items.heatpump_day_heating_state.state) ? 'An' : "
                  "['normal', 'off'].includes(items.heatpump_day_heating_state.state) ? 'Aus' : '–')")



def hp_tile(cx, y, w, title, icon, color, on, rows, state=None):
    """A tile of the drawing, built like the switch tiles under the energy flow: a rounded card, faintly grey, tinted
    and outlined in its colour while `on`; its icon and title at the top left, then a row
    per (name, value, colour), the name small at the left, raised so the middle of its capitals meets the middle of
    the value's digits, the value bold at the right. Centred on cx from y, w wide, 35 + 17 per row high; state, an
    expression, stands at the top right where given."""
    x = cx - w / 2
    out = [svg("rect", x=x, y=y, width=w, height=35 + TILE_ROW * len(rows), rx=12,
               style={"fill": f"={on} ? '{rgba(color, 0.2)}' : '{TILE_BG}'"},
               stroke=f"={on} ? '{rgba(color, 0.6)}' : 'none'", **{"stroke-width": 1.5}),
           glyph(x + 19, y + 16, icon, 18, f"={on} ? '{color}' : 'currentColor'"),
           hp_text(x + 34, y + 21, title, 13, "600", anchor="start"),
           *([hp_text(x + w - 10, y + 21, state, 11, "700", anchor="end", opacity="0.7")] if state else [])]
    for k, (name, value, value_color) in enumerate(rows):
        base = y + 42 + TILE_ROW * k
        out += [hp_text(x + 10, base - 1.85, name, 11, anchor="start", opacity="0.7"),
                hp_text(x + w - 10, base, value, 15, "700", anchor="end", color=value_color)]
    return out


WATER_PACE = (num(HPX["flow"]), FLOW_STEPS)


def hp_orbit(xy, color, active, share=None, share_color=None):
    """A node's ring as in the energy flow; while `active` pulsing in the node's colour, softly where a share fills
    part of it (from 1 % on, in share_color, an expression, or the node's colour), the share's arc pulsing in step
    with it."""
    arc = f"({share}) > 0.01" if share else "false"
    return [track(*xy), active_ring(xy, color, active, arc)] + \
        ([share_orbit(xy, share, share_color or color, 0.01, active)] if share else [])


def hp_node(kind, xy, tank_id="hpTank", loop_id="hpLoopV"):
    """A device of the drawing at xy, drawn like the energy flow's nodes, as (its ring, its drawing, its badges); shared
    by the drawing, the heating card and the heads of the popups the drawing opens (user, 2026-10-14), so a device
    looks and moves alike everywhere. Its grey ring pulses while it works: the outdoor unit's filled by the
    compressor's frequency; the wall unit's by the water's flow, red while its backup heater runs; the tank's by its
    temperature; the heating circuits' by the leaving water while they carry it. Badges upper right on the rings,
    clear of the pipes: the outdoor unit's says what its ring shows, the compressor's frequency (Hz as text), filled
    while it runs; the wall unit's the water's flow, filled while water flows (user, 2026-10-04), the red bolt instead
    while its backup heater runs; the tank's, as in the heating card, where its heat comes from. tank_id and loop_id:
    the ids of the svg's gradients of the tank's layers (tank_layers) and of the floor loops (LOOP_STOPS)."""
    corner = round(xy[0] + ON_RING, 1), round(xy[1] - ON_RING, 1)
    if kind == "outdoor":
        return (hp_orbit(xy, "#fb8c00", COMPRESSOR, f"{num(HPX['hz'])} / {HZ_FULL}"),
                [flow_node("heat-pump", xy, num(HPX["circuit"]), frequency=num(HPX["hz"]))],
                [ring_badge(*corner, "Hz", HP_ORANGE, COMPRESSOR, text=True)])
    if kind == "indoor":
        return (hp_orbit(xy, "#64b5f6", PUMP_ON, f"{num(HPX['flow'])} / {FLOW_FULL}",
                         f"={BUH_ON} ? '#e53935' : '#64b5f6'"),
                wall_unit_node(*xy),
                [shown(ring_badge(*corner, "water", "#64b5f6", f"{num(HPX['flow'])} > 0"), f"=!{BUH_ON}"),
                 shown(ring_badge(*corner, "bolt", HEATER_RED, "true"), f"={BUH_ON}")])
    if kind == "valve":
        return hp_orbit(xy, "#ffb74d", PUMP_ON), valve_node(*xy), []
    if kind == "tank":
        return (hp_orbit(xy, "#e57373", f"({TANK_FLOW} || {BSH_ON})",
                         f"({num(HPX['tank'])} - {TANK_EMPTY}) / {TANK_FULL - TANK_EMPTY}"),
                tank_node(*xy, tank_id), tank_source_badge(*xy))
    if kind == "radiators":
        return hp_orbit(xy, "#ffab91", HEATING_FLOW, CIRCUIT_SHARE), radiator_node(*xy), []
    if kind == "floor":
        return hp_orbit(xy, "#f48fb1", HEATING_FLOW, CIRCUIT_SHARE), floor_node(*xy, loop_id), []
    raise ValueError(kind)


# the drawing's devices where they are
HP_DEVICES = [("outdoor", OUT), ("indoor", WALL), ("valve", VALVE), ("tank", TANK), ("radiators", RADIATORS),
              ("floor", GROUND_FH), ("floor", UPPER_FH)]
HP_NODES = [hp_node(kind, xy) for kind, xy in HP_DEVICES]

hp_svg = svg("svg", [
    svg("defs", [grad("hpLoopV", LOOP_STOPS), tank_layers("hpTank")]),
    # the house as one outline without eaves, corners rounded like the cards; ground level marked inside
    svg("path", d=rounded_polygon([(LEFT, BOTTOM), (LEFT, EAVE), ((LEFT + RIGHT) / 2, RIDGE), (RIGHT, EAVE),
                                   (RIGHT, BOTTOM)], 12),
        **stroke(2, opacity=str(HOUSE), **{"stroke-linejoin": "round"})),
    svg("line", x1=LEFT + 1, y1=FLOOR_1, x2=RIGHT - 1, y2=FLOOR_1, **stroke(1.4, opacity="0.25")),
    svg("line", x1=LEFT + 2, y1=GROUND_LEVEL, x2=RIGHT - 2, y2=GROUND_LEVEL, **stroke(3, "#a5d6a7")),
    # pipes, drawn in flow direction: refrigerant from the roof down inside the wall, supply riser with one
    # branch per level; during a defrost the dots run back, as the heat goes from the water to the outdoor unit
    *hp_route(f"M{REFRIGERANT_X},{OUT[1] + REFRIGERANT_START} V{WALL[1]} H{WALL[0] + 30}", REFRIGERANT, COMPRESSOR,
              reverse=DEFROSTING, pace=(num(HPX["hz"]), FREQUENCY_STEPS)),
    *hp_route(f"M{WALL[0] - 30},{WALL[1]} H{VALVE[0] + 30}", SUPPLY, PUMP_ON, reverse=DEFROSTING, pace=WATER_PACE),
    *hp_route(f"M{VALVE[0] - 30},{VALVE[1]} H{TANK[0] + 30}", SUPPLY, TANK_FLOW, reverse=DEFROSTING, pace=WATER_PACE),
    *hp_route(f"M{VALVE[0]},{VALVE[1] - 30} V{UPPER_FH[1]} H{UPPER_FH[0] + 30}", SUPPLY, HEATING_FLOW,
              reverse=DEFROSTING, pace=WATER_PACE),
    *hp_route(f"M{VALVE[0]},{GROUND_FH[1]} H{GROUND_FH[0] + 30}", SUPPLY, HEATING_FLOW, reverse=DEFROSTING,
              pace=WATER_PACE),
    *hp_route(f"M{VALVE[0]},{BRANCH_Y} H{RADIATORS[0]} V{RADIATORS[1] - 30}", SUPPLY, HEATING_FLOW,
              reverse=DEFROSTING, pace=WATER_PACE),
    # the devices (hp_node): every ring first, over the pipes they hide, then the drawings, then the badges on top
    *[part for orbit, _, _ in HP_NODES for part in orbit],
    *[part for _, drawing, _ in HP_NODES for part in drawing],
    *[part for _, _, badges in HP_NODES for part in badges],
    # the outdoor unit's tile in the sky left of it, clear of the roof: the power of its own circuit, the compressor's
    # frequency, both its outdoor sensors (the one the control reads, its air sensor) and the middle of its heat
    # exchanger; Abtauen during a defrost. 176 wide, so Abtauen at its top right clears the title
    *hp_tile(*OUTDOOR_TILE, "Außengerät", "heat_pump", "#fb8c00", COMPRESSOR, [
        ("Leistung", f"={kw2(HPX['circuit'])}", "#fb8c00"),
        ("Verdichter", f"={disp(HPX['hz'])}", "currentColor"),
        ("Außen", f"={disp(HPX['outdoor'])}", "currentColor"),
        ("Außenluft", f"={disp(HPX['outdoor_air'])}", "currentColor"),
        ("Wärmetauscher", f"={disp(HPX['exchanger'])}", "currentColor")],
             state=f"=items.{HPX['defrost']}.state === 'ON' ? 'Abtauen' : ''"),
    # the control's tile flush with the left wall: whether heating and hot water are on (Boost while the powerful
    # mode runs), the Smart Grid state, whether the day heating regulates (user, 2026-11-21: instead of the switch)
    # and the outdoor mean its heating curve works with (user, 2026-10-09); tinted while the grid asks for something
    *hp_tile(*CONTROL_TILE, "Regelung", "tune", "#fb8c00", "items.espaltherma_smart_grid.state !== '0'", [
        ("Heizung", "=items.pyaltherma_climate_control_power.state === 'ON' ? 'An' : 'Aus'", "currentColor"),
        ("Warmwasser", "=items.pyaltherma_dhw_powerful.state === 'ON' ? 'Boost' : "
                       "items.pyaltherma_dhw_power.state === 'ON' ? 'An' : 'Aus'", "currentColor"),
        ("Smart Grid", "=(" + " : ".join(f"items.espaltherma_smart_grid.state === '{v}' ? '{t}'" for v, t in
                                          [("1", "Sperre"), ("2", "Empfehlung"), ("3", "Befehl")]) + " : 'Normal')",
         "currentColor"),
        ("Tagheizung", f"={DAY_HEATING_ON}", "currentColor"),
        (f"Außen {HP_AVG_NAME}", f"={disp(HPX['outdoor_avg'])}", "currentColor")]),
    # right of the riser, centred between it and the refrigerant line: the refrigerant in the upper floor, between
    # its sloping ceiling and its floor, the heating circuit in the ground floor
    *hp_tile(*REFRIGERANT_TILE, "Kältemittel", "severe_cold", REFRIGERANT, COMPRESSOR, [
        ("Heißgas", f"={disp(HPX['hot_gas'])}", "currentColor"),
        ("Flüssig", f"={disp(HPX['refrigerant'])}", "currentColor"),
        ("Druck", f"={disp(HPX['pressure'])}", "currentColor")]),
    # the heating circuit's tile: the leaving water's setpoint (the curve with the offset, lowered while the cycle
    # guard holds the starts back) over the leaving and inlet water (user, 2026-10-13: instead of the water's heat)
    *hp_tile(*CIRCUIT_TILE, "Heizkreis", "waves", SUPPLY, HEATING_FLOW, [
        ("VL-Soll", f"={disp('espaltherma_leaving_water_setpoint')}", "currentColor"),
        ("Vorlauf", f"={disp(HPX['supply'])}", SUPPLY), ("Rücklauf", f"={disp(HPX['return'])}", RETURN)]),
    # the floors' climate left of their floor loops, tinted while those carry water:
    # the upper floor's from its Tado zone (temperature and humidity; user, 2026-11-26: instead of the air
    # conditioner's temperature in 0.5 K steps), the ground floor's from the heat pump's room sensor (temperature)
    # and the Apollo AIR-1 beside it (humidity, CO₂; user, 2026-11-11: instead of the Netatmo station)
    *hp_tile(*UPPER_TILE, "Obergeschoss", "bed",
             "#f48fb1", HEATING_FLOW, [
        ("Temperatur", f"={disp('tado_temperature')}", "currentColor"),
        ("Luftfeuchtigkeit", f"={percent('tado_humidity')}", "currentColor")]),
    *hp_tile(*GROUND_TILE, "Erdgeschoss", "weekend",
             "#f48fb1", HEATING_FLOW, [
        ("Temperatur", f"={disp(HPX['indoor'])}", "currentColor"),
        ("Luftfeuchtigkeit", f"={percent('apollo_air_1_humidity')}", "currentColor"),
        ("CO₂", f"={disp('apollo_air_1_co2')}", "currentColor")]),
    # below the house, flush with its walls, the tank's and the indoor unit's tiles: the tank's temperature,
    # its setpoint and its booster heater, at work while it charges or heats; the indoor unit's flow, the circuit's
    # pressure (red outside its range) and the backup heater, at work while the pump runs; no electrical power
    # (user, 2026-10-13), the outdoor unit's tile has the circuit's
    *hp_tile(*TANK_TILE, "Warmwasserspeicher", "propane_tank", DHW_C, f"({TANK_FLOW} || {BSH_ON})", [
        ("Temperatur", f"={disp(HPX['tank'])}", tank_text), ("Soll", f"={disp(HPX['tank_set'])}", "currentColor"),
        ("Zusatzheizung", f"={BSH_ON} ? {kw2(HPX['bsh_power'])} : 'Aus'", "currentColor")]),
    *hp_tile(*INDOOR_TILE, "Innengerät", "hvac", "#64b5f6", PUMP_ON, [
        ("Durchfluss", f"={disp(HPX['flow'])}", "currentColor"),
        ("Druck", f"={disp(HPX['water_pressure'])}", f"={WATER_PRESSURE_BAD} ? '#e57373' : 'currentColor'"),
        ("Heizstab", f"={BUH_ON} ? {kw2(HPX['buh_power'])} : 'Aus'", "currentColor")]),
], viewBox=" ".join(map(str, HP_VB)), width="100%", style={"display": "block", "overflow": "visible"})


def stat_tile(title, value, color, icon, popup):
    """A figure of the heat pump card: a value tile sized by the width of its row (a container): a tenth larger than
    elsewhere where the row is as wide as the drawing, smaller down to 11.9 px in a narrow card or on a phone, where a
    power still fits. A tap opens its quick popup."""
    tile = comp("widget:value-tile", {"title": title, "value": value, "icon": f"material:{icon}", "color": color,
                                      "fontSize": "clamp(11.9px, 2.93cqw, 15.4px)"})
    link = hp_popup_link({"position": "absolute", "inset": "0", "display": "block", "border-radius": "12px"}, popup)
    return div([tile, link], **{"position": "relative", "min-width": "0"})


PART_GAP = 1.6  # per cent of a ring left free between two of its parts


def part_shares(total, parts):
    """(key, name, value, colour, share, before) per part (key, name, value, colour): its per cent of total and the
    per cent of the parts before it, clamped so they never add up beyond 100; 0 while the total is."""
    out, before = [], "0"
    for key, name, value, color in parts:
        share = f"({total} > 0 ? Math.max(0, Math.min(100 * {value} / {total}, 100 - {before})) : 0)"
        out.append((key, name, value, color, share, before))
        before = f"({before} + {share})"
    return out


def parts_ring(total, split, size=66):
    """A day's energy (total, a value expression in kWh) as a ring of its parts (part_shares()): each an arc in its
    colour, clockwise from the top, PART_GAP apart, the total inside; an arc's tooltip names the part with its kWh,
    hovering it lifts the part wherever its key stands in the hover group (hover_group()). Grey while nothing counts."""
    arcs = []
    for key, name, value, color, share, before in split:
        # its own transform lifts it, so the turn to the top sits on the group around the arcs
        arcs.append(svg("circle", [svg("title", content=f"='{name} · ' + {fixed(value, 1)} + ' kWh'")],
                        visible=f"={share} > 0.05", cx=25, cy=25, r=20, fill="none", stroke=color, pathLength=100,
                        style={"transform-box": "fill-box", "transform-origin": "center"},
                        **{"class": f"wedge k k-{key}", "stroke-width": 7,
                           "stroke-dasharray": f"=Math.max(0, {share} - ({share} < 99.9 ? {PART_GAP} : 0))"
                                               f".toFixed(2) + ' 100'",
                           "stroke-dashoffset": f"=(-({before} + {PART_GAP / 2})).toFixed(2)"}))
    return svg("svg", [svg("circle", cx=25, cy=25, r=20, fill="none", stroke="rgba(127, 127, 127, 0.25)",
                           visible=f"={total} <= 0", **{"stroke-width": 7}),
                       svg("g", arcs, transform="rotate(-90 25 25)"),
                       svg_text(25, 26.5, f"={fixed(total, 1)}", 11, "700"),
                       svg_text(25, 34, "kWh", 6, opacity="0.6")],
               viewBox="0 0 50 50", width=size, height=size,
               style={"display": "block", "flex": "0 0 auto", "overflow": "visible"})


def split_ring(title, total_item, parts, better, named=False):
    """Today's energy as a ring of its parts (key, name, value expression, colour; parts_ring()) in a small card
    (user, 2026-11-09: rings, after pies with their shares written in looked bad); beside it the title, each part's
    share in per cent behind a dot in its colour (from 1 %), with its name and kWh where named (no legend names them),
    and the pill against yesterday; hovering a share lifts its part as hovering its arc does."""
    total = num(total_item)
    split = part_shares(total, parts)
    ring_ = parts_ring(total, split)
    # a name as a literal of its own, which the repository's English texts translate whole
    text = (lambda name, value, share: f"=Math.round({share}) + ' % ' + '{name}' + ' · ' + {fixed(value, 1)} + ' kWh'"
            ) if named else (lambda name, value, share: f"=Math.round({share}) + ' %'")
    shares = div([keyed(f"item k k-{key}",
                        [div([], **{"width": "8px", "height": "8px", "border-radius": "50%", "background": color}),
                         label(text(name, value, share), **{"font-size": "12px", "opacity": "0.85",
                                                            "white-space": "nowrap"})],
                        visible=f"=Math.round({share}) >= 1",
                        style={"display": "flex", "align-items": "center", "gap": "4px"})
                  for key, name, value, color, share, _ in split],
                 **{"display": "flex", "flex-wrap": "wrap", "gap": "2px 12px" if named else "2px 8px"})
    # the pill never reaches past the card; where a card leaves too little room it is cut short
    chip = vt_chip(*day_change(total_item, better))
    chip["config"]["style"].update({"max-width": "100%", "overflow": "hidden", "text-overflow": "ellipsis"})
    texts = div([label(title, **VT_TITLE), shares, chip],
                **{"display": "flex", "flex-direction": "column", "gap": "4px", "min-width": "0"})
    return div([ring_, texts], **{"display": "flex", "align-items": "center", "gap": "14px", "padding": "10px 12px",
                                  "border-radius": "12px", "background": TILE_BG, "min-width": "0"})


# the electricity each day's COP is a ratio of: its pill shows where yesterday's had a base, coloured once today's has
COP_BASE = {"espaltherma_dcop": "espaltherma_energy_today", "espaltherma_dcop_space": "espaltherma_energy_space_today",
            "espaltherma_dcop_dhw": "espaltherma_energy_dhw_today"}
# the value a day's COP fills its ring at in its popup
COP_FULL = 6
# the heat each day's COP is the ratio of, beside its electricity (COP_BASE) in its popup
COP_HEAT = {"espaltherma_dcop": "espaltherma_heating_energy_today",
            "espaltherma_dcop_space": "espaltherma_heating_energy_space_today",
            "espaltherma_dcop_dhw": "espaltherma_heating_energy_dhw_today"}


MEAN_AIR = 0.35  # the heat from the air: its purpose's colour at this opacity (the card's chart, the bars per day)


MEAN_PLOT = (38, 312, 126, 16)  # the area chart's plot in its drawing: left, right, the axis, the scale's top
RUN_PHASES = "heatpump_run_phases"  # today's and yesterday's run phases (rule hp_run_phases)


def run_phases(day):
    """A day's run phases from RUN_PHASES, 't' today's or 'y' yesterday's, [] while it holds none: each [purpose 's'
    or 'd', start and end in minutes since midnight, kW electricity, kW heat] (applied/hp_run_phases.py)."""
    return f"(((s) => s.charAt(0) === '{{' ? JSON.parse(s) : {{}})(items.{RUN_PHASES}.state || '').{day} || [])"


def mean_area():
    """The day's run phases under the heating card's sum of the day, each at its time of day with its mean powers (user,
    2026-12-01: the x axis the real time of the modes, "Ø je Laufphase"; the fifth of five proposals, "Fläche =
    Energie", chosen earlier that day, had put a rectangle per purpose, as wide as its hours, side by side from
    midnight): a 24-hour axis with a rectangle for each phase of RUN_PHASES (applied/hp_run_phases.py) from its start
    to its end, as high as its mean heat; at its foot its mean electricity as a solid band, above it the heat from the
    air in a light shade of its purpose's colour (MEAN_AIR), so each area is the phase's energy. Yesterday's phases
    stand behind as dashed outlines at their times; the scale is an even number of kW, written in W, up to the highest
    heat of today's and yesterday's phases, with a line at its half. A phase's heat in whole watts stands above it where
    it is 10 wide and clear of the next one's, or hot water (a narrow run, but above its neighbours), a heating's beside
    a charge moved aside from it, or left out between two charges without room for it, its electricity inside its band
    where it fits, else just above it while the heat from the air leaves room there. Two oh-repeaters
    draw the phases: a fragment adds no element, so their rects stand right in the svg, the card stays small and takes
    any number of phases. Below, a legend with each purpose's hours of the day. A tap opens the quick popup with the
    means and hours per day of the month. The chart takes the height the row leaves the card, on a desktop, where the
    cards beside it are taller together (user, 2026-12-24), and the card's whole width: its bars lie in per cent of the
    plot, its texts, strokes and margins are em of its font size, a 32nd of the width up to 460 px, so only the bars
    grow. MEAN_PLOT and the labels' places are in 320ths of that width, the plot at its least."""
    x0, x1, base, top = MEAN_PLOT
    pw, ph = x1 - x0, base - top
    grey = "rgba(127, 127, 127, {})".format
    # an even number of kW, so the half line's label is whole too
    full_kw = f"(2 * Math.ceil({run_phases('t')}.concat({run_phases('y')}).reduce((m, p) => Math.max(m, p[4]), 1) / 2))"
    pct = lambda expr: f"=({expr}).toFixed(2) + '%'"  # noqa: E731
    share = lambda kw_: f"(100 * ({kw_}) / {full_kw})"  # noqa: E731
    em = lambda units, size=10: f"{round(units / size, 3)}em"  # noqa: E731
    high = lambda kw_: f"(({kw_}) / {full_kw} * {ph})"  # noqa: E731
    at_min = lambda minutes: f"({x0} + Math.min(1440, Math.max(0, {minutes})) / 1440 * {pw})"  # noqa: E731
    of_day = lambda minutes: f"(Math.min(1440, Math.max(0, {minutes})) / 14.4)"  # noqa: E731
    kids = []
    for frac in (1, 0.5):  # the scale: dotted lines at its full and half height, labelled on the left
        yy = f"{round(100 - 100 * frac)}%"
        kids += [svg("line", x1="0%", x2="100%", y1=yy, y2=yy, stroke=grey(0.3),
                     **{"stroke-width": em(0.6), "stroke-dasharray": f"{em(2)} {em(3)}"}),
                 svg("text", x="0%", y=yy, dx=em(-4, 8), dy=em(3, 8), fill="currentColor", opacity="0.6",
                     content=f"=Math.round(1000 * {full_kw} * {frac})" + (" + ' W'" if frac == 1 else ""),
                     **{"font-size": em(8), "text-anchor": "end"})]
    kids.append(svg("line", x1="0%", x2="100%", y1="100%", y2="100%", stroke=grey(0.6), **{"stroke-width": em(0.8)}))
    for hour in (0, 6, 12, 18, 24):
        xx = f"{round(hour / 24 * 100)}%"
        kids += [svg("svg", [svg("line", x1="0", x2="0", y1="0", y2=em(3), stroke=grey(0.6),
                                 **{"stroke-width": em(0.8)})], x=xx, y="100%", style={"overflow": "visible"}),
                 svg("text", x=xx, y="100%", dy=em(12, 8), content=f"{hour} h" if hour == 24 else str(hour),
                     fill="currentColor", opacity="0.6",
                     **{"font-size": em(8), "text-anchor": "end" if hour == 24 else "middle"})]
    repeat = lambda name, phases, parts: comp("oh-repeater", {  # noqa: E731
        "for": name, "sourceType": "array", "in": phases, "fragment": True}, default=parts)
    p = "loop.past"  # yesterday's phases, behind today's
    kids.append(repeat("past", f"={run_phases('y')}", [svg(
        "rect", x=pct(of_day(f"{p}[1]")), y=pct(f"100 - {share(f'{p}[4]')}"),
        width=pct(f"{of_day(f'{p}[2]')} - {of_day(f'{p}[1]')}"), height=pct(share(f"{p}[4]")), fill="none",
        stroke="currentColor", **{"stroke-width": em(0.8), "stroke-dasharray": f"{em(3)} {em(2)}",
                                  "stroke-opacity": "0.55"})]))
    # each of today's phases with where its labels stand, [5], and whether that is clear of its purpose's others, [6]: a
    # label in watts is up to 21 wide. In its phase's middle, a heating's beside a hot-water charge moved aside until it
    # clears the charge's bar and label (user, 2026-12-23: "2215" and "1447" stood too close); without room for it
    # between two charges off the drawing (-99) and not shown
    middle = lambda q: (f"Math.max({x0 + 10}, Math.min({x1 - 12}, "  # noqa: E731
                        f"{at_min(f'({q}[1] + {q}[2]) / 2')}))")
    charges = lambda side: f"ps.filter((o) => o[0] === 'd' && o[1] {side} q[1])"  # noqa: E731
    left = (f"{charges('<')}.reduce("
            f"(m, o) => Math.max(m, {at_min('o[2]')} + 11, {middle('o')} + 21), 0)")
    right = (f"{charges('>')}.reduce("
             f"(m, o) => Math.min(m, {at_min('o[1]')} - 11, {middle('o')} - 21), 999)")
    placed = (f"((ps) => ps.map((q) => q.concat([q[0] === 'd' ? {middle('q')} : ((l, r) => l > r ? -99 : "
              f"Math.max(l, Math.min(r, {middle('q')})))({left}, {right})])))({run_phases('t')})")
    placed = (f"=((ps) => ps.map((q) => q.concat([q[5] > 0 && ps.every((o) => o[0] !== q[0] || o[1] === q[1] || "
              f"Math.abs(o[5] - q[5]) >= 21)])))({placed})")
    p = "loop.phase"
    w = f"({at_min(f'{p}[2]')} - {at_min(f'{p}[1]')})"
    x, wide = pct(of_day(f"{p}[1]")), pct(f"{of_day(f'{p}[2]')} - {of_day(f'{p}[1]')}")
    color = f"={p}[0] === 'd' ? '{DHW_C}' : '{SPACE_C}'"
    mid = pct(f"100 * ({p}[5] - {x0}) / {pw}")
    band = high(f"{p}[3]")
    inside = f"({band} >= 12 && {w} >= 22)"
    labelled = f"({p}[0] === 'd' || ({w} >= 10 && {p}[6]))"
    kids.append(repeat("phase", placed, [
        svg("rect", x=x, y=pct(f"100 - {share(f'{p}[4]')}"), width=wide, height=pct(share(f"{p}[4]")), fill=color,
            rx=em(1.5), **{"fill-opacity": str(MEAN_AIR)}),
        svg("rect", x=x, y=pct(f"100 - {share(f'{p}[3]')}"), width=wide, height=pct(share(f"{p}[3]")), fill=color,
            rx=em(1.5)),
        svg("text", visible=f"={labelled}", x=mid, y=pct(f"100 - {share(f'{p}[4]')}"), dy=em(-4, 9),
            fill="currentColor", content=f"=Math.round(1000 * {p}[4])",
            **{"font-size": em(9), "font-weight": "700", "text-anchor": "middle"}),
        svg("text", visible=f"={labelled} && ({inside} || {high(f'{p}[4]')} - {band} >= 11)", x=mid,
            y=pct(f"100 - {share(f'{p}[3]')}"), dy=f"={inside} ? '{em(10, 8.5)}' : '{em(-3, 8.5)}'",
            content=f"=Math.round(1000 * {p}[3])", fill=f"={inside} ? 'rgba(0, 0, 0, 0.78)' : 'currentColor'",
            **{"font-size": em(8.5), "font-weight": "600", "text-anchor": "middle"})]))
    plot = svg("svg", kids, style={
        "position": "absolute", "left": em(x0), "top": em(top), "width": f"calc(100% - {em(x0 + 320 - x1)})",
        "height": f"calc(100% - {em(top + 142 - base)})", "display": "block", "overflow": "visible"})
    drawing = div([plot], **{"position": "relative", "flex": f"1 1 {em(142)}", "min-height": em(142),
                             "font-size": "calc(min(100cqw, 460px) / 32)"})
    entry = lambda swatch, text: div(  # noqa: E731
        [swatch, label(text, **{"font-size": "11px", "opacity": "0.75", "white-space": "nowrap"})],
        **{"display": "flex", "align-items": "center", "gap": "4px"})
    square = lambda **style: div([], **{"width": "8px", "height": "8px", "flex": "0 0 auto", **style})  # noqa: E731
    legend = div([entry(square(**{"border-radius": "50%", "background": color}),
                        f"='{name} · ' + {fixed(num(hours), 1)} + ' h'") for name, hours, color in HP_DAY_HOURS]
                 + [entry(square(**{"border-radius": "2px", "background": grey(0.6)}),
                          "kräftig Strom, hell aus der Luft"),
                    entry(square(**{"width": "10px", "border": "1px dashed currentColor", "opacity": "0.6",
                                    "box-sizing": "border-box"}), "gestern")],
                 **{"display": "flex", "flex-wrap": "wrap", "gap": "4px 14px", "margin-top": "6px"})
    link = hp_popup_link({"position": "absolute", "inset": "0", "display": "block", "border-radius": "12px"},
                         "heatpump-means-quick")
    return div([label("Ø Leistung je Laufphase · heute", **{**VT_TITLE, "display": "block", "margin-bottom": "4px"}),
                drawing, legend, link],
               **{"position": "relative", "overflow": "hidden", "padding": "10px 12px", "border-radius": "12px",
                  "background": TILE_BG, "min-width": "0", "margin-top": "8px", "container-type": "inline-size",
                  "flex": "1 1 auto", "display": "flex", "flex-direction": "column"})


def hp_stats():
    """The figures above the drawing, built with it, as their tiles link to quick popups; a row across the card's
    whole width, as the energy flow's tiles under its star (user, 2026-10-05); the powers as power_fmt() writes them
    (user, 2026-12-23)."""
    return div([stat_tile("Electrical", f"={kw2(HPX['power'])}", ELECTRIC_C, "bolt",
                          "heatpump-electric-quick"),
                stat_tile("Heat", f"={kw2(HPX['heat'])}", SUPPLY, "local_fire_department",
                          "heatpump-heat-quick"),
                stat_tile("COP", f"={num(HPX['cop'])} > 0 ? {fixed(num(HPX['cop']), 2)} : '–'", COP_C, "eco",
                          "heatpump-cop-quick")],
               **{"display": "grid", "grid-template-columns": "repeat(3, minmax(0, 1fr))", "gap": "8px",
                  "font-size": "14px", "container-type": "inline-size"})


def hp_day_sum():
    """Today's electricity times the day's COP is today's heat, in one tile (user, 2026-12-23, the first of four looks:
    "1, Streifen"; before, a small card per ring, a legend and a card per COP): electricity and heat as rings of space
    heating, hot water and standby (parts_ring()) with the COP between them, each over its pill against yesterday; under
    them the same sum per purpose, its kWh and share on the sides and its COP in the middle, whose dot names the rings'
    colours; standby, electricity without heat, in a line of its own from 1 % on. Hovering a part lifts it everywhere.
    A tap on a COP opens its popup with its course over the day (user, 2026-10-15), named as the heat pump page does."""
    energy, heat_ = "espaltherma_energy_today", "espaltherma_heating_energy_today"
    purposes = [("heizung", "Heizung", SPACE_C, "space", "Tages-COP Heizung"),
                ("warmwasser", "Warmwasser", DHW_C, "dhw", "Tages-COP Warmwasser")]
    standby = num("espaltherma_energy_standby_today")
    column = {"display": "flex", "flex-direction": "column", "align-items": "center", "min-width": "0"}
    head = {"gap": "4px", "padding-bottom": "7px"}  # the rows as far under the pills as from each other, 17 px

    def side(title, item, better, *more):
        prefix = item.removesuffix("_today")
        parts = [(key, name, num(f"{prefix}_{part}_today"), color) for key, name, color, part, _ in purposes]
        # on a phone the pill is as wide as its column and leaves out the unit, which the ring above it names
        text, cls, seen = day_change(item, better)
        return div([label(title, **VT_TITLE), parts_ring(num(item), part_shares(num(item), [*parts, *more]), 92),
                    vt_chip(f"={NARROW} ? ({text[1:]}).replace(' kWh', '') : ({text[1:]})", cls, seen)],
                   **{**column, **head})

    cop = lambda item: f"={num(item)} > 0 ? {fixed(num(item), 1)} : '–'"  # noqa: E731
    link = lambda item, name, color: comp("oh-link", {  # noqa: E731
        **item_modal(item, name, color),
        "style": {"position": "absolute", "inset": "0", "display": "block", "border-radius": "8px"}})
    sign = lambda char: label(f"='{char}'", **{"flex": "1 1 0", "text-align": "center",  # noqa: E731
                                               "font-size": "20px", "opacity": "0.5"})
    total = "espaltherma_dcop"
    big = div([sign("×"), label(cop(total), **{"font-size": "28px", "font-weight": "700", "line-height": "1.1",
                                               "color": f"={VT_DARK} ? '#81c784' : '#2e7d32'"}),
               sign("="), link(total, "Tages-COP", COP_C)],
              # from the electricity's ring (86 px in its column, 1 / 1.1 as wide as this one) to the heat's, so each
              # sign stands in the middle between a ring and the COP
              **{"position": "relative", "display": "flex", "align-items": "center", "align-self": "stretch",
                 "margin": "0 calc(43px - 45.45%)", "min-height": "92px"})
    cells = [side("Electricity Today", energy, "less", ("standby", "Standby", standby, STANDBY_C)),
             div([label("COP heute", **VT_TITLE), big, vt_chip(*day_value_change(total, 1, base=COP_BASE[total]))],
                 **{**column, **head}),
             side("Heat Today", heat_, "more")]

    dot = lambda color: div([], **{"width": "8px", "height": "8px", "border-radius": "50%",  # noqa: E731
                                   "background": color, "flex": "0 0 auto"})
    share_of = lambda part, whole: (f"({num(whole)} > 0 ? "  # noqa: E731
                                    f"Math.min(100, Math.round(100 * {part} / {num(whole)})) : 0)")
    small = {"font-size": "11px", "opacity": "0.75"}
    place = {"margin": "0", "padding": "2px 0"}  # over the hover group's own

    def amount(key, item, whole):
        return keyed(f"item k k-{key}", [
            label(f"={fixed(num(item), 1)} + ' kWh'", **{"font-size": "13px", "font-weight": "600",
                                                         "white-space": "nowrap"}),
            label(f"={share_of(num(item), whole)} + ' %'", **small)], style={**column, **place})

    for key, name, color, part, popup in purposes:
        item = f"espaltherma_dcop_{part}"
        text, cls, seen = day_value_change(item, 1, base=COP_BASE[item])
        cells += [
            amount(key, f"espaltherma_energy_{part}_today", energy),
            keyed(f"item k k-{key}", [
                div([dot(color), label(name, **{"font-size": "12px"}),
                     label(cop(item), **{"font-size": "13px", "font-weight": "700"})],
                    **{"display": "flex", "align-items": "baseline", "gap": "5px", "white-space": "nowrap"}),
                label(text, seen, **{"font-size": "11px", "font-weight": "600", "white-space": "nowrap",
                                     "color": "=" + cls_color(cls)}),
                link(item, popup, color)], style={**column, **place, "position": "relative"}),
            amount(key, f"espaltherma_heating_energy_{part}_today", heat_)]
    idle = share_of(standby, energy)
    cells.append(keyed("item k k-standby", [
        dot(STANDBY_C), label(f"='Standby ' + {fixed(standby, 1)} + ' kWh · ' + {idle} + ' %'", **small)],
        visible=f"={idle} >= 1", style={**place, "grid-column": "1 / -1", "display": "flex", "align-items": "center",
                                        "justify-content": "center", "gap": "5px"}))
    return hover_group([div(cells, **{"display": "grid", "gap": "4px 0", "grid-template-columns":
                                      "minmax(0, 1fr) minmax(0, 1.1fr) minmax(0, 1fr)"})],
                       [("heizung", SPACE_C), ("warmwasser", DHW_C), ("standby", STANDBY_C)],
                       **{"padding": "10px 12px", "border-radius": "12px", "background": TILE_BG, "min-width": "0"})


def hp_box(x, y, w, h, radius):
    """A link's place over the heat pump drawing, in percent of its viewBox."""
    x0, y0, vw, vh = HP_VB
    return {"position": "absolute", "display": "block", "border-radius": radius,
            "left": f"{(x - x0) / vw * 100:.2f}%", "top": f"{(y - y0) / vh * 100:.2f}%",
            "width": f"{w / vw * 100:.2f}%", "height": f"{h / vh * 100:.2f}%"}


def hp_popup_link(style, uid):
    """Transparent link that opens a quick popup with the items it reads."""
    panel = quick_panel(uid)
    return comp("oh-link", {"action": "popup", "actionModal": panel["component"],
                            "actionModalConfig": dict(panel["config"]), "style": style})


# what a tap opens: a tile its popup, the wall unit, the outdoor unit, the tank and the valve theirs, the floor loops
# their floor's (user, 2026-10-14); radiators open nothing (user, 2026-10-06: the heat pump card keeps its own popups,
# which the rest of the UI gave up on 2026-10-05 for the device pages)
HP_TILE_POPUPS = [(CONTROL_TILE, 5, "heatpump-control-quick"), (OUTDOOR_TILE, 5, "heatpump-outdoor-quick"),
                  (REFRIGERANT_TILE, 3, "heatpump-refrigerant-quick"),
                  (CIRCUIT_TILE, 3, "heatpump-circuit-quick"), (UPPER_TILE, 2, "upper-floor-quick"),
                  (GROUND_TILE, 3, "ground-floor-quick"), (INDOOR_TILE, 3, "heatpump-indoor-quick"),
                  (TANK_TILE, 3, "heatpump-tank-quick")]
HP_NODE_POPUPS = [(WALL, "heatpump-indoor-quick"), (OUT, "heatpump-outdoor-quick"), (TANK, "heatpump-tank-quick"),
                  (VALVE, "heatpump-valve-quick"), (UPPER_FH, "upper-floor-quick"),
                  (GROUND_FH, "ground-floor-quick")]


def heatpump_content():
    """The heat pump card's content, built when the card is, as its links need the quick popups: the three figures as
    a row across the card's whole width at its top, as the energy flow's tiles, and the drawing below at its own
    size, one unit a pixel, so its texts keep the sizes of the rest of the UI instead of growing with the card; it
    stands centred in a wider card, and in the middle of a higher one (a filled card, its auto margins)."""
    links = [*[hp_popup_link(hp_box(cx - w / 2, y, w, 35 + TILE_ROW * rows, "12px"), uid)
               for (cx, y, w), rows, uid in HP_TILE_POPUPS],
             *[hp_popup_link(hp_box(cx - HP_ORBIT, cy - HP_ORBIT, 2 * HP_ORBIT, 2 * HP_ORBIT, "50%"), uid)
               for (cx, cy), uid in HP_NODE_POPUPS]]
    drawing = div([hp_svg, *links], **{"position": "relative"})
    # its tiles as far in from the card's edge as the other cards' tiles, on a phone too (user, 2026-10-05)
    return [div([hp_stats()], **{"padding": "16px 16px 0"}),
            div([drawing],
                # at its own size outside a phone, so its circles never shrink there (user, 2026-10-05: below 1500 px
                # the card was narrower than the drawing, which since 2026-10-08 fits even the narrowest card, 522 px);
                # centred
                # on a phone its padding inside its width, 16 px to both edges of the card as the figures' tiles
                # above it, so the house and its outer tiles line up with them (user, 2026-10-08)
                **{"display": "flex", "flex-direction": "column", "gap": "12px", "box-sizing": "border-box",
                   "width": f"={NARROW} ? '100%' : '{HP_VB[2]}px'",
                   "max-width": f"={NARROW} ? '{HP_VB[2] + 32}px' : 'none'",
                   "margin": f"={NARROW} ? 'auto' : 'auto calc((100% - {HP_VB[2]}px) / 2)'",
                   "padding": f"={NARROW} ? '8px 16px 12px' : '8px 0 16px'"})]

# the renewable energy community the house belongs to (WiEnergy): its forecast per quarter hour, filled by
# the rule energy_community_forecast (2026-10-16); its balance in a colour of its own, teal, so its bars are not read as
# the price scale's green for a cheap hour
EC = "energy_community_"
EC_COLOR = "#26a69a"
EC_LEVEL_CLS = f"(({{surplus: 'good', balanced: 'neutral', deficit: 'neutral'}})[items.{EC}level.state] || 'neutral')"
EC_CERT_CLS = (f"(({{certain: 'good', likely: 'ok', possible: 'caution'}})[items.{EC}window_certainty.state] "
               "|| 'neutral')")
EC_HAS_WINDOW = f"!['NULL', 'UNDEF'].includes(items.{EC}window_end.state)"
EC_FRESH = f"!['NULL', 'UNDEF'].includes(items.{EC}level.state)"


def ec_kw(item, sign=False):
    """An EEG power item as power_fmt() writes it, with a plus before a surplus where sign, a dash while it has
    none."""
    text = power_fmt(num(item))
    if sign:
        text = f"({num(item)} > 0 ? '+' : '') + {text}"
    return f"(['NULL', 'UNDEF'].includes(items.{item}.state) ? '–' : {text})"


def ec_when(prefix=""):
    """The next surplus window's time: 'bis 17:45' while it runs, '08:45 – 17:45' before it starts, another day with
    its weekday; none ahead: 'keiner erwartet', or a dash without a current forecast. prefix before a window's time."""
    start, end = f"items.{EC}window_start.state", f"items.{EC}window_end.state"

    def hm(state, item_):
        return f"(dayjs({state}).isSame(dayjs(), 'day') ? dayjs({state}).format('HH:mm') : items.{item_}.displayState)"
    return (f"({EC_HAS_WINDOW} ? '{prefix}' + (dayjs({start}).isAfter(dayjs()) ? {hm(start, EC + 'window_start')} + "
            f"' – ' + dayjs({end}).format('HH:mm') : 'bis ' + {hm(end, EC + 'window_end')}) : "
            f"({EC_FRESH} ? 'keiner erwartet' : '–'))")


def ec_bars(name, axis, **cfg):
    """The community's balance per quarter hour as bars: teal for a surplus, grey for a deficit."""
    return time_series(name, EC + "balance", type="bar", yAxisIndex=axis, z=2,
                       itemStyle={"color": "=(p) => p.value[1] >= 0 ? 'rgba(38, 166, 154, 0.6)' : "
                                           "'rgba(158, 158, 158, 0.45)'"}, **cfg)


# ---------------------------------------------------------------- 3. price

PRICE_HOURS = 24  # hours ahead the price card shows, the running one first
PRICE_SPAN = 3  # hours of the cheapest stretch it marks


def price_card():
    """The price now, what waiting would save as a sentence, the next 24 hours as bars with the running hour, the
    cheapest three hours in a row, and the dearest marked, and the community's next surplus as a sentence (user,
    2026-12-22: one axis and one message; price, taxes, and the community's balance lay over each other on two axes
    before). The whole course with market price and community stays on the price page, which the bars open."""
    track_history(PRICE, f=[2, 40])
    # the hours from the running one on as [unix, ct], the index of the cheapest stretch's first hour (-1 without
    # prices) and of the dearest hour, for the functions of an oh-context, which cannot call each other; they read the
    # history once each
    hours = (f"(({vt_hv(PRICE, 'f')}) || []).filter((r) => r[1] !== null && r[0] + 3600 > dayjs().unix())"
             f".slice(0, {PRICE_HOURS}).map((r) => [r[0], 100 * r[1]])")
    span = lambda i: " + ".join(f"P[{i} + {k}][1]" for k in range(PRICE_SPAN))
    tall = "1, " + ", ".join(f"P[b + {k}][1]" for k in range(PRICE_SPAN))
    best = (f"(P.length < {PRICE_SPAN} ? -1 : P.slice(0, 1 - {PRICE_SPAN}).map((r, i) => {span('i')})"
            f".reduce((m, x, i, a) => x < a[m] - 0.0001 ? i : m, 0))")
    dear = "P.reduce((m, r, i, a) => r[1] > a[m][1] ? i : m, 0)"
    now = f"(100 * {num(PRICE)})"
    hm = lambda t: f"dayjs.unix({t}).format('HH:mm')"
    functions = {
        # per bar: its hour t and price v, its height h in per cent of the dearest, whether it is one of the cheapest
        # (best), their middle (mid), or the dearest (dear), and whether that stands clear of the cheapest (far); mean:
        # the cheapest hours' mean, lift: the highest of them by their middle one, over which their label stands
        "hours": (f"=() => ((P) => ((b, d) => P.map((r, i) => ({{t: r[0], v: r[1], best: b >= 0 && i >= b && i < b + "
                  f"{PRICE_SPAN}, mid: b >= 0 && i === b + 1, dear: i === d, far: Math.abs(i - b - 1) > 8, "
                  "h: Math.max(1, 100 * r[1] / Math.max(1, P[d][1])), "
                  f"mean: b < 0 ? 0 : ({span('b')}) / {PRICE_SPAN}, "
                  f"lift: b < 0 ? 1 : Math.max({tall}) / Math.max(1, P[b + 1][1]) }})))({best}, {dear}))({hours})"),
        # where the running hour stands among the next: dear in their upper quarter, cheap in their lower
        "place": (f"=() => ((P) => P.length < 6 ? 'pro kWh gesamt' : ((x) => x >= 0.75 ? 'gerade teuer' : x <= 0.25 ? "
                  f"'gerade günstig' : 'gerade mittel')(P.filter((r) => r[1] < {now} - 0.05).length / P.length))"
                  f"({hours})"),
        "advice": (
            "=() => ((P) => ((b) => b < 0 ? 'Noch keine Preise für die nächsten Stunden' : ((start, end, less) => "
            f"b === 0 ? 'Günstiger wird es nicht, am besten bis ' + {hm('end')} : "
            "less < 0.5 ? 'Viel günstiger wird es in den nächsten Stunden nicht' : "
            f"(dayjs.unix(start).isSame(dayjs(), 'day') ? 'Von ' : 'Morgen von ') + {hm('start')} + ' bis ' + "
            f"{hm('end')} + ' kostet es rund ' + Math.round(less) + ' ct weniger')(P[b][0], "
            f"P[b + {PRICE_SPAN - 1}][0] + 3600, {now} - ({span('b')}) / {PRICE_SPAN}))({best}))({hours})")}
    head = div([label(f"={disp(PRICE)}", **{**HERO, "color": price_color}), label("=fn.place()", **{"opacity": "0.7"})],
               **{"display": "flex", "flex-wrap": "wrap", "align-items": "baseline", "column-gap": "8px"})
    i, p = "loop.hour_idx", "loop.hour"
    # a bar's label stands centred over it, at the card's edges flush with it
    last = f"{i} > {p}_source.length - 4"  # before the next day's prices are known fewer hours stand here
    shift = f"={i} < 3 ? 'none' : {last} ? 'translateX(-100%)' : 'translateX(-50%)'"
    left = f"={i} < 3 ? '0' : {last} ? '100%' : '50%'"
    over = lambda text, visible, cls, up="100%": label(text, visible, **{
        "position": "absolute", "bottom": f"calc({up} + 3px)" if up[0] != "=" else up,
        "left": left, "transform": shift, "font-size": "13px",
        "font-weight": "700", "white-space": "nowrap", "line-height": "16px", "color": "=" + cls_color(cls)})
    hour = f"dayjs.unix({p}.t).hour()"
    bar = div([
        div([over(f"={fixed(f'{p}.mean', 1)} + ' ct'", f"={p}.mid", "'good'",
                  f"='calc(' + (100 * {p}.lift).toFixed(1) + '% + 3px)'"),
             # the hour beside the dearest price only where it does not run into the cheapest stretch's label
             over(f"={fixed(f'{p}.v', 1)} + ' ct' + ({p}.far ? ' um ' + {hm(f'{p}.t')} : '')",
                  f"={p}.dear && !{p}.best", "'neutral'")],
            **{"position": "relative", "border-radius": "2px 2px 0 0", "height": f"={p}.h.toFixed(1) + '%'",
               "background": f"={p}.best ? '#66bb6a' : {i} === 0 ? '#fb8c00' : 'rgba(127, 127, 127, 0.85)'"}),
        ], **{"flex": "1 1 0", "min-width": "0", "height": "100%", "display": "flex", "flex-direction": "column",
              "justify-content": "flex-end"})
    bar["config"]["title"] = f"={hm(f'{p}.t')} + ' · ' + {fixed(f'{p}.v', 1)} + ' ct/kWh'"
    under = div([label(f"={i} === 0 ? 'jetzt' : {hour} % 6 === 0 && {i} > 2 ? ({hour} === 0 ? "
                       f"dayjs.unix({p}.t).format('dd') + ' 00' : ('0' + {hour}).slice(-2)) : ''",
                       **{"position": "absolute", "top": "0", "left": left, "transform": shift, "white-space": "nowrap",
                          "font-weight": f"={i} === 0 ? '700' : '400'", "opacity": f"={i} === 0 ? '1' : '0.7'",
                          "color": f"={i} === 0 ? {cls_color(js_str('warn'))} : 'inherit'"})],
                **{"flex": "1 1 0", "min-width": "0", "position": "relative"})
    every = lambda part: comp("oh-repeater", {"for": "hour", "sourceType": "array", "in": "=fn.hours()",
                                              "fragment": True}, default=[part])
    line = {"display": "flex", "gap": "3px"}
    chart_ = div([div([every(bar)], **{**line, "flex": "1 1 auto", "min-height": "110px", "padding-top": "24px"}),
                  div([every(under)], **{**line, "height": "18px", "font-size": "12px", "line-height": "18px"}),
                  page_link(TILE_LINK, "epex_spot")],
                 "=fn.hours().length > 0", **{"position": "relative", "display": "flex", "flex-direction": "column",
                                             "flex": "1 1 auto", "margin": "10px 0 12px"})
    chart_["config"]["role"] = "group"
    chart_["config"]["aria-label"] = "Strompreis der nächsten 24 Stunden"
    surplus = (f"={EC_HAS_WINDOW} ? 'EEG-Überschuss ' + {ec_when()} + ' · ' + {fixed(num(EC + 'window_energy'), 0)} + "
               f"' kWh' : {EC_FRESH} ? 'EEG-Überschuss: in den nächsten Tagen keiner erwartet' : 'EEG-Überschuss: –'")
    return comp("oh-context", {"functions": functions}, default=[
        div([head, label("=fn.advice()", **{"font-size": "15px", "margin-top": "2px"}), chart_,
             label(surplus, **{"font-size": "13px", "opacity": "0.7"})],
            **{"padding": "4px 16px 16px", "display": "flex", "flex-direction": "column", "flex": "1 1 auto"})])

# ---------------------------------------------------------------- 4. controls


def switch_row_widget():
    """The widget every switch row is an instance of: icon, name, An or Aus and a switch in the card's colour. The
    switch is drawn, not Framework7's: a track that fills with the colour while on and a white knob that slides over;
    the icon sits in a circle tinted in the colour while on, as on the sliders. A tap anywhere on the row switches.
    offText replaces Aus while off, e.g. when a pause ends."""
    on = "items[props.item].state === 'ON'"
    badge = div([comp("oh-icon", {"icon": "=props.icon || 'material:power_settings_new'", "width": 15, "height": 15})],
                **{"width": "26px", "height": "26px", "flex": "0 0 auto", "border-radius": "50%", "display": "flex",
                   "align-items": "center", "justify-content": "center", "transition": "background 0.2s ease",
                   "background": f"={on} ? 'color-mix(in srgb, var(--switch-color) 22%, transparent)' : "
                                 "'rgba(127, 127, 127, 0.12)'"})
    knob = div([], **{"position": "absolute", "top": "2px", "left": f"={on} ? '20px' : '2px'", "width": "20px",
                      "height": "20px", "border-radius": KNOB_R, "background": "#ffffff",
                      "box-shadow": "0 1px 3px rgba(0, 0, 0, 0.3)", "transition": "left 0.2s ease"})
    track = div([knob], **{"position": "relative", "width": "42px", "height": "24px", "flex": "0 0 auto",
                           "border-radius": TOGGLE_R, "transition": "background 0.2s ease",
                           "background": f"={on} ? 'var(--switch-color)' : 'rgba(127, 127, 127, 0.35)'"})
    link = comp("oh-link", {"action": "toggle", "actionItem": "=props.item", "actionCommand": "ON",
                            "actionCommandAlt": "OFF",
                            "style": {"position": "absolute", "inset": "0", "display": "block", "border-radius": "8px"}})
    return div([badge,
                label("=props.title", **{"flex": "1", "font-size": "14px", "white-space": "nowrap", "overflow": "hidden",
                                         "text-overflow": "ellipsis"}),
                label(f"={on} ? 'An' : (props.offText || 'Aus')",
                      **{"font-size": "10px", "font-weight": "700", "opacity": "0.6", "min-width": "24px",
                         "text-align": "right", "white-space": "nowrap"}),
                track, link],
               **{"--switch-color": "=props.color || '#78909c'", "position": "relative", "display": "flex",
                  "align-items": "center", "gap": "8px", "padding": "5px 2px",
                  "border-bottom": "1px solid rgba(127, 127, 127, 0.15)"})


def switch_row(title, icon, item, color, off_text=None):
    """One compact row with a switch in the card's colour, an instance of the switch row widget."""
    cfg = {"item": item, "title": title, "icon": icon, "color": color}
    if off_text:
        cfg["offText"] = off_text
    return comp("widget:switch-row", cfg)


def watts(item):
    return f"=Math.round({num(item)}) + ' W'"


SWITCHES = [
    # title, icon, item, colour, live value; in this order under the energy flow
    ("Kaffee", "material:coffee", "coffee_machine_switch", "#8d6e63", watts("coffee_machine_power")),
    ("E-Bikes", "material:electric_bike", "bicycle_batteries_switch", "#7cb342", watts("bicycle_batteries_power")),
    ("Büro 1", "material:computer", "office_1_switch", "#ab47bc", watts("office_1_power")),
    ("Büro 2", "material:computer", "office_2_switch", "#ab47bc", watts("office_2_power")),
    ("Terrasse", "material:light", "terrace_light_switch", "#fbc02d", watts("terrace_light_power")),
]
def is_on(item):
    return f"items.{item}.state === 'ON'"


def toggle_link(item, radius):
    """Transparent link over a whole tile or pill: a tap switches the item."""
    return comp("oh-link", {"action": "toggle", "actionItem": item, "actionCommand": "ON", "actionCommandAlt": "OFF",
                            "style": {"position": "absolute", "inset": "0", "display": "block",
                                      "border-radius": radius}})


AC_BLUE = "#29b6f6"
HP_RUNNING = f"{num(HPX['power'])} > {HP_ON}"
AC_MODES = [("A", "Auto"), ("H", "Heizen"), ("C", "Kühlen"), ("D", "Entfeuchten"), ("F", "Lüften")]
# the energy flow's badge of the air conditioner: its mode as a Material icon
AC_MODE_ICON = ("=" + " : ".join(f"items.faikout_perfera_mode.state === '{m}' ? '{i}'" for m, i in (
    ("H", "local_fire_department"), ("C", "ac_unit"), ("D", "water_drop"), ("F", "air"))) + " : 'autorenew'")
AC_FAN = [("Q", "Leise"), ("A", "Auto"), ("1", "1"), ("2", "2"), ("3", "3"), ("4", "4"), ("5", "5")]
# the Smart Grid states in their short texts at every width; the long ones (Einschaltempfehlung …) crowd the bar
SMART_GRID = [("0", "Normal"), ("1", "Sperre"), ("2", "Empfehlung"), ("3", "Befehl")]


# Framework7 slides a highlight under the active segment of a strong bar, sized for equal segments; bars sized
# by their labels colour the active segment themselves and hide it, or it would stick out beside a narrow one
BY_TEXT_BAR = ".segmented-highlight { display: none; }"


def state_bar_widget():
    """The widget every segmented bar of the controls is an instance of: the states of one item as the segments of a
    strong bar, the current one filled in the colour; a tap sends a segment's state. options holds value=label pairs
    separated by semicolons. byText sizes the segments by their labels instead of equal widths and hides Framework7's
    sliding highlight, which is sized for equal segments and would stick out beside a narrow one."""
    def bar(by_text):
        opt = "loop.option.split('=')"
        active = f"items[props.item].state === {opt}[0]"
        width = {"flex": "1 1 auto", "width": "auto", "padding": "0 6px"} if by_text else {"padding": "0 4px"}
        button = comp("oh-button", {"text": f"={opt}[1]", "action": "command", "actionItem": "=props.item",
                                    "actionCommand": f"={opt}[0]", "small": True, "active": f"={active}",
                                    "style": {"font-size": "12px", **width,
                                              "background-color": f"=({active}) ? props.color : ''",
                                              "color": f"=({active}) ? '#ffffff' : ''"}})
        config = {"strong": True, "visible": "=!!props.byText" if by_text else "=!props.byText",
                  "style": {"flex": "=props.flex || ''", "width": "=props.width || '100%'"}}
        if by_text:
            config["stylesheet"] = BY_TEXT_BAR
        return comp("f7-segmented", config, default=[
            comp("oh-repeater", {"for": "option", "sourceType": "array", "in": "=(props.options || '').split(';')",
                                 "fragment": True}, default=[button])])
    return div([bar(True), bar(False)], **{"display": "contents"})


def state_bar(item, options, color, by_text=False, flex=None, width=None):
    """An instance of the segmented bar widget; options are (value, label) pairs, color may be an expression."""
    cfg = {"item": item, "options": ";".join(f"{v}={t}" for v, t in options), "color": color}
    if by_text:
        cfg["byText"] = True
    if flex:
        cfg["flex"] = flex
    if width:
        cfg["width"] = width
    return comp("widget:state-bar", cfg)


def smart_grid_bar():
    """The Smart Grid states sized by their texts, so Empfehlung fits on a phone; equal segments cut it off."""
    return state_bar("espaltherma_smart_grid", SMART_GRID, HP_ORANGE, by_text=True)


def smart_grid_section(row=False):
    """Smart Grid: its title, the bar below."""
    return section("material:power", "Smart Grid", HP_ORANGE, [smart_grid_bar()], row=row)


def power_pill_widget():
    """The widget every An/Aus pill is an instance of: on and off as a wide pill, a knob with the power symbol slides
    to the right and the pill fills with the device colour while on; a tap anywhere switches."""
    on = "items[props.item].state === 'ON'"
    knob = div([comp("oh-icon", {"icon": "material:power_settings_new", "width": 20, "height": 20})],
               **{"position": "absolute", "top": "4px", "left": f"={on} ? 'calc(100% - 36px)' : '4px'",
                  "width": "32px", "height": "32px", "border-radius": KNOB_R, "display": "flex",
                  "align-items": "center", "justify-content": "center", "background": "#ffffff",
                  "color": f"={on} ? 'var(--power-color)' : '#9e9e9e'", "box-shadow": "0 1px 3px rgba(0, 0, 0, 0.3)",
                  "transition": "left 0.25s ease, color 0.25s ease"})
    text = label(f"={on} ? (props.onText || 'An') : 'Aus'",
                 **{"width": "100%", "text-align": "center", "padding": "0 44px", "font-size": "14px",
                    "font-weight": "600", "white-space": "nowrap", "overflow": "hidden", "text-overflow": "ellipsis",
                    "color": f"={on} ? '#ffffff' : ''"})
    return div([text, knob, toggle_link("=props.item", SWITCH_R)],
               **{"--power-color": "=props.color || '#78909c'", "position": "relative", "display": "flex",
                  "align-items": "center", "height": "40px", "border-radius": SWITCH_R, "flex": "0 0 auto",
                  "background": f"={on} ? 'var(--power-color)' : 'rgba(127, 127, 127, 0.18)'",
                  "transition": "background 0.25s ease"})


def power_pill(item, color, on_text):
    """An instance of the An/Aus pill widget; on_text is an expression, evaluated where the pill stands."""
    return comp("widget:power-pill", {"item": item, "color": color, "onText": f"={on_text}"})


def pill_switch_widget():
    """The widget every switch pill is an instance of: the air conditioner's An/Aus pill made small, for switches that
    stand side by side. A white knob with the icon of what it switches (the power symbol without one) slides to the
    right and the pill fills with the card's colour while on; the name stands in the part the knob leaves free. Every
    pill has the same sizes. A tap anywhere switches."""
    on = "items[props.item].state === 'ON'"
    knob = div([comp("oh-icon", {"icon": "=props.icon || 'material:power_settings_new'", "width": 16, "height": 16})],
               **{"position": "absolute", "top": "4px", "left": f"={on} ? 'calc(100% - 30px)' : '4px'",
                  "width": "26px", "height": "26px", "border-radius": KNOB_R, "display": "flex",
                  "align-items": "center", "justify-content": "center", "background": "#ffffff",
                  "color": f"={on} ? 'var(--pill-color)' : '#9e9e9e'", "box-shadow": "0 1px 3px rgba(0, 0, 0, 0.3)",
                  "transition": "left 0.25s ease, color 0.25s ease"})
    text = label("=props.title", **{
        "width": "100%", "text-align": "center", "box-sizing": "border-box",
        "padding": f"={on} ? '0 34px 0 5px' : '0 5px 0 34px'", "font-size": "12px", "font-weight": "600",
        "white-space": "nowrap", "overflow": "hidden", "text-overflow": "ellipsis",
        "color": f"={on} ? '#ffffff' : ''", "transition": "padding 0.25s ease"})
    link = comp("oh-link", {"action": "toggle", "actionItem": "=props.item", "actionCommand": "ON",
                            "actionCommandAlt": "OFF",
                            "style": {"position": "absolute", "inset": "0", "display": "block", "border-radius": SWITCH_R}})
    return div([text, knob, link],
               **{"--pill-color": "=props.color || '#78909c'", "position": "relative", "display": "flex",
                  "align-items": "center", "height": "34px", "min-width": "0", "border-radius": SWITCH_R,
                  "background": f"={on} ? 'var(--pill-color)' : 'rgba(127, 127, 127, 0.18)'",
                  "transition": "background 0.25s ease"})


def pill_switch(title, item, color, icon=None):
    """An instance of the switch pill widget."""
    cfg = {"item": item, "title": title, "color": color}
    if icon:
        cfg["icon"] = icon
    return comp("widget:pill-switch", cfg)


def pill_switches(*pills, columns=None, min_width="150px"):
    """Switch pills side by side: a fixed number of columns, or as many as fit at min_width."""
    cols = f"repeat({columns}, minmax(0, 1fr))" if columns else f"repeat(auto-fit, minmax({min_width}, 1fr))"
    return div(list(pills), **{"display": "grid", "grid-template-columns": cols, "gap": "6px"})


def section(icon, title, color, children, row=False, divider=True, dim=None):
    """A group of controls under its title: the icon in a circle tinted in the device colour and the title, as on a
    slider (pill-slider), the controls below. In the controls of a page (row) it has the slider rows' padding and
    divider, without row neither."""
    badge = div([comp("oh-icon", {"icon": icon, "width": 15, "height": 15})],
                **{"width": "26px", "height": "26px", "flex": "0 0 auto", "border-radius": "50%",
                   "background": f"color-mix(in srgb, {color} 20%, transparent)", "display": "flex",
                   "align-items": "center", "justify-content": "center"})
    head = div([badge, label(title, **{"font-size": "13px", "line-height": "16px"})],
               **{"display": "flex", "align-items": "center", "gap": "8px"})
    style = {"display": "flex", "flex-direction": "column", "gap": "6px",
             "padding": "8px 2px 10px" if row else "4px 0 0"}
    if row and divider:
        style["border-bottom"] = "1px solid rgba(127, 127, 127, 0.15)"
    return div([head, *children], **style, **(dim or {}))

def boost_pill_widget():
    """The widget every boost pill is an instance of: a boost as an action, icon, title and state, and Starten or
    Stoppen; while it runs the pill fills with the device colour and rings pulse from the icon. A tap anywhere
    switches. The state line wraps where it does not fit, rather than being cut (user, 2026-11-01: the car's charging
    line lost its clock on a laptop)."""
    on = "items[props.item].state === 'ON'"
    # two rings growing from 11 to 19 as they fade, half a period apart
    pulse = svg("svg", [animated(svg("circle", cx=20, cy=20, r=11, fill="none", stroke="#ffffff", **{"stroke-width": 2}),
                                 "a-ripple", **{"--grow": "1.727", "animation-delay": delay})
                        for delay in ("0s", "-0.8s")],
                visible=f"={on}", viewBox="0 0 40 40", width=40, height=40, style={"position": "absolute", "inset": "0"})
    badge_ = div([pulse, comp("oh-icon", {"icon": "=props.icon || 'material:bolt'", "state": "=items[props.item].state",
                                          "width": 22, "height": 22})],
                 **{"position": "relative", "width": "40px", "height": "40px", "flex": "0 0 auto", "border-radius": "50%",
                    "display": "flex", "align-items": "center", "justify-content": "center",
                    "background": f"={on} ? 'rgba(255, 255, 255, 0.22)' : "
                                  "'color-mix(in srgb, var(--boost-color) 15%, transparent)'"})
    texts = div([label("=props.title || 'Boost'", **{"font-size": "14px", "font-weight": "600", "line-height": "18px"}),
                 label(f"={on} ? (props.running || 'läuft') : 'Aus'",
                       **{"font-size": "11px", "opacity": "0.8", "line-height": "15px"})],
                **{"flex": "1", "min-width": "0", "display": "flex", "flex-direction": "column"})
    action = label(f"={on} ? 'Stoppen' : 'Starten'",
                   **{"flex": "0 0 auto", "padding": "3px 12px", "border-radius": PILL_R, "font-size": "12px",
                      "font-weight": "700",
                      "border": f"=({on} ? '1.5px solid #ffffff' : '1.5px solid var(--boost-color)')",
                      "color": f"={on} ? '#ffffff' : 'var(--boost-color)'"})
    return div([badge_, texts, action, toggle_link("=props.item", SWITCH_R)],
               **{"--boost-color": "=props.color || '#fb8c00'", "position": "relative", "display": "flex",
                  "align-items": "center", "gap": "10px", "padding": "6px 10px 6px 6px", "border-radius": SWITCH_R,
                  "background": f"={on} ? 'linear-gradient(135deg, var(--boost-color), "
                                "color-mix(in srgb, var(--boost-color) 75%, transparent))' : "
                                "'rgba(127, 127, 127, 0.1)'",
                  "color": f"={on} ? '#ffffff' : ''", "transition": "background 0.3s ease"})


def boost_pill(item, icon, color, title, running):
    """An instance of the boost pill widget; running is an expression, evaluated where the pill stands."""
    return comp("widget:boost-pill", {"item": item, "icon": icon, "color": color, "title": title,
                                      "running": f"={running}"})


def ac_mode_bar():
    """The mode can be chosen while the unit is off: the chosen one is marked grey then, blue while it runs."""
    # by text: Entfeuchten fits on phones
    return state_bar("faikout_perfera_mode", AC_MODES, f"={AC_ON_STATE} ? '{AC_BLUE}' : '#90a4ae'", by_text=True,
                     flex="1 1 100%")


def ac_fan_bar():
    return state_bar("faikout_perfera_fan", AC_FAN, f"={AC_ON_STATE} ? '{AC_BLUE}' : '#90a4ae'")


def ac_mode_section(row=False):
    return section("material:thermostat_auto", "Modus", AC_BLUE, [ac_mode_bar()], row=row)


def ac_fan_section(row=False, dim=None):
    return section("material:air", "Lüfter", AC_BLUE, [ac_fan_bar()], row=row, dim=dim)


def ac_airflow_section(row=False):
    """Luftstrom: both swings and the streamer as pills side by side."""
    return section("material:open_with", "Luftstrom", AC_BLUE, [pill_switches(
        pill_switch("Schwenken H", "faikout_perfera_swingh", AC_BLUE, "material:swap_horiz"),
        pill_switch("Schwenken V", "faikout_perfera_swingv", AC_BLUE, "material:swap_vert"),
        pill_switch("Streamer", "faikout_perfera_streamer_mode", AC_BLUE, "material:auto_awesome"),
        min_width="120px")], row=row)


def ac_modes_section(row=False):
    """Modi: Faikin's special modes as switch rows, which draw their own dividers."""
    return section("material:settings_suggest", "Modi", AC_BLUE, [div([
        switch_row("Eco", "material:eco", "faikout_perfera_eco_mode", AC_BLUE),
        switch_row("Komfort", "material:weekend", "faikout_perfera_comfort_mode", AC_BLUE),
        switch_row("Leise", "material:volume_off", "faikout_perfera_quiet_mode", AC_BLUE)])], row=row, divider=False)


def ac_control_rows():
    """The air conditioner's controls on its page, in one order."""
    return [ac_power(), ac_mode_section(row=True), ac_fan_section(row=True), ac_airflow_section(row=True),
            ac_setpoint(row=True), ac_boost(), ac_timer(row=True), ac_modes_section(row=True)]


def ac_power():
    return power_pill("faikout_perfera_switch", AC_BLUE, f"'An · ' + {disp('faikout_perfera_mode')}")


def dhw_boost():
    return boost_pill("pyaltherma_dhw_powerful", "material:rocket_launch", HP_ORANGE, "Warmwasser-Boost",
                      f"'läuft · Speicher ' + {disp(HPX['tank'])}")


def ac_boost():
    return boost_pill("faikout_perfera_powerful", "material:rocket_launch", AC_BLUE, "Boost", "'volle Leistung'")


# air_conditioning_timer_trigger sets this many minutes when the unit is switched on without a running timer
AC_AUTO_TIMER = 360
BATTERY_GREEN = "#7cb342"


def minutes_text(m):
    """Minutes as '1 h 25 min', '2 h' or '45 min'."""
    return (f"({m} >= 60 ? Math.floor({m} / 60) + ' h' + (Math.round({m} % 60) ? ' ' + Math.round({m} % 60) + ' min' : '')"
            f" : Math.round({m}) + ' min')")


def ends_at(m):
    return f"dayjs().add({m}, 'minute').format('HH:mm')"


def pill_slider_widget():
    """The widget every slider is an instance of: a setting as a wide pill slider in the device colour. A gradient
    fills the bar up to the value, the white knob stays inside it at both ends (limitKnobPosition) and its centre marks
    the value; only the knob can be dragged, so scrolling across a slider on a phone leaves it alone; dragging shows
    the value on a label, and it is sent once on release. Above the bar a badge (the icon in
    a tinted circle, or for a timer a ring that empties as the time runs down), the title with a line of context and
    the value large on the right; marks below. The tints are mixed from the colour in CSS, so the stylesheet is fixed."""
    n = "Number(items[props.item].numericState)"
    circ = 62.83  # the ring's circumference, 2π × 10
    ring = div([svg("svg", [
        svg("circle", cx=13, cy=13, r=10, fill="none", stroke="=props.color", **{"stroke-width": 3, "stroke-opacity": 0.25}),
        svg("circle", cx=13, cy=13, r=10, fill="none", stroke="=props.color", transform="rotate(-90 13 13)",
            **{"stroke-width": 3, "stroke-linecap": "round",
               "stroke-dasharray": f"=Math.min(1, Math.max(0, {n}) / (Number(props.ringFull) || Number(props.max))) * "
                                   f"{circ} + ' {circ}'",
               "opacity": f"={n} > 0 ? 1 : 0"})],
        viewBox="0 0 26 26", width=26, height=26, style={"position": "absolute", "inset": "0"}),
        comp("oh-icon", {"icon": "material:timer", "width": 14, "height": 14})],
        visible="=!!props.ring", **{"position": "relative", "width": "26px", "height": "26px", "flex": "0 0 auto",
                                     "display": "flex", "align-items": "center", "justify-content": "center"})
    badge = div([comp("oh-icon", {"icon": "=props.icon || 'material:tune'", "width": 15, "height": 15})],
                visible="=!props.ring", **{"width": "26px", "height": "26px", "flex": "0 0 auto", "border-radius": "50%",
                                           "background": "color-mix(in srgb, var(--pill-color) 20%, transparent)",
                                           "display": "flex", "align-items": "center", "justify-content": "center"})
    texts = div([label("=props.title", **{"font-size": "13px", "line-height": "16px"}),
                 label("=props.context || ''", **{"font-size": "11px", "opacity": "0.7", "line-height": "14px",
                                                  "white-space": "nowrap", "overflow": "hidden", "text-overflow": "ellipsis"})],
                **{"flex": "1", "min-width": "0", "display": "flex", "flex-direction": "column"})
    big = label("=props.value", **{"font-size": "15px", "font-weight": "700", "white-space": "nowrap",
                                   "color": "=props.valueColor !== undefined ? props.valueColor : props.color"})
    header = div([ring, badge, texts, big], **{"display": "flex", "align-items": "center", "gap": "8px"})
    # oh-slider starts at its minimum while the item's state is not known yet, and any touch that ends on it sends
    # its value, so it is only built once the state is a number (a reload, a reconnect after a restart); the box
    # keeps the bar's height meanwhile. MainUI's expressions know Number, Math, JSON and dayjs but not the global
    # isNaN or parseFloat, and an expression that fails counts as visible, hence Number.isNaN(Number.parseFloat(…)).
    # Only the knob can be dragged (draggableBar off): otherwise a finger that lands on the bar while scrolling a phone
    # sets the value there, and oh-slider sends it when the finger lifts
    knob = comp("oh-slider", {"item": "=props.item", "min": "=Number(props.min)", "max": "=Number(props.max)",
                              "step": "=Number(props.step)", "releaseOnly": True, "label": True,
                              "unit": "=props.unit", "limitKnobPosition": True, "draggableBar": False,
                              "visible": "=!Number.isNaN(Number.parseFloat(items[props.item].state))"})
    # built anew whenever the item's state changes, in an oh-repeater over it (it keys its children by the values):
    # MainUI 5.3's oh-slider does not send the value it sent last a second time and on release sends the item's state
    # instead, so a value set again after the item fell back went out as the old one (2026-12-06: the Enyaq's charge
    # target set to 80 % a second time, after a read had brought back the car's 70 %, went to the car as 70 %)
    slider = div([comp("oh-repeater", {"for": "fresh", "sourceType": "array", "in": "=[items[props.item].state]",
                                       "fragment": True}, default=[knob])], **{"min-height": "32px"})
    span = "(Number(props.max) - Number(props.min))"
    mark = label("=loop.mark.split('=')[1]", **{
        "position": "absolute", "left": f"=(Number(loop.mark.split('=')[0]) - Number(props.min)) / {span} * 100 + '%'",
        "transform": "=loop.mark_idx === 0 ? 'translateX(0)' : loop.mark_idx === loop.mark_source.length - 1 ? "
                     "'translateX(-100%)' : 'translateX(-50%)'",
        "font-size": "10px", "opacity": "0.55", "white-space": "nowrap"})
    marks = div([comp("oh-repeater", {"for": "mark", "sourceType": "array", "in": "=(props.marks || '').split(';')",
                                      "fragment": True}, default=[mark])], **{"position": "relative", "height": "13px"})
    css = "\n".join([
        f".range-slider {{ --f7-range-size: 32px; --f7-range-bar-size: 32px; --f7-range-bar-border-radius: {SWITCH_R};",
        "  --f7-range-bar-bg-color: color-mix(in srgb, var(--pill-color) 18%, transparent);",
        "  --f7-range-bar-active-bg-color: var(--pill-color); --f7-range-knob-size: 28px; --f7-range-knob-color: #ffffff;",
        "  --f7-range-knob-box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35); --f7-range-label-bg-color: var(--pill-color);",
        "  --f7-range-label-text-color: #ffffff; margin: 0; }",
        f".range-knob {{ border-radius: {KNOB_R} !important; }}",
        ".range-bar-active { background: linear-gradient(90deg, color-mix(in srgb, var(--pill-color) 55%, transparent),",
        "  var(--pill-color)) !important; }",
        # the value while dragging: Framework7's md pin is 26 px with 10 px type and sits right above the knob, under
        # the finger on a phone; instead a label as wide as its text, well above the knob
        ".range-knob-label { width: auto !important; min-width: 0 !important; height: auto !important;",
        "  line-height: 20px !important; margin: 0 0 34px 0 !important; padding: 6px 12px !important; font-size: 16px !important;",
        f"  font-weight: 700 !important; border-radius: {PILL_R} !important; white-space: nowrap;",
        "  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35); transform: translate(-50%, 100%) scale(0) !important;",
        "  transform-origin: 50% 100%; }",
        ".range-knob-label:before { display: none !important; }",
        ".range-knob-active-state .range-knob-label { transform: translate(-50%, 0) scale(1) !important; }"])
    return comp("div", {"stylesheet": css, "style": {
        "--pill-color": "=props.color || '#78909c'", "display": "flex", "flex-direction": "column", "gap": "6px",
        "padding": "=props.row ? '8px 2px 10px' : '4px 0 0'",
        "border-bottom": "=props.row ? '1px solid rgba(127, 127, 127, 0.15)' : 'none'",
        "opacity": "=props.opacity || '1'"}}, default=[header, slider, marks])


def pill_slider(item, color, low, high, step, title, value, context, marks, unit, icon=None, ring=False,
                value_color=None, dim=None, row=False, ring_full=None):
    """An instance of the slider widget; value, context and ring_full are expressions, evaluated where it stands."""
    cfg = {"item": item, "color": color, "min": low, "max": high, "step": step, "unit": unit, "title": title,
           "value": f"={value}", "context": f"={context}", "marks": ";".join(f"{v}={t}" for v, t in marks)}
    if icon:
        cfg["icon"] = icon
    if ring:
        cfg["ring"] = True
    if ring_full:
        cfg["ringFull"] = f"={ring_full}"
    if value_color is not None:
        cfg["valueColor"] = value_color
    if dim:
        cfg["opacity"] = dim["opacity"]
    if row:
        cfg["row"] = True
    return comp("widget:pill-slider", cfg)


def timer_slider(item, color, high, hours_per_tick, context, dim=None, row=False):
    """A timer on its slider: the minutes left, Aus at 0, its ring full at what it was last set to; the countdown is
    the item's rule's."""
    m = num(item)
    ticks = [(h * 60, f"{h} h" if h else "0") for h in range(0, high // 60 + 1, hours_per_tick)]
    return pill_slider(item, color, 0, high, 15, "Timer", f"{m} > 0 ? {minutes_text(m)} : 'Aus'", context, ticks,
                       "min", ring=True, value_color=f"={m} > 0 ? '{color}' : ''", dim=dim, row=row,
                       ring_full=timer_full(item, high))


def ac_timer(dim=None, row=False):
    on, m = AC_ON_STATE, num("air_conditioning_timer")
    context = (f"{m} > 0 ? ({on} ? 'schaltet um ' + {ends_at(m)} + ' aus' : 'läuft bis ' + {ends_at(m)})"
               f" : ({on} ? 'läuft ohne Timer' : 'beim Einschalten {AC_AUTO_TIMER // 60} h')")
    return timer_slider("air_conditioning_timer", AC_BLUE, 720, 3, context, dim, row)


def vent_timer(row=False):
    auto, m = is_on("ventilation_management"), num("ventilation_timer")
    context = (f"{m} > 0 ? ({auto} ? 'Automatik pausiert bis ' : 'bis ') + {ends_at(m)}"
               f" : ({auto} ? 'Automatik regelt die Stufe' : 'Automatik aus')")
    return timer_slider("ventilation_timer", VENT_TEAL, 360, 2, context, row=row)


def degrees(item):
    n = num(item)
    return f"({n} % 1 ? {fixed(n, 1)} : {n}) + ' °C'"


def ac_setpoint(dim=None, row=False):
    ticks = [(t, f"{t} °C" if t in (18, 30) else str(t)) for t in range(18, 31, 2)]
    return pill_slider("faikout_perfera_temperature_setpoint", AC_BLUE, 18, 30, 0.5, "Soll",  # the unit's range
                       degrees("faikout_perfera_temperature_setpoint"), f"'Raum ' + {disp('faikout_perfera_temperature')}",
                       ticks, "°C", icon="material:device_thermostat", dim=dim, row=row)


def dhw_setpoint(dim=None, row=False):
    auto = is_on("heatpump_dhw_management")
    return pill_slider("pyaltherma_dhw_temp_heating", HP_ORANGE, 30, 60, 5, "Warmwasser Soll",
                       degrees("pyaltherma_dhw_temp_heating"),
                       f"'Speicher ' + {disp(HPX['tank'])} + ({auto} ? ' · Automatik regelt' : '')",
                       [(30, "30 °C"), (40, "40"), (50, "50"), (60, "60 °C")], "°C", icon="material:shower", dim=dim,
                       row=row)


def lw_offset(dim=None, row=False):
    n = f"Math.round({num('pyaltherma_leaving_water_temp_offset_heating')})"
    heating = is_on("pyaltherma_climate_control_power")
    # whether the day heating holds the offset by the day's decision (day or night phase), not whether its switch is
    # on, as the hot water's "Automatik regelt" (user, 2026-10-31)
    day_heating = "['day', 'night'].includes(items.heatpump_day_heating_state.state)"
    # the item is a plain Number in K (applied/lw_offset_kelvin.py; user, 2026-11-01, as the day heating's offset): no
    # unit given, the slider's label takes "K" from the item's display state and sends a bare number, which the MQTT
    # channel takes in its °C, as a difference
    return pill_slider("pyaltherma_leaving_water_temp_offset_heating", HP_ORANGE, -10, 10, 1, "Vorlauf-Offset",
                       f"({n} > 0 ? '+' : '') + {n} + ' K'",
                       f"'Vorlauf-Soll ' + {disp('espaltherma_leaving_water_setpoint')} + "
                       f"({heating} ? ({day_heating} ? ' · Tagheizung regelt' : '') : ' · Heizung aus')",
                       [(-10, "−10 K"), (-5, "−5"), (0, "0"), (5, "+5"), (10, "+10 K")], "", icon="material:tune",
                       dim=dim, row=row)


def day_heating_offset(row=False):
    """The day heating's offset in its window (heatpump_day_heating_offset), which its rule writes as the leaving water
    offset there (user, 2026-11-01: a slider under the Vorlauf-Offset, as moving that one in day mode is undone by the
    rule within a minute); whole K as the controller takes them, 0 to +5, its window as the context. The item is a
    plain Number, so the slider sends no unit."""
    item = "heatpump_day_heating_offset"
    n = f"Math.round({num(item)})"
    hour = lambda i: f"Math.round({num(i)})"
    return pill_slider(item, HP_ORANGE, 0, 5, 1, "Tagheizung-Offset", f"({n} > 0 ? '+' : '') + {n} + ' K'",
                       f"'Tagfenster ' + {hour('heatpump_day_heating_start')} + ':00–' + "
                       f"{hour('heatpump_day_heating_end')} + ':00'",
                       [(0, "0"), (1, "+1"), (2, "+2"), (3, "+3"), (4, "+4"), (5, "+5 K")], "",
                       icon="material:wb_sunny", row=row)


def battery_power_slider(item, title, context):
    return pill_slider(item, BATTERY_GREEN, 100, 3500, 100, title, f"Math.round({num(item)}) + ' W'", f"'{context}'",
                       [(100, "100 W"), (1000, "1000 W"), (2000, "2000 W"),
                        (3500, "3500 W")], "W", icon="material:bolt",
                       row=True)


def battery_period_slider():
    item = "huawei_inverter_energy_storage_forced_charging_period"
    return pill_slider(item, BATTERY_GREEN, 5, 360, 5, "Zwangsladedauer", minutes_text(num(item)),
                       "'wie lange zwangsweise geladen wird'", [(5, "5 min"), (120, "2 h"), (240, "4 h"), (360, "6 h")],
                       "min", icon="material:hourglass_bottom", row=True)


# heating and hot water as two switch pills side by side, named short to fit a phone; under them the automations'
# switches as rows, one under the other as on the ventilation's page (user, 2026-10-30): Automatik first, the group
# heatpump_management (OR), which passes the command on to its members, then each of them alone, the hot-water
# automation, the cycle guard and the day heating; the day heating off alone is a pause until the next window start,
# when its rule switches it on again (with all automations off it stays off)
HP_SWITCH_BAR = [("Heizung", "pyaltherma_climate_control_power", "material:local_fire_department"),
                 ("Warmwasser", "pyaltherma_dhw_power", "material:shower")]
def day_heating_decision():
    """The day heating's last decision as a line (user, 2026-11-21, in the Regelung popup), from its JSON item
    {at, source: forecast or mean, forecast, mean}: when, what came of it, the 24-hour mean it took (the forecast with
    its offset, or the measured mean without a fresh forecast) against the threshold, and when the next one falls (the
    window's start or end). Hidden while the item holds no decision."""
    dec = "((x) => x.charAt(0) === '{' ? JSON.parse(x) : null)('' + items.heatpump_day_heating_decision.state)"
    start, end = (f"Math.round(Number(items.heatpump_day_heating_{k}.state))" for k in ("start", "end"))
    text = (f"((d, a, b) => 'Entscheidung ' + "
            # the day only when it is not today (openHAB down at a decision point)
            "(d.at.slice(0, 10) === dayjs().format('YYYY-MM-DD') ? '' : d.at.slice(8, 10) + '.' + d.at.slice(5, 7) + "
            "'. ') + Number(d.at.slice(11, 13)) + d.at.slice(13, 16) + ': ' + "
            f"(d.mean >= {DAY_HEATING_SEASON} ? (Number(d.at.slice(11, 13)) < b ? 'Tagheizung' : 'Nachtabsenkung') : "
            "'Normalbetrieb') + ' · ' + "
            f"(d.source === 'forecast' ? 'Prognose' : 'gemessen') + ' {HP_AVG_NAME} ' + {fixed('Number(d.mean)', 1)} + "
            f"' °C, ' + 'Schwelle' + ' {DAY_HEATING_SEASON} °C · ' + 'nächste' + ' ' + "
            "((h) => h >= a && h < b ? b : a)(dayjs().hour()) + ':00')"
            f"({dec}, {start}, {end})")
    return label(f"={text}", visible=f"={dec} !== null",
                 **{"font-size": "11px", "opacity": "0.7", "line-height": "15px", "padding": "0 2px"})


DAY_HEATING_PAUSE_END = ("=items.heatpump_management.state === 'ON' ? ((s) => Number.isFinite(s) ? 'Aus bis ' + "
                         "Math.floor(s) + ':' + ('0' + Math.round(s % 1 * 60)).slice(-2) : 'Aus')"
                         "(Number(items.heatpump_day_heating_start.state)) : 'Aus'")
# Automatik with the ventilation's icon for its Automatik (user, 2026-10-30)
HP_AUTOMATION = [("Automatik", "material:tune", "heatpump_management", None),
                 ("Warmwasser-Automatik", "material:shower", "heatpump_dhw_management", None),
                 # named as the hot water's, "-Automatik" (user, 2026-11-01)
                 ("Taktschutz-Automatik", "material:timer", "heatpump_cycle_management", None),
                 ("Tagheizung-Automatik", "material:wb_sunny", "heatpump_day_heating", DAY_HEATING_PAUSE_END)]
HP_PILL_WIDTH = "120px"  # Warmwasser fits; three abreast in a wide panel, two and one on a phone


def hp_pill(title):
    return next(pill_switch(t, item, HP_ORANGE, icon) for t, item, icon in HP_SWITCH_BAR if t == title)


def operation_section(*titles, row=False):
    """Betrieb: heating and hot water as switch pills under their title, both or the ones given, and under them the
    automation's switches as rows, which draw their own dividers."""
    pills = [hp_pill(t) for t in (titles or [t for t, _, _ in HP_SWITCH_BAR])]
    rows = [switch_row(t, icon, item, HP_ORANGE, off) for t, icon, item, off in HP_AUTOMATION]
    return section("material:toggle_on", "Betrieb", HP_ORANGE, [pill_switches(*pills, min_width=HP_PILL_WIDTH),
                                                                 div(rows)], row=row, divider=False)


# ---- the popups of the heat pump card's tiles (the only quick popups left, user 2026-10-06): Regelung all the heat
# pump's controls, the devices their values over the day, one grid per value in one stacked chart with one tooltip
# (user, 2026-10-04), two together only where they belong together: a temperature and its target, leaving and inlet
# water, the outdoor air and the heat exchanger that draws heat from it; the parts of the heat pump's power and energy
# stay together, as energy balances do

# a quick panel opens at Framework7's 630 × 630 px, as every item popup (user, 2026-11-20: as large as all the others)


def details_button(page, color):
    return div([comp("oh-button", {"text": "Alle Details", "action": "popup", "actionModal": f"page:{page}",
                                   "outline": True, "small": True,
                                   "style": {"color": color, "border-color": color, "width": "auto",
                                             "padding": "0 12px"}})],
               **{"display": "flex", "justify-content": "flex-end", "padding-top": "4px"})


def quick(icon, title, color, state, children, page):
    """A part's values or controls under a head with its state, and the way to its page; opened as a popup of
    the item popups' size, the bar names the part (config.label). icon: a glyph, or a device's drawing as the heat
    pump card shows it (hp_device_icon()); either large in its ring as a device page's head (user, 2026-10-17: as the
    household appliances' popups), the drawing's units scaled from the card's pixels to ICON_SIZE."""
    if isinstance(icon, dict):
        icon["config"].update({"width": ICON_SIZE, "height": ICON_SIZE})
    else:
        icon = glyph_icon(icon, color)
    # beside the large icon the state may take a second line instead of being cut
    head = div([icon,
                div([label(title, **{"font-size": "15px", "font-weight": "600"}),
                     label(f"={state}", **{"font-size": "12px", "opacity": "0.7"})],
                    **{"display": "flex", "flex-direction": "column", "gap": "2px", "min-width": "0"})],
               **{"display": "flex", "align-items": "center", "gap": "18px", "padding-bottom": "4px"})
    root = div([div([head, *children, details_button(page, color)],
                    **{"display": "flex", "flex-direction": "column", "gap": "6px", "padding": "12px 14px"})])
    # a chart's closed period menu would stretch the popup by its full length, as on the pages (PERIOD_MENU)
    root["config"].update({"label": title, "stylesheet": "\n".join([CARD_STYLE, PERIOD_MENU])})
    return root


QUICK_GRID = 120  # a grid's height in a quick popup's stacked chart


def quick_stack(*panels, weights=None):
    """A quick popup's values over the day: stacked_chart() with grids of QUICK_GRID (a panel's own weight scales
    it), so the popup's charts share one tooltip and one pair of period arrows."""
    weights = [pnl[3] if len(pnl) > 3 else 1 for pnl in panels]
    # a fixed height ("16px", a state band) counts as it is
    total = sum(float(w[:-2]) if isinstance(w, str) else w * QUICK_GRID for w in weights)
    return stacked_chart(list(panels), round(STACK_TOP + STACK_BOTTOM + (len(panels) - 1) * STACK_GAP + total))


def hp_control_quick():
    """The heat pump's control: all its controls, as on its page: Smart Grid, heating, hot water and the automation,
    the DHW setpoint, the hot-water boost, the leaving water offset and under it the day heating's, with its last
    decision."""
    on = lambda item: f"(items.{item}.state === 'ON' ? 'an' : 'aus')"
    state = f"'Heizung ' + {on('pyaltherma_climate_control_power')} + ' · Warmwasser ' + {on('pyaltherma_dhw_power')}"
    return quick("material:tune", "Regelung", HP_ORANGE, state,
                 [smart_grid_section(row=True), operation_section(row=True), dhw_setpoint(row=True), dhw_boost(),
                  lw_offset(row=True), day_heating_offset(row=True), day_heating_decision()], "heatpump")


# the heat pump's charts over the day, as panels of stacked_chart(), shared by the card's popups and its page

def hp_indoor_panels():
    """The indoor unit: the heat pump's measured draw without the backup heater, the water's flow and pressure, the
    backup heater."""
    return [("Leistung ohne Heizstab", [area("Leistung", HPX["circuit"], HP_ORANGE)], value_axis("W", min=0)),
            ("Durchfluss", [area("Durchfluss", HPX["flow"], "#64b5f6")], value_axis("l/min", min=0)),
            ("Wasserdruck", [line("Wasserdruck", HPX["water_pressure"], "#4fc3f7")], span_axis("bar")),
            ("Heizstab", [area("Heizstab", HPX["buh_power"], HEATER_RED)], value_axis("W", min=0))]


def hp_outdoor_panels():
    """The outdoor unit: its circuit's power, the compressor's frequency, the outdoor temperature against its heat
    exchanger's, whose gap tells how hard it pulls heat from the air, and its outdoor air sensor."""
    return [("Leistung", [area("Leistung", HPX["circuit"], HP_ORANGE)], value_axis("W", min=0)),
            ("Verdichter", [line("Verdichter", HPX["hz"], "#78909c")], value_axis("Hz", min=0)),
            ([("Außen", "#26a69a"), ("Wärmetauscher", "#4fc3f7")],
             [line("Außen", HPX["outdoor"], "#26a69a"), line("Wärmetauscher", HPX["exchanger"], "#4fc3f7")],
             span_axis("°C")),
            ("Außenluft", [line("Außenluft", "espaltherma_outdoor_air_temp", "#9e9e9e")], span_axis("°C"))]


def hp_refrigerant_panels():
    """The refrigerant: hot gas with its target, liquid, the outdoor heat exchanger, the pressure."""
    return [([("Heißgas", REFRIGERANT), ("Soll gestrichelt", REFRIGERANT)],
             [line("Heißgas", HPX["hot_gas"], REFRIGERANT),
              line("Heißgas Soll", "espaltherma_target_discharge_temp", REFRIGERANT, dashed=True)], span_axis("°C")),
            ("Flüssig", [line("Flüssig", HPX["refrigerant"], "#4fc3f7")], span_axis("°C")),
            ("Wärmetauscher", [line("Wärmetauscher", HPX["exchanger"], "#26a69a")], span_axis("°C")),
            ("Druck", [line("Druck", HPX["pressure"], REFRIGERANT)], span_axis("bar"))]


def hp_circuit_panels():
    """The heating circuit: leaving and inlet water, the water's heat (negative while a defrost takes heat from it)."""
    return [([("Vorlauf", SUPPLY), ("Rücklauf", RETURN)],
             [line("Vorlauf", HPX["supply"], SUPPLY), line("Rücklauf", HPX["return"], RETURN)], span_axis("°C")),
            ("Wärme", [area("Wärme", HPX["water_heat"], HP_ORANGE)], value_axis("W"))]


BAND_H = "16px"  # every state band as high, its bars filling it
BAND_GAP = 40  # above a band, which has no axis name: room for its title
# a band's track, a grey that reads on both themes' backgrounds (MainUI evaluates no expression in a grid's config)
BAND_TRACK = "rgba(127, 127, 127, 0.13)"


def band_panel(title, item, active, rest, extra=(), in_tooltip=False, display=None):
    """An item's states as a slim horizontal band, a panel of stacked_chart() (user, 2026-10-05): the periods of the
    active states, (state, label, colour), as bars in their colours on a faint track (the grid's background, see
    stacked_chart()); every other state, named rest, transparent, so a quiet day is an empty track instead of a grey
    bar saying Aus. No text in the bars: the title names the active state in its colour (display, (name, colour)
    pairs; by default the title in the first active state's colour). It stays out of the chart's axis tooltip: MainUI's
    smart formatter would read a bar's start as its value and a part of its id as its unit ("NaN" and a long number)."""
    # MainUI draws every bar's state as text in it and leaves out UNDEF and NULL only: the rest becomes UNDEF, so
    # nothing is drawn there, an active state a run of zero-width spaces, a key of its own for its colour that writes
    # nothing; a bar's tooltip names it in words where the band stands alone (state_band()). MainUI maps into a copy of
    # the fetched states since 5.3.0.M4 (openhab-webui#4587), so each pass maps the item's own states
    keys = {v: "\u200b" * (k + 1) for k, (v, _, _) in enumerate(active)}
    names = " : ".join(f"s === '{v}' ? '{keys[v]}'" for v, _, _ in active)
    words = " : ".join(f"p.value[3] === '{keys[v]}' ? '{t}'" for v, t, _ in active)
    tip = state_tooltip(f"({words} : '{rest}')")
    return (display or [(title, active[0][2])],
            [comp("oh-state-series", {"name": title, "item": item, "yValue": 0, "yHeight": 1,
                                      "mapState": f"=(s) => {names} : 'UNDEF'",
                                      "stateColor": {keys[v]: c for v, _, c in active},
                                      "tooltip": {"formatter": tip} if in_tooltip else {"show": False}}), *extra],
            comp("oh-category-axis", {"categoryType": "values", "data": [title], "show": False}), BAND_H)


def state_band(title, item, active, rest, display=None):
    """A day chart of nothing but an item's states as a band (band_panel()); its tooltip gives a bar's state and
    duration, the rest's too."""
    band = stacked_chart([band_panel(title, item, active, rest, in_tooltip=True, display=display)], 120)
    band["slots"]["tooltip"] = [comp("oh-chart-tooltip", {"show": True, "confine": True})]  # alone, a bar's own
    return band


def hp_tank_panels():
    """The DHW tank: its temperature with its setpoint, and when its booster heater (BSH) ran, as a band."""
    return [([("Temperatur", DHW_C), ("Soll gestrichelt", DHW_C)],
             [line("Temperatur", HPX["tank"], DHW_C), line("Soll", HPX["tank_set"], DHW_C, dashed=True)],
             span_axis("°C")),
            # the band's own state series stays out of the tooltip (band_panel()); its state comes in by the heater's
            # power, 2 kW while it heats
            band_panel("Zusatzheizung", HPX["bsh"], [("ON", "An", HP_ORANGE)], "Aus",
                       extra=[on_off_series("Zusatzheizung", HPX["bsh_power"], HP_ORANGE)])]


def hp_valve_band():
    """The three-way valve: when it served the heating circuits and when the tank."""
    return state_band("Stellung", HPX["valve"], [("DHW", "Warmwasser", DHW_C)], "Heizung",
                      display=[("Auf Warmwasser", DHW_C)])


def hp_bands():
    """The valve's position and the defrosts as bands."""
    # the bands' states reach the tooltip by numeric mirrors (rule heatpump_state_numbers), as ECharts leaves a band
    # out of a shared tooltip; the valve's position for the heating circuits, its rest, stays an empty track
    return [band_panel("Ventil", HPX["valve"], [("DHW", "Warmwasser", DHW_C)], "Heizung",
                       extra=[state_text_series("Ventil", "heatpump_valve_value", DHW_C,
                                                [(0, "Heizung"), (1, "Warmwasser")])],
                       display=[("Ventil auf Warmwasser", DHW_C)]),
            band_panel("Abtauen", HPX["defrost"], [("ON", "An", "#4fc3f7")], "Aus",
                       extra=[state_text_series("Abtauen", "heatpump_defrost_value", "#4fc3f7", [(0, "Aus"), (1, "An")])])]


def hp_operation_panels():
    """How the heat pump heats over the day: the valve's position and the defrosts as bands, the compressor, the
    water's flow, leaving and inlet water, the water's heat and the two electric heaters."""
    return hp_bands() + [
            ("Verdichter", [line("Verdichter", HPX["hz"], "#78909c")], value_axis("Hz", min=0)),
            ("Durchfluss", [area("Durchfluss", HPX["flow"], "#64b5f6")], value_axis("l/min", min=0)),
            ([("Vorlauf", SUPPLY), ("Rücklauf", RETURN)],
             [line("Vorlauf", HPX["supply"], SUPPLY), line("Rücklauf", HPX["return"], RETURN)], span_axis("°C")),
            ("Wärme", [area("Wärme", HPX["water_heat"], HP_ORANGE)], value_axis("W")),
            ([("Heizstab", HEATER_RED), ("Zusatzheizung", HP_ORANGE)],
             [area("Heizstab", HPX["buh_power"], HEATER_RED), area("Zusatzheizung", HPX["bsh_power"], HP_ORANGE)],
             value_axis("W", min=0))]


def hp_cop_panels():
    """The COP over the day and the outdoor temperature it follows."""
    return [("COP", [area("COP", HPX["cop"], COP_C)], value_axis("COP", min=0)),
            ("Außentemperatur", [line("Außen", HPX["outdoor"], "#26a69a")], span_axis("°C"))]


# a day's COP in a tooltip, a dash on a day without its part (no heating that day, today before the first run)
COP_TIP = "(v > 0 ? v.toLocaleString('de-AT', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '–')"


def cop_day_line(name, item, color, **extra):
    """A day's COP per day of the month as a line that leaves out the days at 0, a day without its part (no heating
    that day, today before its first run), where a plain line plunged to 0 (user, 2026-10-18: lines instead of
    columns): a custom series that draws the whole line at its last day through the days above 0 only, a dot on each,
    so such a day shows as a missing dot (MainUI's expressions know no loop: the points come from a string of as many
    spaces). Its tooltip wants COP_TIP among its chart's texts."""
    pts = ("' '.repeat(params.dataInsideLength).split('').map((s, i) => [api.value(0, i), api.value(1, i)])"
           ".filter((v) => v[1] > 0).map((v) => api.coord(v))")
    render = (f"=(params, api) => params.dataIndexInside === params.dataInsideLength - 1 ? ((pts) => "
              f"({{type: 'group', children: [{{type: 'polyline', shape: {{points: pts}}, style: {{fill: 'none', "
              f"stroke: '{color}', lineWidth: 2}}}}].concat(pts.map((p) => ({{type: 'circle', shape: "
              f"{{cx: p[0], cy: p[1], r: 3}}, style: {{fill: '{color}'}}}})))}}))({pts}) : null")
    return daily(name, item, color, type="custom", renderItem=render, encode={"x": 0, "y": 1}, progressive=0, **extra)


def hp_cop_month(total=True, height="270px"):
    """The day's COPs per day of the month as lines (cop_day_line()): space heating, hot water and the total, their
    mix (total: False leaves it to Wärmepumpe pro Tag)."""
    chart_ = month_chart([cop_day_line("Heizung", "espaltherma_dcop_space", SPACE_C),
                          cop_day_line("Warmwasser", "espaltherma_dcop_dhw", DHW_C)]
                         + [cop_day_line("Gesamt", "espaltherma_dcop", COP_C)] * total, "COP", height=height)
    chart_["slots"]["tooltip"][0]["config"]["texts"] = {n: COP_TIP for n in ("Heizung", "Warmwasser", "Gesamt")}
    return chart_


# the heat pump's mean powers per day (rule energy_daily_totals, applied/hp_day_means.py), each the day's energy over
# the hours of its purpose (user, 2026-11-28: "Die Warmwasserleistung nur für den Betrieb im Warmwasser rechnen, der
# Rest fällt nur im Heizbetrieb auf die Heizung"; "Rest des Tages"): the hot water's over the hours the heat pump made
# hot water (the valve on DHW, or the booster heater on), the space heating's electricity and heat (user, the same day:
# "nur Heizung, ohne Warmwasser") over the rest of the hours with the heating switched on; today's those so far, 0
# below 6 minutes. The hot water's electricity too (user, the same day: "Für das Warmwasser braucht es doch auch eine
# durchschnittliche Stromleistung"); each pair in its purpose's colour, as the heating card's chart (hp_day_means()
# lightens the heat's). Four names do not fit one line of the legend at 412 px: the heating's pair over the hot water's
HP_DAY_MEANS = [("Strom Heizung", "energy_daily_heatpump_space_electric_mean", SPACE_C),
                ("Wärme Heizung", "energy_daily_heatpump_space_heat_mean", SPACE_C),
                ("Strom Warmwasser", "energy_daily_heatpump_dhw_electric_mean", DHW_C),
                ("Wärme Warmwasser", "energy_daily_heatpump_dhw_heat_mean", DHW_C)]
# the hours the means divide by, the day's or today's so far
SPACE_HOURS, DHW_HOURS = "energy_daily_heatpump_space_hours", "energy_daily_heatpump_dhw_hours"
HP_DAY_HOURS = [("Heizung", SPACE_HOURS, SPACE_C), ("Warmwasser", DHW_HOURS, DHW_C)]


def hp_day_means(height="320px"):
    """The heat pump's mean powers per day of the month, a bar per purpose and day, as the heating card's chart (user,
    2026-12-01: "Die Balken im Pop-up für die Leistung sollen je nach Modus gestackt sein"): as high as the mean heat,
    in a light shade of the purpose's colour (MEAN_AIR), the mean electricity a solid foot in it, the rest the heat
    from the air. The heat holds the electricity, so the electricity's bars are not stacked on the heat's, which would
    count it twice, but drawn over their foot: they stand on a hidden twin of the month's axis, which lays out its two
    bars a day as the visible one does. The legend in two lines, the heating's pair over the hot water's (an empty
    name breaks a plain legend's line), the plot 22 px higher above it; it switches no series off, as one hidden on
    one axis would move the other axis's bars off theirs. The tooltip in the legend's order (bySeries)."""
    light = lambda c: "rgba({}, {}, {}, {})".format(*(int(c[i:i + 2], 16) for i in (1, 3, 5)), MEAN_AIR)  # noqa: E731
    series = []
    for (el_name, el, c), (heat_name, heat, _) in (HP_DAY_MEANS[:2], HP_DAY_MEANS[2:]):
        series += [daily(el_name, el, c, xAxisIndex=1, z=3),
                   daily(heat_name, heat, light(c), itemStyle={"color": light(c), "borderRadius": [4, 4, 0, 0]})]
    chart_ = month_chart(series, "W", height=height)
    chart_["slots"]["yAxis"][0]["config"]["axisLabel"] = W_LABELS  # the means are persisted in kW
    twin = copy.deepcopy(chart_["slots"]["xAxis"][0])
    twin["config"]["show"] = False
    chart_["slots"]["xAxis"].append(twin)
    names = [name for name, _, _ in HP_DAY_MEANS]
    chart_["slots"]["legend"][0]["config"].update({"type": "plain", "data": names[:2] + [""] + names[2:],
                                                   "selectedMode": False})
    chart_["slots"]["tooltip"][0]["config"]["bySeries"] = True
    chart_["slots"]["grid"][0]["config"]["bottom"] = "82"
    return chart_


def hp_day_hours(height="270px"):
    """The hours of each purpose per day of the month, stacked, which the day's means divide by: the heating's (with
    the heating switched on, without the hot water's) and the hot water's."""
    last = len(HP_DAY_HOURS) - 1
    return month_chart([daily(name, item, c, stack="day",
                              **({"itemStyle": {"color": c, "borderRadius": [4, 4, 0, 0]}} if i == last else {}))
                        for i, (name, item, c) in enumerate(HP_DAY_HOURS)], "h", height=height)


def hp_split_charts(part_power, part_energy, parts):
    """Electricity or heat by part: the parts' power over the day, their energy per day of the month stacked;
    part_power and part_energy name a part's items by its key. A balance of one quantity, so the parts share a chart
    (each on a time axis of its own, see own_time_axes())."""
    day = day_chart([area(name, part_power.format(key), c) for name, key, c in parts], height="260px")
    month = month_chart([daily(name, part_energy.format(key), c, stack="day",
                               **({"itemStyle": {"color": c, "borderRadius": [4, 4, 0, 0]}} if i == len(parts) - 1
                                  else {}))
                         for i, (name, key, c) in enumerate(parts)], "kWh")
    return day, month


# ---- the popups


def quick_values(*tiles):
    """Values of a quick popup in the device pages' forms, at most two abreast, over its charts. The tiles
    open no item popup here: an item popup over this one would cover it, and its charts show the course."""
    def unlinked(v):
        if isinstance(v, dict):
            if v.get("component") == "oh-link" and v.get("config", {}).get("actionModal") == "widget:item-popup":
                return None
            return {k: unlinked(x) for k, x in v.items()}
        if isinstance(v, list):
            return [x for x in (unlinked(y) for y in v) if x is not None]
        return v
    tiles = [unlinked(t) for t in tiles]
    if len(tiles) == 1:  # alone it takes the whole row, no empty half beside it
        tiles[0]["config"]["style"]["grid-column"] = "1 / -1"
    # a track at least half the row (less the gap and a pixel's slack): no third column with an empty track in 630 px
    return div(tiles, **{"display": "grid",
                         "grid-template-columns": "repeat(auto-fill, minmax(max(170px, calc(50% - 5px)), 1fr))",
                         "gap": "8px"})


def hp_indoor_quick():
    """The indoor unit over the day, as the outdoor unit's popup shows its own."""
    state = (f"{kw2(HPX['circuit'], HPX['buh_power'])} + ' · ' + {disp(HPX['flow'])} + ' · ' + "
             f"{disp(HPX['water_pressure'])}")
    return quick(hp_device_icon("indoor"), "Innengerät", "#64b5f6", state,
                 [quick_values(pump_tile("", HPX["flow"]), rating_tile("Wasserdruck", "espaltherma_water_pressure",
                                                                       "pressure")),
                  quick_stack(*hp_indoor_panels())], "heatpump")


def hp_outdoor_quick():
    """The outdoor unit over the day."""
    state = f"{kw2(HPX['circuit'])} + ' · ' + {disp(HPX['hz'])} + ' · außen ' + {disp(HPX['outdoor'])}"
    # how hard it pulls heat from the air: the outdoor air against its heat exchanger
    return quick(hp_device_icon("outdoor"), "Außengerät", HP_ORANGE, state,
                 [quick_values(ring_tile("Verdichter", HPX["hz"], "#fb8c00", pct_expr=f"{num(HPX['hz'])} / {HZ_FULL} * 100",
                                         sub=f"von {HZ_FULL} Hz"),
                               pair_tile("Luft · Tauscher", HPX["outdoor"], HPX["exchanger"], "außen",
                                         "Wärmetauscher")),
                  quick_stack(*hp_outdoor_panels())], "heatpump")


def hp_refrigerant_quick():
    """The refrigerant over the day."""
    state = f"'Heißgas ' + {disp(HPX['hot_gas'])} + ' · ' + {disp(HPX['pressure'])}"
    target = "espaltherma_target_discharge_temp"
    return quick("material:severe_cold", "Kältemittel", REFRIGERANT, state,
                 [quick_values(setpoint_tile("Heißgas gegen Soll", HPX["hot_gas"], num(target), dash(disp(target)),
                                             0, 100, "#ba68c8", tol=3, valid=f"{num(target)} > 0", set_item=target)),
                  quick_stack(*hp_refrigerant_panels())], "heatpump")


def hp_circuit_quick():
    """The heating circuit: its leaving water offset and its course over the day."""
    state = f"'Vorlauf ' + {disp(HPX['supply'])} + ' · Rücklauf ' + {disp(HPX['return'])}"
    lws = "espaltherma_leaving_water_setpoint"
    return quick("material:waves", "Heizkreis", SUPPLY, state,
                 [lw_offset(row=True),
                  quick_values(spread_tile("Vorlauf → Rücklauf", HPX["supply"], HPX["return"], "Vorlauf", "Rücklauf"),
                               setpoint_tile("Vorlauf gegen Soll", HPX["supply"], num(lws), dash(disp(lws)), 20, 50,
                                             "#e57373", set_item=lws)),
                  quick_stack(*hp_circuit_panels())], "heatpump")


def hp_tank_quick():
    """The DHW tank over the day."""
    state = (f"{disp(HPX['tank'])} + ' · Soll ' + {disp(HPX['tank_set'])} + ' · Zusatzheizung ' + "
             f"({BSH_ON} ? 'an' : 'aus')")
    return quick(hp_device_icon("tank"), "Warmwasserspeicher", DHW_C, state,
                 [quick_values(tank_tile("Temperatur oben", HPX["tank"], HPX["tank_set"])),
                  quick_stack(*hp_tank_panels())], "heatpump")


def hp_valve_quick():
    """The three-way valve over the day."""
    state = f"({DHW_MODE} ? 'Warmwasser' : 'Heizung')"
    return quick(hp_device_icon("valve"), "3-Wege-Ventil", "#ffb74d", state, [hp_valve_band()], "heatpump")


def floor_quick(title, temperature, humidity, co2, page):
    """A floor's climate over the day: temperature, humidity, the CO₂ where it is measured; its floor loops in the
    head, as the heat pump card draws them."""
    state = f"{disp(temperature)} + ' · ' + {percent(humidity)}" + (f" + ' · ' + {disp(co2)}" if co2 else "")
    panels = [("Temperatur", [line("Temperatur", temperature, "#f48fb1")], span_axis("°C")),
              ("Luftfeuchtigkeit", [line("Luftfeuchtigkeit", humidity, "#4fc3f7")], span_axis("%"))]
    if co2:
        panels.append(("CO₂", [area("CO₂", co2, "#78909c")], value_axis("ppm", scale=True)))
    # the air rated in words above its course (user, 2026-10-06)
    ratings = ([rating_tile("Luftfeuchtigkeit", humidity, "humidity", value_expr=f"={percent(humidity)}")] +
               ([rating_tile("CO₂", co2, "co2")] if co2 else []))
    return quick(hp_device_icon("floor"), title, "#f48fb1", state, [quick_values(*ratings), quick_stack(*panels)],
                 page)


# the parts heatpump_metering splits the heat pump's power and energy into, in the colours of the card's day bars
HP_PARTS = [("Heizung", "space", SPACE_C), ("Warmwasser", "dhw", DHW_C), ("Standby", "standby", STANDBY_C)]
HP_ELECTRIC = ("espaltherma_electrical_power_{}", "espaltherma_energy_{}_today", HP_PARTS)
HP_HEAT = ("espaltherma_heating_power_{}", "espaltherma_heating_energy_{}_today", HP_PARTS[:2])


def hp_split_quick(title, icon, color, power, today, split):
    """Electricity or heat by part (hp_split_charts(), split: HP_ELECTRIC or HP_HEAT)."""
    state = f"{kw2(power)} + ' · heute ' + {fixed(num(today), 1)} + ' kWh'"
    day, month = hp_split_charts(*split)
    # by purpose now and today, as bars of the parts, over the charts (user, 2026-10-06)
    part_power, part_energy, parts = split
    now_parts = [(n, num(part_power.format(k)), c) for n, k, c in parts]
    day_parts = [(n, num(part_energy.format(k)), c) for n, k, c in parts]
    now_total = " + ".join(e for _, e, _ in now_parts)
    day_total = " + ".join(e for _, e, _ in day_parts)
    values = quick_values(
        vt_tile([vt_head("Jetzt nach Zweck"), vt_value(f"={power_fmt(now_total)}"),
                 split_bar(now_parts, now_total), split_legend(now_parts, power_fmt)], wide=True),
        vt_tile([vt_head("Heute nach Zweck"), vt_value(f"={fixed(f'({day_total})', 1)} + ' kWh'"),
                 split_bar(day_parts, day_total), split_legend(day_parts)], wide=True))
    return quick(f"material:{icon}", title, color, state,
                 [values, titled(day, "Leistung"), titled(month, "Energie pro Tag")], "heatpump")


def hp_means_quick():
    """The heat pump's mean powers of the day, each over the hours of its purpose (applied/hp_day_means.py), as the
    heating card's tiles of the means open it (user, 2026-11-28): today's with their hours, over the means per day of
    the month and the hours per day."""
    (_, electric, _), (_, heat, _), (_, dhw_electric, _), (_, dhw, _) = HP_DAY_MEANS
    space_h, dhw_h = num(SPACE_HOURS), num(DHW_HOURS)
    # these means are persisted in kW
    kw = lambda item: f"({num(item)} > 0 ? {power_fmt(f'1000 * {num(item)}')} : '–')"
    hours = lambda h: f"({h} >= 0 ? {fixed(h, 1)} : '–') + ' h'"
    state = f"'heute Heizung ' + {hours(space_h)} + ' · Warmwasser ' + {hours(dhw_h)}"
    values = quick_values(
        vt_tile([vt_head("Heizwärme heute"), vt_value(f"={kw(heat)}"),
                 label(f"='Strom ' + {kw(electric)} + ' · ' + {hours(space_h)}", **VT_SUB)]),
        vt_tile([vt_head("Warmwasser heute"), vt_value(f"={kw(dhw)}"),
                 label(f"='Strom ' + {kw(dhw_electric)} + ' · Ladezeit ' + {hours(dhw_h)}", **VT_SUB)]))
    return quick("material:speed", "Ø Leistung", HP_ORANGE, state,
                 [values, titled(hp_day_means(), "Ø Leistung pro Tag"), titled(hp_day_hours(), "Stunden pro Tag")],
                 "heatpump")


def hp_cop_quick():
    """The COP over the day with the outdoor temperature, and the day's COPs per day of the month."""
    cop = num(HPX["cop"])
    day_cop = num("espaltherma_dcop")
    state = f"'jetzt ' + ({cop} > 0 ? {fixed(cop, 2)} : '–') + ' · heute ' + ({day_cop} > 0 ? {fixed(day_cop, 2)} : '–')"
    # the conversion now (while the compressor runs) and of the day with the purposes' COPs, over the charts
    return quick("material:eco", "COP", COP_C, state,
                 [quick_values(hp_flow("", HPX["heat"]), hp_day_flow("", "espaltherma_dcop")),
                  quick_stack(*hp_cop_panels()), titled(hp_cop_month(), "COP pro Tag")], "heatpump")


QUICK_PANELS = {"heatpump-control-quick": hp_control_quick, "heatpump-indoor-quick": hp_indoor_quick,
                "heatpump-outdoor-quick": hp_outdoor_quick,
                "heatpump-refrigerant-quick": hp_refrigerant_quick, "heatpump-circuit-quick": hp_circuit_quick,
                "heatpump-tank-quick": hp_tank_quick, "heatpump-valve-quick": hp_valve_quick,
                "heatpump-electric-quick": lambda: hp_split_quick(
                    "Elektrisch", "bolt", ELECTRIC_C, HPX["power"], "espaltherma_energy_today", HP_ELECTRIC),
                "heatpump-heat-quick": lambda: hp_split_quick(
                    "Wärme", "local_fire_department", SUPPLY, HPX["heat"], "espaltherma_heating_energy_today", HP_HEAT),
                "heatpump-cop-quick": hp_cop_quick, "heatpump-means-quick": hp_means_quick,
                "upper-floor-quick": lambda: floor_quick("Obergeschoss", "tado_temperature", "tado_humidity",
                                                         None, "tado"),
                "ground-floor-quick": lambda: floor_quick("Erdgeschoss", HPX["indoor"], "apollo_air_1_humidity",
                                                          "apollo_air_1_co2", "apollo_air_1")}
_QUICK = {}


def quick_panel(uid):
    """An instance of a quick panel widget with its items (built once)."""
    if uid not in _QUICK:
        _QUICK[uid] = role_widget(uid, QUICK_PANELS[uid])
    return _QUICK[uid]


# widgets whose props are items named by their role, built with the items and turned into props (see widgets()):
# uid: (builder, title); a card places them with their items, which it takes from its own props in turn
ROLE_WIDGETS = {}
ITEM_PARAMS = {}  # uid: the props of a widget that take an item, for the widgets that place it


def role_widget(uid, builder):
    """An instance of a widget built from builder with its items as role props; its charts start below their period
    buttons, as on the pages."""
    tree = plots_below_controls(builder())
    props = {i: item_prop(i) for i in items_in(tree)}
    ROLE_WIDGETS[uid] = (tree, props)
    ITEM_PARAMS[uid] = set(props.values())
    return comp(f"widget:{uid}", {p: i for i, p in props.items()})


# a switch tile's share pill while lit: its colour lightened as the strip's pastel colours are, so the dark text of
# every share pill reads on it (on the full colours it would not on the purple and brown ones, white not on the
# yellow and green ones)
SWITCH_SHARE_FILL = "color-mix(in srgb, var(--tile-color) 55%, #ffffff)"
SWITCH_STANDBY = 2  # W, at most what a switched-on plug draws idle (the coffee machine's 1 to 2 W): its pill at rest
# a switch tile too narrow for a four-digit power and its share's pill side by side (about 89 px with "100 %"; 92 px
# of content is a tile of 110 px: the overview's two columns up to about 1650 px window width): the pill under the
# power instead of cutting it (container query on the tile, which measures its content box); there 5 px under the
# power and no room over it, as the power keeps the name's distance
SWITCH_NARROW = ("@container (max-width: 91.9px) { .switch-value { flex-direction: column !important; "
                 "align-items: flex-start !important; gap: 5px !important; margin-top: 0 !important; } }")
# the share pill's air: about 3 px from the glyphs above and below it (it reaches 2 px into the name's above and
# touched today's energy below without; user, 2026-12-04: "sitzt etwas knapp"), as the strip's pill keeps about 4 px
SWITCH_PILL_AIR = "5px 0 3px"


def switch_tile_widget():
    """The widget every switch tile is an instance of: a plug or device as a small card, its icon and a round on/off
    badge (power_badge(); An or Aus before 2026-12-04), name, a value and an optional second one (e.g. power and
    today's energy); a tap anywhere switches it; while on it is tinted and outlined in its colour. With share, a
    share (e.g. of the house's power) in a pill beside the value as the tiles under the energy flow show theirs
    (share_badge(); user, 2026-12-04): filled in a light shade of the tile's colour while shareOn, grey at rest; under
    the value where the tile is too narrow for both (SWITCH_NARROW), with room above and below (SWITCH_PILL_AIR)."""
    on = "items[props.item].state === 'ON'"
    line = {"white-space": "nowrap", "overflow": "hidden", "text-overflow": "ellipsis"}
    value = div([label("=props.value || ''", **{**line, "font-size": "12px", "opacity": "0.7", "line-height": "15px",
                                                "flex": "0 1 auto", "min-width": "0"}),
                 share_badge("=props.share", "props.shareOn", SWITCH_SHARE_FILL, "=!!props.share", flex="none")],
                **{"display": "flex", "align-items": "center", "gap": "8px", "min-width": "0",
                   "margin": f"=props.share ? '{SWITCH_PILL_AIR}' : '0'"})
    value["config"]["class"] = "switch-value"
    tile = div([div([comp("oh-icon", {"icon": "=props.icon", "state": "=items[props.item].state", "width": 22,
                                      "height": 22}),
                     power_badge(on, "var(--tile-color)")],
                    **{"display": "flex", "justify-content": "space-between", "align-items": "center"}),
                label("=props.title", **{**line, "font-size": "13px", "font-weight": "600", "margin-top": "5px",
                                         "line-height": "16px"}),
                value,
                label("=props.energy || ''", visible="=!!props.energy",
                      **{**line, "font-size": "11px", "opacity": "0.55", "line-height": "14px"}),
                toggle_link("=props.item", "12px")],
               **{"--tile-color": "=props.color || '#78909c'", "position": "relative", "padding": "8px 9px",
                  "border-radius": "12px", "min-width": "0", "display": "flex", "flex-direction": "column",
                  "container-type": "inline-size",
                  "background": f"={on} ? 'color-mix(in srgb, var(--tile-color) 20%, transparent)' : '{TILE_BG}'",
                  "box-shadow": f"={on} ? 'inset 0 0 0 1.5px color-mix(in srgb, var(--tile-color) 60%, transparent)' : "
                                "'none'"})
    tile["config"]["stylesheet"] = SWITCH_NARROW
    return tile


def switch_tile(title, icon, item, color, value, energy=None, share=None, share_on=None):
    cfg = {"item": item, "title": title, "icon": icon, "color": color, "value": value}
    if energy:
        cfg["energy"] = energy
    if share:
        cfg["share"], cfg["shareOn"] = share, share_on
    return comp("widget:switch-tile", cfg)


def switch_tiles():
    """The switches under the energy flow, five abreast, three on a phone, with power, its share of the house's power
    now in a pill (lit above SWITCH_STANDBY; user, 2026-12-04) and today's energy."""
    tiles = [switch_tile(title, icon, item, color, value,
                         f"={fixed(num(item.replace('_switch', '_energy_today')), 1)} + ' kWh'",
                         f"={share_text(num(item.replace('_switch', '_power')))}",
                         f"={flowing(num(item.replace('_switch', '_power')), SWITCH_STANDBY)}")
             for title, icon, item, color, value in SWITCHES]
    return div(tiles, **{"display": "grid", "gap": "6px",
                         "grid-template-columns": f"={NARROW} ? 'repeat(3, minmax(0, 1fr))' : "
                                                  f"'repeat({len(SWITCHES)}, minmax(0, 1fr))'"})


# ---------------------------------------------------------------- 5. consumption today

parts = [
    # name, items, pastel colour
    ("Wärmepumpe", ["espaltherma_energy_today"], "#ffb74d"),
    ("Klimaanlage", ["air_conditioning_energy_today"], "#4fc3f7"),
    ("Büros", ["office_1_energy_today", "office_2_energy_today"], "#ce93d8"),
    ("Netzwerk", ["network_energy_today"], "#9fa8da"),
    ("Lüftung", ["ventilation_energy_today"], "#80cbc4"),
    ("Kühlschrank", ["refrigerator_energy_today"], "#b0bec5"),
    ("Kaffeemaschine", ["coffee_machine_energy_today"], "#bcaaa4"),
    ("Wohnzimmer Medien", ["living_room_entertainment_energy_today"], "#f48fb1"),
    ("Wäsche & Geschirr", ["dishwasher_energy_today", "washing_machine_1_energy_today",
                          "washing_machine_2_energy_today", "tumble_dryer_energy_today"], "#aed581"),
    # each a group of its own since 2026-11-08 (user; one group "Terrasse & Fahrräder" before)
    ("Terrasse", ["terrace_light_energy_today"], "#fff176"),
    ("Fahrräder", ["bicycle_batteries_energy_today"], "#ff8a65"),
]
HOME_DAY = num("home_ec_day")
metered = " + ".join(num(i) for _, its, _ in parts for i in its)
values = [(name, "(" + " + ".join(num(i) for i in its) + ")", color) for name, its, color in parts]
# the E-Car charges on the air conditioning's circuit: the air conditioner's own energy and the car's make the
# row of the meter, whose value stays in the sum
ECAR_DAY = num("e_car_energy_today")
values[1] = ("Klimaanlage", num("air_conditioning_unit_energy_today"), values[1][2])
values.insert(1, ("E-Auto", ECAR_DAY, "#26a69a"))
values.append(("Nicht gemessen", f"Math.max(0, {HOME_DAY} - ({metered}))", "#e0e0e0"))
# the items of each row of values, for its change against yesterday (None: the house less every meter)
value_items = [its for _, its, _ in parts]
value_items[1] = ["air_conditioning_unit_energy_today"]
value_items.insert(1, ["e_car_energy_today"])
value_items.append(None)
# the same groups by their power, for the grid's strongest quarter-hours (rule grid_peaks, user 2026-11-02): the heat
# pump by its circuit's meter, which counts its heaters too, not by its own estimate; with the grid's charge of the
# battery and what no meter counts
PEAK_POWER = {"espaltherma_energy_today": "heatpump_power",
              "air_conditioning_energy_today": "air_conditioning_unit_power"}
PEAK_GROUPS = [(name, [PEAK_POWER.get(i, i.replace("_energy_today", "_power")) for i in its], color)
               for name, its, color in parts]
PEAK_GROUPS.insert(1, ("E-Auto", ["e_car_power"], "#26a69a"))
PEAK_COLORS = {**{name: color for name, _, color in PEAK_GROUPS}, "Nicht gemessen": "#e0e0e0", "Akku laden": "#4db6ac",
               # the finished months' breakdowns before 2026-11-08, when Terrasse and Fahrräder were one group
               "Terrasse & Fahrräder": "#fff176"}
# rule grid_peaks: every month since October 2024 with its 7 strongest days and their breakdowns, the running first
GRID_PEAK_BREAKDOWN = "grid_peak_breakdown"
GRID_PEAK_MONTHLY = "grid_peak_monthly"  # the running month's strongest quarter-hour mean of the import, kW
GRID_PEAK_DAILY = "grid_peak_daily"  # every day's strongest quarter-hour mean of the import, kW (rule grid_peaks)
# the house's consumption from PV (the battery's discharge included) and from the grid (less the battery's grid charge,
# which is no consumption), rule home_energy since 2026-10-19
FROM_PV = f"({num('home_from_pv_day')} + {num('home_from_battery_day')})"
FROM_GRID = num("home_from_grid_day")
PV_GREEN, GRID_RED = "#a5d6a7", "#ef9a9a"


def share(value):
    return f"({HOME_DAY} > 0 ? Math.round(100 * {value} / {HOME_DAY}) : 0)"


def consumer_diff(items_):
    """Whether yesterday's kWh of a consumer until this time are known, and today's less them; items_ None: the house
    less every meter."""
    if items_ is None:
        all_ = [i for its in value_items if its for i in its]
        for i in ["home_ec_day", *all_]:
            track_history(i, c=True)
        today = f"Math.max(0, {HOME_DAY} - ({' + '.join(num(i) for i in all_)}))"
        ys = " + ".join(f"(Number({vt_hv(i, 'y')}) || 0)" for i in all_)
        yday = f"Math.max(0, Number({vt_hv('home_ec_day', 'y')}) - ({ys}))"
        known = vt_has(vt_hv("home_ec_day", "y"))
    else:
        for i in items_:
            track_history(i, c=True)
        today = "(" + " + ".join(num(i) for i in items_) + ")"
        yday = "(" + " + ".join(f"(Number({vt_hv(i, 'y')}) || 0)" for i in items_) + ")"
        known = "(" + " || ".join(vt_has(vt_hv(i, "y")) for i in items_) + ")"
    return known, f"({today} - {yday})"


def consumer_change(items_):
    """A consumer's kWh more (orange) or fewer (green) than yesterday until this time, "+0,9 zu gestern", only from
    CHANGE_LEAST on: a smaller difference says nothing about a day (user, 2026-12-22; every row had one before)."""
    known, d = consumer_diff(items_)
    words = label("zu gestern")
    words["config"]["class"] = "since"  # left out in two narrow columns, where the heading says it
    return div([label(f"=({d} > 0 ? '+' : '−') + {fixed(f'Math.abs({d})', 1)}"), words],
               f"={known} && Math.abs({d}) >= {CHANGE_LEAST}",
               **{"display": "flex", "gap": "0.3em", "font-size": "12px", "font-weight": "600", "white-space": "nowrap",
                  "color": "=" + cls_color(f"({d} > 0 ? 'warn' : 'good')")})


CHANGE_LEAST = 0.5  # kWh, the least difference to yesterday the ranking names
USED_LEAST = 0.005  # kWh, below it a consumer has used nothing today


def rank_row(name, value, color, items_):
    """A consumer in the ranking: its name, its change where it counts, its kWh, and a bar of its own under them, as
    long as its part of the largest consumer's; its place in the list by its kWh (CSS order), its share of the house
    in its tooltip."""
    # what no meter counts is a light grey, on the light theme's ground a darker one
    tone = f"={VT_DARK} ? '{color}' : '#9e9e9e'" if items_ is None else color
    row_ = div([label(name, **{"min-width": "0", "white-space": "nowrap", "overflow": "hidden",
                               "text-overflow": "ellipsis"}),
                consumer_change(items_),
                label(f"={value} >= 0.05 ? {fixed(value, 1)} : '< 0,1'",
                      **{"min-width": "42px", "text-align": "right", "font-weight": "700", "white-space": "nowrap"}),
                div([div([], **{"width": f"=Math.max(0.8, 100 * {value} / fn.largest()).toFixed(1) + '%'",
                                "height": "100%", "border-radius": "4px", "background": tone})],
                    **{"grid-column": "1 / -1", "height": "8px", "border-radius": "4px", "overflow": "hidden",
                       "background": "rgba(127, 127, 127, 0.14)", "margin-top": "3px"})],
               f"={value} >= {USED_LEAST}",
               **{"display": "grid", "grid-template-columns": "minmax(0, 1fr) auto auto", "align-items": "baseline",
                  "gap": "0 10px", "padding": "5px 0", "font-size": "14px", "order": f"=-Math.round(1000 * {value})"})
    # with the change left out, name and kWh keep their places
    for cell, place in zip(row_["slots"]["default"], ("1", "2", "3")):
        cell["config"]["style"]["grid-column"] = place
    row_["config"]["title"] = f"='{name} · ' + {fixed(value, 1)} + ' kWh · ' + {share(value)} + ' %'"
    return row_


# one column on a phone, two from 480 px, read down the first, then the second (--rows: half the rows shown)
RANK_CSS = (".ranking { display: grid; grid-template-columns: minmax(0, 1fr); }\n"
            "@container (min-width: 480px) { .ranking { grid-auto-flow: column; column-gap: 28px; "
            "grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: repeat(var(--rows), auto); } }\n"
            ".since-head { display: none; }\n"
            "@container (min-width: 480px) and (max-width: 679.9px) { .since { display: none; } "
            ".since-head { display: inline; } }")


def consumers_ranking():
    """The day's consumers with the largest on top, each with a bar of its own, those that used nothing named in one
    line under them (user, 2026-12-22: "Verbraucher als Rangliste"; one bar of segments with a list in a fixed order
    under it before)."""
    amounts = "[" + ", ".join(f"[{js_str(n)}, {v}]" for n, v, _ in values) + "]"
    rows = div([rank_row(n, v, c, its) for (n, v, c), its in zip(values, value_items)],
               **{"--rows": f"=Math.max(1, Math.ceil({amounts}.filter((x) => x[1] >= {USED_LEAST}).length / 2))"})
    rows["config"]["class"] = "ranking"
    idle = f"{amounts}.filter((x) => x[1] < {USED_LEAST}).map((x) => x[0])"
    narrow = comp("Label", {"text": ", farbig der Unterschied zu gestern", "class": "since-head"})
    largest = f"=() => {amounts}.reduce((m, x) => Math.max(m, x[1]), 0.001)"
    parts_ = [div([label("kWh heute, das Größte oben"), narrow],
                  **{"display": "flex", "font-size": "13px", "opacity": "0.7", "margin": "0 0 2px"}),
              rows,
              label(f"='Nichts verbraucht: ' + {idle}.join(', ')", f"={idle}.length > 0",
                    **{"font-size": "13px", "opacity": "0.7", "margin-top": "8px"})]
    box = comp("div", {"stylesheet": RANK_CSS, "style": {"container-type": "inline-size"}}, default=parts_)
    return comp("oh-context", {"functions": {"largest": largest}}, default=[box])


def consumption_content():
    """Today's consumption card: from PV and from the grid as a ring with the total inside and the total's change
    against yesterday beside it (split_ring(); user, 2026-11-09: a ring as the heating card's, instead of the bar),
    the consumers as a ranking (consumers_ranking(); user, 2026-12-22)."""
    # today's self-consumption and self-sufficiency as its top row (user, 2026-11-08: from under the energy flow),
    # and the ring, unless the place shows them already (props.selfRow false: the house's popup, whose Heute has them)
    # the pill in kWh, as the consumers' changes below (user, 2026-10-07)
    ring_ = hover_group([split_ring("Herkunft", "home_ec_day", [("pv", "aus PV", FROM_PV, PV_GREEN),
                                                                ("grid", "aus dem Netz", FROM_GRID, GRID_RED)],
                                    "less", named=True)],
                        [("pv", PV_GREEN), ("grid", GRID_RED)])
    # the tiles 8 px apart as in the other cards, the ranking further below so it reads well (user, 2026-12-23)
    shares = div([div([self_share_tiles()], **{"margin-bottom": "8px"}), ring_],
                 "=props.selfRow !== false && props.selfRow !== 'false'", **{"margin-bottom": "16px"})
    return [div([
    shares,
    consumers_ranking(),
], **{"padding": "4px 16px 16px"})]

# ---------------------------------------------------------------- 6. energy per day

SELF_C, IMPORT_C, PV_C = "#81c784", "#e57373", "#ffa000"
BATTERY_C = "#4db6ac"  # the battery's share of a day's consumption, between PV's green and the grid's red
PV_AMBER = "#ffb300"  # the PV calendar's view bar and the monthly PV line


def daily(name, item, color, **extra):
    return comp("oh-aggregate-series", {"name": name, "gridIndex": 0, "xAxisIndex": 0, "yAxisIndex": 0, "type": "bar",
                                        "item": item, "aggregationFunction": "last", "dimension1": "date",
                                        "itemStyle": {"color": color}, **extra})


# one column per day of the month: home consumption split into PV straight, the battery and the grid (less the battery's
# grid charge), the strings' generation as a line (the inverter's yield counts the battery's discharge; 2026-10-19)
energy_days = chart({"chartType": "month", "periodVisible": True, "height": "100%"},
                    grid=[comp("oh-chart-grid", {"top": "40", "bottom": "70", "left": "45", "right": "20"})],
                    xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "month", "name": "Tag", "nameGap": 12,
                                                     "axisTick": {"show": False}})],
                    yAxis=[comp("oh-value-axis", {"gridIndex": 0, "name": "kWh", "nameGap": 14,
                                                  "nameTextStyle": AXIS_NAME,
                                                  "splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}})],
                    series=[daily("From PV", "energy_daily_house_pv", SELF_C, stack="home"),
                            daily("From Battery", "energy_daily_house_battery", BATTERY_C, stack="home"),
                            daily("From Grid", "energy_daily_house_grid", IMPORT_C, stack="home",
                                  itemStyle={"color": IMPORT_C, "borderRadius": [4, 4, 0, 0]}),
                            daily("PV Production", "energy_daily_pv_generation", PV_C, type="line", symbol="circle",
                                  symbolSize=7, lineStyle={"width": 2.5, "color": PV_C}, z=3)],
                    tooltip=tooltip(trigger="axis", smartFormatter=True), legend=legend())

# ---------------------------------------------------------------- 7. PV calendar

# the card's views of the year, by the value of its variable pvView, and the texts of the bar that switches them:
# on a wider screen the year's calendar, by default, the month calendars and the bars; on a phone the year's 53 weeks
# would leave a day about 5 px wide, so there the bar offers the half-years, by default, instead of the year. pvView
# starts empty, so each width opens on its own default (day_view)
PV_VIEWS = [("year", "Jahr"), ("halves", "Halbjahre"), ("months", "Monate"), ("bars", "Balken")]


def day_view(cfg):
    """The card's view: its variable, else the width's default."""
    return f"(vars.{cfg['var']} || ({NARROW} ? 'halves' : 'year'))"


def day_shows(cfg, view, width=None):
    """The visible expression of a view's chart; width 'narrow' or 'wide' for a chart made for one of them."""
    where = {"narrow": f"({NARROW}) && ", "wide": f"!({NARROW}) && ", None: ""}[width]
    return f"={where}{day_view(cfg)} === '{view}'"


PV_SCALE = ["#eeeeee", "#ffe082", "#ffb300", "#e65100"]
# The calendar cards of daily values (the PV yield, the grid's daily peak; user, 2026-11-02: the peak as the PV's)
# are built from one set of views, by cfg: the card's variable, the daily item, the series' name, the colour scale and
# its top, the unit, the bars' aggregation, name and colour, the line's name and colour, the buttons' accent and the
# bars' tooltip value.
# Every series reads only the stored days (DAY_ONLY): for a period around now MainUI asks the persistence for the
# boundary, which moves the last value before the period, 31 December's, to its start, into January, and for the
# item's state as a point at now, which repeats today's stored value; January's bar took in 31 December and the
# running month's sum and average today twice (found 2026-11-02: PV November 18.1 instead of 14.6 kWh). The month
# sums of the flow popups (month_sums) read the same way; the charts of a value per day ('last') are not affected
DAY_ONLY = {"noBoundary": True, "noItemState": True}


def day_year(cfg):
    """Jahr: the year's calendar on a wider screen."""
    return chart({"chartType": "year", "periodVisible": True, "height": "250px",
                  "visible": day_shows(cfg, "year", "wide")},
                 calendar=[comp("oh-calendar-axis", {"orient": "horizontal", "cellSize": ["auto", "auto"],
                                                     "top": "75", "bottom": "10", "left": "40", "right": "20",
                                                     "dayLabel": {"firstDay": 1}, "yearLabel": {"show": False},
                                                     "monthLabel": {"fontSize": "=screen.width < 600 ? 8 : 12"}})],
                 series=[comp("oh-calendar-series", {"name": cfg["name"], "type": "heatmap", "calendarIndex": 0,
                                                     "item": cfg["item"], "aggregationFunction": "last", **DAY_ONLY})],
                 visualMap=[comp("oh-chart-visualmap", {"show": "=!(screen.width < 600)", "min": 0, "max": cfg["max"],
                                                        "type": "continuous", "calculable": True,
                                                        "orient": "horizontal", "left": "center", "top": "8", "itemWidth": 12, "itemHeight": 200,
                                                        **(W_SCALE if cfg.get("factor") else {}),
                                                        "inRange": {"color": cfg["scale"]}})],
                 tooltip=tooltip())


# Halbjahre on a phone: the year in two halves, January to June above July to December, cells twice as wide as in the
# year's calendar. MainUI gives every calendar the whole selected year (oh-calendar-axis sets range to the chart's period), so
# both show the whole year, 53 week columns of a fixed width, the second shifted left by 26 columns, to the week of
# 1 July; masks in the chart's colour hide what either shows beyond its half, and the second half's weekday names are
# drawn beside it, its own standing far off to the left. The size is given as width and height: MainUI always sets
# right and bottom, and with both sides set ECharts sizes the cells itself. The canvas is 28 px narrower than the
# screen: 27 columns fill it, the lower half's
PV_CW = "(screen.width - 64) / 27"  # a week column
PV_X0, PV_CH, PV_T1, PV_T2 = 28, 14, 78, 210  # the cells' left edge, a day's height, the halves' tops
PV_BG = "=themeOptions.dark === 'dark' ? '#121212' : '#ffffff'"  # MainUI's dark chart background, the white card
PV_DAYS = ["M", "D", "M", "D", "F", "S", "S"]


def pv_half(top, left):
    return comp("oh-calendar-axis", {"orient": "horizontal", "cellSize": ["auto", "auto"], "width": f"=53 * {PV_CW}",
                                     "height": 7 * PV_CH, "top": str(top), "bottom": "10", "left": left, "right": "20",
                                     "dayLabel": {"firstDay": 1}, "yearLabel": {"show": False},
                                     "monthLabel": {"fontSize": 10}})


def pv_mask(x, y, width, height):
    return {"type": "rect", "z": 100, "shape": {"x": x, "y": y, "width": width, "height": height},
            "style": {"fill": PV_BG}}


pv_halves_graphic = [pv_mask(f"={PV_X0} + 26 * {PV_CW}", PV_T1 - 20, "=screen.width", 7 * PV_CH + 22),  # July, above
                     pv_mask(f"={PV_X0} + 27 * {PV_CW}", PV_T2 - 20, "=screen.width", 7 * PV_CH + 22),  # beyond December
                     pv_mask(0, PV_T2 - 20, PV_X0 - 1, 7 * PV_CH + 22),  # the first half, below
                     *[{"type": "text", "z": 101, "silent": True,
                        "style": {"text": d, "x": PV_X0 - 5, "y": PV_T2 + (i + 0.5) * PV_CH, "textAlign": "right",
                                  "textVerticalAlign": "middle", "fontSize": 12,
                                  "fill": "=themeOptions.dark === 'dark' ? '#aaa' : '#000'"}}
                       for i, d in enumerate(PV_DAYS)]]
def day_halves(cfg):
    """Halbjahre: the year in two halves on a phone."""
    return chart({"chartType": "year", "periodVisible": True, "height": "318px",
                  "visible": day_shows(cfg, "halves", "narrow"),
                  "options": {"graphic": copy.deepcopy(pv_halves_graphic)}},
                 calendar=[pv_half(PV_T1, PV_X0), pv_half(PV_T2, f"={PV_X0} - 26 * {PV_CW}")],
                 series=[comp("oh-calendar-series", {"name": cfg["name"], "type": "heatmap", "calendarIndex": i,
                                                     "item": cfg["item"], "aggregationFunction": "last", **DAY_ONLY})
                         for i in (0, 1)],
                 visualMap=[comp("oh-chart-visualmap", {"show": True, "min": 0, "max": cfg["max"], "type": "continuous",
                                                        "calculable": True, "orient": "horizontal", "left": PV_X0,
                                                        "top": "8", "itemWidth": 10, "itemHeight": 110,
                                                        **(W_SCALE if cfg.get("factor") else {}),
                                                        "inRange": {"color": cfg["scale"]}})],
                 tooltip=tooltip())


def pv_hidden_calendar():
    """The calendar a custom series draws on: MainUI sets its range to the selected year, the series takes the year
    from it; the calendar itself stays unseen."""
    return comp("oh-calendar-axis", {"orient": "horizontal", "cellSize": ["auto", "auto"], "top": "75", "bottom": "10",
                                     "left": "40", "right": "20", "dayLabel": {"firstDay": 1, "show": False},
                                     "yearLabel": {"show": False}, "monthLabel": {"show": False},
                                     "splitLine": {"show": False}, "itemStyle": {"opacity": 0}})


def day_custom_days(cfg, render):
    """The days' values as a custom series on the hidden calendar, drawn by render."""
    return comp("oh-calendar-series", {"name": cfg["name"], "calendarIndex": 0, "type": "custom",
                                       "renderItem": render, "item": cfg["item"], "aggregationFunction": "last",
                                       **DAY_ONLY})


def day_short_scale(cfg):
    """A short scale at the top left, without handles, clear of the year's buttons down to 360 px; its ends name the
    scale's values."""
    return comp("oh-chart-visualmap", {"show": True, "min": 0, "max": cfg["max"], "type": "continuous",
                                       "calculable": False, "orient": "horizontal", "left": 4, "top": "22",
                                       "itemWidth": 10, "itemHeight": 60,
                                       "text": [f"{cfg['max'] * cfg.get('factor', 1)} {cfg['unit']}", "0"],
                                       "inRange": {"color": cfg["scale"]}})


# Monate: twelve wall calendars in square cells, three a row on a phone; where the chart is 600 px wide or more six or
# four a row, whichever gives the larger cells in its width and height. MainUI forces the selected year onto every
# oh-calendar-axis, so the calendar series is a custom series here that lays the months out itself, the year taken
# from the calendar's range, so the year navigation keeps working; the calendar itself stays, unseen, for its
# coordinate system. The first day also draws the frame: every month's name and empty cells, and the weekdays'
# initials over the first row
PV_MONTH_NAMES = "['Jänner', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', " \
                 "'November', 'Dezember']"


def pv_wall_calendar():
    """renderItem of the custom series: (params, api) => the day's cell, with the frame on the first day."""
    fg = "(themeOptions.dark === 'dark' ? '#bdbdbd' : '#616161')"
    empty = "(themeOptions.dark === 'dark' ? '#2b2b2b' : '#eeeeee')"
    # (the day and month lists are written without spaces: the generator's guard against hard-coded ventilation levels
    # looks for "1, 2, 3")
    # c6, c4: the cell's pitch with six or four months a row, n months of seven cells and gaps of 10 across and the
    # rows of months in the chart's height; n: three on a phone (where the height follows from the pitch), else the
    # one with the larger cells; x0 centres the months; rows of months 16 (the name) + six weeks + 12 apart, from 80
    # down: the colour scale and the year's buttons above, then the weekdays
    at = ("((W, H, y) => ((c6, c4) => ((n) => ((c) => ((x0) => ((bx, by, off) => {body})"
          "((m) => x0 + (m % n) * (7 * c + 10), (m) => 80 + Math.floor(m / n) * (16 + 6 * c + 12),"
          " (m) => (dayjs().date(1).year(y).month(m).day() + 6) % 7))"
          "((W - n * 7 * c - (n - 1) * 10) / 2))"
          "(Math.floor(n === 3 ? Math.min((W - 32) / 21, (H - 196) / 24) : n === 6 ? c6 : c4)))"
          "(W < 600 ? 3 : c6 >= c4 ? 6 : 4))"
          "(Math.min((W - 82) / 42, (H - 136) / 12), Math.min((W - 62) / 28, (H - 164) / 18)))"
          "(api.getWidth(), api.getHeight(), params.coordSys.rangeInfo.start.y)")
    cell = ("({{type: 'rect', silent: {silent}, shape: {{x: bx({m}) + ({i}) % 7 * c + 1, "
            "y: by({m}) + 16 + Math.floor(({i}) / 7) * c + 1, width: c - 2, height: c - 2, r: 2}}, "
            "style: {{fill: {fill}}}}})")
    day = cell.format(silent="false", m="dayjs(api.value(0)).month()",
                      i="off(dayjs(api.value(0)).month()) + dayjs(api.value(0)).date() - 1", fill="api.visual('color')")
    month = ("({{type: 'group', silent: true, children: [{{type: 'text', silent: true, style: {{x: bx(m), y: by(m), "
             "text: {names}[m], fontSize: 11, fontWeight: 600, fill: {fg}}}}}].concat("
             "[{days}].slice(0, dayjs().date(1).year(y).month(m).daysInMonth()).map((i) => {cell}))}})").format(
        names=PV_MONTH_NAMES, fg=fg, days=",".join(str(i) for i in range(31)),
        cell=cell.format(silent="true", m="m", i="off(m) + i", fill=empty))
    weekdays = ("[0,1,2,3,4,5].slice(0, n).map((m) => ['M', 'D', 'M', 'D', 'F', 'S', 'S'].map((w, k) => ({{type: 'text', silent: true, "
                "style: {{x: bx(m) + k * c + c / 2, y: 64, text: w, fontSize: 9, fill: {fg}, align: 'center'}}}})))"
                ".reduce((a, b) => a.concat(b), [])").format(fg=fg)
    frame = ("({{type: 'group', silent: true, children: [{months}].map((m) => {month}).concat({weekdays})}})").format(
        months=",".join(str(m) for m in range(12)), month=month, weekdays=weekdays)
    body = f"params.dataIndex === 0 ? ({{type: 'group', children: [{frame}, {day}]}}) : {day}"
    return "=(params, api) => " + at.format(body=body)


# on a phone the chart is the screen less 28 px wide, so its cells and height follow from the screen's width; on a
# wider screen the months fit 420 px, two rows of six or three of four
PV_WALL_HEIGHT = f"={NARROW} ? (84 + 4 * (28 + 6 * Math.floor((screen.width - 60) / 21))) + 'px' : '420px'"
def day_wall(cfg):
    """Monate: twelve wall calendars."""
    return chart({"chartType": "year", "periodVisible": True, "height": PV_WALL_HEIGHT,
                  "visible": day_shows(cfg, "months")},
                 calendar=[pv_hidden_calendar()], series=[day_custom_days(cfg, pv_wall_calendar())],
                 visualMap=[day_short_scale(cfg)], tooltip=tooltip())

# Balken: the months as bars, the sum of their days' yields; the average per day, of the days with a value so far,
# only in the tooltip, as a second line would just redraw the bars' shape
PV_MONTHS_SHORT = "['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']"
PV_MONTHS = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
             "Dezember"]
# the month's sum whole, the average per day to a tenth
PV_MONTH_VALUE = ("=(v) => v == null ? '–' : Number(v).toLocaleString('de-AT', {minimumFractionDigits: Number(v) >= 100 ? 0 "
                  ": 1, maximumFractionDigits: Number(v) >= 100 ? 0 : 1}) + ' kWh'")
def day_bars(cfg):
    """Balken: the months as bars and, only in the tooltip, the average per day."""
    return chart({"chartType": "year", "periodVisible": True, "height": "250px", "visible": day_shows(cfg, "bars")},
                  grid=[comp("oh-chart-grid", {"top": "62", "bottom": "28", "left": "45", "right": "12"})],
                  # the months as the axis' own values: the tooltip names the month in full, the axis shortly
                  xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "values", "data": PV_MONTHS,
                                                   "name": " ", "axisTick": {"show": False},
                                                   "axisLabel": {"interval": 0, "fontSize": f"={NARROW} ? 10 : 12",
                                                                 "formatter": f"=(v, i) => {PV_MONTHS_SHORT}[i]"}})],
                  yAxis=[comp("oh-value-axis", {"gridIndex": 0, "name": cfg["unit"], "nameGap": 14,
                                                "nameTextStyle": AXIS_NAME,
                                                "axisLabel": W_LABELS if cfg.get("factor") else
                                                {"formatter": "=(v) => v.toLocaleString('de-AT')"},
                                                "splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}}),
                         comp("oh-value-axis", {"gridIndex": 0, "show": False})],
                  series=[comp("oh-aggregate-series", {"name": cfg["bar_name"], "gridIndex": 0, "xAxisIndex": 0,
                                                       "yAxisIndex": 0, "type": "bar", "item": cfg["item"],
                                                       "aggregationFunction": cfg["bars"], "dimension1": "month",
                                                       **DAY_ONLY,
                                                       "itemStyle": {"color": cfg["bar_color"],
                                                                     "borderRadius": [4, 4, 0, 0]}}),
                          comp("oh-aggregate-series", {"name": cfg["avg"], "gridIndex": 0, "xAxisIndex": 0,
                                                       "yAxisIndex": 1, "type": "line", "item": cfg["item"],
                                                       "aggregationFunction": "average", "dimension1": "month",
                                                       **DAY_ONLY,
                                                       "symbol": "none", "lineStyle": {"opacity": 0},
                                                       "itemStyle": {"color": cfg["avg_color"]}})],
                  # MainUI's smart formatter, on unless switched off, would override valueFormatter
                  tooltip=tooltip(trigger="axis", smartFormatter=False, valueFormatter=cfg["value"]))


def day_view_bar(cfg):
    """The bar that switches the views, in the look of the Smart Grid states (widget state-bar, sized by its texts) in
    the card's accent; state-bar sends an item command, this one sets the card's variable. Jahr only on a wider
    screen, where the bar stays at most 440 px wide, Halbjahre only on a phone."""
    active = f"{day_view(cfg)} === '{{}}'"
    buttons = [comp("oh-button", {"text": text, "action": "variable", "actionVariable": cfg["var"],
                                  "actionVariableValue": view, "small": True, "active": f"={active.format(view)}",
                                  **({"visible": f"=!({NARROW})"} if view == "year" else
                                     {"visible": f"={NARROW}"} if view == "halves" else {}),
                                  "style": {"font-size": "12px", "flex": "1 1 auto", "width": "auto", "padding": "0 6px",
                                            "background-color": f"=({active.format(view)}) ? '{cfg['accent']}' : ''",
                                            "color": f"=({active.format(view)}) ? '#ffffff' : ''"}})
               for view, text in PV_VIEWS]
    bar = comp("f7-segmented", {"strong": True, "stylesheet": BY_TEXT_BAR,
                                "style": {"width": "100%", "max-width": f"={NARROW} ? 'none' : '440px'"}},
               default=buttons)
    return div([bar], **{"padding": "10px 12px 0"})  # 28 px under the title's line, as from the card's edges


def day_calendar(cfg):
    """The card's content: the bar and the chosen view; the variable lives in an oh-context, so it passes into the
    widget's parts, and starts empty, so each width shows its own default (day_view)."""
    return comp("oh-context", {"variables": {cfg["var"]: ""}},
                default=[day_view_bar(cfg), day_year(cfg), day_halves(cfg), day_wall(cfg), day_bars(cfg)])


PV_DAYS_CFG = {"var": "pvView", "item": "energy_daily_pv_generation", "name": "PV Production", "scale": PV_SCALE,
               "max": 60, "unit": "kWh", "bars": "sum", "bar_name": "PV Production", "bar_color": "#ffb300",
               "avg": "Average per Day", "avg_color": "#e65100", "accent": PV_AMBER, "value": PV_MONTH_VALUE}
# the grid's daily peak, the strongest quarter-hour mean of the import (user, 2026-11-02, as the PV yield's calendar):
# white to red up to 8000 W, the month's bar its peak (the strongest day), the line the average daily peak; the item is
# in kW, factor makes the watts of the scale's and the axis' labels (user, 2026-12-23)
PEAK_SCALE = ["#eeeeee", "#ffcdd2", "#e57373", "#b71c1c"]
PEAK_DAYS_CFG = {"var": "peakView", "item": GRID_PEAK_DAILY, "name": "Daily Peak", "scale": PEAK_SCALE, "max": 8,
                 "unit": "W", "factor": 1000, "bars": "max", "bar_name": "Monthly Peak", "bar_color": "#e53935",
                 "avg": "Average Daily Peak", "avg_color": "#b71c1c", "accent": "#e53935",
                 "value": f"=(v) => v == null ? '–' : {power_fmt('1000 * Number(v)')}"}


def pv_days():
    return day_calendar(PV_DAYS_CFG)


def peak_days():
    return day_calendar(PEAK_DAYS_CFG)

# ---------------------------------------------------------------- 8. temperatures, storage, appliances


def gradient(rgb):
    return {"type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
            "colorStops": [{"offset": 0, "color": f"rgba({rgb}, 0.45)"}, {"offset": 1, "color": f"rgba({rgb}, 0.02)"}]}


TEMP_TREND_H = 24  # hours the overview's temperatures show their trend over


def temp_stat(title, item, color, sub, pills=(), detail=None):
    """A temperature large, its trend over the last 24 hours (user, 2026-10-31, as more telling; over the last hour
    before, briefly 6 hours) and further pills right beside it (user, 2026-10-06), the sensor and a detail line under
    it. The history rule keeps one trend per item, so no other tile may ask for another span of these items."""
    track_history(item, t=TEMP_TREND_H)
    kids = [label(title, **{"font-size": "13px", "opacity": "0.7"}),
            # the pills one over the other right beside the value, the trend on top: side by side they did not fit
            # beside it in the overview's column and wrapped under it
            div([label(f"={disp(item)}", **{**HERO, "white-space": "nowrap"}),
                 div([trend_chip(item, 1, "K", TEMP_TREND_H), *pills],
                     **{"display": "flex", "flex-direction": "column", "align-items": "flex-start", "gap": "3px"})],
                **{"display": "flex", "align-items": "center", "gap": "4px 10px", "flex-wrap": "wrap"}),
            label(sub, **{"font-size": "12px", "opacity": "0.6"})]
    if detail is not None:
        kids.append(detail)
    return div(kids, **{"border-left": f"2px solid {color}", "padding": "4px 12px", "min-width": "0"})


INDOOR, OUTDOOR = "espaltherma_indoor_ambient_temp", "espaltherma_ext_ambient_temp"
def marks(color):
    """Outlined dots at the day's minimum and maximum, the value as a badge above (max) or below (min) the line."""
    return {"data": [{"type": "max", "name": "max"}, {"type": "min", "name": "min", "label": {"position": "bottom"}}],
            "symbol": "circle", "symbolSize": 12, "itemStyle": {"color": color, "borderColor": "#ffffff",
                                                                 "borderWidth": 2.5},
            # a function, as an ECharts template cannot write the decimal comma (MainUI's number formatter leaves
            # labels alone)
            "label": {"show": True, "position": "top", "distance": 10,
                      "formatter": f"=(p) => {fixed('Number(p.value)', 1)} + ' °C'",
                      "fontSize": 14, "fontWeight": 700, "color": "#ffffff", "backgroundColor": color,
                      # ECharts keeps a descender's room under the line, which digits leave empty: more room above
                      # sets them in the middle (user, 2026-10-15; measured 1.5 px high with [3, 7])
                      "padding": [5, 7, 3, 7], "borderRadius": 6}}
def soft_marks(color, ink):
    """The minimum and maximum of a reference line such as a mean, set apart from marks()' readings (user,
    2026-10-15): a smaller tinted dot, the value marked Ø in a lighter badge with a dashed edge in the line's colour,
    its text dark on light and light on dark (ink). The badge's ground is the tint made opaque on the card (white, and
    MainUI's dark card rgb(28, 28, 29)), so a line passing under it does not cross its text. A mean's extremes often
    lie at the ends of the day shown (the last 24 hours), where a centred badge hung over the axis labels or out of
    the chart: in the outer eighths a spacer beside it moves it inwards."""
    def ground(bg, a=0.2):
        return "#" + "".join(f"{round(a * int(color[i:i + 2], 16) + (1 - a) * b):02x}" for i, b in zip((1, 3, 5), bg))
    text = f"'Ø ' + {fixed('Number(p.value)', 1)} + ' °C'"
    # the point's place in the day shown, 0 at its left end and 1 at the present
    where = "(p.data.coord[0] - dayjs().valueOf()) / 86400000 + 1"
    return {"data": [{"type": "max", "name": "max"}, {"type": "min", "name": "min", "label": {"position": "bottom"}}],
            "symbol": "circle", "symbolSize": 8,
            "itemStyle": {"color": rgba(color, 0.35), "borderColor": color, "borderWidth": 1.5},
            "label": {"show": True, "position": "top", "distance": 8,
                      "formatter": f"=(p) => ((f, t) => f < 0.12 ? '{{s| }}{{b|' + t + '}}' : f > 0.88 ? "
                                   f"'{{b|' + t + '}}{{s| }}' : '{{b|' + t + '}}')({where}, {text})",
                      "rich": {"b": {"fontSize": 12, "fontWeight": 600,
                                     "color": f"=themeOptions.dark === 'dark' ? '{ink[1]}' : '{ink[0]}'",
                                     "backgroundColor": f"=themeOptions.dark === 'dark' ? '{ground((28, 28, 29))}' : "
                                                        f"'{ground((255, 255, 255))}'",
                                     "borderColor": color, "borderWidth": 1, "borderType": "dashed",
                                     # more room above than below, as in marks(), to set the digits in the middle
                                     "padding": [5, 6, 3, 6], "borderRadius": 6},
                               "s": {"width": 64}}}}
def temps_content():
    """The temperatures card: indoors with the room's climate in a word (the Apollo AIR-1's humidity; the Netatmo's
    until 2026-11-11, user), outdoors with whether airing dries the rooms (the Netatmo's outdoor module against the
    AIR-1), both with their trend; the day's course below, the outdoor one with the mean the heating curve works with
    dashed beside it, as on the heat pump page (user, 2026-10-15)."""
    hum = "apollo_air_1_humidity"
    lo, hi, segs = VT_SCALES["humidity"]
    climate, _ = rating_parts(num(hum), lo, hi, segs)
    airing_text, airing = airing_line(("apollo_air_1_temperature", hum))["slots"]["default"]
    small = {"font-size": "12px", "opacity": "0.6"}
    climate_text = label(f"='Raumklima · Feuchte ' + {percent(hum)}", **small)
    airing_text["config"]["style"] = small
    return [
    div([temp_stat("Indoor", INDOOR, "#fb8c00", "Heatpump sensor", [climate], climate_text),
         temp_stat("Outdoor", OUTDOOR, "#29b6f6", "Heatpump sensor", [airing], airing_text)],
        # on a phone one under the other: side by side the pills beside the values stuck out (user, 2026-10-07)
        **{"display": "grid", "grid-template-columns": f"={NARROW} ? '1fr' : '1fr 1fr'", "gap": "12px",
           "padding": "4px 16px 0"}),
    # room under the plot for the minimum's badge above the legend, which with three entries reaches as far as where
    # the morning's minimum usually lies on a phone
    chart({"period": "D", "height": "320px"},
          grid=[comp("oh-chart-grid", {"top": "40", "bottom": "56", "left": "40", "right": "15"})],
          xAxis=[comp("oh-time-axis", {"gridIndex": 0})],
          yAxis=[comp("oh-value-axis", {"gridIndex": 0, "name": "°C", "scale": True, "nameGap": 14, "nameTextStyle": AXIS_NAME,
                                        "splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}})],
          series=[time_series("Indoor", "temperature_indoor_15min", smooth=0.5,
                              lineStyle={"width": 2.5, "color": "#fb8c00"}, itemStyle={"color": "#fb8c00"},
                              markPoint=marks("#fb8c00")),
                  time_series("Outdoor", "temperature_outdoor_15min", smooth=0.5,
                              lineStyle={"width": 2.5, "color": "#29b6f6"}, itemStyle={"color": "#29b6f6"},
                              areaStyle={"color": gradient("41, 182, 246")}, markPoint=marks("#29b6f6")),
                  # named as on the heat pump page: a longer name did not fit in a phone's legend
                  line(HP_AVG_NAME, HPX["outdoor_avg"], "#29b6f6", dashed=True,
                       markPoint=soft_marks("#29b6f6", ("#01579b", "#b3e5fc")))],
          tooltip=tooltip(trigger="axis", smartFormatter=True), legend=legend()),
    ]


def ok(item):
    return f"(items.{item}.state !== 'UNDEF' && items.{item}.state !== 'NULL')"


def machine_body(front):
    """Common appliance housing inside the ring: body, control panel line, knob, plus the front drawing."""
    return [svg("rect", x=20, y=15, width=24, height=34, rx=3, **stroke(1.6)),
            svg("line", x1=20, y1=21, x2=44, y2=21, **stroke(1.2)),
            svg("circle", cx=39, cy=18, r=1.3, fill="currentColor"),
            *front]


def washer_front(running, water="#42a5f5"):
    """Door with a drum whose laundry turns while the machine runs."""
    drum = [svg("path", d="M26.5,35 a5.5,5.5 0 0 1 11,0", fill=water, **{"fill-opacity": "0.55"}),
            svg("circle", cx=29, cy=37.5, r=1.6, fill=water),
            svg("circle", cx=35, cy=38.5, r=1.2, fill=water)]
    return [svg("circle", cx=32, cy=35, r=9, **stroke(1.6)),
            svg("circle", cx=32, cy=35, r=6.5, **stroke(0.8, "#90a4ae")),
            spinning(drum, 32, 35, 6.5, "1.1s", running)]


def dryer_front(running):
    """Door with a drum whose paddles turn while the dryer runs, plus a lint filter slot."""
    paddles = [svg("line", x1=32, y1=29.5, x2=32, y2=33, transform=f"rotate({a} 32 35)", **stroke(1.6, "#ffb74d"))
               for a in (0, 120, 240)]
    return [svg("circle", cx=32, cy=35, r=9, **stroke(1.6)),
            svg("circle", cx=32, cy=35, r=6.5, **{"fill-opacity": "0.15"}, **stroke(0.8, "#90a4ae", fill="#ffb74d")),
            spinning(paddles, 32, 35, 6.5, "1.8s", running),
            svg("line", x1=27, y1=46, x2=37, y2=46, **stroke(1.2, opacity="0.7"))]


def dishwasher_front(running):
    """Translucent front through which the spray arm turns and droplets rise while it runs."""
    arm = [svg("line", x1=24.5, y1=38, x2=39.5, y2=38, **stroke(2, "#4fc3f7")),
           svg("circle", cx=32, cy=38, r=1.4, fill="#4fc3f7")]
    drops = [animated(svg("circle", cx=x, cy=37, r=0.9, fill="#4fc3f7", visible=f"={running}"), "a-rise", running,
                      **{"animation-duration": f"{1 + i * 0.3:.1f}s"}) for i, x in enumerate((27, 32, 37))]
    return [svg("line", x1=27, y1=24.5, x2=37, y2=24.5, **stroke(1.6)),
            svg("rect", x=22.5, y=27, width=19, height=19, rx=2, **{"fill-opacity": "0.12"},
                **stroke(1, "#90a4ae", fill="#4fc3f7")),
            spinning(arm, 32, 38, 7.5, "1.4s", running), *drops]


def appliance_icon_widget():
    """The widget every appliance icon is an instance of: a washer, dryer or dishwasher (kind: washer, dryer,
    dish-washer) drawn inside a ring, its drum, paddles or spray arm turning while running holds; the ring fills with
    progress (0 to 100) while it runs and pulses in the rest of it, as the energy flow's rings beside an arc do (the
    arc, as wide and in the same colour, covers the pulsing ring under it and pulses in step with it), or pulses as a whole
    when there is no progress."""
    running = "!!props.running"
    has_progress = "(props.progress !== undefined && props.progress !== null && props.progress !== '')"
    # the ring as the energy flow's: at rest SWELL times thinner than at its widest (4), swelling around its middle
    w, r = round(4 / SWELL, 2), round(26 + 4 / SWELL / 2, 2)
    progressing = f"={running} && {has_progress}"
    track = svg("circle", cx=32, cy=32, r=r, **stroke(w, "#9e9e9e", **{"stroke-opacity": "0.25"}))
    arc = animated(svg("circle", cx=32, cy=32, r=r, transform="rotate(-90 32 32)", visible=progressing, pathLength=100,
                       **stroke(w, "=props.color || '#1e88e5'",
                                **{"stroke-dasharray": "=Number(props.progress).toFixed(1) + ' 100'"})), "a-arc")
    # beside the progress arc as weak as the energy flow's pulse, alone as strong as before
    pulse = svg("circle", cx=32, cy=32, r=r, visible=f"={running}", **stroke(w, "=props.color || '#1e88e5'"))
    pulse["config"]["class"] = f"={has_progress} ? 'a-soft' : 'a-full'"
    fronts = [svg("g", front(running), visible=f"=props.kind === '{kind}'") for kind, front in APPLIANCE_FRONTS]
    # the arc swells, and without progress the whole ring as well, as the energy flow's do
    return svg("svg", [track, pulse, halo(pulse, 4, f"={running} && !{has_progress}"), arc,
                       halo(arc, 4, progressing, arc=True), *machine_body(fronts)], viewBox="0 0 64 64",
               width="=props.size || 72",
               height="=props.size || 72")


def appliance_icon(front_kind, running, progress=None, size=72, progress_expr=None):
    """An appliance icon; its ring filled to the item progress (a Miele machine's) or to progress_expr (a plug
    machine's rough one, plug_progress())."""
    cfg = {"kind": front_kind, "running": f"={running}", "size": size}
    if progress:
        cfg["progress"] = f"={num(progress)}"
    elif progress_expr:
        cfg["progress"] = f"={progress_expr}"
    return comp("widget:appliance-icon", cfg)


def chip(text, color):
    return comp("Label", {"text": text, "style": {"background": color, "color": "#ffffff", "border-radius": PILL_R,
                                                  "padding": "2px 10px", "font-size": "12px", "font-weight": "600",
                                                  "white-space": "nowrap"}})


def duration(item, secs=None):
    """Seconds, an item's or an expression's, as '1:05 h', or '35 min' below an hour."""
    secs = secs or num(item)
    return (f"({secs} >= 3600 ? Math.floor({secs} / 3600) + ':' + ('0' + Math.floor({secs} % 3600 / 60)).slice(-2) + ' h'"
            f" : Math.ceil({secs} / 60) + ' min')")


# a tinted pill's text in its colour, darker on the light theme and lighter on the dark one, at least 4.5:1 on the tint
CHIP_TEXT = {"#1e88e5": ("#1565c0", "#64b5f6"), "#7cb342": ("#33691e", "#aed581"), "#fb8c00": ("#bf360c", "#ffb74d"),
             "#29b6f6": ("#01579b", "#81d4fa"), "#26a69a": ("#00695c", "#80cbc4")}


def timer_chip(text, visible, icon="timer", tint="#1e88e5"):
    """Small pill tinted in a device's colour (blue by default) with an icon (a timer by default) and a value: the
    remaining time, a plug machine's power."""
    light, dark = CHIP_TEXT[tint]
    color = f"=themeOptions.dark === 'dark' ? '{dark}' : '{light}'"
    return div([comp("f7-icon", {"f7": icon, "size": 13}), label(text)], visible=visible,
               **{"display": "inline-flex", "align-items": "center", "gap": "4px", "color": color,
                  "background": rgba(tint, 0.16), "border-radius": PILL_R, "padding": "2px 8px",
                  "font-size": "12px", "font-weight": "600", "white-space": "nowrap"})


def remaining_chip(p, running):
    """The program's remaining time as a timer chip."""
    return timer_chip(f"={duration(p + '_program_remaining_time')}",
                      f"={running} && {ok(p + '_program_remaining_time')}")


def chips(*children):
    return div(list(children), **{"display": "flex", "flex-wrap": "wrap", "justify-content": "center", "gap": "6px"})


TILE_LINK = {"position": "absolute", "inset": "0", "display": "block", "border-radius": "12px"}


# a tile's title, 2 px closer to the icon's ring than the tile's gap (user, 2026-10-04), the lines below moving along
TILE_TITLE = {"font-weight": "600", "margin-top": "-2px"}


def tile(children, popup, link=None):
    """Appliance tile; a transparent link over it opens the appliance's page as a popup (popup may be an
    expression), or link is laid over it instead."""
    modal = f"='page:' + {popup[1:]}" if popup and popup.startswith("=") else f"page:{popup}"
    link = link or comp("oh-link", {"action": "popup", "actionModal": modal, "style": TILE_LINK})
    return div([*children, link], **{"position": "relative", "display": "flex", "flex-direction": "column",
                                     "align-items": "center", "justify-content": "center", "gap": "6px",
                                     "padding": "12px 8px",
                                     "border-radius": "12px", "text-align": "center",
                                     "background": TILE_BG})


APPLIANCE_FRONTS = [("washer", washer_front), ("dryer", dryer_front), ("dish-washer", dishwasher_front)]
APPLIANCES = [
    # the device page a tap opens as a popup, title, front drawing, Miele item prefix (None: plug only), plug prefix
    ("washing_machine_1", "Washing Machine 1", washer_front, "miele_washing_machine_wwg360", "washing_machine_1"),
    ("washing_machine_2", "Washing Machine 2", washer_front, None, "washing_machine_2"),
    ("tumble_dryer", "Tumble Dryer", dryer_front, "miele_tumble_dryer_twc560wp", "tumble_dryer"),
    ("dishwasher", "Dishwasher", dishwasher_front, "miele_dishwasher_g7465", "dishwasher"),
]


def miele_finished(p):
    """Whether a Miele machine's operation state says its program has finished."""
    state = f"items.{p}_operation_state.state"
    return f"(['beendet', 'finish', 'end'].some((w) => ('' + {state}).toLowerCase().indexOf(w) >= 0))"


def miele_state(p):
    """Running flag, chip colour, chip text and the program · phase line of a Miele machine (its ready time stands
    large under it, user 2026-11-20: not twice)."""
    running = ok(f"{p}_program_progress")
    finished = miele_finished(p)
    color = f"={running} ? '#1e88e5' : {finished} ? '#43a047' : '#9e9e9e'"
    status = f"={running} ? {disp(p + '_program_progress')} : {disp(p + '_operation_state')}"
    prog, phase = f"items.{p}_active_program.state", f"items.{p}_program_phase.state"
    details = (f"=({ok(p + '_active_program')} ? {prog} : '') + "
               f"({ok(p + '_active_program')} && {ok(p + '_program_phase')} ? ' · ' : '') + "
               f"({ok(p + '_program_phase')} ? {phase} : '')")
    return running, color, status, details


WM2_POWER = num("washing_machine_2_power")
WM2_RUNNING = f"{WM2_POWER} > 10"
WM2_FINISHED = "items.washing_machine_2_finished.state === 'ON'"
WM2_STATUS = (f"={WM2_RUNNING} ? 'läuft' : {WM2_FINISHED} ? 'fertig' : "
              f"{WM2_POWER} >= 1 ? 'An' : 'Aus'")
WM2_COLOR = f"={WM2_RUNNING} ? '#1e88e5' : {WM2_FINISHED} ? '#43a047' : '#9e9e9e'"
# washing machine 2 reports no progress: a rough one fills its ring over WM2_TYPICAL minutes from its start, the
# median of its 529 runs from 2024-09 to 2026-12 (the usual program 1:26-1:44, short ones about 1:12, long ones about
# 2:15), held at WM2_PROGRESS_MAX % until it is done (user, 2026-12-04: "eine grobe Abschätzung für den prozentualen
# Kreis"; it pulsed its whole ring before; estimating each program's end from its power profile was declined)
WM2_TYPICAL, WM2_PROGRESS_MAX = 90, 95


def plug_progress(since_state, since_ok, running):
    """A plug machine's rough progress in % from its start (since_state, the state of its since item), '' while it
    does not run or its start is unknown (its ring then pulses as a whole)."""
    gone = f"dayjs().diff(dayjs({since_state}), 'second') / {WM2_TYPICAL * 60} * 100"
    return f"(({running}) && {since_ok} ? Math.min({WM2_PROGRESS_MAX}, Math.max(0, {gone})) : '')"


WM2_PROGRESS = plug_progress("items.washing_machine_2_since.state", ok("washing_machine_2_since"), WM2_RUNNING)


def appliance_tile_widget():
    """The widget every appliance tile is an instance of: the appliance's icon, its name and state, a tap opening its
    page as a popup. A Miele machine (progress given) shows program progress in the ring, its state as a chip in blue while
    it runs, green when it is finished, grey otherwise, the remaining time, and program, phase and end time while it
    runs; a machine behind a metered plug (power given) runs above 10 W, is finished when done is on, and fills its
    ring roughly from its start (since; plug_progress())."""
    it = lambda key: f"items[props.{key}]"
    ok_ = lambda key: f"(!!props.{key} && {it(key)}.state !== 'UNDEF' && {it(key)}.state !== 'NULL')"
    shown = lambda key: (f"(['NULL', 'UNDEF'].includes({it(key)}.state) ? '–' : "
                         f"({it(key)}.displayState || {it(key)}.state))")
    miele = "!!props.progress"
    watts = f"(Number({it('power')}.numericState) || 0)"
    running = f"({miele} ? {ok_('progress')} : {watts} > 10)"
    finished = (f"({miele} ? (['beendet', 'finish', 'end'].some((w) => ('' + {it('state')}.state).toLowerCase().indexOf(w) >= 0)) : "
                f"(!!props.done && {it('done')}.state === 'ON'))")
    color = f"={running} ? '#1e88e5' : {finished} ? '#43a047' : '#9e9e9e'"
    status = (f"={miele} ? ({running} ? {shown('progress')} : {shown('state')}) : "
              f"({running} ? 'läuft' : {finished} ? 'fertig' : {watts} >= 1 ? 'An' : 'Aus')")
    remaining = duration(None, f"(Number({it('remaining')}.numericState) || 0)")
    remaining_chip_ = timer_chip(f"={remaining}", f"={miele} && {running} && {ok_('remaining')}")
    details = (f"=({ok_('program')} ? {it('program')}.state : '') + "
               f"({ok_('program')} && {ok_('phase')} ? ' · ' : '') + ({ok_('phase')} ? {it('phase')}.state : '') + "
               f"({ok_('finished')} ? ' · fertig ' + dayjs({it('finished')}.state).format('HH:mm') : '')")
    rough = plug_progress(f"{it('since')}.state", ok_("since"), running)
    progress_ = f"={miele} ? Number({it('progress')}.numericState) || 0 : {rough}"
    icon = comp("widget:appliance-icon", {"kind": "=props.kind", "running": f"={running}", "progress": progress_})
    state_chips = chips(chip(status, color), remaining_chip_)
    state_chips["config"]["visible"] = f"={miele}"
    # a plug machine: its state, beside it while it runs its power, dimmed as a Miele's remaining time (user, 2026-10-04)
    plug_chip = chips(chip(status, color), timer_chip(f"=Math.round({watts}) + ' W'", f"={running}", "bolt_fill"))
    plug_chip["config"]["visible"] = f"=!{miele}"
    # a plug machine: since when it runs, as the heating card's tank (user, 2026-10-04)
    minutes = f"dayjs().diff(dayjs({it('since')}.state), 'minute')"
    since = comp("Label", {"text": f"='Läuft seit ' + dayjs({it('since')}.state).format('HH:mm') + ' · ' + {hm(minutes)}",
                           "visible": f"=!{miele} && {running} && {ok_('since')}",
                           "style": {"font-size": "12px", "opacity": "0.75"}})
    return tile([icon, label("=props.title", **TILE_TITLE), state_chips, plug_chip,
                 comp("Label", {"text": details, "visible": f"={miele} && {running}",
                                "style": {"font-size": "12px", "opacity": "0.75"}}), since], "=props.popup")


APPLIANCE_TILE_ITEMS = {  # prop: the Miele item suffix, or the plug's
    "progress": "_program_progress", "state": "_operation_state", "program": "_active_program",
    "phase": "_program_phase", "finished": "_program_finished_time", "remaining": "_program_remaining_time"}
ITEM_PARAMS["appliance-tile"] = {*APPLIANCE_TILE_ITEMS, "power", "done", "since"}


def appliance_tile(uid, title, front, p, plug):
    """An instance of the appliance tile widget: a Miele machine through its items, else the plug's power."""
    cfg = {"kind": front_kind(front), "title": title, "popup": uid}
    if p:
        cfg.update({key: p + suffix for key, suffix in APPLIANCE_TILE_ITEMS.items()})
    else:
        cfg.update({"power": plug + "_power", "done": plug + "_finished", "since": plug + "_since"})
    return comp("widget:appliance-tile", cfg)


def front_kind(front):
    return next(k for k, f in APPLIANCE_FRONTS if f is front)


def machine_icon(front, p, size=72):
    """An appliance icon: a Miele machine's with its program progress, else the plug machine's, pulsing."""
    if p:
        return appliance_icon(front_kind(front), miele_state(p)[0], f"{p}_program_progress", size)
    return appliance_icon(front_kind(front), WM2_RUNNING, size=size, progress_expr=WM2_PROGRESS)


# the large tiles of the appliances' popup (the overview's too until 2026-12-02)
appliances = [div([appliance_tile(*a) for a in APPLIANCES],
                  **{"display": "grid", "grid-template-columns": "1fr 1fr", "grid-auto-rows": "1fr", "gap": "10px",
                     "padding": "12px 16px 16px", "flex": "1 1 auto"})]

# the share pill beside an appliance's power: the consumption card's colour of the appliances, as the strip's pills
# take their groups'
APPL_SHARE_C = dict((name, color) for name, _, color in parts)["Wäsche & Geschirr"]


def appliance_small_tile(uid, title, front, p, plug):
    """An appliance as a small tile of the overview's appliances card, built like the strip's under the star
    (strip_tile(); user, 2026-12-02: "zu kleinen Kacheln ähnlich wie Weitere Verbraucher"): its icon with the
    program's progress in the ring and no An/Aus badge (user, 2026-12-04: the ring shows whether it runs; for a few
    hours that day a round badge with the power symbol stood by the ring, power_badge(), a pill with the state as a
    word before, which said läuft, fertig, Pause, An or Aus; a plug machine's ring roughly by plug_progress(), user,
    2026-12-04); beside the icon its name in bold and under it its
    power as the strip's (user, 2026-12-04) in plain text as the line under it
    (TILE_TEXT; user, 2026-12-04: the power on top in bold and the name under it before) with its share of the
    house's power now in a pill as the strip's (with_share(); user, 2026-12-04), filled in the consumption card's
    colour of the appliances while it draws more than APPL_ON, grey at
    rest; "fertig" once it is finished (user, 2026-12-04, with the badge gone: a Miele machine while its operation
    state says so, miele_finished(), before its progress, which the Miele cloud reports at the end too; a plug
    machine while its finished switch is on and it does not run); while it runs "fertig 01:04 (1:05)", when it will
    be done and how long until then (without an end time from the Miele cloud: now and its remaining time), a plug
    machine "läuft seit 19:56 (0:25)", "läuft" without its start (user, 2026-12-04: the time in brackets as h:mm,
    under the text where the tile is too narrow for both; "fertig um 01:04" alone, "noch 1:05 h", "seit 19:56" before;
    "fertig um 01:04 (1:05)" for an hour, user: it wrapped in tiles up to 178 px, "fertig" fits one line);
    else today's energy. A tap anywhere opens its page as a popup."""
    watts = num(plug + "_power")
    if p:
        running = ok(f"{p}_program_progress")
        end, left = p + "_program_finished_time", p + "_program_remaining_time"
        timed = f"!{miele_finished(p)} && {running} && ({ok(end)} || {ok(left)})"
        ready = f"({ok(end)} ? dayjs(items.{end}.state) : dayjs().add({num(left)}, 'second'))"
        rest = (f"({ok(end)} ? Math.max(0, Math.ceil(dayjs(items.{end}.state).diff(dayjs(), 'second') / 60)) : "
                f"Math.ceil({num(left)} / 60))")
        detail = f"{miele_finished(p)} ? 'fertig' : {timed} ? 'fertig ' + {ready}.format('HH:mm') : "
        icon = appliance_icon(front_kind(front), running, f"{p}_program_progress", TILE_NODE)
    else:
        running = f"{watts} > 10"
        since = plug + "_since"
        timed = f"{running} && {ok(since)}"
        rest = f"Math.max(0, dayjs().diff(dayjs(items.{since}.state), 'minute'))"
        detail = (f"{timed} ? 'läuft seit ' + dayjs(items.{since}.state).format('HH:mm') : {running} ? 'läuft' : "
                  f"items.{plug}_finished.state === 'ON' ? 'fertig' : ")
        icon = appliance_icon(front_kind(front), running, size=TILE_NODE,
                              progress_expr=plug_progress(f"items.{since}.state", ok(since), running))
    detail += f"{fixed(num(plug + '_energy_today'), 1)} + ' kWh heute'"
    value = label(f"={kw2(plug + '_power')}", **TILE_TEXT)
    # the third line: the time in brackets beside the text, under it where the tile is too narrow for both
    third = div([label(f"={detail}", **{"white-space": "nowrap"}),
                 label(f"='(' + {h_mm(rest)} + ')'", f"={timed}", **{"white-space": "nowrap"})],
                **{"display": "flex", "flex-wrap": "wrap", "column-gap": "0.3em", "font-size": "11px",
                   "opacity": "0.5"})
    lines = [label(GEN_DE[title], **TILE_NAME), with_share(value, watts, APPL_SHARE_C, APPL_ON), third]
    node = div([icon], **{"flex": "0 0 auto", "display": "flex"})
    return strip_tile(node, lines, page_link(TILE_LINK, uid))


def appliance_strip():
    """The overview's appliances card: the small tiles in equal columns of at least STRIP_TILE_MIN as the strip's
    under the star, two on a phone."""
    return [div([appliance_small_tile(*a) for a in APPLIANCES],
                **{"display": "grid", "grid-template-columns": f"repeat(auto-fill, minmax({STRIP_TILE_MIN}px, 1fr))",
                   "gap": "8px", "padding": "12px 16px 16px"})]


# ---------------------------------------------------------------- 8a. hot water and heating, beside today's consumption

HEAT_ICON = 2 * HP_ORBIT + 8  # a drawing with its grey ring, one unit a pixel as in the heat pump card


def heat_icon(drawing, orbit, defs=None):
    """A device of the heat pump card as an icon: its drawing in its ring and the grey ring round it, filled and
    running as in the card."""
    h = HEAT_ICON / 2
    return svg("svg", [*([svg("defs", defs)] if defs else []), *orbit, *drawing], viewBox=f"{-h} {-h} {HEAT_ICON} {HEAT_ICON}",
               width=HEAT_ICON, height=HEAT_ICON, style={"display": "block", "overflow": "visible"})


def hp_device_icon(kind, tank_id="quickTank", loop_id="quickLoop"):
    """A device of the heat pump card (hp_node) as an icon of HEAT_ICON, ring, drawing and badges moving as in the
    card; with its own gradient ids, as the card stands on the same page."""
    orbit, drawing, badges = hp_node(kind, (0, 0), tank_id, loop_id)
    defs = {"tank": [tank_layers(tank_id)], "floor": [grad(loop_id, LOOP_STOPS)]}.get(kind)
    return heat_icon([*drawing, *badges], orbit, defs)


def heat_tile(icon, title, on, color, value, setpoint, dark, light, runtime=None, notes=(), starts=None,
              setpoint_off=None):
    """A tile like the appliances': the icon, the title, the temperature as a pill (user's variant E, 2026-10-03),
    filled in the tile's colour while switched on, only outlined in it while off, and beside it the setpoint as a tinted
    pill with a small target icon, as the dishwasher's remaining time; both pills the size of the appliances' (user,
    2026-10-04: 12 px, the outline inside the chip's size). dark and light: the setpoint's text colour in each theme.
    runtime: (since item, what, while) for a line under them while a run lasts and the expression while holds, 'Laden
    seit 18:05 · 35 min', in the style of a Miele machine's program line; notes: (text, visible) expressions for further
    lines in its style; starts: an item with today's compressor starts, for a round badge with the count right of the
    pills, hidden while its count is unknown; setpoint_off: an expression, the setpoint left out while it holds. A tap
    opens the heat pump's page, as in the energy flow."""
    temperature = label(value, **{"background": f"={on} ? '{color}' : 'transparent'",
                                  "color": f"={on} ? '#ffffff' : '{color}'", "border": f"1.5px solid {color}",
                                  "border-radius": PILL_R, "padding": "0.5px 8.5px", "font-size": "12px",
                                  "font-weight": "600", "white-space": "nowrap"})
    pill = {"display": "inline-flex", "align-items": "center", "gap": "4px",
            "color": f"=themeOptions.dark === 'dark' ? '{dark}' : '{light}'", "background": rgba(color, 0.16),
            "border-radius": PILL_R, "padding": "2px 8px", "font-size": "12px", "font-weight": "600",
            "white-space": "nowrap"}
    target = div([comp("f7-icon", {"f7": "scope", "size": 13}), label(setpoint)], **pill)
    pills = [temperature, target]
    if setpoint_off:
        target["config"]["visible"] = f"=!({setpoint_off})"
    if starts:
        # today's compressor starts as a round badge right of the pills, as high as they are (22 px; user, 2026-10-11:
        # "das Badge ... rechts neben die Pillen"): outlined in the tile's colour, transparent, the number in the
        # setpoint's text colour, grey at 0; its digits centred by their cap height (text-box), whatever the font's
        # ascent and descent; it stays with the last pill when the row wraps. The ring is an inset box-shadow, not a
        # border: Chrome floors border widths to whole device pixels, so at a scale of 1 the ring was 1 px with
        # uneven anti-aliasing and looked pixelated (user, 2026-10-12); a shadow keeps its 1.5 px
        n = f"Number.parseFloat(items.{starts}.state)"
        some = f"{n} > 0"
        badge = div([label(f"=Math.round({n})", **{"text-box": "trim-both cap alphabetic", "line-height": "1",
                                                     "font-variant-numeric": "proportional-nums"})],
                    visible=f"=!Number.isNaN({n})",
                    **{"display": "inline-flex", "align-items": "center", "justify-content": "center",
                       "flex": "0 0 auto", "width": "22px", "height": "22px", "border-radius": "50%",
                       "box-shadow": f"={some} ? 'inset 0 0 0 1.5px {color}' : 'inset 0 0 0 1.5px {BADGE_OFF}'",
                       "color": f"={some} ? (themeOptions.dark === 'dark' ? '{dark}' : '{light}') : "
                                f"(themeOptions.dark === 'dark' ? '{BADGE_OFF}' : '#757575')",
                       "font-size": "12px", "font-weight": "700"})
        last = div([*pills[1:], badge], **{"display": "inline-flex", "align-items": "center", "gap": "6px",
                                           "white-space": "nowrap"})
        pills = [pills[0], last]
    lines = []
    if runtime:
        since, what, shown = runtime
        minutes = f"dayjs().diff(dayjs(items.{since}.state), 'minute')"
        lines = [(f"{what} + ' seit ' + dayjs(items.{since}.state).format('HH:mm') + ' · ' + {hm(minutes)}",
                  f"{shown} && {ok(since)}")]
    lines += list(notes)
    # the lines as one block, close together (user, 2026-10-06: the tile's gap between them was too wide), shown only
    # while one of them is, so an empty block adds no gap
    block = div([comp("Label", {"text": f"={text}", "visible": f"={visible}"}) for text, visible in lines],
                visible="=" + " || ".join(f"({visible})" for _, visible in lines),
                **{"display": "flex", "flex-direction": "column", "font-size": "12px", "line-height": "1.35",
                   "opacity": "0.75"}) if lines else None
    row = chips(*pills)
    row["config"]["style"]["padding"] = "0 4px"  # wraps before a pill comes nearer than 12 px to the tile's edge
    tile_ = tile([icon, label(title, **TILE_TITLE), row, *([block] if block else [])], "heatpump")
    # from the top, so the two icons stand at one height whatever lines stand under them (user, 2026-12-23)
    tile_["config"]["style"]["justify-content"] = "flex-start"
    return tile_


def heat_specs():
    """What the heating card's two tiles show, as keyword arguments of a tile builder: the tank as in the heat pump
    card with the source of its heat as a badge, its grey ring filled by its temperature, and the tank's temperature;
    the heat pump as its node in the energy flow with its badge (the red bolt only for the backup heater), its ring as
    the energy flow's (user, 2026-10-04): full while it draws, no share as what one would show was unclear, but filling
    towards the tank's expected end while it charges; and the leaving water; on is the switch for hot water and for
    heating. The charge's time left and end stand in a strip under both tiles (dhw_strip(); user, 2026-12-23), which
    then says since when, so the tank's tile does until then only; while the heat pump charges the tank, not its booster
    heater alone (the valve off hot water with the booster heater on), the heating's tile says so in its setpoint's
    place, as its temperature is then the water's into the tank. starts: today's compressor runs in the tile's mode
    (rule heatpump_starts_today, user 2026-10-11, runs since 2026-10-19); while the cycle guard lifts the setpoint, a
    line under the heating says by how much."""
    tank = hp_device_icon("tank", "heatTank")
    # the heating's badge: its red bolt only for the backup heater in the wall unit, filled by the heat pump's own
    # draw, not by the booster heater in the tank (user, 2026-10-04)
    pump = heat_icon([flow_node("heat-pump-split", (0, 0), num(HPX["power"]), frequency=num(HPX["hz"])),
                      *hp_mode_badges(0, 0, heaters=BUH_ON, running=f"{num(HPX['circuit'])} > {HP_ON}")],
                     hp_orbit((0, 0), HP_ORANGE, flowing(num(HP), HP_FLOW), DHW_PROGRESS))
    charging = f"({ok(DHW_SINCE)} && !({BSH_ON} && !({DHW_MODE})))"
    heating_on = "items.pyaltherma_climate_control_power.state === 'ON'"
    # while the cycle guard locks the heating's starts after a stop (rule heatpump_cycle_management, user
    # 2026-10-11, a start lock since 2026-10-12), a line under the heating says so, as its setpoint pill then shows the
    # setpoint lowered by the lock
    lock = num("heatpump_cycle_lock")
    notes = [("'Warmwasserladung'", charging), ("'Heizen pausiert'", f"{charging} && {heating_on} && {lock} <= 0"),
             ("'Taktschutz · Pause'", f"{lock} > 0")]
    return [dict(icon=tank, title="Warmwasserspeicher", on="items.pyaltherma_dhw_power.state === 'ON'", color=DHW_C,
                 value=f"={disp(HPX['tank'])}", setpoint=f"={disp(HPX['tank_set'])}", dark=DHW_C, light="#c62828",
                 runtime=(DHW_SINCE, f"({BSH_ON} ? 'Zusatzheizung' : 'Laden')", f"!{DHW_ETA_OK}"),
                 starts="heatpump_starts_dhw_today"),
            dict(icon=pump, title="Heizung", on=heating_on,
                 color=SPACE_C, value=f"={disp(HPX['supply'])}",
                 setpoint=f"={disp('espaltherma_leaving_water_setpoint')}", dark=SPACE_C, light="#e65100",
                 runtime=("heatpump_heating_since", "'Heizen'", "true"), notes=notes, setpoint_off=charging,
                 starts="heatpump_starts_heating_today")]


def dhw_strip():
    """The hot water's charge across both tiles, from its tenth minute on, when its end is known (DHW_ETA): the time
    left large, a bar filling towards the end, under it since when it runs and when it is done (user, 2026-12-23: the
    time left shown at the hot water "hat mir gefallen", as a strip of its own); a tap opens the tank's popup."""
    ends = lambda *kids: div(list(kids), **{"display": "flex", "justify-content": "space-between",  # noqa: E731
                                            "align-items": "baseline", "gap": "8px", "white-space": "nowrap"})
    run = f"dayjs().diff(dayjs(items.{DHW_SINCE}.state), 'minute')"
    fill = div([], **{"width": f"=Math.min(100, 100 * {DHW_PROGRESS}).toFixed(1) + '%'", "height": "100%",
                      "border-radius": "4px", "background": DHW_C})
    return div([
        ends(label("Warmwasser lädt", **{"font-size": "14px", "font-weight": "600"}),
             label(f"='noch ' + {duration(None, f'({DHW_LEFT}) * 60')}",
                   **{"font-size": "16px", "font-weight": "700", "color": f"={VT_DARK} ? '#ef9a9a' : '#c62828'"})),
        div([fill], **{"height": "8px", "border-radius": "4px", "overflow": "hidden",
                       "background": "rgba(127, 127, 127, 0.18)"}),
        ends(label(f"=({BSH_ON} ? 'Zusatzheizung seit ' : 'seit ') + dayjs(items.{DHW_SINCE}.state).format('HH:mm') + "
                   f"' · ' + {hm(run)}", opacity="0.75"),
             label(f"='fertig ' + {DHW_DONE}", opacity="0.75")),
        hp_popup_link(TILE_LINK, "heatpump-tank-quick")], f"={DHW_ETA_OK}",
        **{"position": "relative", "grid-column": "1 / -1", "display": "grid", "gap": "6px", "font-size": "12px",
           "padding": "10px 12px", "border-radius": "12px", "background": TILE_BG})


def heating(tile=heat_tile):
    """The heating card's content: the tank and the heat pump as tiles (built by tile), under them the hot water's
    charge while it runs (dhw_strip()), the day's electricity, COP and heat as one sum (hp_day_sum()) and the day's
    mean powers of space heating and hot water (mean_area())."""
    # every tile 8 px from the next, as in the energy flow and the appliances (user, 2026-12-23: the gaps, 16, 10 and
    # 8 px before, "passen noch nicht")
    tiles = div([*(tile(**spec) for spec in heat_specs()), dhw_strip()],
                **{"display": "grid", "grid-template-columns": "1fr 1fr", "gap": "8px", "margin-bottom": "8px"})
    # the day's mean powers under the COPs (user, 2026-11-28: "auf der Übersicht in der Karte"), since
    # 2026-12-01 as an area chart
    means = mean_area()
    content = div([tiles, hp_day_sum(), means],
                  **{"padding": "12px 16px 16px", "font-size": "14px", "flex": "1 1 auto", "display": "flex",
                     "flex-direction": "column"})
    return [content]

# ---------------------------------------------------------------- 8b. appliance pages


def value_tile_widget():
    """The widget every value tile is an instance of: title and value in the text colour, a tap opening the item's
    popup where an item is given and the popup has a course to show (kind not none; user, 2026-11-09). Its lengths are
    em of its font size, 14 px unless fontSize sets another, so a tile in a card that grows grows with it; wrap lets a
    long text wrap across the whole row of the grid."""
    return div([
        # the texts in their own positioned box, the link above them
        div([label("=props.title", **{"font-size": "0.8571em", "opacity": "0.65"}),
             label("=props.value", **{"font-size": "=props.wrap ? '1em' : '1.429em'",
                                      "font-weight": "=props.wrap ? 600 : 700",
                                      "line-height": "=props.wrap ? '1.357' : '1.3'",
                                      "white-space": "=props.wrap ? 'normal' : 'nowrap'",
                                      "overflow": "hidden", "text-overflow": "=props.wrap ? 'clip' : 'ellipsis'",
                                      "overflow-wrap": "anywhere"})],
            **{"position": "relative"}),
        comp("oh-link", {"visible": "=!!props.item && (props.kind !== 'none' || (props.action || 'popup') !== 'popup')",
                         "action": "=props.action || 'popup'", "actionItem": "=props.item",
                         "actionModal": "widget:item-popup",
                         "actionModalConfig": {"item": "=props.item", "title": "=props.title",
                                               "color": f"=props.color || '{POPUP_COLOR}'",
                                               "kind": "=props.kind || 'number'", "states": "=props.states || ''"},
                         "style": {"position": "absolute", "inset": "0", "display": "block",
                                   "border-radius": "0.8571em"}})],
        **{"position": "relative", "overflow": "hidden", "box-sizing": "border-box", "height": "100%",
           "min-width": "0", "font-size": "=props.fontSize || '14px'", "padding": "0.7143em 0.8571em",
           "border-radius": "0.8571em", "grid-column": "=props.wrap ? '1 / -1' : 'auto'",
           "background": TILE_BG})


def value_tile(title, value, visible=None, color=None):
    """An instance of the value tile widget; color is its item popup's."""
    cfg = {"title": title, "value": value, **({"color": color} if color else {})}
    if visible:
        cfg["visible"] = visible
    return comp("widget:value-tile", cfg)


def tile_grid(tiles, minw="140px"):
    return div(tiles, **{"display": "grid", "grid-template-columns": f"repeat(auto-fit, minmax({minw}, 1fr))",
                         "gap": "10px", "padding": "4px 16px 16px"})


def bar(pct, color, left, right, visible=None):
    """A progress bar under a device's head, as Waschmaschine 1's: filled to pct (an expression, per cent) in the
    device's colour, a small text under each end (expressions)."""
    return div([
        div([div([], **{"width": f"=Math.min(100, {pct}) + '%'", "height": "100%", "background": color,
                        "border-radius": "4px"})],
            **{"height": "8px", "border-radius": "4px", "background": "rgba(127, 127, 127, 0.18)", "overflow": "hidden"}),
        div([label(left), label(right)],
            **{"display": "flex", "justify-content": "space-between", "font-size": "12px", "opacity": "0.7",
               "margin-top": "4px"}),
    ], visible=visible, **{"padding": "0 16px 16px"})


def progress_bar(p):
    return bar(num(f"{p}_program_progress"), "#42a5f5", f"={duration(p + '_program_elapsed_time')} + ' vergangen'",
               f"={duration(p + '_program_remaining_time')} + ' übrig'", f"={miele_state(p)[0]}")


def timer_bar(m, full, color):
    """A timer's progress as a bar: m minutes left of full, the time gone and the time left under it, while it runs."""
    gone = f"Math.max(0, {full} - {m})"
    return bar(f"100 * {gone} / {full}", color, f"={hm(gone)} + ' vergangen'", f"={hm(m)} + ' übrig'", f"={m} > 0")


def appliance_header(front, p):
    """The machine drawn large beside its state; while a Miele program runs also program, phase and ready time."""
    if p:
        running, color, status, details = miele_state(p)
        lines = [chips(chip(status, color), remaining_chip(p, running)),
                 comp("Label", {"text": details, "visible": f"={running}", "style": {"font-size": "14px"}}),
                 comp("Label", {"text": f"='fertig um ' + dayjs(items.{p}_program_finished_time.state).format('HH:mm')",
                                "visible": f"={running} && {ok(p + '_program_finished_time')}",
                                "style": {"font-size": "22px", "font-weight": "700"}})]
    else:  # the plug machine: its state, beside it while it runs its power, dimmed as a Miele's remaining time
        lines = [chips(chip(WM2_STATUS, WM2_COLOR),
                       timer_chip(f"=Math.round({WM2_POWER}) + ' W'", f"={WM2_RUNNING}", "bolt_fill"))]
    return div([machine_icon(front, p, size=104),
                div(lines, **{"display": "flex", "flex-direction": "column", "align-items": "flex-start", "gap": "6px",
                              "min-width": "0"})],
               **{"display": "flex", "align-items": "center", "gap": "18px", "padding": "12px 16px 16px"})


# ---------------------------------------------------------------- 8c. energy flow popups


def rgb_of(hex_):
    return ", ".join(str(int(hex_[i:i + 2], 16)) for i in (1, 3, 5))


def area(name, item, color, y=0, **extra):
    return time_series(name, item, yAxisIndex=y, symbol="none", sampling="lttb",
                       lineStyle={"width": 1.5, "color": color}, itemStyle={"color": color},
                       areaStyle={"color": gradient(rgb_of(color))}, **extra)


def line(name, item, color, y=0, dashed=False, **extra):
    style = {"width": 1.5, "type": "dashed", "color": color} if dashed else {"width": 2, "color": color}
    return time_series(name, item, yAxisIndex=y, symbol="none", lineStyle=style, itemStyle={"color": color}, **extra)


def now_mark():
    """A series' markLine at the present, dashed as the price charts draw it, for a grid with a forecast (user,
    2026-10-24); ECharts leaves it out on a day the present is not in."""
    return {"symbol": ["none", "none"], "silent": True, "label": {"show": False},
            "lineStyle": {"color": "#888", "type": "dashed"}, "data": [{"xAxis": "=dayjs().valueOf()"}]}


def value_axis(name, **extra):
    return comp("oh-value-axis", {"gridIndex": 0, "name": name, "nameGap": 14, "nameTextStyle": AXIS_NAME,
                                  "splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}, **extra})


# the labels of an axis whose series is in EUR/kWh, in ct (user, 2026-12-22)
CT_LABELS = {"formatter": "=(v) => (100 * v).toLocaleString('de-AT', {maximumFractionDigits: 1})"}
# the labels of an axis whose series is in kW, in W (user, 2026-12-23)
W_LABELS = {"formatter": "=(v) => Math.round(1000 * v).toLocaleString('de-AT')"}
# the ends of a colour scale of such a series, with the unit no axis names there, as the months' scale writes it
# (day_short_scale(); user, 2026-12-23)
W_SCALE = {"formatter": "=(v) => Math.round(1000 * v) + ' W'"}


# the least span of an axis scaled to its values, so a sensor stepping by its resolution (a room's 24 and 24,5 °C, a
# humidity's whole per cent, a pressure's tenth of a bar) does not fill a chart of its own as a block (2026-10-04)
LEAST_SPAN = {"°C": 4, "%": 10, "bar": 1}


def span_axis(name, **extra):
    """A value axis scaled to its values, at least LEAST_SPAN of its unit wide around their middle, on whole units."""
    span = LEAST_SPAN[name]
    return value_axis(name, scale=True, min=f"=(v) => Math.floor(Math.min(v.min, (v.min + v.max - {span}) / 2))",
                      max=f"=(v) => Math.ceil(Math.max(v.max, (v.min + v.max + {span}) / 2))", **extra)


def day_chart(series, axes=None, height="260px", **slots):
    """The last day with arrows for earlier days; a legend once there is more than one series. A second axis stands
    on the right, its name over its labels."""
    axes = axes or [value_axis("W")]
    axes = axes[:1] + [{**a, "config": {**a["config"], "nameTextStyle": RIGHT_AXIS_NAME}} for a in axes[1:]]
    extra = {"legend": legend()} if len(series) > 1 else {}
    return chart({"period": "D", "periodVisible": True, "height": height},
                 grid=[comp("oh-chart-grid", {"top": "35", "bottom": "60" if extra else "35", "left": "50",
                                              "right": "50" if len(axes) > 1 else "20"})],
                 xAxis=[comp("oh-time-axis", {"gridIndex": 0})], yAxis=axes, series=series,
                 tooltip=tooltip(trigger="axis", smartFormatter=True), **extra, **slots)


# several values over one period stacked in one chart, a grid each, as the weather's forecast: their time axes'
# pointers are linked, so the tooltip gives every value at the time pointed at, each grid's nearest reading (user,
# 2026-10-04), in a box per grid (grid_boxes(), 2026-10-10); one set of period buttons pages them all
STACK_TOP, STACK_GAP, STACK_BOTTOM = 62, 60, 30  # the first plot below the period buttons; title and axis name between


def stack_title(title, top):
    """A grid's title over its top left corner: plain, or (name, colour) pairs, each name in its series' colour."""
    style = {"fontSize": 13, "fontWeight": 600}
    if isinstance(title, str):
        text, rich = title, {}
    else:
        text = " · ".join(f"{{s{i}|{name}}}" for i, (name, _) in enumerate(title))
        rich = {f"s{i}": {**style, "color": color} for i, (_, color) in enumerate(title)}
    return comp("oh-chart-title", {"show": True, "text": text, "left": 10, "top": top,
                                   "textStyle": {**style, **({"rich": rich} if rich else {})}})


SERIES_UNIT = "p.seriesId.split('#')[2]"  # MainUI writes a series' unit into its id


def tip_value(texts, bands, value_formatter=None):
    """A tooltip's value of the series p, as a JS expression: its number with the unit from its id, as MainUI's smart
    formatter writes it, or by the chart's own valueFormatter; by words for a series in texts, a JS expression of its
    value v each (on_off_series(), text_values()); with bands a state series' bar by its state."""
    cases = "".join(f"p.seriesName === '{n}' ? {expr} : " for n, expr in texts.items())
    state = "p.seriesId.indexOf('oh-state-series') === 0 ? p.value[3] : " if bands else ""
    # MainUI's expressions know no Array (nor isNaN, parseFloat); a time series' value is [time, number]
    if value_formatter:
        # as ECharts hands it: the value itself, which may be missing (a month without data)
        return f"((v) => {state}{cases}({value_formatter.lstrip('=')})(p.value[1]))(Number(p.value[1]))"
    return f"((v) => {state}{cases}{unit_text('v', SERIES_UNIT)})(Number(p.value[1]))"


def tip_fresh(texts):
    """A state named by words shows only where its series has a reading within 16 minutes of the pointer (they are
    persisted at least every 15): a mirror item's history starts when it was made, and before that its nearest
    reading would name today's state. A JS condition on the series p to add to a tooltip's filter, '' without texts."""
    near = " || ".join(f"p.seriesName === '{n}'" for n in texts)
    return f" && (!({near}) || Math.abs(p.value[0] - H) <= 960000)" if texts else ""


# every tooltip looks like MainUI's own (ECharts' themes in MainUI 5.3, read off the page 2026-10-10); its head, the
# time, 12 px against the values' 14, over a line from edge to edge in the box's border colour, as Grafana's (user,
# 2026-10-10); the margin undoes the box's padding of 10 px
TIP_HEAD = ("font-size: 12px; line-height: 18px; margin: 0 -10px 6px; padding: 0 10px 6px; border-bottom: 1px solid; "
            "border-bottom-color: inherit")
TIP_ROW = ("p.marker + ' ' + p.seriesName + '<span style=\"float: right; margin-left: 20px\"><b style=\"text-align: "
           "right;\">' + {value} + '</b></span><br/>'")
# the boxes of grid_boxes() take font and text colour from the tooltip, whose own ground they replace
TIP_BOX = ("'border: 1px solid; border-radius: 4px; padding: 10px; box-shadow: rgba(0, 0, 0, 0.2) 1px 2px 10px; ' + "
           "(themeOptions.dark === 'dark' ? 'background-color: rgb(58, 62, 68); border-color: rgb(91, 94, 100)' "
           ": 'background-color: rgb(255, 255, 255); border-color: rgb(183, 185, 190)')")
# the border of a tooltip that is a box itself: an item's tooltip (a calendar's day, a band's bar) would take its
# colour from the series, and its head's line with it
TIP_BORDER = "=themeOptions.dark === 'dark' ? 'rgb(91, 94, 100)' : 'rgb(183, 185, 190)'"
TIP_GAP = 20  # between the pointer and a box, as ECharts leaves it
BOX_GAP = 4  # between two boxes one above the other


def tip_head(text, raw=None):
    """A tooltip's head as JS: the text, a JS expression; raw, another, kept in its data-head attribute for
    grid_boxes() to name a category's date by."""
    attr = f"' data-head=\"' + {raw} + '\"' + " if raw else ""
    return f"'<div' + {attr}' style=\"{TIP_HEAD}\">' + {text} + '</div>'"


def tip_widths(box, n, key):
    """A position function's step, as JS: the tooltip's boxes (box, a JS expression of a box's index i; n of them)
    only ever widen while the pointer stays on the chart (user, 2026-10-10): their values and times differ in width
    from reading to reading, and the boxes' far edges jumped with them. Each box is set to the widest it has been,
    kept in an attribute of the tooltip (data-<key><i>: its style ECharts writes anew on every show, its content the
    formatter), which a listener, added once, drops when the pointer leaves the chart. A hidden box is left alone."""
    js = "[" + ",".join(str(i) for i in range(n)) + "]"
    forget = (f"dom.hasAttribute('data-{key}') || [dom.parentNode.addEventListener('mouseleave', () => "
              f"{js}.map((i) => dom.removeAttribute('data-{key}' + i))), dom.setAttribute('data-{key}', '')], ")
    widen = (f"{js}.map((i) => ((b) => b.style.display === 'none' ? 0 : ((w) => [b.style.setProperty('box-sizing', "
             f"'border-box'), b.style.setProperty('min-width', w + 'px'), dom.setAttribute('data-{key}' + i, w)])"
             f"(Math.max(b.offsetWidth, Number(dom.getAttribute('data-{key}' + i)))))({box}))")
    return forget + widen


def tip_position():
    """The position function of a tooltip that is a box itself (an item's, the heating curve's): ECharts' own
    placement (20 px right of and below the pointer, left of or above it where it would run out of the chart),
    with the box's width only growing (tip_widths())."""
    return (f"=(pt, ps, dom, rect, size) => [{tip_widths('dom', 1, 'wt')}, ((w, h) => "
            f"[pt[0] + w + {TIP_GAP} + 2 > size.viewSize[0] ? pt[0] - w - {TIP_GAP} : pt[0] + {TIP_GAP}, "
            f"pt[1] + h + {TIP_GAP} > size.viewSize[1] ? pt[1] - h - {TIP_GAP} : pt[1] + {TIP_GAP}])"
            "(dom.offsetWidth, dom.offsetHeight)][2]")


CLOCK = "oh-data-series#clock"
# the clock's points: every 5 minutes for 72 hours from the hour begun (12 x 12 x 6), as MainUI's expressions know no
# loop and no Array; lists without spaces (PLACEHOLDER_JS)
CLOCK_DATA = ("=((t0) => [0,1,2,3,4,5,6,7,8,9,10,11].map((a) => [0,1,2,3,4,5,6,7,8,9,10,11].map((b) => "
              "[0,1,2,3,4,5].map((c) => [t0 + ((a * 12 + b) * 6 + c) * 300000, null]))).flat(2))"
              "(dayjs().startOf('hour').valueOf())")


def add_clock(chart_):
    """An invisible series of a point every 5 minutes for the next 72 hours, on a hidden time axis of its own, in a
    chart over time that reaches into the future (a calendar day, or a period with a future part): ECharts hands an
    axis tooltip, for every axis, the time of the reading nearest the pointer, not the pointer's (MainUI 5.3's
    ECharts 6.1, axisPointer's showTooltip gets snapToValue whatever snap says), so past the first series' last
    reading, now, the tooltip's time stood still while the pointer moved on into the forecast (user, 2026-10-20).
    The clock's reading is the pointer's time to 5 minutes; grid_boxes() takes it where the first series has none
    near. A legend without its own list gets one, as an unnamed series would add an empty entry. True if added."""
    slots, cfg = chart_["slots"], chart_["config"]
    xs = slots.get("xAxis", [])
    if not xs or any(a["component"] != "oh-time-axis" for a in xs) or not (cfg.get("chartType") == "day" or cfg.get("future")):
        return False
    if any(one["config"].get("id") == CLOCK for one in slots.get("series", [])):
        return True
    if slots.get("legend") and "data" not in slots["legend"][0]["config"]:
        names = [one["config"].get("name") for one in slots.get("series", [])]
        slots["legend"][0]["config"]["data"] = [n for i, n in enumerate(names) if n and n not in names[:i]]
    extra = copy.deepcopy(xs[0])
    extra["config"]["show"] = False
    xs.append(extra)
    for a in xs:
        a["config"]["axisPointer"] = {"snap": False, "label": {"show": False}}
    cfg.setdefault("options", {}).setdefault("axisPointer", {"link": [{"xAxisIndex": "all"}]})
    grid = int(xs[0]["config"].get("gridIndex", 0))
    y = next((i for i, a in enumerate(slots.get("yAxis", [])) if int(a["config"].get("gridIndex", 0)) == grid), 0)
    slots["series"].append(comp("oh-data-series", {"id": CLOCK, "name": "", "type": "line", "xAxisIndex": len(xs) - 1,
                                                   "yAxisIndex": y, "data": CLOCK_DATA, "symbol": "none",
                                                   "silent": True, "animation": False, "lineStyle": {"opacity": 0}}))
    return True


def grid_boxes(chart_, texts=None, bands=False, value_formatter=None, by_series=False, above=None):
    """The tooltip of a chart over one or more grids, a box per grid, as Grafana's shared tooltip (user,
    2026-10-10): each grid's values in its box under the time (tip_head()), a state band's words in a box of its own.
    ECharts draws one tooltip per chart (several oh-chart-tooltip: only the first shows), so this one is
    invisible and holds the boxes: its formatter writes them as a column of no height of its own, its position
    function stands the column beside the pointer (left of it in the chart's right half, the boxes then flush right:
    by the pointer alone, as a side chosen by the boxes' width flipped to and fro while their values changed) and
    sets each box's top: the hovered grid's beside the pointer, a gap below it but inside its grid (instead of
    ECharts' jump above the pointer near the bottom, which small grids made jerky), the others' level with their
    grid's top, every box below the one before. A chart of one grid gets the same, so every tooltip over a grid looks
    and moves alike. The rows are those of MainUI's smart formatter, or the chart's own valueFormatter's, with words
    (tip_value()). The head is the time on a time axis; on a category axis of days (chartType month) or months (year)
    the position function names the date, from the category and the period MainUI's period button shows ('5' and
    'Okt. 2026' become 'Mo., 5. Okt. 2026'). The time H is the first series' reading's; where that series ends
    before now (a measurement, not a forecast) but today, and the pointer is past it into the future by
    more than 10 minutes, the clock's (add_clock()), and a reading more than 30 minutes older than a time to come is
    left out (a measurement's
    last one, now, under the forecast); a first series with readings to come (prices, the weather) keeps its own. A grid's top and height or
    bottom are taken as pixels; it runs last (tooltips_designed()), once every grid stands where it stays. by_series
    (the tooltip's bySeries): the rows in the series' order, where ECharts lists one axis's series after another's
    (hp_day_means()). above: series named only above a value each (run_band()). In place."""
    clock = add_clock(chart_)
    slots = chart_["slots"]
    # lists written without spaces: the generator takes "1, 2, 3" for its colour placeholder (PLACEHOLDER_JS)
    js = lambda xs: "[" + ",".join(str(x) for x in xs) + "]"
    px = lambda v: float(str(v).removesuffix("px"))
    tops, bottoms = [], []
    for g in slots["grid"]:
        c = g["config"]
        top = px(c.get("top", 60))  # ECharts' defaults
        tops.append(round(top))
        # a grid fixed by its bottom ends where the chart's height, known only in the browser, puts it
        bottoms.append(round(top + px(c["height"])) if "height" in c else f"size.viewSize[1] - {round(px(c.get('bottom', 60)))}")
    of_axis = js(int(x["config"].get("gridIndex", 0)) for x in slots["xAxis"])
    texts = texts or {}
    # a series as the smart formatter lists it: a time series without a fifth part in its id, any other with an id;
    # a state series only where its bars name their state (bands)
    stale = " && !(H > dayjs().valueOf() && H - p.value[0] > 1800000)" if clock else ""
    keep = (f"p.seriesId && p.seriesId !== '{CLOCK}' && (p.seriesId.indexOf('oh-time-series') === 0 ? "
            "!p.seriesId.split('#')[4] : " + ("true" if bands else "p.seriesId.indexOf('oh-state-series') !== 0")
            + f"){tip_fresh(texts)}{stale}"
            + "".join(f" && !(p.seriesName === '{n}' && !(p.value[1] > {v}))" for n, v in (above or {}).items()))
    # the time: the first series' reading's, or the clock's past it into the future
    # (the clock's hidden axis stays on today's period while the arrows page the others: on an earlier period it gave
    # the pointer's time of day today, past now in the afternoon, and every reading of that grid fell out as stale
    # (user, 2026-11-08: no tooltip on 6 November's upper grid); a paged period ends before today, so the clock counts
    # only while the first series' reading is today's)
    at = (f"((c, now) => c && c.axisValue > now && ps[0].axisValue <= now && "
          f"ps[0].axisValue >= dayjs().startOf('day').valueOf() && "
          f"c.axisValue - ps[0].axisValue > 600000 ? c.axisValue : ps[0].axisValue)"
          f"(ps.filter((p) => p.seriesId === '{CLOCK}')[0], dayjs().valueOf())"
          if clock else "ps[0].axisValue")
    row = TIP_ROW.format(value=tip_value(texts, bands, value_formatter))
    label = "(ps[0].axisType === 'xAxis.time' ? dayjs(H).format('llll') : ps[0].axisValueLabel)"
    order = ".sort((a, b) => a.seriesIndex - b.seriesIndex)" if by_series else ""
    rows = f"ps.filter((p) => {of_axis}[p.axisIndex] === g && {keep}){order}.map((p) => {row}).join('')"
    # a grid without a value keeps its box, hidden, so the boxes stay in the grids' order
    formatter = ("=(ps) => ((H) => '<div style=\"display: flex; flex-direction: column; align-items: flex-start; "
                 "height: 0\">'"
                 f" + {js(range(len(tops)))}.map((g) => ((r) => '<div style=\"' + (r ? {TIP_BOX} : 'display: none')"
                 f" + '\">' + (r ? {tip_head(label, label)} + r : '') + '</div>')({rows})).join('') + '</div>')({at})")
    # a category's date: the day of the month or the month, and the year, from the period button's text ('Okt. 2026'
    # or '2026'); a month's short name is matched by dayjs' own, from the first of a month so no day runs over
    chart_type = chart_["config"].get("chartType")
    cat = any(x["component"] == "oh-category-axis" for x in slots["xAxis"])
    named = {"month": ("((w) => ((k) => k === undefined ? 0 : hd.replaceChildren(dayjs().date(1).year(Number(w[1]))"
                       ".month(k).date(Number(hd.getAttribute('data-head'))).format('ddd, ll')))"
                       f"({js(range(12))}.filter((k) => dayjs().date(1).month(k).format('MMM') === w[0])[0]))"
                       "(per.textContent.trim().split(' '))"),
             "year": "hd.replaceChildren(hd.getAttribute('data-head') + ' ' + per.textContent.trim())"}.get(chart_type)
    date = (f"((hd, per) => hd && per ? {named} : 0)(c.querySelector('[data-head]'), "
            "(dom.closest('.oh-chart-container') || dom).querySelector('.menu-item-content:not(:has(i))')), "
            if cat and named else "")
    # a box's top: the hovered grid's (h) by the pointer, the others' at their grid's top, none above the bottom of
    # the box before (y) and a gap; MainUI's expressions know no loop, f walks the boxes by calling itself
    hovered = f"Math.max(T[i], Math.min(pt[1] + {TIP_GAP}, B[i] - b.offsetHeight))"
    place = (f"((f) => f(f, 0, 0))((f, i, y) => i < {len(tops)} ? ((b) => b.style.display === 'none' ? f(f, i + 1, y) "
             f": ((top) => [b.style.setProperty('margin-top', (top - y) + 'px'), f(f, i + 1, top + b.offsetHeight)][1])"
             f"(Math.max(y ? y + {BOX_GAP} : 0, i === h ? {hovered} : T[i])))(c.children[i]) : 0)")
    # the boxes' widths and with them the column's measured after the date is named, which widens it
    position = ("=(pt, ps, dom, rect, size) => ((T, B) => ((c, left, h) => "
                f"[{date}c.style.setProperty('align-items', left ? 'flex-end' : 'flex-start'), "
                f"{tip_widths('c.children[i]', len(tops), 'wb')}, {place}, "
                f"[left ? pt[0] - {TIP_GAP} - c.offsetWidth : pt[0] + {TIP_GAP}, 0]][{5 if date else 4}])"
                f"(dom.firstChild, pt[0] > size.viewSize[0] / 2, "
                f"T.filter((t) => t <= pt[1]).length - 1))({js(tops)}, {js(bottoms)})")
    # no transition: with one, ECharts runs the position function at most every 50 ms but writes the content at once,
    # so the boxes of new content stood unplaced, at the column's top, for most frames (measured 2026-10-10: 332 of
    # 431 frames of a sweep), which made the tooltip flicker; without, the boxes move with the pointer, as Grafana's
    old = {k: v for k, v in slots["tooltip"][0]["config"].items()
           if k not in ("show", "confine", "trigger", "smartFormatter", "formatter", "valueFormatter")} \
        if slots.get("tooltip") else {}
    slots["tooltip"] = tooltip(trigger="axis", **old, smartFormatter=False, formatter=formatter, position=position,
                               backgroundColor="transparent", borderWidth=0, padding=0, transitionDuration=0,
                               extraCssText="box-shadow: none;")
    return chart_


def state_tooltip(state="p.value[3]"):
    """A state series' bar: its span as every tooltip's head (tip_head(), the end's time only on the start's day),
    then the series' marker and name, the bar's state (state, a JS expression) and length bold on the right."""
    span = ("dayjs(p.value[1]).format('llll') + ' – ' + dayjs(p.value[2]).format(dayjs(p.value[2]).isSame(p.value[1], "
            "'day') ? 'HH:mm' : 'llll')")
    return (f"=(p) => p.value && p.value.length > 3 ? {tip_head(span)} + p.marker + ' ' + p.seriesName + "
            f"'<span style=\"float: right; margin-left: 20px\"><b>' + {state} + ' \u00b7 ' + "
            f"{hm('((p.value[2] - p.value[1]) / 60000)')} + '</b></span>' : ''")


def calendar_tooltip():
    """A calendar's day: its date as every tooltip's head, then the series' marker, name and value with its unit."""
    value = unit_text("Number(p.value[1])", SERIES_UNIT)
    return ("=(p) => p.seriesId && p.value ? " + tip_head("dayjs(p.value[0]).format('ddd, ll')") + " + "
            + TIP_ROW.format(value=value) + " : ''")


def tooltips_designed(tree):
    """Every chart's tooltip in one design, the last step for every page and widget (user, 2026-10-10): a tooltip
    over grids by grid_boxes(), with the words stacked_chart() left on it (texts, bands) and the chart's
    valueFormatter; a calendar's by calendar_tooltip(); a state series' bars by state_tooltip() where they bring no
    formatter of their own (MainUI's would write the name over the state and its length as (00:45)); any other (the
    heating curve's) has the head of its own formatter (tip_head()). None moves with a transition (see grid_boxes()),
    and none narrows while the pointer stays on its chart (tip_widths()). In place."""
    def fix(chart_):
        slots = chart_.get("slots", {})
        for one in slots.get("series", []):
            if one["component"] == "oh-state-series":
                tip = one["config"].setdefault("tooltip", {})
                if tip.get("show") is not False and "formatter" not in tip:
                    tip["formatter"] = state_tooltip()
        if not slots.get("tooltip"):
            return
        cfg = slots["tooltip"][0]["config"]
        texts, bands, by_series = cfg.pop("texts", None), cfg.pop("bands", False), cfg.pop("bySeries", False)
        above = cfg.pop("above", None)
        if "position" in cfg:
            return
        if cfg.get("trigger") == "axis" and slots.get("grid") and "formatter" not in cfg:
            grid_boxes(chart_, texts, bands, cfg.get("valueFormatter"), by_series, above)
            return
        if slots.get("calendar") and "formatter" not in cfg:
            # MainUI switches its smart formatter on for a calendar series, as for an aggregate one, over any formatter
            cfg.update(smartFormatter=False, formatter=calendar_tooltip())
        cfg.update(transitionDuration=0, borderColor=TIP_BORDER, position=tip_position())

    def walk(v):
        if isinstance(v, dict):
            if v.get("component") == "oh-chart":
                fix(v)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(tree)
    return tree


def on_off_series(name, item, color, on="An", off="Aus"):
    """A switch's state for a stacked chart's tooltip, by a numeric item above 0 while it is on: an invisible series on
    a hidden axis of its own; stacked_chart() names it by on and off in its tooltip (MainUI turns a switch's ON into
    NaN in a time series)."""
    one = time_series(name, item, symbol="none", lineStyle={"opacity": 0}, itemStyle={"color": color})
    one["config"]["tooltipText"] = f"(v > 0 ? '{on}' : '{off}')"
    one["config"]["ownAxis"] = True
    return one


def state_text_series(name, item, color, labels):
    """A state's words for a stacked chart's tooltip, from a numeric mirror of it (labels: value, word): an invisible
    series on a hidden axis of its own, beside the band that draws it."""
    one = time_series(name, item, symbol="none", lineStyle={"opacity": 0}, itemStyle={"color": color})
    one["config"]["ownAxis"] = True
    return text_values(one, labels)


def text_values(one, labels):
    """A series whose whole values stand for words (labels: value, word), named by them in a stacked chart's
    tooltip."""
    one["config"]["tooltipText"] = "(" + " : ".join(f"v === {v} ? '{t}'" for v, t in labels) + " : v)"
    return one


def stacked_chart(panels, height, visual_map=None, gap=STACK_GAP, band_gap=BAND_GAP, **cfg):
    """panels: (title, series, value axis[, weight]); the grids share the height by weight, the time labels stand
    under the last. The value axis may be a list of two, the second on the right, for two values that overlap in one
    grid; a series picks its axis by its yAxisIndex, 0 or 1. A title is a string or (name, colour) pairs, for two values that belong together. Every series
    gets a time axis of its own, the second of a grid hidden: ECharts' axis tooltip lists, per axis, only the series
    whose reading lies nearest to the time pointed at, so two values persisted at different moments would hide each
    other. gap: above a plot, for its title and its axis' name; less where the axes have no name (the item popup's
    phases); band_gap: above a state band, for its title."""
    weights = [pnl[3] if len(pnl) > 3 else 1 for pnl in panels]
    # a weight may be a fixed height ("16px", a state band); the others share what is left
    fixed = sum(float(w[:-2]) for w in weights if isinstance(w, str))
    is_band = [any(one["component"] == "oh-state-series" for one in pn[1]) for pn in panels]
    # above a band only its title, above a plot its title and its axis' name
    gaps = sum(band_gap if b else gap for b in is_band[1:])
    unit = ((height - STACK_TOP - STACK_BOTTOM - gaps - fixed)
            / (sum(w for w in weights if not isinstance(w, str)) or 1))
    grids, xs, ys, series, titles, top, texts, above, bands = [], [], [], [], [], STACK_TOP, {}, {}, False
    gap_before = gap
    for i, (pnl, w) in enumerate(zip(panels, weights)):
        title, ser, axis = pnl[:3]
        h = float(w[:-2]) if isinstance(w, str) else unit * w
        band = any(one["component"] == "oh-state-series" for one in ser)
        grids.append(comp("oh-chart-grid", {"top": round(top), "height": round(h), "left": "50",
                                             "right": "50" if any(isinstance(pn[2], list) for pn in panels) else "20",
                                             # a state band's track
                                             **({"show": True, "backgroundColor": BAND_TRACK, "borderWidth": 0}
                                                if band else {})}))
        y_of = []
        for k, ax in enumerate(axis if isinstance(axis, list) else [axis]):
            ax = copy.deepcopy(ax)
            ax["config"]["gridIndex"] = i
            if k:
                ax["config"].update(position="right", nameTextStyle=RIGHT_AXIS_NAME,
                                    splitLine={"show": False})
            ys.append(ax)
            y_of.append(len(ys) - 1)
        for j, one in enumerate(ser):
            # the pointer stands where the mouse is, one line through every grid, without a label of its own
            xs.append(comp("oh-time-axis", {"gridIndex": i, "axisPointer": {"snap": False, "label": {"show": False}},
                                            # a band without its axis line and ticks, its track is enough
                                            **({"axisLine": {"show": False}, "axisTick": {"show": False}}
                                               if band and i < len(panels) - 1 else {}),
                                            **({"show": False} if j else {} if i == len(panels) - 1
                                               else {"axisLabel": {"show": False}})}))
            one = copy.deepcopy(one)
            y = y_of[min(int(one["config"].get("yAxisIndex", 0) or 0), len(y_of) - 1)]
            if "tooltipText" in one["config"]:
                texts[one["config"]["name"]] = one["config"].pop("tooltipText")
            if "tooltipAbove" in one["config"]:
                above[one["config"]["name"]] = one["config"].pop("tooltipAbove")
            if one["config"].pop("ownAxis", False):  # on a hidden value axis, so it leaves the grid's own axis alone
                ys.append(comp("oh-value-axis", {"gridIndex": i, "show": False}))
                y = len(ys) - 1
            if one["component"] == "oh-state-series" and one["config"].get("tooltip", {}).get("show") is not False:
                bands = True
            one["config"].update(xAxisIndex=len(xs) - 1, yAxisIndex=y, gridIndex=i)
            series.append(one)
        titles.append(stack_title(title, 15 if i == 0 else round(top - gap_before + min(8, gap_before - 20))))
        gap_before = band_gap if i + 1 < len(panels) and is_band[i + 1] else gap
        top += h + gap_before
    slots = {"visualMap": visual_map} if visual_map else {}
    # the words stay on the tooltip for tooltips_designed(), which gives it its boxes once the grids stand where they
    # stay (a filled card's chart moves its grid's bottom)
    words = {**({"texts": texts} if texts else {}), **({"above": above} if above else {})}
    return chart({"period": "D", "periodVisible": True, "height": f"{height}px",
                  "options": {"axisPointer": {"link": [{"xAxisIndex": "all"}]}}, **cfg},
                 grid=grids, xAxis=xs, yAxis=ys, series=series, title=titles,
                 tooltip=tooltip(trigger="axis", smartFormatter=True, **words, **({"bands": True} if bands else {})),
                 **slots)


def fill_stacked(chart_, min_height):
    """A stacked chart of one grid that fills a filled card: its grid reaches down to the chart's bottom instead of
    standing at a fixed height, and the chart takes the card's height, at least min_height (as high as the card
    beside it, user 2026-10-05)."""
    chart_["config"]["height"] = "100%"
    cfg = chart_["slots"]["grid"][0]["config"]
    cfg.pop("height", None)
    cfg["bottom"] = STACK_BOTTOM
    return fill_chart(chart_, min_height)


def own_time_axes(tree):
    """Every series of a chart over time on a time axis of its own, the extra ones hidden, their pointers linked and
    standing where the mouse is, so the tooltip lists every value at the time pointed at (user, 2026-10-04): ECharts'
    axis tooltip lists per axis only the series whose reading lies nearest, so values persisted at different moments
    would hide each other. Series without a tooltip (a chart's invisible floor) stay where they are. In place."""
    def fix(chart_):
        slots = chart_.get("slots", {})
        xs = slots.get("xAxis", [])
        if not xs or any(a.get("component") != "oh-time-axis" for a in xs):
            return
        used, changed = set(), False
        for one in slots.get("series", []):
            cfg = one.get("config", {})
            if cfg.get("tooltip", {}).get("show") is False:
                continue
            index = cfg.get("xAxisIndex", 0)
            if index in used:
                extra = copy.deepcopy(xs[index])
                extra["config"]["show"] = False
                xs.append(extra)
                cfg["xAxisIndex"] = len(xs) - 1
                changed = True
            used.add(index)
        if changed:
            for a in xs:
                a["config"]["axisPointer"] = {"snap": False, "label": {"show": False}}
            chart_["config"].setdefault("options", {}).setdefault("axisPointer", {"link": [{"xAxisIndex": "all"}]})

    def walk(v):
        if isinstance(v, dict):
            if v.get("component") == "oh-chart":
                fix(v)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(tree)
    return tree


def scaled(factor, unit):
    """Axis labels and tooltip values of a series persisted in a larger unit, multiplied into the unit shown."""
    fmt = f"=(v) => Math.round(v * {factor}).toLocaleString('de-AT')"
    return {"axisLabel": {"formatter": fmt}}, tooltip(trigger="axis", valueFormatter=fmt + f" + ' {unit}'")


def month_bars(name, item, color, unit="kWh", factor=None):
    """The daily totals of a day counter over the current month; the arrows page through months."""
    axis, tip = scaled(factor, unit) if factor else ({}, tooltip(trigger="axis", smartFormatter=True))
    return chart({"chartType": "month", "periodVisible": True, "height": "260px"},
                 grid=[comp("oh-chart-grid", {"top": "40", "bottom": "35", "left": "45", "right": "20"})],
                 xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "month", "name": "Tag", "nameGap": 12,
                                                  "axisTick": {"show": False}})],
                 yAxis=[value_axis(unit, **axis)],
                 series=[comp("oh-aggregate-series", {"name": name, "gridIndex": 0, "xAxisIndex": 0, "yAxisIndex": 0,
                                                      "type": "bar", "item": item, "aggregationFunction": "last",
                                                      "dimension1": "date",
                                                      "itemStyle": {"color": color, "borderRadius": [4, 4, 0, 0]}})],
                 tooltip=tip)


# A month chart ends 20 px before its right edge, as the stacked charts: its axis' name, Tag, is drawn past the grid's
# end and fits there (user, 2026-10-05: 45 px made the charts end too early)
def month_chart(series, unit, height="270px"):
    """Several day series over the current month with a legend; the arrows page through months."""
    return chart({"chartType": "month", "periodVisible": True, "height": height},
                 grid=[comp("oh-chart-grid", {"top": "40", "bottom": "60", "left": "45", "right": "20"})],
                 xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "month", "name": "Tag", "nameGap": 12,
                                                  "axisTick": {"show": False}})],
                 yAxis=[value_axis(unit)], series=series, legend=legend(),
                 tooltip=tooltip(trigger="axis", smartFormatter=True))


def plots_below_controls(tree):
    """The period buttons sit in the top right corner of a chart, 6 to 42 px from its top (PERIOD_MENU); with the
    plot starting below them they hide no data. A second axis names its unit at the plot's top right corner, 14 px
    above it, so with one the plot starts lower still. Returns a copy, as parts of a tree may be shared with the
    overview."""
    def lower(v):
        if isinstance(v, dict):
            if v.get("component") == "oh-chart" and v.get("config", {}).get("periodVisible") and \
                    len(v.get("slots", {}).get("grid", [])) == 1:  # stacked_chart() places its grids itself
                named = [a for a in v.get("slots", {}).get("yAxis", []) if a["config"].get("name")]
                for g in v.get("slots", {}).get("grid", []):
                    g["config"]["top"] = "80" if len(named) > 1 else "62"
            for x in v.values():
                lower(x)
        elif isinstance(v, list):
            for x in v:
                lower(x)
        return v
    return lower(copy.deepcopy(tree))


def water_rate_chart():
    """The water meter's flow over the day, stored in m³/min and shown in l/min."""
    axis, tip = scaled(1000, "l/min")
    rate = day_chart([area("Durchfluss", "water_meter_rate", "#1e88e5")], [value_axis("l/min", **axis)])
    rate["slots"]["tooltip"] = tip
    return rate


def pct(part, whole):
    return f"=({num(whole)} > 0 ? Math.round(100 * {num(part)} / {num(whole)}) : 0) + ' %'"


def sign_colors(series_index=0):
    """Colours a series (the first by default) by its sign: green below zero, red above. The pieces must be finite:
    with only open-ended ones ECharts has no colour stops for the line gradient and throws instead of drawing."""
    return [comp("oh-chart-visualmap", {"show": False, "type": "piecewise", "dimension": 1, "seriesIndex": series_index,
                                        "pieces": [{"min": -100000, "max": 0, "color": "#43a047"},
                                                   {"min": 0, "max": 100000, "color": "#e53935"}]})]


def controls_box(*rows, top=4):
    """Rows of controls in a card. top: with the room the first row has of its own above, what its content stands
    below the title's line is the 32 px it has at its sides (a switch row brings less than a section's head)."""
    return div(list(rows), **{"padding": f"{top}px{CONTROLS_PAD}"})


HOME_BLUE = "#1e88e5"


def split_now(title, parts):
    """Power split by where it comes from or goes to now, as the device pages' parts of a whole (user, 2026-10-06):
    one tile with the whole, a bar of the parts' shares and each part's power below; parts: (title, watts, colour,
    icon)."""
    whole = "(" + " + ".join(v for _, v, _, _ in parts) + ")"
    w_parts = [(t, f"({v})", c) for t, v, c, _ in parts]
    tile_ = vt_tile([vt_head(title), vt_value(f"={power_fmt(whole)}"),
                     split_bar(w_parts, whole), split_legend(w_parts, power_fmt)], wide=True)
    return [vt_grid([tile_])]


GRID_IN, GRID_OUT = f"Math.max(0, {num(GRID)})", f"Math.max(0, -{num(GRID)})"
BATT_OUT, BATT_IN = f"Math.max(0, {num(BATT)})", f"Math.max(0, -{num(BATT)})"
# PV's part of the house's power: what the grid's import and the battery's discharge leave, at most PV's power
PV_HOUSE = f"Math.max(0, Math.min({num(PV)}, {num(HOME)} - {GRID_IN} - {BATT_OUT}))"


def home_sources():
    """Where the house's power comes from now: from PV directly, from the battery and from the grid. The grid counts
    only while it imports, the battery only while it discharges; PV covers the rest, at most its own power."""
    return split_now("Woher der Strom jetzt kommt", [
        ("aus PV", PV_HOUSE, "#ffb300", "solar_power"), ("aus der Batterie", BATT_OUT, BATTERY_GREEN, "battery_full"),
        ("aus dem Netz", GRID_IN, "#e53935", "electric_meter")])


# where PV's power goes, in this order and never more than it is: into the house, into the battery while it charges,
# into the grid while it exports (an export beyond it comes from the battery)
PV_BATT = f"Math.max(0, Math.min({BATT_IN}, {num(PV)} - {PV_HOUSE}))"
PV_GRID = f"Math.max(0, Math.min({GRID_OUT}, {num(PV)} - {PV_HOUSE} - {PV_BATT}))"


def pv_destinations():
    """Where PV's power goes now: into the house, into the battery, into the grid."""
    return split_now("Wohin der PV-Strom jetzt geht", [
        ("ins Haus", PV_HOUSE, "#1e88e5", "home"), ("in den Akku", PV_BATT, BATTERY_GREEN, "battery_charging_full"),
        ("ins Netz", PV_GRID, "#78909c", "upload")])


def day_sums(series, stack, unit="kWh"):
    """The daily totals of the current month as stacked bars, the arrows paging through months; series: (name,
    item, colour)."""
    return chart({"chartType": "month", "periodVisible": True, "height": "260px"},
                 grid=[comp("oh-chart-grid", {"top": "40", "bottom": "60", "left": "45", "right": "20"})],
                 xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "month", "name": "Tag", "nameGap": 12,
                                                  "axisTick": {"show": False}})],
                 yAxis=[value_axis(unit)],
                 series=[daily(name, item, color, stack=stack,
                               **({"itemStyle": {"color": color, "borderRadius": [4, 4, 0, 0]}} if i == len(series) - 1
                                  else {}))
                         for i, (name, item, color) in enumerate(series)],
                 tooltip=tooltip(trigger="axis", smartFormatter=True), legend=legend())


def month_sums(series, unit="kWh", value_formatter=PV_MONTH_VALUE):
    """Sums per month of the daily total items over a year, the arrows paging through years; series: (name, item,
    colour, extra), bars unless extra says otherwise. Only the stored days count (DAY_ONLY): else January took in
    31 December and the running month today twice."""
    return chart({"chartType": "year", "periodVisible": True, "height": "260px"},
                 grid=[comp("oh-chart-grid", {"top": "40", "bottom": "60", "left": "45", "right": "12"})],
                 xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "values", "data": PV_MONTHS,
                                                  "name": " ", "axisTick": {"show": False},
                                                  "axisLabel": {"interval": 0, "fontSize": f"={NARROW} ? 10 : 12",
                                                                "formatter": f"=(v, i) => {PV_MONTHS_SHORT}[i]"}})],
                 yAxis=[comp("oh-value-axis", {"gridIndex": 0, "name": unit, "nameGap": 14, "nameTextStyle": AXIS_NAME,
                                               "axisLabel": {"formatter": "=(v) => v.toLocaleString('de-AT')"},
                                               "splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}})],
                 series=[comp("oh-aggregate-series", {"name": name, "gridIndex": 0, "xAxisIndex": 0, "yAxisIndex": 0,
                                                      "type": "bar", "item": item, "aggregationFunction": "sum",
                                                      "dimension1": "month", "itemStyle": {"color": color},
                                                      **DAY_ONLY, **extra})
                         for name, item, color, extra in series],
                 # MainUI's smart formatter, on unless switched off, would override valueFormatter
                 tooltip=tooltip(trigger="axis", smartFormatter=False, valueFormatter=value_formatter), legend=legend())


def year_sums(series, unit, value_formatter):
    """Sums per year of the daily total items over five calendar years, the arrows paging by five; series: (name,
    item, colour). MainUI's chartType fiveYears runs from the first of January four years back to the end of this one,
    its category axis years names them, and the aggregate series puts each year's sum at its place. Only the stored
    days count (DAY_ONLY), as in month_sums()."""
    return chart({"chartType": "fiveYears", "periodVisible": True, "height": "260px"},
                 grid=[comp("oh-chart-grid", {"top": "40", "bottom": "40", "left": "55", "right": "12"})],
                 xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "years", "name": " ",
                                                  "axisTick": {"show": False}})],
                 yAxis=[comp("oh-value-axis", {"gridIndex": 0, "name": unit, "nameGap": 14, "nameTextStyle": AXIS_NAME,
                                               "axisLabel": {"formatter": "=(v) => v.toLocaleString('de-AT')"},
                                               "splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}})],
                 series=[comp("oh-aggregate-series", {"name": name, "gridIndex": 0, "xAxisIndex": 0, "yAxisIndex": 0,
                                                      "type": "bar", "item": item, "aggregationFunction": "sum",
                                                      "dimension1": "year", "barMaxWidth": 60,
                                                      "itemStyle": {"color": color, "borderRadius": [4, 4, 0, 0]},
                                                      **DAY_ONLY})
                         for name, item, color in series],
                 tooltip=tooltip(trigger="axis", smartFormatter=False, valueFormatter=value_formatter))


def home_sources_today():
    """Where today's consumption came from, as a donut: PV straight, the battery and the grid, which counts less the
    battery's charge from the grid (rule home_energy since 2026-10-19)."""
    pv, battery, grid = num("home_from_pv_day"), num("home_from_battery_day"), num("home_from_grid_day")
    return donut_tile("Verbrauch heute: woher", "home_ec_day",
                      [("aus PV", pv, SELF_C), ("aus dem Akku", battery, BATTERY_C), ("aus dem Netz", grid, IMPORT_C)],
                      f"{pv} + {battery} + {grid}", fixed(num("home_ec_day"), 1), "kWh")


def self_rings():
    """Self-sufficiency and self-consumption of the day as rings."""
    # on the strings' generation since 2026-10-19: self-consumption the generation less the export of the generation,
    # self-sufficiency the consumption not taken from the grid
    own, home, pv = num("photovoltaics_own_ec_day"), num("home_ec_day"), num("photovoltaics_generation_day")
    autark = f"Math.max(0, {home} - {num('huawei_inverter_power_meter_ec_day')})"
    share = lambda part, whole: f"({whole} > 0 ? 100 * {part} / {whole} : 0)"
    return (ring_tile("Autarkie heute", "home_ec_day", "#43a047", pct_expr=share(autark, home),
                      value_expr=f"=Math.round({share(autark, home)}) + ' %'", sub="des Verbrauchs nicht aus dem Netz"),
            ring_tile("Eigenverbrauch heute", "photovoltaics_own_ec_day", "#43a047", pct_expr=share(own, pv),
                      value_expr=f"=Math.round({share(own, pv)}) + ' %'", sub="des PV-Ertrags selbst genutzt"))


def home_icon():
    """The house's icon at the head of its popups: its node from the energy flow with its ring as the pie of its
    power (user, 2026-10-05), pulsing while it draws power, as in the energy flow."""
    return device_icon([*house_pie((0, 0)), flow_node("home", (0, 0), num(HOME))], HOME_BLUE)


def house_two_days():
    """The house's kWh so far today and yesterday's course as two lines over the day, the gap between them now in
    words above them, and under them which consumers it comes from; their kWh stand in the ranking on the same page
    (user, 2026-12-22: "Mehr oder weniger als sonst?"; three bars and a pill before, which did not show whether the
    gap grows)."""
    item, today_c = "home_ec_day", "#42a5f5"
    track_history(item, c=True)
    now, then, whole = num(item), f"Number({vt_hv(item, 'y')})", f"Number({vt_hv(item, 'd')})"
    known, d = vt_has(vt_hv(item, "y")), f"({num(item)} - Number({vt_hv(item, 'y')}))"
    grey = f"={NEUTRAL_LINE}"
    start = lambda back: f"dayjs().startOf('day').valueOf() - {86400000 * back}"

    def but_first_minutes(series, back, color):
        """The counter jumps to 2 to 4 kWh and back within the first half minute of a day, as its parts are reset one
        after the other: the line shows from 00:10 on, two pixels on a phone, more than half its own width (the
        colours are the map's, a colour in the line's style would win over it)."""
        return comp("oh-chart-visualmap", {
            "show": False, "type": "piecewise", "dimension": 0, "seriesIndex": series,
            "pieces": [{"min": f"={start(back)}", "max": f"={start(back)} + 600000", "color": "transparent"},
                       {"min": f"={start(back)} + 600000", "max": f"={start(back)} + 90000000", "color": color}]})

    # "heute" on the side of its line that yesterday's leaves free, moved inwards at the day's ends
    good = "=" + cls_color(f"({d} > 0 ? 'warn' : 'good')")
    dot_ = {"silent": True, "symbol": "circle", "symbolSize": 10, "itemStyle": {"color": today_c}, "data": [
        {"xAxis": "=dayjs().valueOf()", "yAxis": f"={now}",
         "label": {"show": True, "fontSize": 13, "fontWeight": 700, "color": today_c, "formatter": "heute",
                   "distance": 6, "position": f"={d} > 0 ? 'top' : 'bottom'",
                   "offset": "=[dayjs().hour() < 3 ? 22 : dayjs().hour() > 20 ? -22 : 0, 0]"}}]}
    gap = {"silent": True, "symbol": ["none", "none"], "label": {"show": False},
           "lineStyle": {"color": good, "type": "solid", "width": 2},
           "data": [[{"coord": ["=dayjs().valueOf()", f"={now}"]},
                     {"coord": ["=dayjs().valueOf()", f"={known} ? {then} : {now}"]}]]}
    end = {"silent": True, "symbol": "circle", "symbolSize": 0.01, "data": [
        {"xAxis": f"={start(0)} - 60000", "yAxis": f"={vt_has(vt_hv(item, 'd'))} ? {whole} : 0",
         "label": {"show": True, "fontSize": 13, "position": "left", "distance": 0, "offset": [0, -10], "color": grey,
                   "formatter": f"={vt_has(vt_hv(item, 'd'))} ? 'gestern ' + {fixed(whole, 1)} : ''"}}]}
    lines = [time_series("heute", item, symbol="none", noBoundary=True, z=3, itemStyle={"color": today_c},
                         lineStyle={"width": 3}, markPoint=dot_, markLine=gap),
             # on a time axis of its own: MainUI sets a calendar day's axis to the day of its readings
             time_series("gestern", item, symbol="none", noBoundary=True, offsetAmount=1, offsetUnit="day",
                         xAxisIndex=1, itemStyle={"color": grey}, markPoint=end,
                         lineStyle={"width": 2, "type": [5, 4]})]
    every_six = [f"={start(0)} + {3600000 * h}" for h in (0, 6, 12, 18, 24)]
    hours = {"axisLabel": {"formatter": "{HH}:{mm}", "alignMinLabel": "left", "alignMaxLabel": "right",
                           "customValues": every_six},
             "axisTick": {"customValues": every_six}, "axisPointer": {"snap": False, "label": {"show": False}}}
    # both at the time pointed at; past the present yesterday's alone
    row = TIP_ROW.format(value="Number(p.value[1]).toLocaleString('de-AT', {minimumFractionDigits: 1, "
                               "maximumFractionDigits: 1}) + ' kWh'")
    tip = (f"=(ps) => ((t, y) => {tip_head("dayjs((y || t).value[0]).format('HH:mm')")} + [t, y].filter((p) => p && "
           "(p === y || !y || Math.abs(t.value[0] - 86400000 - y.value[0]) < 1800000))"
           f".map((p) => {row}).join(''))(ps.filter((p) => p.seriesIndex === 0)[0], "
           "ps.filter((p) => p.seriesIndex === 1)[0])")
    chart_ = chart({"chartType": "day", "height": "170px"},
                   grid=[comp("oh-chart-grid", {"top": "24", "bottom": "24", "left": "2", "right": "6"})],
                   xAxis=[comp("oh-time-axis", {"gridIndex": 0, **hours}),
                          comp("oh-time-axis", {"gridIndex": 0, "show": False, "axisPointer": hours["axisPointer"]})],
                   yAxis=[comp("oh-value-axis", {"gridIndex": 0, "show": False, "min": 0})], series=lines,
                   visualMap=[but_first_minutes(0, 0, today_c), but_first_minutes(1, 1, grey)],
                   tooltip=tooltip(trigger="axis", smartFormatter=False, formatter=tip))
    says = (f"={known} ? 'bis jetzt, ' + (Math.abs({d}) < 0.05 ? 'so viel wie gestern um diese Zeit' : "
            f"{fixed(f'Math.abs({d})', 1)} + ({d} > 0 ? ' kWh mehr als gestern um diese Zeit' : "
            f"' kWh weniger als gestern um diese Zeit')) : ''")
    head = div([div([label(f"={disp(item)}", **HERO), label(says, **{"opacity": "0.7"})],
                    **{"display": "flex", "flex-wrap": "wrap", "align-items": "baseline", "column-gap": "8px"}),
                link_over(item, title="Verbrauch heute", color=HOME_BLUE)], **{"position": "relative"})
    # the two consumers that moved the most the way the house did
    names = [("nicht Gemessenes" if its is None else n, *consumer_diff(its))
             for (n, _, _), its in zip(values, value_items)]
    moved = ("[" + ", ".join(f"[{js_str(n)}, {k} ? {x} : 0]" for n, k, x in names) + "]"
             f".filter((x) => (x[1] > 0) === ({d} > 0) && Math.abs(x[1]) >= {CHANGE_LEAST})"
             ".sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 2).map((x) => x[0])")
    foot = [label(f"=((m) => m.length > 0 ? 'Vor allem ' + m.join(' und ') : '')({moved})",
                  f"={known} && Math.abs({d}) >= {CHANGE_LEAST}"),
            label(f"='Ø 7 Tage: ' + {fixed(f'Number({vt_hv(item, 'e')})', 1)} + ' kWh pro Tag'",
                  f"={vt_has(vt_hv(item, 'e'))}")]
    line_ = {"display": "flex", "flex-wrap": "wrap", "justify-content": "space-between", "gap": "2px 16px"}
    return div([head, chart_, div(foot, **line_, **{"font-size": "13px", "opacity": "0.7"})],
               **{"padding": "4px 16px 16px"})


def run_band(title, item, color):
    """When a machine ran, as a slim band, a panel of stacked_chart(): the periods in which its power stood above
    APPL_ON; its watts reach the tooltip by an invisible series beside it (band_panel()), while it runs: a box for
    each that stood still covered the bands.
    The seconds between two moves of a drum split a programme into many bars, far below a pixel each on a day's
    axis."""
    # a zero-width space as the state of a run: MainUI writes every bar's state into it
    return (title,
            [comp("oh-state-series", {"name": title, "item": item, "yValue": 0, "yHeight": 1,
                                      "mapState": f"=(s) => Number.parseFloat(s) > {APPL_ON} ? '\u200b' : 'UNDEF'",
                                      "stateColor": {"\u200b": color}, "tooltip": {"show": False}}),
             time_series(title, item, symbol="none", lineStyle={"opacity": 0}, itemStyle={"color": color}, ownAxis=True,
                         tooltipAbove=APPL_ON, markLine=now_mark())],
            comp("oh-category-axis", {"categoryType": "values", "data": [title], "show": False}), BAND_H)


def run_area(name, item, color, **extra):
    """A power item's runs as a filled area without a line, which would run along zero while it stands still: as wide
    as each run, as high as what it draws. Its tooltip only while it runs, as run_band()'s."""
    return time_series(name, item, symbol="none", sampling="lttb", lineStyle={"width": 0}, itemStyle={"color": color},
                       areaStyle={"color": color, "opacity": 0.85}, tooltipAbove=APPL_ON, **extra)


# what is left of today, in days: how far a day's chart that reaches to midnight looks ahead; 2 s short, as MainUI adds
# it to a present some milliseconds later, and a day that begins after midnight misses the price of its first hour
REST_OF_DAY = "=(dayjs().startOf('day').add(1, 'day').valueOf() - 2000 - dayjs().valueOf()) / 86400000"


def house_day(height):
    """The day on one time axis, from midnight to midnight: the price, the house's power over PV's with its forecast,
    the grid, the battery, what the heat pump drew for the rooms and for hot water, and when the appliances ran; right
    of the present the price and PV's forecast (user, 2026-12-22: "Ein Tag auf einer Zeitachse"; the four powers of the
    last 24 hours alone before).
    The heat pump by its power as well (user, 2026-12-22): as a band above 10 W it seemed to run through nights in
    which only its water pump did, at 30 to 50 W; the compressor draws 200 W and more."""
    peak = lambda text, color: {
        "data": [{"type": "max", "name": "max"}], "symbol": "circle", "symbolSize": 8, "silent": True,
        "itemStyle": {"color": color}, "label": {"show": True, "position": "top", "distance": 5, "fontSize": 12,
                                                 "fontWeight": 700, "color": color, "formatter": f"=(p) => {text}"}}
    # of the hot water only: the heating's peak is its start right after it, and the two labels ran into each other; a
    # day without hot water has none
    dhw_peak = peak(f"p.value > {APPL_ON} ? {power_fmt('Number(p.value)')} : ''", DHW_C)
    dhw_peak["symbolSize"] = f"=(v) => v > {APPL_ON} ? 8 : 0"
    price_c = "#fb8c00"
    power = [
        ("Strompreis",
         [time_series("Strompreis", PRICE, step="end", symbol="none", lineStyle={"width": 2, "color": price_c},
                      itemStyle={"color": price_c}, markLine=now_mark(),
                      markPoint=peak(f"{fixed('100 * p.value', 1)} + ' ct'", price_c)),
          # an hour later, with the first price of the next day, which draws the day's last hour
          time_series("Strompreis", PRICE, step="end", symbol="none", lineStyle={"width": 2, "color": price_c},
                      itemStyle={"color": price_c}, offsetAmount=-1, offsetUnit="hour", silent=True,
                      tooltip={"show": False})],
         # room over the highest price for its label, which else touches the period buttons
         value_axis("ct/kWh", axisLabel=CT_LABELS, scale=True, splitNumber=3, boundaryGap=[0, "18%"]), 0.8),
        ([("Haus", HOME_BLUE), ("PV", PV_AMBER), ("Prognose gestrichelt", PV_AMBER)],
         [area("Haus", HOME, HOME_BLUE, markLine=now_mark(), markPoint=peak(power_fmt("Number(p.value)"), HOME_BLUE)),
          area("PV", PV, PV_AMBER), line("PV-Prognose", "pv_forecast_power", PV_AMBER, dashed=True)],
         value_axis("W"), 1.5),
        # coloured by its sign as on its page
        ("Netz", [time_series("Netz", GRID, symbol="none", sampling="lttb", lineStyle={"width": 1.5},
                              areaStyle={"opacity": 0.25}, markLine=now_mark())], value_axis("W")),
        # negative while it charges
        ("Batterie", [area("Batterie", BATT, BATTERY_GREEN, markLine=now_mark())], value_axis("W")),
        ([("Wärmepumpe: Heizung", HP_ORANGE), ("Warmwasser", DHW_C)],
         [run_area("Heizung", "espaltherma_electrical_power_space", HP_ORANGE, markLine=now_mark()),
          run_area("Warmwasser", "espaltherma_electrical_power_dhw", DHW_C, markPoint=dhw_peak)],
         value_axis("W", splitNumber=3))]
    grid_index = sum(len(p[1]) for p in power[:2])
    bands = [run_band(GEN_DE[t], p + "_power", c) for p, t, c in FLOW_APPLIANCES]
    return stacked_chart(power + bands, height, visual_map=sign_colors(grid_index), band_gap=24, future=REST_OF_DAY)


# so high that the day against yesterday over it ends with Jetzt over Heute over the day's consumers beside them in the
# popup at its full width of 1240 px (measured in the browser)
HOME_DAY_H = 1085


def home_blocks():
    """The house, which has no device page: where its power comes from now, the day on one time axis (house_day()),
    the day's balance with today against yesterday (house_two_days()), the consumers of the day (the overview's
    card), and its energy per day and per month."""
    pv_share = f"Math.round(100 * Math.max(0, Math.min({num(PV)}, {num(HOME)} - Math.max(0, {num(GRID)}) - " \
               f"Math.max(0, {num(BATT)}))) / Math.max(1, {num(HOME)}))"
    now = [hero("material:home", HOME_BLUE, "Hausverbrauch", f"={kw(HOME)}",
                [chip(f"='jetzt ' + {pv_share} + ' % aus PV'", "#ffb300")], picture=home_icon()),
           *home_sources()]
    # the day's values in the device pages' forms (user, 2026-10-06)
    # wide, as the tile that stood beside it is a card of its own now
    pv = compare_tile("PV-Ertrag", "photovoltaics_generation_day", "#ffb300", better="more")
    pv["config"]["style"] = {**pv["config"]["style"], **VT_WIDE}
    today = vt_grid([pv, home_sources_today(), self_rings()[0], self_rings()[1],
                     grid_day("huawei_inverter_power_meter_ec_day", "huawei_inverter_power_meter_ep_day")(
                         {"title": "", "item": "huawei_inverter_power_meter_ec_day"})[0],
                     battery_day("Akku heute", "huawei_inverter_energy_storage_day_charge",
                                 "huawei_inverter_energy_storage_day_discharge")])
    props = overview_widget_props()
    months = month_sums([("From PV", "energy_daily_house_pv", SELF_C, {"stack": "home"}),
                         ("From Battery", "energy_daily_house_battery", BATTERY_C, {"stack": "home"}),
                         ("From Grid", "energy_daily_house_grid", IMPORT_C,
                          {"stack": "home", "itemStyle": {"color": IMPORT_C, "borderRadius": [4, 4, 0, 0]}}),
                         ("PV Production", "energy_daily_pv_generation", PV_AMBER,
                          {"type": "line", "symbol": "circle", "symbolSize": 7, "lineStyle": {"width": 2.5, "color": PV_AMBER},
                           "z": 3})])
    # beside them the day against yesterday over its course; the ranking without the rows on where the power came from,
    # which Heute shows
    return [two(widget_stack(card("Jetzt", now), card("Heute", [today]),
                             widget_ref("consumption-card", **props["consumption-card"], selfRow=False)),
                widget_stack(card("Verbrauch heute und gestern", [house_two_days()]),
                             card("Tagesverlauf", [house_day(HOME_DAY_H)]))),
            block(row(col([widget_ref("energy-days-card", **props["energy-days-card"])]),
                      col([card("Energie pro Monat", [months])])))]


def appliances_blocks():
    """The household appliances together, which have no device page: their tiles, each opening its machine's page,
    the power now, the day's energy and its share of the house's, energy per day, each one's power over the day and
    the meters."""
    powers = [num(p + "_power") for p, _, _ in FLOW_APPLIANCES]
    running = "[" + ", ".join(powers) + f"].filter((w) => w > {APPL_ON}).length"
    state = f"=((n) => n === 0 ? 'alle aus' : n === 1 ? '1 läuft' : n + ' laufen')({running})"
    total = power_fmt(APPL_POWER)
    home_share = f"({num('home_ec_day')} > 0 ? 100 * {APPL_DAY} / {num('home_ec_day')} : 0)"
    now = [hero("material:local_laundry_service", APPL_COLOR, "Leistung", f"={total}",
                [chip(state, f"=({running}) > 0 ? '#1e88e5' : '#9e9e9e'")],
                picture=node_icon("appliances", APPL_COLOR, flowing(APPL_POWER, APPL_ON), power=APPL_POWER)),
           # the power now by machine, as the device pages' parts of a whole, and their share of the house's
           # consumption today, which fills the card as high as the machines' tiles beside it (user, 2026-10-06)
           vt_grid([vt_tile([vt_head("Leistung jetzt nach Gerät"),
                             split_bar([(GEN_DE[t], num(p + "_power"), c) for p, t, c in FLOW_APPLIANCES], APPL_POWER),
                             split_legend([(GEN_DE[t], num(p + "_power"), c) for p, t, c in FLOW_APPLIANCES], power_fmt)],
                            wide=True),
                    ring_tile("Anteil am Hausverbrauch heute", "home_ec_day", HOME_BLUE, pct_expr=home_share,
                              value_expr=f"=({home_share} < 10 ? {fixed(home_share, 1)} : Math.round({home_share})) + ' %'",
                              sub=f"='Geräte ' + {fixed(APPL_DAY, 1)} + ' kWh'")])]
    # one grid per machine: the four plugs are persisted at different moments, so one grid's axis tooltip would mix
    # their times (user, 2026-10-04); each with an invisible point at 100 W, so standby noise does not fill its axis
    floor = comp("oh-data-series", {"name": "", "type": "line", "data": [["=dayjs().valueOf()", 100]], "symbol": "none",
                                     "silent": True, "tooltip": {"show": False}})
    power = stacked_chart([(GEN_DE[title], [area(GEN_DE[title], p + "_power", color), floor], value_axis("W"))
                           for p, title, color in FLOW_APPLIANCES], 520)  # as high as Heute beside it
    # the day by machine as a donut, each machine against yesterday (user, 2026-10-06: the device pages' forms)
    parts = [(GEN_DE[title], num(p + "_energy_today"), color) for p, title, color in FLOW_APPLIANCES]
    today = vt_grid([donut_tile("Heute nach Gerät", None, parts, APPL_DAY, fixed(APPL_DAY, 1), "kWh"),
                     *[compare_tile(GEN_DE[title], p + "_energy_today", color) for p, title, color in FLOW_APPLIANCES]])
    days = chart({"chartType": "month", "periodVisible": True, "height": "260px"},
                 grid=[comp("oh-chart-grid", {"top": "40", "bottom": "60", "left": "45", "right": "20"})],
                 xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "month", "name": "Tag", "nameGap": 12,
                                                  "axisTick": {"show": False}})],
                 yAxis=[value_axis("kWh")],
                 series=[daily(title, p + "_energy_today", color, stack="appliances")
                         for p, title, color in FLOW_APPLIANCES],
                 tooltip=tooltip(trigger="axis", smartFormatter=True), legend=legend())
    meters = vt_grid([counter_tile(GEN_DE[title], p + "_energy_total", 5, 1, "kWh") for p, title, _ in FLOW_APPLIANCES])
    return [two(card("Geräte", copy.deepcopy(appliances)), card("Jetzt", now)),
            two(card("Leistung heute", [power]), card("Heute", [today])),
            two(card("Energie pro Tag", [days]), card("Zählerstände", [meters]))]


# the energy flow's own popups, for the two nodes without a device page, laid out like the device pages and opened as
# wide as they are: uid: (label, builder of the blocks)
def self_consumption_blocks():
    """Self-consumption, the share of the strings' generation the house uses itself, in the battery included: where
    PV's power goes now, today's generation and its parts, and per day and per month what was used and what was fed
    in (on the generation since 2026-10-19, as the inverter's yield counts the battery's discharge)."""
    now = [hero("material:solar_power", "#ffb300", "PV-Leistung", f"={kw(PV)}",
                [chip(f"={num(PV)} > 10 ? 'jetzt ' + Math.round(100 * ({PV_HOUSE} + {PV_BATT}) / {num(PV)}) + "
                      f"' % selbst genutzt' : 'PV ruht'", f"={num(PV)} > 10 ? '#43a047' : '#9e9e9e'")],
                picture=node_icon("pv", "#ffb300", flowing(num(PV), 10), power=num(PV))),
           *pv_destinations()]
    today = vt_grid([self_rings()[1], compare_tile("PV-Ertrag", "photovoltaics_generation_day", "#ffb300", better="more"),
                     own_use("", "photovoltaics_own_ec_day"),
                     vtile("Akku geladen", "huawei_inverter_energy_storage_day_charge")])
    split = [("Selbst genutzt", "energy_daily_self_use", SELF_C), ("Eingespeist", "energy_daily_grid_export", "#90a4ae")]
    months = month_sums([(n, i, c, {"stack": "pv"}) for n, i, c in split])
    return two_filled(now, today, day_sums(split, "pv"), months)


def self_sufficiency_blocks():
    """Self-sufficiency, the share of the house's consumption that PV covers, by way of the battery too: where the
    house's power comes from now, today's consumption and its sources, and per day and per month from PV straight,
    from the battery and from the grid (less the battery's grid charge; 2026-10-19)."""
    own = f"({PV_HOUSE} + {BATT_OUT})"
    now = [hero("material:home", HOME_BLUE, "Hausverbrauch", f"={kw(HOME)}",
                [chip(f"='jetzt ' + Math.round(100 * Math.min(1, {own} / Math.max(1, {num(HOME)}))) + "
                      f"' % aus eigenen Quellen'", "#43a047")], picture=home_icon()),
           *home_sources()]
    today = vt_grid([self_rings()[0], compare_tile("Verbrauch heute", "home_ec_day", HOME_BLUE, better="less"),
                     home_sources_today(), vtile("Akku entladen", "huawei_inverter_energy_storage_day_discharge")])
    split = [("From PV", "energy_daily_house_pv", SELF_C), ("From Battery", "energy_daily_house_battery", BATTERY_C),
             ("From Grid", "energy_daily_house_grid", IMPORT_C)]
    months = month_sums([(n, i, c, {"stack": "home"}) for n, i, c in split])
    return two_filled(now, today, day_sums(split, "home"), months)


def two_filled(now, today, days, months):
    """Jetzt over the days beside Heute over the months, the days' chart taking the height Jetzt leaves beside the
    taller Heute, so no card stands with empty space (user, 2026-10-06)."""
    days["config"]["height"] = "100%"
    return [two(stack(card("Jetzt", now), card("Pro Tag", [fill_chart(days, "260px")], fill=True)),
                stack(card("Heute", [today]), card("Pro Monat", [months])))]


FLOW_POPUPS = {"flow_home": ("Home", home_blocks), "flow_appliances": ("Appliances", appliances_blocks),
               "flow_self_consumption": ("Self-consumption", self_consumption_blocks),
               "flow_self_sufficiency": ("Self-sufficiency", self_sufficiency_blocks)}


# ---------------------------------------------------------------- 10. device pages

def wide_grid(tiles):
    """Tiles on the device pages are a little wider than in the popups, so long values fit."""
    return tile_grid(tiles, "160px")


def dash(expr):
    """An empty string, as a String item holds while its device sleeps, shown as a dash like NULL."""
    return f"({expr} || '–')"


def kwc(item):
    return "=" + kw(item)


def kw_signed(item):
    return "=" + power_fmt(num(item))


POPUP_COLOR = "#5c6bc0"  # the course in an item popup, where the tile has no colour of its own
POPUP_COLOR2 = "#78909c"  # a second item's, where the tile gives it none
# the phases in the popups of the phase tiles (2026-10-10), L1 to L3 in every one of them: the first three slots of
# the dataviz reference palette in its dark-mode steps, which pass its all-pairs checks (colour vision deficiency,
# normal vision, contrast) against both themes' cards; the neutral conductor, the item popup's fourth item without a
# colour of its own, dashed in a grey of each theme that passes them beside the phases
PHASE_COLORS = ["#3987e5", "#d95926", "#199e70"]
NEUTRAL_LINE = "(themeOptions.dark === 'dark' ? '#a8a8a8' : '#5a5a5a')"


def item_modal(item, title, color=None, second=None, extra=None):
    """The props of the item popup for one item: what it shows depends on the item's type and state options. second:
    a tile of two values, {item2, name, name2, color, color2}, the popup then shows both; of up to four, with item3,
    name3, color3, item4, name4, color4 (phases_popup()), and abs or scale for how their chart draws them."""
    kind, states = item_kind(item)
    props = {"item": item, "title": title, "color": color or POPUP_COLOR, "kind": kind}
    if states:
        props["states"] = states
    if item in COP_BASE:
        # a day's COP stands at 0 from midnight until the heat pump's first run of the day: no COP yet, not one of 0;
        # its course is the calendar day's, as it starts again at midnight (user, 2026-10-15: "Tagesverlauf"); its
        # value large inside a ring filled as its tile's, as the household appliances' popups show their machines
        # (user, 2026-10-17: "einheitlich"), beside it the heat and electricity it is the ratio of and yesterday's
        # whole day (user, 2026-10-17: "rechts daneben bisschen sinnvolle Informationen")
        track_history(item, c=True)
        props.update({"positive": True, "today": True, "ring": COP_FULL, "caption": "heute",
                      "fact1": COP_HEAT[item], "factName1": "Wärme", "fact2": COP_BASE[item], "factName2": "Strom",
                      "history": TILE_HISTORY})
    if second:
        props.update({"item2": second["item2"], "name": second["name"], "name2": second["name2"],
                      "color": second.get("color") or color or POPUP_COLOR,
                      "color2": second.get("color2") or POPUP_COLOR2})
        for k in ("dashed2", "curve", "item3", "name3", "color3", "item4", "name4", "color4", "dashed4", "stacked",
                  "abs", "scale"):
            if second.get(k):
                props[k] = second[k]
    if extra:
        props.update(extra)
    return {"action": "popup", "actionModal": "widget:item-popup", "actionModalConfig": props}


def phases_popup(items_, names, colors=None, neutral=None, abs_=False, scale=False):
    """The item popup of a tile of several phases or strings (vt_tile()'s second; user, 2026-10-10: the popups showed
    the first phase alone): every value beside the others under its name, their courses one under the other on one
    time axis and one scale (stacked; user, 2026-10-10: in one plot they were a blot of colour), in the phases'
    colours or the tile's own; the neutral conductor as a fourth, dashed in grey. abs_ draws amounts (a line's load,
    whatever the direction its meter signs), scale an axis fitted to the values (voltages)."""
    colors = colors or PHASE_COLORS
    its, nms = list(items_) + ([neutral] if neutral else []), list(names) + (["N"] if neutral else [])
    assert 2 <= len(its) <= 4 and (not neutral or len(its) == 4), its
    props = {"name": nms[0], "color": colors[0], "item2": its[1], "name2": nms[1], "color2": colors[1],
             "stacked": True}
    for k in range(2, len(its)):
        props.update({f"item{k + 1}": its[k], f"name{k + 1}": nms[k]})
        if k < len(colors) and not (neutral and k == 3):
            props[f"color{k + 1}"] = colors[k]
    if neutral:
        props["dashed4"] = True
    return {**props, **({"abs": True} if abs_ else {}), **({"scale": True} if scale else {})}


def link_over(item, action="popup", radius="12px", title="", color=None, second=None, popup=None):
    """Transparent link over a tile: a tap opens the item's popup (or the item's options); popup: more of its props."""
    cfg = {"action": action, "style": {"position": "absolute", "inset": "0", "display": "block", "border-radius": radius}}
    if action == "popup":
        cfg.update(item_modal(item, title, color, second, popup))
    else:
        cfg["actionItem"] = item
    return comp("oh-link", cfg)


def item_tap(item, action="popup"):
    """The props of a value tile for a tap on it: the item, and what its popup shows or the other action."""
    if action != "popup":
        return {"item": item, "action": action}
    kind, states = item_kind(item)
    # kind none: no popup (value_tile_widget()), the item stays for value_grid()'s renderers
    return {"item": item, "kind": kind, **({"states": states} if states else {})}


def vtile(title, item, value=None, color=None, visible=None, action="popup"):
    """A value tile that opens its item's popup when tapped."""
    t = value_tile(title, value or f"={dash(disp(item))}", visible, color)
    t["config"].update(item_tap(item, action))
    return t


def text_tile(title, item):
    """A tile for longer text, which wraps across the whole row instead of being cut."""
    t = value_tile(title, f"={dash(disp(item))}")
    t["config"].update({"wrap": True, **item_tap(item)})
    return t


def status_tile(title, item, color="#fb8c00"):
    """An on/off state as a pill, lit while on; opens the item's popup."""
    on = f"items.{item}.state === 'ON'"
    return div([label(title, **{"font-size": "13px", "flex": "1", "min-width": "0", "white-space": "nowrap",
                                "overflow": "hidden", "text-overflow": "ellipsis"}),
                chip(f"={on} ? 'An' : 'Aus'", f"={on} ? '{color}' : '#9e9e9e'"),
                *([link_over(item, title=title, color=color)] if item_kind(item)[0] != "none" else [])],
               **{"position": "relative", "display": "flex", "align-items": "center", "gap": "8px",
                  "padding": "8px 12px", "border-radius": "12px", "background": TILE_BG})


def status_grid(tiles):
    return div(tiles, **{"display": "grid", "grid-template-columns": "repeat(auto-fill, minmax(210px, 1fr))",
                         "gap": "8px", "padding": "4px 16px 16px"})


ICON_SIZE = 104  # a device's icon at the head of its page, as Waschmaschine 1's


def device_icon(drawing, color, active="false", share=None, least=0, visible=None):
    """A device's icon at the head of its page, large in a ring as Waschmaschine 1's (user, 2026-10-05: on every
    page), drawn as the energy flow draws its node: the drawing (around (0, 0)) inside the grey ring; while active (an
    expression) the ring pulses in the colour, strongly and swelling as a whole, or softly beside an arc that shows
    share (an expression of 0 to 1, shown above least) and pulses in step with it. Badges may reach out of the box."""
    parts = [track(0, 0), active_ring((0, 0), color, active, f"({share}) > {least}" if share else "false")]
    if share:
        parts.append(share_orbit((0, 0), share, color, least, active=active))
    box = ORBIT + RING_MAX / 2 + 1.75  # the ring's widest edge and a little room
    return svg("svg", [*parts, *drawing], visible=visible, viewBox=f"{-box:g} {-box:g} {2 * box:g} {2 * box:g}",
               width=ICON_SIZE, height=ICON_SIZE, style={"display": "block", "flex": "0 0 auto", "overflow": "visible"})


def node_icon(kind, color, active, share=None, badges=(), **node):
    """A device's icon with its node's drawing from the energy flow (node: power, soc, frequency, as flow_node takes),
    and the badges its node has there."""
    return device_icon([flow_node(kind, (0, 0), **node), *badges], color, active, share)


def glyph_parts(name, color):
    """A Material icon (its name, or an expression) on a node's tinted disc, for a device the energy flow does not
    draw."""
    return [ring(0, 0, color), glyph(0, 0, name, 30, color)]


def glyph_icon(icon, color, active="false"):
    return device_icon(glyph_parts(icon.replace("material:", ""), color), color, active)


def hero(icon, color, caption, value, extra=(), value_color=None, picture=None):
    """Head of a device card: its icon large in a ring (picture, by default the Material icon at rest), the main value
    large beside it, chips below."""
    return div([picture or glyph_icon(icon, color), hero_texts(caption, value, extra, value_color)],
               **{"display": "flex", "align-items": "center", "gap": "18px", "padding": "12px 16px 8px"})


def hero_texts(caption, value, extra=(), value_color=None, aside=None):
    """A device head's texts: the caption small, the main value large, chips and lines below; aside: a component at
    the right end of the main value's line, under it where the two do not fit beside each other."""
    big = {**HERO, "white-space": "nowrap"}
    if value_color:
        big["color"] = value_color
    main = label(value, **big)
    if aside is not None:
        main = div([main, aside], **{"display": "flex", "flex-wrap": "wrap", "align-items": "baseline",
                                     "gap": "2px 12px", "align-self": "stretch"})
    return div([label(caption, **{"font-size": "12px", "opacity": "0.7"}), main, *extra],
               **{"display": "flex", "flex-direction": "column", "align-items": "flex-start", "gap": "3px",
                  "min-width": "0"})


def hero_trend(item):
    """A device page's main temperature's change of the last hour, under it (user, 2026-11-11: Tado, Netatmo inside
    and outside, Apollo AIR-1); its course is the page's chart. The history rule keeps one trend span per item."""
    track_history(item, t=1)
    return trend_chip(item, 1, "K", 1)


def plug_chart(item, color, floor=100, height="260px"):
    series = [area("Leistung", item, color)]
    if floor:  # keeps standby noise of a few tenths of a watt from filling the axis
        series.append(comp("oh-data-series", {"name": "", "type": "line", "xAxisIndex": 0, "yAxisIndex": 0,
                                              "data": [["=dayjs().valueOf()", floor]], "symbol": "none",
                                              "silent": True, "tooltip": {"show": False}}))
    chart_ = day_chart(series, height=height)
    chart_["slots"].pop("legend", None)  # one visible series needs no legend
    chart_["slots"]["grid"][0]["config"]["bottom"] = "35"
    return chart_


def two(a, b):
    return block(row(col([a]), col([b])))


def one(a):
    return block(row(full(a)))


def plug_now_card(prefix, icon, color, title, note, switch_item=None):
    """A metered plug now: power with the switch state, the switch as an on/off pill in the device colour (hidden
    while props.controllable is false), energy today and total, and a note when there is one."""
    switch_item = switch_item or f"{prefix}_switch"
    on = f"items.{switch_item}.state === 'ON'"
    switch = controls_box(power_pill(switch_item, color, "'An'"))  # the same on/off pill as the air conditioner's
    switch["config"]["visible"] = "=props.controllable !== false && props.controllable !== 'false'"
    return card(title, [
        hero(icon, color, "Leistung", f"={disp(prefix + '_power')}",
             [chip(f"={on} ? 'An' : 'Aus'", f"={on} ? '{color}' : '#9e9e9e'")], picture=plug_icon(prefix, icon, color)),
        switch,
        energy_grid(prefix),
        label(note, visible="=!!props.note", **{"font-size": "12px", "opacity": "0.6", "padding": "0 16px 14px"})])


def energy_grid(prefix):
    """Energy today and total, and for a car what today's charge means in kilometres (props.range kWh per 100 km;
    user, 2026-10-06: the E-car at 20)."""
    grid_ = value_grid([vtile("Energie heute", f"{prefix}_energy_today"), vtile("Energie gesamt", f"{prefix}_energy_total")])
    grid_["slots"]["default"].append(range_tile(prefix))
    return grid_


def plug_icon(prefix, icon, color):
    """A metered device's icon, pulsing while it works: as props.active says where the page passes how the energy flow
    or the device's head decides it (the air conditioner while switched on, a Miele machine while its programme runs),
    else while it draws more than props.threshold watts (10 by default). Its drawing is its node's from the energy
    flow (props.kind one of FLOW_KINDS; the heat pump's fan by props.frequency), its appliance icon (washer, dryer,
    dish-washer; the ring filled to props.progress), else its Material icon."""
    power = num(prefix + "_power")
    given = "(props.active !== undefined && props.active !== null && props.active !== '')"
    active = (f"({given} ? (props.active === true || props.active === 'true') : "
              f"{power} > (Number(props.threshold) || 10))")
    # any other kind is a node's; the nodes' kinds, some of them item names too, would trip the check for items left
    machine = "[" + ", ".join(f"'{k}'" for k, _ in APPLIANCE_FRONTS) + "].includes(props.kind)"
    drawn = f"(!!props.kind && !{machine})"
    # the drawing moves only above the threshold too, as standby would turn its fan or let its air flow
    node = shown(comp("widget:flow-node", {"kind": "=props.kind", "x": 0, "y": 0, "power": f"=({active}) ? {power} : 0",
                                            "frequency": "=props.frequency", "plugged": "=props.plugged"}), f"={drawn}")
    plain = svg("g", glyph_parts(f"=('{icon}').replace('material:', '')", color), visible=f"=!{drawn}")
    appliance = shown(comp("widget:appliance-icon", {"kind": "=props.kind", "running": f"={active}",
                                                     "progress": "=props.progress", "size": ICON_SIZE}),
                      f"={machine}")
    return div([appliance, device_icon([node, plain], color, active, visible=f"=!{machine}")], **{"flex": "0 0 auto"})


def plug_power_card(prefix, color):
    return card("Leistung heute", [fill_chart(plug_chart(f"{prefix}_power", color, height="100%"), "260px")], fill=True)


def plug_days_card(prefix, color):
    return card("Energie pro Tag", [month_bars("Energie", f"{prefix}_energy_today", color)])


def plug_electric_card(prefix, title="Elektrisch"):
    """Voltage and current, under them the power triangle, whose tile takes the height a taller plug card beside the
    card leaves (user, 2026-10-08: the two side by side without empty space); on a phone the card keeps its own."""
    grid_ = value_grid([
        vtile("Spannung", f"{prefix}_voltage"), vtile("Stromstärke", f"{prefix}_current"),
        vtile("Leistungsfaktor", f"{prefix}_power_factor"), vtile("Scheinleistung", f"{prefix}_apparent_power"),
        vtile("Blindleistung", f"{prefix}_reactive_power")])
    *values, triangle = grid_["slots"]["default"]
    assert len(values) == 2, "the electrical card expects voltage, current and the power triangle"
    grid_["slots"]["default"] = values
    grid_["config"]["style"]["padding-bottom"] = "10px"  # the grid's gap to the triangle below it
    triangle["config"]["style"]["flex"] = "1 1 auto"
    rest = div([triangle], **{"flex": "1 1 auto", "display": "flex", "flex-direction": "column", "padding": "0 16px 16px"})
    return card(title, [grid_, rest], fill=True)


# ---------------------------------------------------------------- 9b. value tiles of the device pages

# The device pages' values each in the form that fits them best (user, 2026-10-06, from the proposals of that day,
# applied/proposals_values.py; the design canvas numbers the forms): day
# counters compared with yesterday at this time and the last 7 days (15), measurements with their day's course and
# trend (03), ratings in words on a segment band (12), setpoints as bars (02), percentages as rings (04), parts of a
# whole as donut or 100 % bar (05, 06), opposing amounts as a balance (06), pairs with their difference (07),
# conversions as flow bands (08), fill levels and pictures (11), times on a time line (13), phases as pictures (14),
# meter readings on rollers (16). The user rejected the semicircle gauge (01), dial instruments (09), one shared
# temperature scale (10) and an energy label for the COP. value_grid() takes the tiles a page's builder lists, as
# vtile() makes them, and swaps each for its form (VALUE_RENDER, by item); a form may take in further items of the
# same grid, which then stand nowhere else. Items without a form stay plain value tiles.

# The history the tiles need and no item holds (yesterday at this time, the mean of the last 7 days at this time, the
# value hours ago, 24 hourly means, the prices ahead) is written every 10 minutes as JSON into the String item
# tile_history by the rule tile_history (applied/tile_history.py, which takes the items to keep from
# tile_history_track()). Inside the plug widgets the item comes from their prop history, as no widget names an item.
TILE_HISTORY = "tile_history"
TILE_HISTORY_REF = TILE_HISTORY  # PLUG_PLACEHOLDERS["history"] while the plug widgets are built
TRACK = {}  # item: what the history rule keeps of it
PLUG_PREFIXES = set()  # the metered plugs' prefixes, for the plug widgets' items


def track_history(item, **want):
    """Note what the history rule has to keep of an item: c (comparison), t (hours back), s (24 hourly means), f
    (hours behind and ahead of a forecast). A plug widget's placeholder item stands for every plug's."""
    if item.startswith(PLUG_PLACEHOLDERS["prefix"]):
        for prefix in PLUG_PREFIXES:
            track_history(prefix + item[len(PLUG_PLACEHOLDERS["prefix"]):], **want)
        return
    TRACK.setdefault(item, {}).update(want)


def openhab_location():
    """openHAB's location as (latitude, longitude), read from its own configuration, so the location stands in no
    script; None where it cannot be read."""
    try:
        with open("/var/lib/openhab/config/org/openhab/i18n.config", encoding="utf-8") as f:
            lat, lon = re.search(r'location="([^"]*)"', f.read()).group(1).split(",")[:2]
        return float(lat), float(lon)
    except (OSError, AttributeError, ValueError):
        return None


def solar_noon_utc():
    """The solar noon at openHAB's location in minutes after midnight UTC (from its longitude, without the equation of
    time, a few minutes); noon UTC plus one hour where the location cannot be read."""
    loc = openhab_location()
    return round(720 - 4 * loc[1]) if loc else 660


SOLAR_NOON_UTC = solar_noon_utc()


def sun_scale():
    """The sun arc's time scale in local minutes: the longest day at openHAB's location (summer solstice, in summer
    time) from sunrise to sunset, 10 % of it wider on each side, so every day's inverter start and end and their
    labels fit (user, 2026-10-07: not 0 to 24 h; 10 % in all left the labels of the longest day outside)."""
    loc = openhab_location()
    lat = math.radians(loc[0] if loc else 45.0)
    half = math.degrees(math.acos(-math.tan(lat) * math.tan(math.radians(23.44)))) * 4  # minutes, 15° an hour
    summer = datetime.datetime(datetime.date.today().year, 6, 21, 12).astimezone().utcoffset().total_seconds() / 60
    noon, pad = SOLAR_NOON_UTC + summer, 0.2 * half
    return round(noon - half - pad), round(noon + half + pad)


SUN_LO, SUN_HI = sun_scale()


def sun_js(day="dayjs()"):
    """JS: the sun at openHAB's location on the day of the dayjs expression day, as {rise, set, noon, elev}: sunrise,
    sunset and the solar noon in local minutes after midnight, the sun's height at noon in degrees; NOAA's
    approximation (within a minute or two; the sun's centre 0.833° below the horizon) with the location read at
    generation time, so that it stands in the page, not in the code; 45° N on the zone's meridian where it cannot be
    read."""
    lat, lon = openhab_location() or (45.0, 15.0)
    phi = math.radians(lat)
    eq = ("229.18 * (0.000075 + 0.001868 * Math.cos(g) - 0.032077 * Math.sin(g) - 0.014615 * Math.cos(2 * g) "
          "- 0.040849 * Math.sin(2 * g))")
    dec = ("0.006918 - 0.399912 * Math.cos(g) + 0.070257 * Math.sin(g) - 0.006758 * Math.cos(2 * g) "
           "+ 0.000907 * Math.sin(2 * g) - 0.002697 * Math.cos(3 * g) + 0.00148 * Math.sin(3 * g)")
    ha = (f"Math.acos(-0.014544 / ({math.cos(phi):.6f} * Math.cos(dec)) - {math.tan(phi):.6f} * Math.tan(dec)) "
          f"* 180 / Math.PI")
    sun = (f"({{rise: 720 - 4 * ({lon:.4f} + ha) - eq + t.utcOffset(), set: 720 - 4 * ({lon:.4f} - ha) - eq + "
           f"t.utcOffset(), noon: 720 - 4 * {lon:.4f} - eq + t.utcOffset(), "
           f"elev: 90 - Math.abs({phi:.6f} - dec) * 180 / Math.PI}})")
    return (f"((t) => ((g) => ((eq, dec) => ((ha) => {sun})({ha}))({eq}, {dec}))"
            f"(2 * Math.PI / (t.endOf('year').diff(t.startOf('year'), 'day') + 1) * t.diff(t.startOf('year'), 'day')))"
            f"(({day}).hour(12).minute(0))")


def hm_js(minutes):
    """JS: minutes as h:mm, rounded to whole minutes first (a computed time is fractional and read 18:60)"""
    return f"((r) => Math.floor(r / 60) + ':' + ('0' + r % 60).slice(-2))(Math.round({minutes}))"

# ---------------------------------------------------------------- expression helpers

VT_DARK = "(themeOptions.dark === 'dark')"


def vt_hist():
    """The history JSON of the tiles (rule tile_history) as an object, empty while the item holds none."""
    hs = f"items.{TILE_HISTORY_REF}.state"
    return f"((({hs}) || '').charAt(0) === '{{' ? JSON.parse({hs}) : {{}})"


def vt_hv(item, key):
    """A value of the history JSON, undefined where it has none. y and a (yesterday, 7 days at this time) interpolated
    to the minute shown between the rule's run (t) and dt seconds later (y2, a2), as the rule runs every 10 minutes and
    yesterday lagged behind today's live value (user, 2026-10-07); in a function, so the JSON is read once."""
    h = f"(({vt_hist()})['{item}'] || {{}})"
    if key not in ("y", "a"):
        return f"({h}.{key})"
    return (f"((h) => h.{key}2 === undefined || h.{key}2 === null || h.{key} === null || h.{key} === undefined ? "
            f"h.{key} : h.{key} + (h.{key}2 - h.{key}) * Math.min(1, Math.max(0, (dayjs().unix() - h.t) / "
            f"Math.max(1, h.dt))))({h})")


def vt_has(expr):
    return f"({expr} !== undefined && {expr} !== null)"


def js_str(text):
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


# text colours for a class, (dark theme, light theme), at least 4.5:1 on the tile and on their own tint
VT_CLS = {"good": ("#81c784", "#2e7d32"), "ok": ("#c5e1a5", "#558b2f"), "caution": ("#fff176", "#8d6e00"), "warn": ("#ffb74d", "#e65100"),
       "bad": ("#ef9a9a", "#c62828"), "info": ("#81d4fa", "#0277bd"), "neutral": ("#c7c7cc", "#5f6368")}
VT_CLS_TABLE = "({" + ", ".join(f"{k}: [{js_str(v[1])}, {js_str(v[0])}]" for k, v in VT_CLS.items()) + "})"


def cls_color(cls_expr):
    return f"(({VT_CLS_TABLE})[{cls_expr}] || ({VT_CLS_TABLE}).neutral)[{VT_DARK} ? 1 : 0]"



VT_TILE = {"position": "relative", "box-sizing": "border-box", "min-width": "0", "border-radius": "12px",
        "padding": "10px 12px", "background": TILE_BG, "overflow": "hidden"}
VT_TITLE = {"font-size": "12px", "opacity": "0.65", "white-space": "nowrap", "overflow": "hidden",
         "text-overflow": "ellipsis"}
VT_VALUE = {"font-size": "20px", "font-weight": "700", "line-height": "1.3", "white-space": "nowrap"}
VT_SUB = {"font-size": "11px", "opacity": "0.65"}
VT_WIDE = {"grid-column": "1 / -1"}


def vt_chip(text, cls_expr="'neutral'", visible=None):
    color = cls_color(cls_expr)
    # a pixel more room above than below and the pill a pixel taller: with 2 px each the text sat high (digits 1.4 px
    # on a HiDPI screen), with 3 and 1 px a text in small letters (kWh zu gestern) looked low (user, 2026-10-15). Chrome
    # sets the text on whole CSS pixels, so the half step between the two comes from the taller pill: lower-case
    # letters now centred on HiDPI screens, digits 0.4 to 0.9 px above the middle (measured by pixels)
    return label(text, visible, **{"font-size": "11px", "font-weight": "600", "padding": "3px 8px 2px",
                                   "border-radius": PILL_R, "white-space": "nowrap", "width": "fit-content", "color": "=" + color,
                                   "background": f"='color-mix(in srgb, ' + {color} + ' 16%, transparent)'"})


def vt_icon_chip(icon, text, cls_expr="'neutral'", visible=None):
    """A pill as vt_chip() with a Material icon before its text (icon: an expression of the icon's name)."""
    chip_ = vt_chip(text, cls_expr)
    style = chip_["config"]["style"]
    # the text a pixel lower, the icon where it is: its digits sat 1.4 px above the middle on a HiDPI screen, as
    # vt_chip()'s did (2026-10-15)
    return div([comp("oh-icon", {"icon": icon, "width": 13, "height": 13,
                                 "style": {"width": "13px", "height": "13px", "flex": "0 0 auto"}}),
                label(text, **{"position": "relative", "top": "1px"})], visible,
               **{**style, "display": "inline-flex", "align-items": "center", "gap": "3px", "padding": "1px 8px 1px 6px"})


# a day counter below this (kWh) is no base: a pill against yesterday stays neutral, a day's COP of it uncoloured
DAY_BASE_MIN = 0.05


def change_text(now, then, unit, digits):
    """A pill's text against yesterday: the difference itself in unit (user, 2026-10-07: kWh, not per cent, on every
    comparison; right after midnight a share of a few watt hours said nothing, and kWh read plainer all day)."""
    a = f"({now} - {then})"
    return (f"=(Math.abs({a}) < {0.5 * 10 ** -digits} ? '±0' : ({a} > 0 ? '+' : '−') + "
            f"{fixed(f'Math.abs({a})', digits)}) + '{' ' + unit if unit else ''} zu gestern'")


def change_class(now, then, better, least):
    """A pill's colour against yesterday: neutral without a better direction or below least, green where it moved
    the good way (better: 'less' or 'more'), orange the other."""
    if better is None:
        return "'neutral'"
    a = f"({now} - {then})"
    good = "false" if better == "less" else "true"
    return f"(Math.abs({a}) < {least} ? 'neutral' : ({a} > 0) === {good} ? 'good' : 'warn')"


def day_change(item, better="less", unit="kWh", digits=1):
    """A day counter today against yesterday at this time, as (text, class, visible) for a pill: the difference in
    unit (change_text()), coloured once it reaches DAY_BASE_MIN."""
    track_history(item, c=True)
    y = f"Number({vt_hv(item, 'y')})"
    return (change_text(num(item), y, unit, digits), change_class(num(item), y, better, DAY_BASE_MIN),
            f"={vt_has(vt_hv(item, 'y'))}")


def day_value_change(item, digits=1, base=None):
    """A day's value (a COP) against yesterday's whole day as (text, class, visible) for a pill, "gestern 3,8", as the
    energy flow's shares stand (user, 2026-11-11: against yesterday at this time, the COPs' pills stayed hidden half
    the night and morning, as yesterday's electricity up to this time made no base); green where today's value so far
    is higher, orange where lower, neutral while today's base is below DAY_BASE_MIN. base: the day counter the value is
    a ratio of (a COP's electricity); the pill shows only where yesterday's whole day had a base."""
    track_history(item, c=True)
    d = f"Number({vt_hv(item, 'd')})"
    diff = f"({num(item)} - {d})"
    today_ok = f"{num(base)} >= {DAY_BASE_MIN}" if base else "true"
    cls = (f"(!({today_ok}) || {num(item)} <= 0 || Math.abs({diff}) < {10 ** -digits} ? 'neutral' : "
           f"{diff} > 0 ? 'good' : 'warn')")
    known = f"{vt_has(vt_hv(item, 'd'))} && {d} > 0"
    if base:
        track_history(base, c=True)
        known += f" && Number({vt_hv(base, 'd')}) >= {DAY_BASE_MIN}"
    return f"='gestern ' + {fixed(d, digits)}", cls, f"={known}"


def points_change(own, base, minus=None):
    """A share (own / base) as yesterday's whole day, "gestern 78 %", as (text, class, visible) for a pill; green where
    today's share so far is higher, orange where lower (more is better), neutral while today's whole has no base yet.
    Yesterday's share at this time read nonsense at night: "+100 Pkt." after a night on an empty battery (user,
    2026-10-07). minus: an item taken off own first, as the self-sufficiency's consumption less the import."""
    for i in (own, base, *([minus] if minus else [])):
        track_history(i, c=True)
    d_own, d_base = vt_hv(own, "d"), vt_hv(base, "d")
    part = f"({num(own)} - {num(minus)})" if minus else num(own)
    d_part = f"(Number({d_own}) - Number({vt_hv(minus, 'd')}))" if minus else f"Number({d_own})"
    today = f"(Math.max(0, {part}) / Math.max({num(base)}, 0.001) * 100)"
    yday = f"Math.min(100, Math.max(0, {d_part}) / Math.max(Number({d_base}), 0.001) * 100)"
    d = f"({today} - {yday})"
    cls = f"({num(base)} < {DAY_BASE_MIN} || Math.abs({d}) < 2 ? 'neutral' : {d} > 0 ? 'good' : 'warn')"
    known = f"{vt_has(d_own)} && {vt_has(d_base)}" + (f" && {vt_has(vt_hv(minus, 'd'))}" if minus else "")
    return (f"='gestern ' + Math.round({yday}) + ' %'", cls, f"={known} && Number({d_base}) >= {DAY_BASE_MIN}")


def svg_pill(x, y, text, cls_expr, visible=None):
    """A pill as vt_chip() draws it, inside an svg: from (x, y), as wide as its text (about 5.2 units a character at
    9.5), its text in the class's colour on its tint."""
    color = "=" + cls_color(cls_expr)
    w = f"(({text[1:]}).length * 5.2 + 12)"
    return svg("g", [svg("rect", x=x, y=y, height=13, rx=SVG_PILL_RX[13], width=f"={w}.toFixed(1)", fill=color,
                         **{"fill-opacity": "0.16"}),
                     svg("text", x=x + 6, y=round(y + 9.3, 1), content=text, fill=color,
                         **{"font-size": "9.5", "font-weight": "600"})], visible=visible)


def vt_icon(name, size=12, **style):
    """A Material icon inline with text, in the text's colour."""
    return comp("oh-icon", {"icon": f"material:{name}", "width": size, "height": size,
                            "style": {"width": f"{size}px", "height": f"{size}px", "flex": "0 0 auto", **style}})


def vt_title(title, **style):
    """A tile's title; "A → B" gets its arrow as an icon the size of the text, as text arrows suit the type poorly
    (user, 2026-10-06)."""
    if " → " not in title:
        return label(title, **{**VT_TITLE, **style})
    a, b = title.split(" → ", 1)
    return div([label(a), vt_icon("arrow_forward"), label(b)],
               **{**VT_TITLE, "display": "flex", "align-items": "center", "gap": "3px", **style})


def vt_head(title, right=None):
    kids = [vt_title(title, **{"flex": "1 1 auto"})]
    if right is not None:
        kids += right if isinstance(right, list) else [right]
    return div(kids, **{"display": "flex", "align-items": "center", "gap": "8px"})


def vt_tile(children, item=None, title="", color=None, wide=False, visible=None, second=None, popup=None, **style):
    kids = list(children)
    # no popup where it could only repeat the tile's value: an item without a course, a point in time (kind none; user,
    # 2026-10-22: the sun arc's popup was "komplett sinnlos")
    if item and (second or item_kind(item)[0] != "none"):
        kids.append(link_over(item, title=title, color=color, second=second, popup=popup))
    return div(kids, visible, **{**VT_TILE, **(VT_WIDE if wide else {}), **style})


def vt_value(expr, color=None, right=None, ident=False, **style):
    """A tile's value large, in the text colour as the value tiles' (user, 2026-10-08); color only where it tells the
    two values of a tile apart (ident); with right a chip beside it at the row's end."""
    lbl = label(expr, **{**VT_VALUE, **({"color": color} if color and ident else {}), **style})
    if right is None:
        return lbl
    # where both do not fit beside each other, the chip goes below the value
    return div([lbl, *(right if isinstance(right, list) else [right])],
               **{"display": "flex", "flex-wrap": "wrap", "align-items": "center", "justify-content": "space-between",
                  "gap": "2px 8px"})


def vt_clamp(expr, lo=0, hi=100):
    return f"Math.max({lo}, Math.min({hi}, {expr}))"


def pct_of(expr, lo, hi):
    """Where a value lies between lo and hi, in per cent, clamped."""
    return vt_clamp(f"(({expr}) - ({lo})) / (({hi}) - ({lo})) * 100")


def vt_signed(expr, digits, unit):
    return (f"(({expr}) >= 0 ? '+' : '−') + {fixed(f'Math.abs({expr})', digits)} + ' {unit}'")


def fill_bar(width_expr, color, height=8, opacity=None, visible=None, **style):
    st = {"position": "absolute", "left": "0", "top": "0", "height": f"{height}px", "border-radius": f"{height // 2}px",
          "background": color, "width": f"={width_expr} + '%'", **style}
    if opacity:
        st["opacity"] = opacity
    return div([], visible, **st)


def track_bar(children, height=8, **style):
    return div([div([], **{"position": "absolute", "inset": "0", "border-radius": f"{height // 2}px",
                           "background": "rgba(127, 127, 127, 0.18)"}), *children],
               **{"position": "relative", "height": f"{height}px", **style})


def vt_dot(color):
    return div([], **{"width": "9px", "height": "9px", "border-radius": "50%", "background": color, "flex": "0 0 auto"})


# ---------------------------------------------------------------- 15 · comparison with yesterday and the last 7 days


def compare_tile(title, item, color, better=None, digits=1, unit="kWh", factor=1, value_expr=None, extra=(), tap=True):
    """Today's value against yesterday and the mean of the last 7 days, as three bars on one scale. Yesterday's and the
    mean's numbers are whole days, their bars pale up to them and strong up to this time of day, so that today's bar
    still reads against the same time (user, 2026-10-21: the values at this time said nothing, at 2 a.m. "gestern
    1,01 kWh" of a day of 17,86). The difference to yesterday at this time as a chip, green or orange where more (or
    less) is better."""
    track_history(item, c=True)
    v = f"({num(item)} * {factor})"
    hv = lambda key: f"(Number({vt_hv(item, key)}) * {factor})"
    has = lambda key: vt_has(vt_hv(item, key))
    top = f"(Math.max({v}, {', '.join(f'{has(k)} ? {hv(k)} : 0' for k in 'yade')}) * 1.08 || 1)"
    diff = vt_chip(change_text(v, hv("y"), unit, digits), change_class(v, hv("y"), better, DAY_BASE_MIN * factor),
                   visible=f"={has('y')}")

    def bar(expr, fill, known="true"):
        return div([], f"={known}", **{"position": "absolute", "left": "0", "top": "0", "height": "8px",
                                      "border-radius": "4px", "width": f"={vt_clamp(f'{expr} / {top} * 100')} + '%'",
                                      **fill})

    grey = lambda alpha: {"background": f"rgba(127, 127, 127, {alpha})"}
    dashed = {"border": "1.5px dashed rgba(127, 127, 127, 0.7)", "box-sizing": "border-box"}
    whole = lambda key: f"={has(key)} ? {fixed(hv(key), digits)} : '–'"
    rows = []
    for name, bars, number in (("heute", [bar(v, {"background": color})], f"={fixed(v, digits)}"),
                               ("gestern", [bar(hv("d"), grey(0.22), has("d")), bar(hv("y"), grey(0.55), has("y"))],
                                whole("d")),
                               ("Ø 7 Tage", [bar(hv("e"), dashed, has("e")), bar(hv("a"), grey(0.3), has("a"))],
                                whole("e"))):
        rows += [label(name, **{"font-size": "11px", "opacity": "0.65"}),
                 div(bars, **{"position": "relative", "height": "8px", "border-radius": "4px",
                              "background": "rgba(127, 127, 127, 0.1)"}),
                 label(number, **{"font-size": "11px", "text-align": "right", "white-space": "nowrap",
                                  **({"font-weight": "600"} if name == "heute" else {"opacity": "0.75"})})]
    grid = div(rows, **{"display": "grid", "grid-template-columns": "58px minmax(0, 1fr) auto", "align-items": "center",
                        "gap": "4px 8px", "margin-top": "6px"})
    shown = value_expr or f"={dash(disp(item))}"
    return vt_tile([vt_title(title), vt_value(shown, color, diff), grid, *extra], item if tap else None, title, color)


# ---------------------------------------------------------------- 03 · sparkline and trend


def series_points(item, span, factor=1, w=196, x0=2, top=6, bottom=40):
    """The 24 hourly means as 'x y' points of a sparkline (nulls skipped), scaled to at least span."""
    s = f"(({vt_hv(item, 's')}) || [])"
    lo, hi = "f.reduce((a, b) => Math.min(a, b), 1e12)", "f.reduce((a, b) => Math.max(a, b), -1e12)"
    L = f"((lo + hi) / 2 - Math.max({span}, hi - lo) / 2)"
    R = f"Math.max({span}, hi - lo)"
    pts = (f"s.map((v, i) => v === null ? null : ({x0} + {w} * i / Math.max(1, s.length - 1)).toFixed(1) + ' ' + "
           f"({bottom} - {bottom - top} * (v * {factor} - L) / R).toFixed(1)).filter((p) => p !== null)")
    return (f"((s) => ((f) => ((lo, hi) => ((L, R) => {pts})({L}, {R}))({lo}, {hi}))"
            f"(s.filter((v) => v !== null).map((v) => v * {factor})))({s})"), s


def sparkline(item, color, span, factor=1, threshold=None, threshold_label=None, ref=None):
    """The day's course as a line over its area, its last point marked; a dashed line at a threshold; ref: a second
    item's course as a dashed line in the same colour, both on one scale (user, 2026-10-09: the outdoor temperature's
    mean the heating curve works with)."""
    pts, s = series_points(item, span, factor)
    if ref:
        assert factor == 1 and threshold is None, "a reference line shares the scale only unscaled, without threshold"
        both = pair_points(item, ref, span)
        pts, ref_pts = f"({both})[0]", f"({both})[1]"
    line_d = f"=((p) => p.length > 1 ? 'M' + p.join(' L') : '')({pts})"
    area_d = (f"=((p) => p.length > 1 ? 'M' + p[0].split(' ')[0] + ' 44 L' + p.join(' L') + ' L' + "
              f"p[p.length - 1].split(' ')[0] + ' 44 Z' : '')({pts})")
    last_x = f"=((p) => p.length ? p[p.length - 1].split(' ')[0] : -10)({pts})"
    last_y = f"=((p) => p.length ? p[p.length - 1].split(' ')[1] : -10)({pts})"
    kids = [svg("path", d=area_d, fill=color, **{"fill-opacity": "0.14"}),
            svg("path", d=line_d, fill="none", stroke=color,
                **{"stroke-width": "1.6", "stroke-linejoin": "round", "stroke-linecap": "round"})]
    if threshold is not None:
        # where the threshold lies on the line's own scale, shown only inside it
        f = f"(({s}).filter((v) => v !== null).map((v) => v * {factor}))"
        lo, hi = f"{f}.reduce((a, b) => Math.min(a, b), 1e12)", f"{f}.reduce((a, b) => Math.max(a, b), -1e12)"
        y = (f"((lo, hi) => ((L, R) => 40 - 34 * ({threshold} - L) / R)((lo + hi) / 2 - Math.max({span}, hi - lo) / 2, "
             f"Math.max({span}, hi - lo)))({lo}, {hi})")
        inside = f"(({y}) >= 4 && ({y}) <= 42)"
        kids = [svg("line", x1=2, x2=198, y1=f"=({y}).toFixed(1)", y2=f"=({y}).toFixed(1)", visible=f"={inside}",
                    stroke="currentColor", **{"stroke-opacity": "0.45", "stroke-width": "0.8", "stroke-dasharray": "3 3"}),
                svg("text", x=3, y=f"=({y} - 2.5).toFixed(1)", content=threshold_label or str(threshold),
                    visible=f"={inside}", fill="currentColor", **{"font-size": "7", "opacity": "0.6"}),
                *kids]
    if ref:
        kids.append(svg("path", d=f"=((p) => p.length > 1 ? 'M' + p.join(' L') : '')({ref_pts})", fill="none",
                        stroke=color, **{"stroke-width": "1.4", "stroke-dasharray": "4 3", "stroke-linecap": "round"}))
    kids.append(svg("circle", cx=last_x, cy=last_y, r=2.8, fill=color, style={"stroke": "var(--f7-card-bg-color, #fff)"},
                    **{"stroke-width": "1.5"}))
    return svg("svg", kids, viewBox="0 0 200 46", style={"display": "block", "width": "100%", "height": "auto",
                                                        "margin-top": "4px"},
               visible=f"=({s}).length > 1")


def trend_chip(item, digits, unit, hours=1, factor=1, small=None):
    """The change since some hours ago as an arrow and amount."""
    then = f"(Number({vt_hv(item, 'h')}) * {factor})"
    d = f"({num(item)} * {factor} - {then})"
    small = small if small is not None else 0.5 * 10 ** -digits
    icon = f"='material:' + (Math.abs({d}) < {small} ? 'trending_flat' : {d} > 0 ? 'trending_up' : 'trending_down')"
    text = f"={fixed(f'Math.abs({d})', digits)} + '{' ' + unit if unit else ''} / {hours} h'"
    return vt_icon_chip(icon, text, "'neutral'", visible=f"={vt_has(vt_hv(item, 'h'))}")


def minmax_line(item, digits, factor=1, unit=""):
    s = f"((({vt_hv(item, 's')}) || []).filter((v) => v !== null).map((v) => v * {factor}))"
    lo, hi = f"{s}.reduce((a, b) => Math.min(a, b), 1e12)", f"{s}.reduce((a, b) => Math.max(a, b), -1e12)"
    return label(f"='24 h · min ' + {fixed(lo, digits)} + ' · max ' + {fixed(hi, digits)} + '{unit}'",
                 visible=f"={s}.length > 1", **{**VT_SUB, "margin-top": "2px"})


def ref_line(item, name, color, digits, unit):
    """The legend of a sparkline's dashed reference: a dashed stroke, its name and its value."""
    stroke = svg("svg", [svg("line", x1=1, x2=17, y1=3, y2=3, stroke=color,
                             **{"stroke-width": "1.6", "stroke-dasharray": "4 3", "stroke-linecap": "round"})],
                 viewBox="0 0 18 6", style={"width": "18px", "height": "6px", "flex": "0 0 auto"})
    return div([stroke, label(f"='{name} ' + (['NULL', 'UNDEF'].includes(items.{item}.state) ? '–' : "
                              f"{fixed(num(item), digits)} + ' {unit}')")],
               **{"display": "flex", "align-items": "center", "gap": "6px", **VT_SUB, "margin-top": "2px"})


def spark_tile(title, item, color, unit, digits=1, span=4, factor=1, trend_h=1, threshold=None, threshold_label=None,
          value_expr=None, extra_top=(), wide=False, ref=None, ref_name=None, ref_unit="°C"):
    """A value with its trend over the day as a sparkline; ref: a second item's course dashed on the same scale, its
    name and value under the day's range, and in the popup a tap opens (user, 2026-10-09)."""
    track_history(item, s=True, t=trend_h)
    if ref:
        track_history(ref, s=True)
    second = {"item2": ref, "name": title, "name2": ref_name, "color": color, "color2": color, "dashed2": True}
    return vt_tile([vt_title(title),
                 vt_value(value_expr or f"={dash(disp(item))}", None, trend_chip(item, digits, unit, trend_h, factor)),
                 *extra_top,
                 sparkline(item, color, span, factor, threshold, threshold_label, ref),
                 minmax_line(item, digits, factor),
                 *([ref_line(ref, ref_name, color, digits, ref_unit)] if ref else [])], item, title, color, wide,
                second=second if ref else None)


# ---------------------------------------------------------------- 12 · rating in words


def rating_parts(expr, lo, hi, segs, digits=None, factor=1):
    """A segment band with the value's place marked and the segment's word: segs = [(upper, word, cls, colour)], the
    last upper ends the scale (hi). Under the band the bounds between the segments, times factor. Returns (chip,
    band)."""
    idx = " : ".join(f"({expr}) < {u} ? {i}" for i, (u, *_ ) in enumerate(segs[:-1])) + f" : {len(segs) - 1}"
    idx = f"({idx})"
    words = "[" + ", ".join(js_str(w) for _, w, _, _ in segs) + "]"
    classes = "[" + ", ".join(js_str(c) for _, _, c, _ in segs) + "]"
    word = vt_chip(f"={words}[{idx}]", f"{classes}[{idx}]")
    bounds = [lo] + [u for u, *_ in segs[:-1]] + [hi]
    parts = []
    for i, (_, w, _, colour) in enumerate(segs):
        share = round((bounds[i + 1] - bounds[i]) / (hi - lo) * 100, 2)
        parts.append(div([], **{"flex": f"{share} 1 0", "height": "8px", "border-radius": "4px", "background": colour,
                                "opacity": f"={idx} === {i} ? 1 : 0.28"}))
    fmt = lambda x: (f"{x:.{digits}f}" if digits is not None else f"{x:g}").replace(".", ",")
    ticks = [label(fmt(factor * u), **{"position": "absolute", "top": "0", "transform": "translateX(-50%)",
                              "left": f"{(u - lo) / (hi - lo) * 100:.2f}%"}) for u, *_ in segs[:-1]]
    marker = svg("svg", [svg("path", d="M0 0 H10 L5 6 Z", fill="currentColor")], viewBox="0 0 10 6",
                 style={"position": "absolute", "top": "0", "width": "10px", "height": "6px",
                        "left": f"='calc(' + {pct_of(expr, lo, hi)} + '% - 5px)'"})
    band = div([div([marker, div(parts, **{"position": "absolute", "left": "0", "right": "0", "top": "8px",
                                          "display": "flex", "gap": "3px"})],
                    **{"position": "relative", "height": "16px", "margin-top": "6px"}),
                div(ticks, **{"position": "relative", "height": "13px", "margin-top": "3px", **VT_SUB})])
    return word, band


VT_GOOD, VT_OK, VT_WARN, VT_BAD, VT_INFO = "#66bb6a", "#aed581", "#ffa726", "#ef5350", "#42a5f5"
VT_SCALES = {
    # Umweltbundesamt: below 1000 ppm harmless, up to 2000 conspicuous, above unacceptable
    "co2": (400, 2400, [(1000, "unbedenklich", "good", VT_GOOD), (2000, "auffällig", "warn", VT_WARN),
                        (2400, "zu hoch", "bad", VT_BAD)]),
    "humidity": (20, 80, [(30, "zu trocken", "warn", VT_WARN), (40, "trocken", "caution", "#fdd835"),
                          (60, "behaglich", "good", VT_GOOD), (70, "feucht", "info", "#4fc3f7"),
                          (80, "zu feucht", "bad", VT_INFO)]),
    # outdoor air: dry, usual, damp, near saturation (fog, dew)
    "humidity_out": (20, 100, [(40, "trocken", "caution", "#fdd835"), (70, "normal", "good", VT_GOOD),
                               (90, "feucht", "info", "#4fc3f7"), (100, "gesättigt", "info", VT_INFO)]),
    # the classic barometer's words on the pressure reduced to sea level
    "air_pressure": (960, 1050, [(980, "Sturm", "bad", VT_BAD), (1000, "Regen", "info", VT_INFO),
                                 (1020, "veränderlich", "caution", "#fdd835"), (1035, "schön", "good", VT_GOOD),
                                 (1050, "beständig", "good", "#43a047")]),
    "noise": (30, 75, [(45, "ruhig", "good", VT_GOOD), (60, "normal", "caution", "#fdd835"), (75, "laut", "warn", VT_WARN)]),
    "heat_index": (10, 45, [(27, "unbedenklich", "good", VT_GOOD), (32, "Vorsicht", "caution", "#fdd835"),
                            (41, "erhöhte Vorsicht", "warn", VT_WARN), (45, "Gefahr", "bad", VT_BAD)]),
    "pressure": (0, 3, [(1, "zu niedrig", "bad", VT_BAD), (2.5, "normal", "good", VT_GOOD), (3, "zu hoch", "bad", VT_BAD)]),
    "power_factor": (0, 1, [(0.7, "gering", "warn", VT_WARN), (0.9, "mäßig", "caution", "#fdd835"),
                            (1, "gut", "good", VT_GOOD)]),
    "battery_temp": (0, 50, [(10, "kalt", "info", VT_INFO), (30, "ideal", "good", VT_GOOD), (40, "warm", "caution", "#fdd835"),
                             (50, "heiß", "bad", VT_BAD)]),
    "price": (0.1, 0.5, [(0.2, "günstig", "good", "#43a047"), (0.3, "mittel", "warn", "#fb8c00"),
                         (0.5, "teuer", "bad", "#e53935")]),
    # particulate matter in µg/m³ as the Umweltbundesamt's air quality index grades an hour's mean (LQI since 2024,
    # UMID 2/2025, table 3): PM2.5 up to 5 very good, 15 good, 30 moderate, 50 poor, above very poor; PM10 up to 9,
    # 27, 54, 90; the classes are whole µg/m³, so a tile passes the value less 0.5 (5.4 is still very good)
    "pm2_5": (0, 70, [(5, "sehr gut", "good", "#26a69a"), (15, "gut", "good", VT_GOOD),
                      (30, "mäßig", "caution", "#fdd835"), (50, "schlecht", "warn", VT_WARN),
                      (70, "sehr schlecht", "bad", VT_BAD)]),
    "pm10": (0, 120, [(9, "sehr gut", "good", "#26a69a"), (27, "gut", "good", VT_GOOD),
                      (54, "mäßig", "caution", "#fdd835"), (90, "schlecht", "warn", VT_WARN),
                      (120, "sehr schlecht", "bad", VT_BAD)]),
    # the US EPA's air quality index, which the AIR-1 computes from PM2.5 and PM10 (NowCast); whole numbers, the
    # class bounds 50, 100, 150, 200, 300 belong to the lower class, so a tile passes the value less 0.5
    "aqi_us": (0, 350, [(50, "gut", "good", VT_GOOD), (100, "mäßig", "caution", "#fdd835"),
                        (150, "ungesund für Empfindliche", "warn", VT_WARN), (200, "ungesund", "bad", VT_BAD),
                        (300, "sehr ungesund", "bad", "#8e24aa"), (350, "gefährlich", "bad", "#880e4f")]),
    # Sensirion's VOC index: 100 is the room's mean of the last 24 h (Info Note VOC Index, as the AIR-1 words it)
    "voc": (0, 500, [(80, "besser als üblich", "good", "#26a69a"), (150, "üblich", "good", VT_GOOD),
                     (250, "auffällig", "caution", "#fdd835"), (400, "stark auffällig", "warn", VT_WARN),
                     (500, "extrem auffällig", "bad", VT_BAD)]),
    # Sensirion's NOx index: 1 is the room's mean, above it an event such as a gas stove; 20 is Sensirion's example
    # threshold for starting an air purifier (Info Note NOx Index)
    "nox": (0, 50, [(2, "unauffällig", "good", VT_GOOD), (20, "leicht erhöht", "caution", "#fdd835"),
                    (50, "erhöht", "warn", VT_WARN)]),
}


def rating_tile(title, item, scale, expr=None, value_expr=None, color=None, spark_of=None, extra=(), wide=False):
    """The value with its word and a segment band; with spark_of=(colour, span, unit, digits, threshold) its day's
    course below as well (12 + 03), the change of the last hour beside the value."""
    lo, hi, segs = VT_SCALES[scale]
    word, band = rating_parts(expr or num(item), lo, hi, segs, factor=100 if scale == "price" else 1)
    shown = value_expr or f"={dash(disp(item))}"
    if not spark_of:
        return vt_tile([vt_head(title, word), vt_value(shown, color), band, *extra], item, title, color, wide)
    colour, span, unit, digits, threshold, *rest = spark_of
    hours = rest[0] if rest else 1
    track_history(item, s=True, t=hours)
    return vt_tile([vt_head(title, word), vt_value(shown, color, trend_chip(item, digits, unit, hours)), band, *extra,
                 sparkline(item, colour, span, threshold=threshold), minmax_line(item, digits)], item, title, color,
                   wide)


# ---------------------------------------------------------------- 02 · setpoint bar and normal band


def setpoint_tile(title, item, set_expr, set_text, lo, hi, color, tol=1, unit="K", digits=1, value_expr=None, valid=None,
                  set_item=None):
    """The actual value as a bar, the setpoint as a tick, the difference beside; past the setpoint the bar pales.
    valid: when the setpoint counts (else the bar alone, 'kein Soll'). set_item: the setpoint's item, which a tap shows
    beside the actual value and as a dashed line under its course (user, 2026-10-18: a popup of the actual value alone
    said nothing about the comparison)."""
    v, s_ = num(item), set_expr
    ok = valid or "true"
    d = f"({v} - {s_})"
    cls = f"(Math.abs({d}) <= {tol} ? 'good' : 'warn')"
    bars = track_bar([fill_bar(pct_of(v, lo, hi), color, opacity=f"={ok} ? 0.45 : 1"),
                      fill_bar(f"Math.min({pct_of(v, lo, hi)}, {pct_of(s_, lo, hi)})", color, visible=f"={ok}"),
                      div([], visible=f"={ok}", **{"position": "absolute", "top": "-6px", "height": "20px",
                                                     "width": "2px", "margin-left": "-1px", "border-radius": "1px",
                                                     "background": "currentColor", "left": f"={pct_of(s_, lo, hi)} + '%'"})],
                     **{"margin": "14px 0 4px"})
    scale = div([label(str(lo).replace(".", ",")), label(f"={ok} ? 'Soll ' + {set_text} : 'kein Soll'"),
                 label(str(hi).replace(".", ","))],
                **{"display": "flex", "justify-content": "space-between", **VT_SUB, "margin-top": "6px"})
    delta = label(f"={vt_signed(d, digits, unit)}", visible=f"={ok}",
                  **{"font-size": "14px", "font-weight": "700", "color": "=" + cls_color(cls), "white-space": "nowrap"})
    # on an axis fitted to the two: from 0, a room's 22.7 against 23 °C were two flat lines on top of each other
    second = {"item2": set_item, "name": title.replace(" gegen Soll", ""), "name2": "Soll", "color": color,
              "color2": color, "dashed2": True, "scale": True} if set_item else None
    return vt_tile([vt_title(title), vt_value(value_expr or f"={dash(disp(item))}", None, delta), bars, scale],
                item, title, color, second=second)


def band_bar(title, item, lo, hi, ok_lo, ok_hi, color, nominal=None, ok_text="im Bereich", value_expr=None):
    """The value on a scale with its normal range shaded; the word says whether it lies inside."""
    v = num(item)
    inside = f"({v} >= {ok_lo} && {v} <= {ok_hi})"
    word = vt_chip(f"={inside} ? '{ok_text}' : 'außerhalb'", f"{inside} ? 'good' : 'bad'")
    kids = [div([], **{"position": "absolute", "top": "-5px", "height": "18px", "border-radius": "5px",
                       "background": "rgba(102, 187, 106, 0.28)", "left": f"{(ok_lo - lo) / (hi - lo) * 100:.2f}%",
                       "width": f"{(ok_hi - ok_lo) / (hi - lo) * 100:.2f}%"})]
    if nominal is not None:
        kids.append(div([], **{"position": "absolute", "top": "-5px", "height": "18px", "width": "1px",
                               "background": "currentColor", "opacity": "0.5",
                               "left": f"{(nominal - lo) / (hi - lo) * 100:.2f}%"}))
    kids.append(div([], **{"position": "absolute", "top": "-3px", "width": "14px", "height": "14px",
                           "margin-left": "-7px", "border-radius": "50%", "box-sizing": "border-box",
                           "background": color, "border": "2px solid var(--f7-card-bg-color, #fff)",
                           "left": f"={pct_of(v, lo, hi)} + '%'"}))
    fmt = lambda x: f"{x:g}".replace(".", ",")
    scale = div([label(fmt(lo)), label(f"{fmt(ok_lo)}–{fmt(ok_hi)}"), label(fmt(hi))],
                **{"display": "flex", "justify-content": "space-between", **VT_SUB, "margin-top": "8px"})
    return vt_tile([vt_head(title, word), vt_value(value_expr or f"={dash(disp(item))}"),
                 track_bar(kids, **{"margin": "10px 0 0"}), scale], item, title, color)


def socket_load(title, item, limit=16):
    """A plug's current against what the socket carries."""
    v = num(item)
    p = vt_clamp(f"{v} / {limit} * 100")
    cls = f"({p} < 60 ? 'good' : {p} < 85 ? 'warn' : 'bad')"
    return vt_tile([vt_head(title, vt_chip(f"={fixed(p, 0)} + ' % von {limit} A'", cls)), vt_value(f"={dash(disp(item))}"),
                 track_bar([fill_bar(p, "=" + cls_color(cls))], **{"margin": "10px 0 2px"})], item, title)


# ---------------------------------------------------------------- 04 · rings


def ring_svg(pct_expr, color, size=46, width=7):
    return svg("svg", [svg("circle", cx=32, cy=32, r=26, fill="none", stroke="rgba(127, 127, 127, 0.22)",
                           **{"stroke-width": width}),
                       svg("circle", cx=32, cy=32, r=26, fill="none", stroke=color, pathLength=100,
                           transform="rotate(-90 32 32)",
                           **{"stroke-width": width, "stroke-linecap": "round",
                              "stroke-dasharray": f"=({vt_clamp(pct_expr)}).toFixed(1) + ' 100'"})],
               viewBox="0 0 64 64", style={"width": f"{size}px", "height": f"{size}px", "flex": "0 0 auto"})


def ring_tile(title, item, color, pct_expr=None, value_expr=None, sub=None):
    p = pct_expr or num(item)
    texts = [vt_title(title), vt_value(value_expr or f"={dash(disp(item))}")]
    if sub:
        texts.append(label(sub, **VT_SUB))
    return vt_tile([div([ring_svg(p, color), div(texts, **{"min-width": "0"})],
                     **{"display": "flex", "align-items": "center", "gap": "12px"})], item, title, color)


# ---------------------------------------------------------------- 05 · donut, 06 · 100 % bar and balance


def donut_svg(parts, total_expr, size, center_expr=None, unit=""):
    """The donut of parts of a whole (parts = [(name, expr, colour)]), each its share of the ring, with the whole in
    its middle when center_expr is given."""
    rings, before = [], "0"
    total = f"(Math.max({total_expr}, 0.0001))"
    for name, expr, colour in parts:
        share = vt_clamp(f"({expr}) / {total} * 100")
        rings.append(svg("circle", cx=50, cy=50, r=35.5, fill="none", stroke=colour, pathLength=100,
                         transform="rotate(-90 50 50)",
                         **{"stroke-width": 23, "stroke-dasharray": f"=Math.max(0, {share} - 0.6).toFixed(2) + ' 100'",
                            "stroke-dashoffset": f"=(-({before})).toFixed(2)"}))
        before = f"{before} + {share}"
    middle = [svg("text", x=50, y=52, content=f"={center_expr}", fill="currentColor",
                  **{"font-size": "14", "font-weight": "700", "text-anchor": "middle"}),
              svg("text", x=50, y=63, content=unit, fill="currentColor",
                  **{"font-size": "8", "text-anchor": "middle", "opacity": "0.65"})] if center_expr else []
    return svg("svg", [svg("circle", cx=50, cy=50, r=35.5, fill="none", stroke="rgba(127, 127, 127, 0.15)",
                           **{"stroke-width": 23}), *rings, *middle],
               viewBox="0 0 100 100", style={"width": f"{size}px", "height": f"{size}px", "flex": "0 0 auto"})


def donut_split(parts, total_expr, digits=1, size=92):
    """Parts of a whole inside a tile, under its value: the donut, its middle empty as the tile names the whole, and
    beside it each part on two lines, its name, then its value and share, so that it fits a tile half a card wide
    (user, 2026-11-11: the heat pump's Heute as pies, as the AIR-1's particle sizes). The donut as high as three
    parts' lines, which stood taller than it at 76 px (user, same evening)."""
    total = f"(Math.max({total_expr}, 0.0001))"
    rows = []
    for name, expr, colour in parts:
        share = vt_clamp(f"({expr}) / {total} * 100")
        rows.append(div([vt_dot(colour),
                         div([label(name, **{"font-size": "12px", "line-height": "14px"}),
                              div([label(f"={fixed(expr, digits)}", **{"font-weight": "600"}),
                                   label(f"='· ' + Math.round({share}) + ' %'",
                                         **{"opacity": "0.6", "margin-left": "4px"})],
                                  **{"display": "flex", "font-size": "11px", "line-height": "14px",
                                     "white-space": "nowrap"})], **{"min-width": "0"})],
                        **{"display": "flex", "align-items": "flex-start", "gap": "7px"}))
    return div([donut_svg(parts, total_expr, size),
                div(rows, **{"display": "flex", "flex-direction": "column", "gap": "4px", "min-width": "0"})],
               **{"display": "flex", "align-items": "center", "gap": "12px", "margin-top": "10px"})


def donut_tile(title, item, parts, total_expr, center_expr, unit, color=None, footer=None, digits=1, wide=True,
               size=112):
    """Parts of a whole as a donut with the whole in its middle, each part with value and share beside it:
    parts = [(name, expr, colour)]."""
    rows = []
    total = f"(Math.max({total_expr}, 0.0001))"
    for name, expr, colour in parts:
        share = vt_clamp(f"({expr}) / {total} * 100")
        # in a narrow tile a name on one line, cut short rather than wrapped
        one_line = {} if wide else {"white-space": "nowrap", "min-width": "0", "overflow": "hidden",
                                    "text-overflow": "ellipsis"}
        rows.append(div([vt_dot(colour), label(name, **{"flex": "1 1 auto", **one_line}),
                         label(f"={fixed(expr, digits)}", **{"font-weight": "700"}),
                         label(f"=Math.round({share}) + ' %'", **{"width": "36px", "text-align": "right",
                                                                   "opacity": "0.65"})],
                        **{"display": "flex", "align-items": "center", "gap": "7px", "font-size": "12px"}))
    if footer:
        rows.append(footer)
    pie = donut_svg(parts, total_expr, size, center_expr, unit)
    return vt_tile([vt_title(title),
                 div([pie, div(rows, **{"display": "flex", "flex-direction": "column", "gap": "8px", "flex": "1 1 auto",
                                        "min-width": "0", "max-width": "320px"})],
                     **{"display": "flex", "align-items": "center", "gap": "14px", "margin-top": "6px"})],
                item, title, color, wide=wide)


def split_bar(parts, total_expr, height=16):
    """Parts of a whole as one bar of segments, each with its share inside where it fits; a part of 0 % is left out,
    so a part of 100 % fills the bar to both rounded ends."""
    total = f"(Math.max({total_expr}, 0.0001))"
    segs = []
    for name, expr, colour in parts:
        share = vt_clamp(f"({expr}) / {total} * 100")
        segs.append(div([label(f"={share} >= 14 ? Math.round({share}) + ' %' : ''")], f"={share} > 0",
                        **{"flex": f"=({share}).toFixed(2) + ' 1 0'", "background": colour, "text-align": "center",
                           "font-size": "10px", "font-weight": "700", "color": "#1a1a1a",
                           "line-height": f"{height}px", "overflow": "hidden"}))
    return div(segs, **{"display": "flex", "gap": "2px", "height": f"{height}px", "border-radius": "6px",
                        "overflow": "hidden", "margin-top": "8px", "background": "rgba(127, 127, 127, 0.12)"})


def split_legend(parts, text=lambda e: fixed(e, 1)):
    """The parts of a split_bar() by name and amount; text: writes an amount (power_fmt() for a power)."""
    return div([div([vt_dot(c), label(f"='{n} ' + {text(e)}")],
                    **{"display": "inline-flex", "align-items": "center", "gap": "5px"}) for n, e, c in parts],
               **{"display": "flex", "flex-wrap": "wrap", "gap": "4px 14px", "font-size": "11px", "opacity": "0.8",
                  "margin-top": "6px"})


def bars_tile(title, item, rows, value_expr, color=None, digits=2, least=1):
    """Values beside each other as horizontal bars on one scale (rows: (name, expr, colour)), as long as the largest
    and at least least; a value of 0 or less as a dash."""
    top = f"(Math.max({least}, {', '.join(e for _, e, _ in rows)}) * 1.08)"
    cells = []
    for name, expr, colour in rows:
        cells += [label(name, **{"font-size": "11px", "opacity": "0.65"}),
                  div([div([], **{"height": "8px", "border-radius": "4px", "background": colour,
                                  "width": f"={vt_clamp(f'Math.max(0, {expr}) / {top} * 100')} + '%'"})],
                      **{"height": "8px", "border-radius": "4px", "background": "rgba(127, 127, 127, 0.1)"}),
                  label(f"={expr} > 0 ? {fixed(expr, digits)} : '–'",
                        **{"font-size": "11px", "font-weight": "600", "text-align": "right", "white-space": "nowrap"})]
    grid = div(cells, **{"display": "grid", "grid-template-columns": "74px minmax(0, 1fr) auto", "align-items": "center",
                         "gap": "6px 8px", "margin-top": "8px"})
    return vt_tile([vt_title(title), vt_value(value_expr, color), grid], item, title, color)


def split_tile(title, item, parts, total_expr, value_expr, color=None, right=None):
    """A power as one bar of its parts, all in W."""
    return vt_tile([vt_head(title, right), vt_value(value_expr, color), split_bar(parts, total_expr),
                    split_legend(parts, power_fmt)], item, title, color)


def balance_tile(title, item, left, right, net_words=("eingespeist", "bezogen"), extra=(), least=0.05,
                 text=lambda e: f"{fixed(e, 1)} + ' kWh'"):
    """Two opposing amounts around a middle line: left = (name, expr, colour), right likewise; the net below, its word
    from net_words left out below least. text: writes an amount, an energy unless given."""
    (ln, le, lc), (rn, re_, rc) = left, right
    top = f"(Math.max(Math.abs({le}), Math.abs({re_}), 0.0001) * 1.1)"
    net = f"({re_} - {le})"
    bars = div([div([], **{"position": "absolute", "left": "0", "right": "0", "top": "9px", "height": "8px",
                           "border-radius": "4px", "background": "rgba(127, 127, 127, 0.12)"}),
                div([], **{"position": "absolute", "right": "50%", "top": "6px", "height": "14px",
                           "border-radius": "7px 0 0 7px", "background": lc,
                           "width": f"=({vt_clamp(f'Math.abs({le}) / {top} * 50', 0, 50)}).toFixed(2) + '%'"}),
                div([], **{"position": "absolute", "left": "50%", "top": "6px", "height": "14px",
                           "border-radius": "0 7px 7px 0", "background": rc,
                           "width": f"=({vt_clamp(f'Math.abs({re_}) / {top} * 50', 0, 50)}).toFixed(2) + '%'"}),
                div([], **{"position": "absolute", "left": "50%", "top": "0", "width": "2px", "height": "26px",
                           "margin-left": "-1px", "background": "currentColor", "opacity": "0.8"})],
               **{"position": "relative", "height": "26px", "margin-top": "4px"})
    ends = div([div([label(ln, **VT_SUB), label(f"={text(f'Math.abs({le})')}",
                                             **{"font-size": "15px", "font-weight": "700"})]),
                label(title, **{**VT_TITLE, "align-self": "flex-start"}),
                div([label(rn, **{**VT_SUB, "text-align": "right"}),
                     label(f"={text(f'Math.abs({re_})')}",
                           **{"font-size": "15px", "font-weight": "700", "text-align": "right"})])],
               **{"display": "flex", "justify-content": "space-between", "align-items": "flex-end", "gap": "8px"})
    words = f"(Math.abs({net}) < {least} ? '' : {net} >= 0 ? ' {net_words[0]}' : ' {net_words[1]}')"
    saldo = label(f"='Saldo ' + {text(f'Math.abs({net})')} + {words}",
                  **{"text-align": "center", "font-size": "12px", "font-weight": "600", "opacity": "0.8"})
    return vt_tile([ends, bars, saldo, *extra], item, title, wide=True)


# ---------------------------------------------------------------- 07 · pairs


def spread_tile(title, hot, cold, hot_name, cold_name, color_hot="#e57373", color_cold="#64b5f6", sub=None):
    """Two temperatures of one flow, the hot on the left, the cold on the right, their difference in the middle
    between them (user, 2026-10-08), a pipe shading from one into the other below them."""
    d = f"({num(hot)} - {num(cold)})"
    side = lambda name, item, color, align: div([label(name, **{**VT_SUB, "text-align": align}),
                                                 vt_value(f"={fixed(num(item), 1)} + ' °C'", color, ident=True,
                                                       **{"text-align": align})], **{"min-width": "0"})
    pipe = div([vt_icon("chevron_right", 12) for _ in range(3)],
               **{"display": "flex", "justify-content": "space-around", "align-items": "center", "color": "#ffffff",
                  "height": "10px", "border-radius": "5px", "margin-top": "8px", "overflow": "hidden",
                  "background": f"linear-gradient(90deg, {color_hot}, {color_cold})"})
    # the chip centred on the values' line: the grid's middle column, at the row's foot, raised to the value's middle;
    # in a narrow tile (a quick popup's, a phone's) it moves under the two values, centred (container query on the row)
    delta = vt_chip(f"='ΔT ' + {fixed(d, 1)} + ' K'")
    delta["config"]["style"].update({"justify-self": "center", "margin-bottom": "4px"})
    delta["config"]["class"] = "spread-delta"
    row_ = div([side(hot_name, hot, color_hot, "left"), delta, side(cold_name, cold, color_cold, "right")],
               **{"display": "grid", "grid-template-columns": "1fr auto 1fr", "align-items": "end", "gap": "4px 8px",
                  "margin-top": "4px"})
    row_["config"]["class"] = "spread-row"
    narrow = div([row_], **{"container-type": "inline-size"})
    narrow["config"]["stylesheet"] = (
        "@container (max-width: 235px) { .spread-row { grid-template-columns: 1fr 1fr !important; }\n"
        "  .spread-delta { grid-column: 1 / -1; grid-row: 2; margin: 0 !important; } }")
    kids = [vt_head(title), narrow, pipe]
    if sub:
        kids.append(label(sub, **{**VT_SUB, "margin-top": "6px"}))
    # a tap shows both temperatures and their courses as two lines (user, 2026-10-08)
    return vt_tile(kids, hot, title, second={"item2": cold, "name": hot_name, "name2": cold_name, "color": color_hot,
                                            "color2": color_cold})


def pair_points(a, b, span, w=196, x0=2, top=6, bottom=40):
    """The 24 hourly means of two items as two lists of 'x y' points on one scale, at least span wide (no spread
    syntax: MainUI's expressions do not know it)."""
    pts = (f"s.map((v, i) => v === null ? null : ({x0} + {w} * i / Math.max(1, s.length - 1)).toFixed(1) + ' ' + "
           f"({bottom} - {bottom - top} * (v - L) / R).toFixed(1)).filter((p) => p !== null)")
    return (f"((ss) => ((f) => ((lo, hi) => ((L, R) => ss.map((s) => {pts}))"
            f"((lo + hi) / 2 - Math.max({span}, hi - lo) / 2, Math.max({span}, hi - lo)))"
            f"(f.reduce((x, y) => Math.min(x, y), 1e12), f.reduce((x, y) => Math.max(x, y), -1e12)))"
            f"(ss[0].concat(ss[1]).filter((v) => v !== null)))"
            f"([(({vt_hv(a, 's')}) || []), (({vt_hv(b, 's')}) || [])])")


def pair_sparkline(a, b, a_color, b_color, span):
    """Two items' course over the day as two lines on one scale, in their values' colours, their last points marked."""
    track_history(a, s=True)
    track_history(b, s=True)
    pts = pair_points(a, b, span)
    kids = []
    for k, color in ((0, a_color), (1, b_color)):
        p = f"({pts})[{k}]"
        kids += [svg("path", d=f"=((p) => p.length > 1 ? 'M' + p.join(' L') : '')({p})", fill="none", stroke=color,
                     **{"stroke-width": "1.6", "stroke-linejoin": "round", "stroke-linecap": "round"}),
                 svg("circle", cx=f"=((p) => p.length ? p[p.length - 1].split(' ')[0] : -10)({p})",
                     cy=f"=((p) => p.length ? p[p.length - 1].split(' ')[1] : -10)({p})", r=2.8, fill=color,
                     style={"stroke": "var(--f7-card-bg-color, #fff)"}, **{"stroke-width": "1.5"})]
    return svg("svg", kids, viewBox="0 0 200 46", style={"display": "block", "width": "100%", "height": "auto",
                                                        "margin-top": "6px"},
               visible=f"=((({vt_hv(a, 's')}) || []).length > 1 || (({vt_hv(b, 's')}) || []).length > 1)")


def pair_tile(title, a, b, a_name, b_name, digits=1, unit="K", a_color=None, b_color=None, delta_text=None,
         a_expr=None, b_expr=None, sub=None, value_unit="", spark=None, below=(), popup=None):
    """Two values that belong together side by side, their difference as a chip beside the title; with spark (the
    least span of its scale) both values' course over the day under them, in their colours (user, 2026-10-07);
    below: further content under them; popup: further props of the item popup a tap opens."""
    av, bv = a_expr or num(a), b_expr or num(b)
    d = f"({av} - {bv})"
    def side(name, item, expr, color, align):
        shown = f"={dash(disp(item))}" if item and not expr else f"={fixed(expr, digits)} + '{value_unit}'"
        return div([label(name, **{**VT_SUB, "text-align": align}),
                    vt_value(shown, color, ident=True, **{"font-size": "18px", "text-align": align})], **{"min-width": "0"})
    right = None if delta_text is False else vt_chip(f"={delta_text or vt_signed(d, digits, unit)}")
    kids = [vt_head(title, right),
            div([side(a_name, a, a_expr, a_color, "left"), side(b_name, b, b_expr, b_color, "right")],
                **{"display": "flex", "align-items": "flex-end", "justify-content": "space-between", "gap": "8px",
                   "margin-top": "4px"})]
    if sub:
        kids.append(label(sub, **{**VT_SUB, "margin-top": "4px"}))
    if spark:
        kids.append(pair_sparkline(a, b, a_color, b_color, spark))
    kids += list(below)
    # a tap shows both values and their courses, where the second is an item of its own
    second = {"item2": b, "name": a_name, "name2": b_name, "color": a_color, "color2": b_color} if b and a else None
    if second and popup:
        second.update(popup)
    return vt_tile(kids, a, title, second=second)


# ---------------------------------------------------------------- the heating curve


HEATING_CURVE = "heatpump_heating_curve"
HC_BOX = (30, 210, 8, 112)  # the plot's left, right, top and bottom in the drawing (viewBox 0 0 220 128)


def hc_expr(body, fallback="''"):
    """An expression over the heating curve the rule heatpump_heating_curve learns (JSON: p its polyline of six points,
    the first and last segment beyond the data, k its two knees, n, from, to); body sees c, the curve, X and Y, an
    outdoor temperature and a setpoint as places in the drawing (clamped to it), and fallback stands while it has none."""
    L, R, T, B = HC_BOX
    s = f"items.{HEATING_CURVE}.state"
    ys = "c.p.map((p) => p[1])"
    lo = f"(Math.floor({ys}.reduce((a, b) => Math.min(a, b), 1e9)) - 1)"
    hi = f"(Math.ceil({ys}.reduce((a, b) => Math.max(a, b), -1e9)) + 1)"
    x = (f"(x) => ({L} + {R - L} * (Math.max(c.p[0][0], Math.min(c.p[5][0], x)) - c.p[0][0]) / "
         f"(c.p[5][0] - c.p[0][0])).toFixed(1)")
    y = f"(y) => ({B} - {B - T} * (Math.max(lo, Math.min(hi, y)) - lo) / (hi - lo)).toFixed(1)"
    return (f"=((c) => c === null ? {fallback} : ((lo, hi) => ((X, Y) => {body})({x}, {y}))({lo}, {hi}))"
            f"((({s}) || '').charAt(0) === '{{' ? JSON.parse({s}) : null)")


def heating_curve_svg(x_item, y_item, x_color, y_color):
    """The learnt heating curve drawn as the controller's display draws it: the leaving water setpoint over the outdoor
    temperature, flat, sloping, flat, solid where the last year's heating went, dashed beyond; the knees' values on the
    axes; the present point on it, its guides to the axes in the colours of its two values."""
    L, R, T, B = HC_BOX
    axis = {"stroke": "currentColor", "stroke-opacity": "0.5", "stroke-width": "1", "fill": "none",
            "stroke-linecap": "round", "stroke-linejoin": "round"}
    pt = lambda i: f"X(c.p[{i}][0]) + ' ' + Y(c.p[{i}][1])"
    fmt = "((v) => (Math.round(v * 10) / 10).toString().replace('.', ',').replace('-', '−'))"
    text = {"fill": "currentColor", "font-size": "8", "opacity": "0.7"}
    kids = [svg("path", d=f"M{L} {B} L{L} {T - 4} M{L - 3} {T} L{L} {T - 4} L{L + 3} {T}", **axis),
            svg("path", d=f"M{L} {B} L{R + 6} {B} M{R + 2} {B - 3} L{R + 6} {B} L{R + 2} {B + 3}", **axis)]
    for a, b in ((0, 1), (4, 5)):
        kids.append(svg("path", d=hc_expr(f"'M' + {pt(a)} + ' L' + {pt(b)}"), fill="none", stroke=y_color,
                        **{"stroke-width": "1.6", "stroke-dasharray": "4 3", "stroke-opacity": "0.7"}))
    kids.append(svg("path", d=hc_expr("'M' + [1, 2, 3, 4].map((i) => X(c.p[i][0]) + ' ' + Y(c.p[i][1])).join(' L')"),
                    fill="none", stroke=y_color, **{"stroke-width": "2.2", "stroke-linejoin": "round",
                                                    "stroke-linecap": "round"}))
    for i in (0, 1):
        kx, ky = f"X(c.k[{i}][0])", f"Y(c.k[{i}][1])"
        kids += [svg("path", d=hc_expr(f"'M' + {kx} + ' {B} L' + {kx} + ' {B + 3} M{L - 3} ' + {ky} + ' L{L} ' + {ky}"),
                     **axis),
                 svg("text", x=hc_expr(kx, "-50"), y=B + 12, content=hc_expr(f"{fmt}(c.k[{i}][0])"),
                     **{**text, "text-anchor": "middle"}),
                 svg("text", x=L - 5, y=hc_expr(f"(Number({ky}) + 3).toFixed(1)", "-50"),
                     content=hc_expr(f"{fmt}(c.k[{i}][1])"), **{**text, "text-anchor": "end"})]
    # the present point: the mean the controller works with and the setpoint it made of it
    px, py = f"X({num(x_item)})", f"Y({num(y_item)})"
    known = f"!['NULL', 'UNDEF'].includes(items.{x_item}.state) && !['NULL', 'UNDEF'].includes(items.{y_item}.state)"
    guide = {"stroke-width": "1", "stroke-dasharray": "2 2", "stroke-opacity": "0.8"}
    kids += [svg("path", d=hc_expr(f"'M' + {px} + ' {B} L' + {px} + ' ' + {py}"), stroke=x_color, fill="none",
                 visible=f"={known}", **guide),
             svg("path", d=hc_expr(f"'M{L} ' + {py} + ' L' + {px} + ' ' + {py}"), stroke=y_color, fill="none",
                 visible=f"={known}", **guide),
             svg("circle", cx=hc_expr(px, "-10"), cy=hc_expr(py, "-10"), r=3.6, fill=y_color, visible=f"={known}",
                 style={"stroke": "var(--f7-card-bg-color, #fff)"}, **{"stroke-width": "1.5"})]
    return svg("svg", kids, viewBox="0 0 220 128", visible=hc_expr("true", "false"),
               style={"display": "block", "width": "100%", "height": "auto", "margin-top": "8px",
                      "overflow": "visible"})


def heating_curve_tile(title, x_item, y_item, x_name, y_name, x_color, y_color):
    """The heating curve learnt from the last year's heating (rule heatpump_heating_curve, daily) as a tile: the
    outdoor mean the controller works with and the leaving water setpoint it made of it side by side, as in pair_tile,
    the curve under them with the present point, and what it was learnt from (user, 2026-10-09)."""
    learnt = label(hc_expr("Math.round(c.n / 4).toLocaleString('de-DE') + ' Heizstunden, ' + "
                           "dayjs(c.from).format('DD.MM.YY') + '–' + dayjs(c.to).format('DD.MM.YY')",
                           "'noch keine Heizperiode erfasst'"), **{**VT_SUB, "margin-top": "2px"})
    # a tap opens the item popup with the curve as a chart on top (user, 2026-10-09)
    return pair_tile(title, x_item, y_item, x_name, y_name, a_color=x_color, b_color=y_color, delta_text=False,
                     below=[heating_curve_svg(x_item, y_item, x_color, y_color), learnt],
                     popup={"curve": HEATING_CURVE})


def inout_tile(title, inside, outside, in_color="#fb8c00", out_color="#29b6f6", in_name="innen", out_name="außen"):
    """Inside and outside side by side in their colours, the difference beside the title."""
    return pair_tile(title, inside, outside, in_name, out_name, digits=1, unit="K", a_color=in_color, b_color=out_color)


def dew_tile(title, dewpoint, temp, temp_name, inside=True):
    """The distance between a temperature and its dew point: both as dots on a 0–30 °C bar, the distance large."""
    d = f"({num(temp)} - {num(dewpoint)})"
    risk = f"({d} > 3)"
    word = vt_chip(f"={risk} ? '{'kein Kondensat' if inside else 'kein Tau'}' : "
                f"'{'Kondensat möglich' if inside else 'Tau oder Nebel möglich'}'", f"{risk} ? 'good' : 'warn'")
    p = lambda e: pct_of(e, 0, 30)
    dot = lambda e, color: div([], **{"position": "absolute", "top": "-4px", "width": "16px", "height": "16px",
                                     "margin-left": "-8px", "border-radius": "50%", "box-sizing": "border-box",
                                     "background": color, "border": "2px solid var(--f7-card-bg-color, #fff)",
                                     "left": f"={p(e)} + '%'"})
    span_ = div([], **{"position": "absolute", "top": "0", "height": "8px", "background": "rgba(127, 127, 127, 0.45)",
                       "left": f"={p(num(dewpoint))} + '%'", "width": f"=({p(num(temp))} - {p(num(dewpoint))}) + '%'"})
    bar_ = track_bar([span_, dot(num(dewpoint), "#4fc3f7"), dot(num(temp), "#fb8c00")], **{"margin": "12px 6px 6px"})
    ends = div([label(f"='Taupunkt ' + {dash(disp(dewpoint))}", **{"color": "#4fc3f7"}),
                label(f"='{temp_name} ' + {dash(disp(temp))}", **{"color": "#fb8c00"})],
               **{"display": "flex", "justify-content": "space-between", "gap": "8px", "font-size": "11px"})
    return vt_tile([vt_head(title, word), vt_value(f"={fixed(d, 1)} + ' K'"), bar_, ends], dewpoint, title)


def day_range(title, lo_item, hi_item, now_item, color):
    """Today's lowest and highest value as a bar, the present value as a dot on it."""
    lo, hi, v = num(lo_item), num(hi_item), num(now_item)
    span = f"Math.max(4, {hi} - {lo})"
    a, b = f"({lo} - ({span} - ({hi} - {lo})) / 2)", f"({lo} - ({span} - ({hi} - {lo})) / 2 + {span})"
    p = lambda e: pct_of(e, a, b)
    bar_ = div([div([], **{"position": "absolute", "top": "0", "height": "10px", "border-radius": "5px",
                           "background": color, "opacity": "0.35", "left": f"={p(lo)} + '%'",
                           "width": f"=({p(hi)} - {p(lo)}) + '%'"}),
                div([], **{"position": "absolute", "top": "-3px", "width": "16px", "height": "16px",
                           "margin-left": "-8px", "border-radius": "50%", "box-sizing": "border-box",
                           "background": color, "border": "2px solid var(--f7-card-bg-color, #fff)",
                           "left": f"={p(v)} + '%'"})],
               **{"position": "relative", "height": "10px", "margin": "12px 4px 6px"})
    ends = div([label(f"='min ' + {dash(disp(lo_item))}"), label(f"='jetzt ' + {dash(disp(now_item))}"),
                label(f"='max ' + {dash(disp(hi_item))}")],
               **{"display": "flex", "justify-content": "space-between", **VT_SUB})
    return vt_tile([vt_title(title), bar_, ends], lo_item, title, color)


def strings_tile(title, items_, names, volts, amps, colors):
    """Strings side by side on one scale, the weaker one's shortfall named."""
    vals = [num(i) for i in items_]
    top = f"(Math.max({', '.join(vals)}, 1) * 1.08)"
    hi, lo = f"Math.max({', '.join(vals)})", f"Math.min({', '.join(vals)})"
    gap = f"(({hi} - {lo}) / Math.max({hi}, 1) * 100)"
    weak = " : ".join(f"{v} === {lo} ? '{n}'" for v, n in zip(vals[:-1], names[:-1])) + f" : '{names[-1]}'"
    word = vt_chip(f"={hi} < 50 ? 'keine Leistung' : ({weak}) + ' ' + Math.round({gap}) + ' % schwächer'",
                f"({hi} < 50 || {gap} < 10) ? 'neutral' : 'warn'")
    rows = []
    for item, name, volt, amp, color in zip(items_, names, volts, amps, colors):
        rows += [label(name, **{"font-size": "12px", "opacity": "0.65"}),
                 track_bar([fill_bar(vt_clamp(f"{num(item)} / {top} * 100"), color, height=14)], height=14),
                 label(f"={dash(disp(item))}", **{"font-size": "12px", "font-weight": "700", "text-align": "right",
                                                    "white-space": "nowrap"}),
                 label(""), label(f"={dash(disp(volt))} + ' · ' + {dash(disp(amp))}",
                                  **{**VT_SUB, "margin-top": "-2px"}), label("")]
    return vt_tile([vt_head(title, word), div(rows, **{"display": "grid", "grid-template-columns": "40px minmax(0, 1fr) auto",
                                                "align-items": "center", "gap": "4px 8px", "margin-top": "8px"})],
                items_[0], title, wide=True, second=phases_popup(items_, names, colors))


# ---------------------------------------------------------------- 08 · flow bands


def flow_cop(title, power, heat, cop_expr=None, unit="kW", factor=0.001, footer=None, still="steht",
             hide_idle=False):
    """Electricity plus ambient heat become heat: band widths by amount, the electricity's share of the heat's
    height, so the widening is the COP; cop_expr the COP beside the title, None where a footer shows the COPs."""
    e, h = f"({num(power)} * {factor})", f"({num(heat)} * {factor})"
    text = (lambda x: power_fmt(f"1000 * {x}")) if unit == "kW" else (lambda x: fixed(x, 1))
    hs = f"({vt_clamp(f'{e} / Math.max({h}, {e}, 0.0001) * 92', 6, 92)})"
    f1 = lambda e_: f"({e_}).toFixed(1)"
    strom = (f"='M70 10 C160 10 160 17 250 17 L250 ' + {f1(f'17 + {hs}')} + ' C160 ' + {f1(f'17 + {hs}')} + "
             f"' 160 ' + {f1(f'10 + {hs}')} + ' 70 ' + {f1(f'10 + {hs}')} + ' Z'")
    umwelt = (f"='M70 ' + {f1(f'24 + {hs}')} + ' C160 ' + {f1(f'24 + {hs}')} + ' 160 ' + {f1(f'17 + {hs}')} + "
              f"' 250 ' + {f1(f'17 + {hs}')} + ' L250 109 C160 109 160 116 70 116 Z'")
    amb = f"Math.max(0, {h} - {e})"
    # the ambient labels' middle, kept inside the drawing when the band is thin at its bottom (COP near 1)
    amb_mid = f"Math.min(108, 24 + {hs} + (92 - {hs}) / 2)"
    texts = [svg("text", x=56, y=f"={f1(f'10 + {hs} / 2 - 1')}", content="Strom", fill="currentColor",
                 **{"font-size": "10.5", "text-anchor": "end", "opacity": "0.65"}),
             svg("text", x=56, y=f"={f1(f'10 + {hs} / 2 + 12')}", content=f"={text(e)}", fill="#ffb74d",
                 **{"font-size": "13", "font-weight": "700", "text-anchor": "end"}),
             svg("text", x=56, y=f"={f1(f'{amb_mid} - 3')}", content="Umwelt", fill="currentColor",
                 **{"font-size": "10.5", "text-anchor": "end", "opacity": "0.65"}),
             svg("text", x=56, y=f"={f1(f'{amb_mid} + 11')}", content=f"={text(amb)}",
                 fill="#4db6ac", **{"font-size": "13", "font-weight": "700", "text-anchor": "end"}),
             svg_text(264, 58, "Wärme", 10.5, anchor="start", opacity="0.65"),
             svg("text", x=264, y=72, content=f"={text(h)}" + ("" if unit == "kW" else f" + ' {unit}'"), fill="#ef5350",
                 **{"font-size": "13", "font-weight": "700"})]
    drawing = svg("svg", [svg("path", d=strom, fill="#fb8c00", **{"fill-opacity": "0.45"}),
                          svg("path", d=umwelt, fill="#26a69a", **{"fill-opacity": "0.4"}),
                          svg("rect", x=62, y=10, width=8, height=f"={f1(hs)}", rx=2, fill="#fb8c00"),
                          svg("rect", x=62, y=f"={f1(f'24 + {hs}')}", width=8, height=f"={f1(f'92 - {hs}')}", rx=2,
                              fill="#26a69a"),
                          svg("rect", x=250, y=17, width=8, height=92, rx=2, fill="#e53935"), *texts],
                  viewBox="0 0 340 126", style={"display": "block", "width": "100%", "height": "auto",
                                                "max-width": "460px", "margin-top": "4px"},
                  visible=f"={h} > {e} && {e} > 0")
    idle = label(still, visible=f"=!({h} > {e} && {e} > 0)", **{**VT_SUB, "margin": "18px 0", "text-align": "center"})
    top_ = vt_head(title, None if cop_expr is None else
                   label(f"='COP ' + {cop_expr}", **{"font-size": "15px", "font-weight": "700", "white-space": "nowrap"}))
    kids = [top_, drawing] + ([] if hide_idle else [idle])
    if footer:
        footer["config"]["visible"] = f"={h} > {e} && {e} > 0"
        kids.append(footer)
    return vt_tile(kids, heat, title, "#e53935", wide=True,
                visible=f"={h} > {e} && {e} > 0" if hide_idle else None)


def flow_split(title, item, parts, unit="kWh", digits=1, source_name="", source_color="#e53935"):
    """A whole fanning out into its two parts, band widths by amount: parts = [(name, expr, colour)]."""
    (an, ae, ac), (bn, be, bc) = parts
    total = f"Math.max({ae} + {be}, 0.0001)"
    ha = f"({vt_clamp(f'{ae} / {total} * 90', 4, 86)})"
    f1 = lambda e_: f"({e_}).toFixed(1)"
    band_a = (f"='M70 17 C160 17 160 10 250 10 L250 ' + {f1(f'10 + {ha}')} + ' C160 ' + {f1(f'10 + {ha}')} + "
              f"' 160 ' + {f1(f'17 + {ha}')} + ' 70 ' + {f1(f'17 + {ha}')} + ' Z'")
    band_b = (f"='M70 ' + {f1(f'17 + {ha}')} + ' C160 ' + {f1(f'17 + {ha}')} + ' 160 ' + {f1(f'24 + {ha}')} + "
              f"' 250 ' + {f1(f'24 + {ha}')} + ' L250 114 C160 114 160 107 70 107 Z'")
    pct_ = lambda e_: f"Math.round({e_} / {total} * 100) + ' %'"
    # the lower part's labels' middle at most 104 of 124: a near-full upper part pushed its value under the edge
    b_mid = f"Math.min(104, 24 + {ha} + (90 - {ha}) / 2)"
    texts = [svg_text(56, 58, source_name, 10.5, anchor="end", opacity="0.65"),
             svg("text", x=56, y=72, content=f"={fixed(f'{ae} + {be}', digits)}", fill=source_color,
                 **{"font-size": "13", "font-weight": "700", "text-anchor": "end"}),
             svg("text", x=264, y=f"={f1(f'10 + {ha} / 2 - 1')}", content=f"='{an} · ' + {pct_(ae)}", fill="currentColor",
                 **{"font-size": "10.5", "opacity": "0.65"}),
             svg("text", x=264, y=f"={f1(f'10 + {ha} / 2 + 13')}", content=f"={fixed(ae, digits)} + ' {unit}'",
                 fill=ac, **{"font-size": "13", "font-weight": "700"}),
             svg("text", x=264, y=f"={f1(f'{b_mid} - 1')}", content=f"='{bn} · ' + {pct_(be)}",
                 fill="currentColor", **{"font-size": "10.5", "opacity": "0.65"}),
             svg("text", x=264, y=f"={f1(f'{b_mid} + 13')}",
                 content=f"={fixed(be, digits)} + ' {unit}'", fill=bc, **{"font-size": "13", "font-weight": "700"})]
    drawing = svg("svg", [svg("path", d=band_a, fill=ac, **{"fill-opacity": "0.45"}),
                          svg("path", d=band_b, fill=bc, **{"fill-opacity": "0.45"}),
                          svg("rect", x=62, y=17, width=8, height=90, rx=2, fill=source_color),
                          svg("rect", x=250, y=10, width=8, height=f"={f1(ha)}", rx=2, fill=ac),
                          svg("rect", x=250, y=f"={f1(f'24 + {ha}')}", width=8, height=f"={f1(f'90 - {ha}')}", rx=2,
                              fill=bc), *texts],
                  viewBox="0 0 360 124", style={"display": "block", "width": "100%", "height": "auto",
                                                "max-width": "480px", "margin-top": "4px"},
                  visible=f"={ae} + {be} > 0.01")
    idle = label("noch keine Wärme heute", visible=f"=!({ae} + {be} > 0.01)",
                 **{**VT_SUB, "margin": "18px 0", "text-align": "center"})
    return vt_tile([vt_title(title), drawing, idle], item, title, source_color, wide=True)


# ---------------------------------------------------------------- 11 · pictures


def cells_tile(title, item, color, n=10, sub=None, pct_expr=None):
    """A battery of n cells, as many lit as its charge fills, the last one partly."""
    p = pct_expr or num(item)
    w = 238 / n
    rects = [svg("rect", x=round(8 + i * w, 1), y=8, width=round(w - 4, 1), height=32, rx=3, fill=color,
                 **{"fill-opacity": f"={p} >= {(i + 1) * 100 / n:g} ? 1 : {p} > {i * 100 / n:g} ? 0.55 : 0.15"})
             for i in range(n)]
    drawing = svg("svg", [svg("rect", x=1, y=2, width=250, height=44, rx=8, fill="none", stroke=color,
                              **{"stroke-width": "2"}),
                          svg("rect", x=253, y=16, width=6, height=16, rx=2, fill=color), *rects],
                  viewBox="0 0 262 48", style={"display": "block", "width": "100%", "height": "auto",
                                               "max-width": "300px", "margin-top": "8px"})
    kids = [vt_head(title, vt_value(f"={dash(disp(item))}", **{"font-size": "18px"})), drawing]
    if sub:
        kids.append(label(sub, **{**VT_SUB, "margin-top": "6px"}))
    return vt_tile(kids, item, title, color)


def tank_color(expr):
    return f"({expr} > 50 ? '#e57373' : {expr} >= 40 ? '#fb8c00' : {expr} >= 35 ? '#fbc02d' : '#64b5f6')"


def tank_tile(title, item, set_item):
    """The hot water tank in layers, its top in the colour of its temperature (as in the heating card), the
    setpoint beside it."""
    t = num(item)
    # an id of its own per item, which names no item (widgets may not), so two tanks on a page keep their gradients
    gid = "tk-" + hashlib.sha1(item.encode()).hexdigest()[:8]
    top = tank_color(t)
    drawing = svg("svg", [svg("defs", [svg("linearGradient", [
        svg("stop", offset="0", **{"stop-color": f"={top}"}), svg("stop", offset="0.52", **{"stop-color": f"={top}"}),
        svg("stop", offset="0.52", **{"stop-color": "#ffcc80"}), svg("stop", offset="0.76", **{"stop-color": "#ffcc80"}),
        svg("stop", offset="0.76", **{"stop-color": "#bbdefb"}), svg("stop", offset="1", **{"stop-color": "#bbdefb"})],
        id=gid, x1="0", x2="0", y1="0", y2="1")]),
        svg("rect", x=8, y=6, width=54, height=108, rx=16, fill=f"url(#{gid})", stroke="currentColor",
            **{"fill-opacity": "0.85", "stroke-opacity": "0.3", "stroke-width": "1.5"})],
        viewBox="0 0 70 120", style={"width": "44px", "height": "auto", "flex": "0 0 auto"})
    d = f"({t} - {num(set_item)})"
    word = vt_chip(f"={d} >= 0 ? 'über Soll' : 'unter Soll'", f"{d} >= 0 ? 'good' : 'warn'")
    texts = div([vt_title(title), vt_value(f"={dash(disp(item))}"),
                 label(f"='Soll ' + {dash(disp(set_item))} + ' · ' + {vt_signed(d, 1, 'K')}", **VT_SUB),
                 div([word], **{"margin-top": "6px"})], **{"min-width": "0"})
    # a tap shows the setpoint beside the temperature and dashed under its course, as setpoint_tile()'s
    return vt_tile([div([drawing, texts], **{"display": "flex", "align-items": "center", "gap": "14px"})], item, title,
                   DHW_C, second={"item2": set_item, "name": "Temperatur", "name2": "Soll", "color": DHW_C,
                                  "color2": DHW_C, "dashed2": True, "scale": True})


def levels_tile(title, item, names, color, sub=None, value_expr=None, idx=None):
    """A level as rising bars, as many lit as the level: names = [(state, word)] from the lowest; idx: the level as
    an expression (1 to len(names), 0 for none) instead of the item's state."""
    n = len(names)
    if idx is None:
        idx = " : ".join(f"items.{item}.state === '{s_}' ? {i + 1}" for i, (s_, _) in enumerate(names)) + " : 0"
    idx = f"({idx})"
    word = "[" + ", ".join(["'–'"] + [js_str(w) for _, w in names]) + f"][{idx}]"
    w, gap = 12, 5
    bars = [svg("rect", x=2 + i * (w + gap), y=round(40 - 10 - 26 * (i + 1) / n, 1), width=w,
                height=round(10 + 26 * (i + 1) / n, 1), rx=3, fill=color,
                **{"fill-opacity": f"={idx} > {i} ? 1 : 0.18"}) for i in range(n)]
    kids = [vt_title(title), vt_value(value_expr or f"={word}", **{"font-size": "17px", "overflow": "hidden",
                                                                       "text-overflow": "ellipsis"})]
    if sub:
        kids.append(label(sub, **VT_SUB))
    vw = 4 + n * (w + gap)
    return vt_tile([div([svg("svg", bars, viewBox=f"0 0 {vw} 42", style={"width": f"{vw}px", "height": "auto",
                                                                       "flex": "0 0 auto"}),
                      div(kids, **{"min-width": "0"})], **{"display": "flex", "align-items": "center", "gap": "12px"})],
                item, title, color)


def tub(x, fill_expr, cid):
    body = "M4 14 H56 V22 C56 31 49 36 40 36 H20 C11 36 4 31 4 22 Z"
    return svg("g", [svg("rect", x=4, y=f"=(36 - 22 * {vt_clamp(fill_expr, 0, 1)}).toFixed(1)", width=52,
                         height=f"=(22 * {vt_clamp(fill_expr, 0, 1)}).toFixed(1)", fill="#42a5f5",
                         **{"fill-opacity": "0.8", "clip-path": f"url(#{cid})"}),
                     svg("path", d=body, fill="none", stroke="#64b5f6", **{"stroke-width": "1.6"}),
                     svg("path", d="M2 14 H58 M12 14 V7 C12 4 15 3 18 4 M14 36 L12 41 M46 36 L48 41", fill="none",
                         stroke="#64b5f6", **{"stroke-width": "1.6", "stroke-linecap": "round"})],
               transform=f"translate({x} 0)")


def tubs(liters_expr, per=150, n=6):
    """Bath tubs of per litres, filled as far as the litres reach (n drawn)."""
    cid = "tub-clip"
    body = "M4 14 H56 V22 C56 31 49 36 40 36 H20 C11 36 4 31 4 22 Z"
    return svg("svg", [svg("defs", [svg("clipPath", [svg("path", d=body)], id=cid)]),
                       *[tub(i * 66, f"({liters_expr} / {per} - {i})", cid) for i in range(n)]],
               viewBox=f"0 0 {n * 66} 44", style={"display": "block", "width": "100%", "height": "auto",
                                                  "max-width": "360px", "margin-top": "8px"})


def counter_tile(title, item, ints, decs, unit, factor=1, sub=None, size=24, wide=False, below=()):
    """A meter's reading on rollers, black for the whole, red for the fraction (none with decs 0); below: parts
    under the rollers."""
    v = f"({num(item)} * {factor})"
    whole = f"('0000000000' + Math.floor({v})).slice(-{ints})"
    frac = f"({v} - Math.floor({v})).toFixed({decs}).slice(2)"
    w, h = round(size * 1.08), round(size * 1.58)
    def roller(text, red):
        bg = ("linear-gradient(#3a0606, #8e1b1b 28%, #8e1b1b 72%, #3a0606)" if red else
              "linear-gradient(#050505, #2b2b2e 28%, #2b2b2e 72%, #050505)")
        return label(text, **{"width": f"{w}px", "height": f"{h}px", "line-height": f"{h}px", "text-align": "center",
                              "border-radius": "3px", "background": bg, "color": "#ffffff", "font-weight": "700",
                              "font-size": f"{size}px", "font-variant-numeric": "tabular-nums"})
    rollers = [roller(f"={whole}.charAt({k})", False) for k in range(ints)]
    if decs:
        rollers.append(div([], **{"width": "3px"}))
        rollers += [roller(f"={frac}.charAt({k})", True) for k in range(decs)]
    meter = div([div(rollers, **{"display": "inline-flex", "gap": "3px", "padding": "5px", "background": "#0b0b0c",
                                 "border-radius": "8px", "border": "1px solid rgba(127, 127, 127, 0.35)"}),
                 label(unit, **{"font-size": "13px", "opacity": "0.7"})],
                **{"display": "flex", "align-items": "center", "gap": "8px", "margin-top": "8px", "flex-wrap": "wrap"})
    kids = [vt_title(title), meter, *below]
    if sub:
        kids.append(label(sub, **{**VT_SUB, "margin-top": "6px"}))
    # wider than a column of about 200 px: the whole row
    return vt_tile(kids, item, title, wide=wide or (ints + decs) * (w + 3) + 16 > 200)


def meter_dials(value, decs):
    """A meter's fraction as its red pointers, one dial per decimal (0,1 to 0,0001 m³ on the water meter, left to
    right): white faces numbered 0 to 9 clockwise from the top, each pointer turned to its place of the reading as
    the gearing turns it, so it stands between two numbers (user, 2026-10-08: as on the meter picture)."""
    step, r, cy = 50, 20, 34
    parts = []
    for k in range(1, decs + 1):
        cx = step * (k - 1) + step // 2
        place = f"((({value} * {10 ** k}) % 10 + 10) % 10)"
        numbers = [svg("text", x=round(cx + 13 * math.sin(math.radians(36 * d)), 2),
                       y=round(cy - 13 * math.cos(math.radians(36 * d)) + 2.4, 2), content=str(d), fill="#263238",
                       **{"font-size": 6.6, "font-weight": "700", "text-anchor": "middle"}) for d in range(10)]
        ticks = [svg("line", x1=round(cx + 17.6 * math.sin(a), 2), y1=round(cy - 17.6 * math.cos(a), 2),
                     x2=round(cx + 19.4 * math.sin(a), 2), y2=round(cy - 19.4 * math.cos(a), 2),
                     **stroke(0.9, "#263238")) for a in (math.radians(36 * d) for d in range(10))]
        pointer = svg("path", d=f"M{cx - 3.4},{cy} L{cx},{cy - 18} L{cx + 3.4},{cy} L{cx},{cy + 4.5} Z",
                      fill="#e53935", **{"fill-opacity": "0.9",
                                         "transform": f"='rotate(' + ({place} * 36).toFixed(1) + ' {cx} {cy})'"})
        parts += [svg_text(cx, 8, f"×0,{'0' * (k - 1)}1", 8.5, opacity="0.65"),
                  svg("circle", cx=cx, cy=cy, r=r, fill="#fafafa", stroke="rgba(127, 127, 127, 0.45)",
                      **{"stroke-width": 1.2}),
                  *ticks, *numbers, pointer, svg("circle", cx=cx, cy=cy, r=2, fill="#263238")]
    return svg("svg", parts, viewBox=f"0 0 {step * decs} {cy + r + 1}",
               style={"display": "block", "width": "100%", "height": "auto", "max-width": f"{step * decs * 1.3:g}px",
                      "margin-top": "10px"})


def counters_tile(title, a, b, a_name, b_name, ints, decs, unit, sub):
    """Two meters side by side, as charged and discharged."""
    def one(item, name):
        c = counter_tile(name, item, ints, decs, unit, size=17)
        c["config"]["style"] = {"min-width": "0"}
        return c
    return vt_tile([vt_title(title), div([one(a, a_name), one(b, b_name)],
                                             **{"display": "flex", "flex-wrap": "wrap", "gap": "6px 18px"}),
                 label(sub, **{**VT_SUB, "margin-top": "6px"})], a, title, wide=True)


def dots_tile(title, online, total, color):
    """Optimizers as dots, lit while online."""
    n = 14
    ds = [svg("circle", cx=8 + i * 16, cy=8, r=5.5, fill=color,
              **{"fill-opacity": f"={num(online)} > {i} ? 1 : 0.16"},
              visible=f"={num(total)} > {i}") for i in range(n)]
    return vt_tile([vt_head(title, vt_value(f"={dash(disp(online))} + ' / ' + {dash(disp(total))}", **{"font-size": "18px"})),
                 svg("svg", ds, viewBox=f"0 0 {n * 16} 16", style={"display": "block", "width": "100%", "height": "auto",
                                                                  "max-width": "300px", "margin-top": "10px"})],
                online, title, color)


def ok_tile(title, item, ok_expr):
    good = f"({ok_expr})"
    return vt_tile([vt_head(title, vt_chip(f"={good} ? 'kein Fehler' : 'Fehler'", f"{good} ? 'good' : 'bad'")),
                 vt_value(f"={good} ? '–' : {dash(disp(item))}", **{"font-size": "16px", "white-space": "normal"})],
                item, title)


def cycle_tile(title, item, switch="heatpump_cycle_management"):
    """The cycle guard (rule heatpump_cycle_management) as the heating card's line shows it, under Betrieb on the heat
    pump's page (user, 2026-10-13): a pill whether it pauses the heating's starts after a stop (item, the kelvins the
    leaving water offset is lowered by, above 0), waits for the next stop or is switched off, and while it pauses by how
    much the leaving water setpoint is lowered, as large as its neighbours' values; a tap opens the lock's history."""
    paused, on = f"({num(item)} > 0)", f"(items.{switch}.state === 'ON')"
    word = f"={paused} ? 'Pause' : {on} ? 'bereit' : 'aus'"
    return vt_tile([vt_head(title, vt_chip(word, f"{paused} ? 'info' : {on} ? 'good' : 'neutral'")),
                 vt_value(f"={paused} ? '−' + {fixed(num(item), 0)} + ' K' : '–'"),
                 label("Vorlauf-Soll gesenkt", f"={paused}", **VT_SUB)],
                item, title)


# ---------------------------------------------------------------- 13 · time


def age_tile(title, item, interval):
    """How long ago a time stamp lies, its ring emptying over the interval in which a new one is due."""
    ok = f"(!['NULL', 'UNDEF'].includes(items.{item}.state))"
    age = f"Math.max(0, dayjs().diff(dayjs(items.{item}.state), 'minute'))"
    text = (f"={ok} ? (({age}) < 1 ? 'gerade eben' : ({age}) < 60 ? 'vor ' + ({age}) + ' min' : ({age}) < 1440 ? "
            f"'vor ' + Math.floor(({age}) / 60) + ':' + ('0' + ({age}) % 60).slice(-2) + ' h' : "
            f"dayjs(items.{item}.state).format('dd D.M. HH:mm')) : '–'")
    fresh = f"({ok} ? 100 - {vt_clamp(f'{age} / {interval} * 100')} : 0)"
    cls = f"(({age}) <= {interval} * 1.5 ? 'good' : 'warn')"
    texts = [vt_title(title), vt_value(text, **{"font-size": "18px"}),
             label(f"={ok} ? dayjs(items.{item}.state).format('HH:mm') + ' Uhr' : ''", **VT_SUB)]
    return vt_tile([div([ring_svg(fresh, "=" + cls_color(cls), size=40), div(texts, **{"min-width": "0"})],
                     **{"display": "flex", "align-items": "center", "gap": "12px"})], item, title)


def countdown_tile(title, item, none_text="keine"):
    ok = f"(!['NULL', 'UNDEF'].includes(items.{item}.state) && dayjs(items.{item}.state).isAfter(dayjs()))"
    left = f"Math.max(0, dayjs(items.{item}.state).diff(dayjs(), 'minute'))"
    text = (f"={ok} ? 'in ' + (({left}) < 60 ? ({left}) + ' min' : Math.floor(({left}) / 60) + ':' + "
            f"('0' + ({left}) % 60).slice(-2) + ' h') : '{none_text}'")
    return vt_tile([vt_title(title), vt_value(text, **{"font-size": "18px"}),
                 label(f"={ok} ? 'um ' + dayjs(items.{item}.state).format('dd HH:mm') : ''", **VT_SUB)], item, title)




def sun_tile(title, start, stop, peak, power_item):
    """The inverter's day as a sun arc from its start to its end (estimated mirror-symmetric around the solar noon
    while it runs), the sun at the present with the power beside it, the day's peak named; a tap opens the sun's day
    (sun_popup_blocks())."""
    ok = lambda i: f"(!['NULL', 'UNDEF'].includes(items.{i}.state) && dayjs(items.{i}.state).isSame(dayjs(), 'day'))"
    mins = lambda d: f"({d}.hour() * 60 + {d}.minute())"
    t0 = f"({ok(start)} ? {mins(f'dayjs(items.{start}.state)')} : 420)"
    # the solar noon with the equation of time (sun_js()): without it the estimated end lay up to half an hour off
    noon = f"({sun_js()}).noon"
    now = mins("dayjs()")
    # while it runs past that estimate (after a late start, or with the west plane's evening sun) the end 5 minutes
    # ahead, not in the past; but no later than 15 minutes after sunset: with the battery the inverter stays on the
    # grid at night and reports no end, so the end ran on into the night and the sun sat on its label (user,
    # 2026-11-07: 22:06)
    sunset = f"({sun_js()}).set"
    t1 = (f"({ok(stop)} ? {mins(f'dayjs(items.{stop}.state)')} : "
          f"Math.min(Math.max(2 * {noon} - {t0}, {now} + 5), {sunset} + 15))")
    X = lambda m: f"(14 + 432 * (({m}) - {SUN_LO}) / {SUN_HI - SUN_LO})"
    cx, rx = f"(({X(t0)} + {X(t1)}) / 2)", f"(({X(t1)} - {X(t0)}) / 2)"
    xn = f"Math.max({X(t0)}, Math.min({X(t1)}, {X(now)}))"
    yn = f"(96 - 64 * Math.sqrt(Math.max(0, 1 - Math.pow(({xn} - {cx}) / {rx}, 2))))"
    f1 = lambda e: f"({e}).toFixed(1)"
    done = f"'M' + {f1(X(t0))} + ' 96 A' + {f1(rx)} + ' 64 0 0 1 ' + {f1(xn)} + ' ' + {f1(yn)}"
    rest = f"='M' + {f1(xn)} + ' ' + {f1(yn)} + ' A' + {f1(rx)} + ' 64 0 0 1 ' + {f1(X(t1))} + ' 96'"
    # whole minutes first: an estimated end (mirrored round the solar noon) is fractional and read 18:60
    hm_ = lambda m: f"((r) => Math.floor(r / 60) + ':' + ('0' + r % 60).slice(-2))(Math.round({m}))"
    up = f"({ok(start)} && {now} < {t1})"
    hours = list(range(-(-SUN_LO // 180) * 3, SUN_HI // 60 + 1, 3))  # every 3 h within the scale
    # start and end 20 off the arc's feet, kept inside the drawing (0..470; the end's label ~37 wide)
    sx, ex = f"Math.max(32, {X(t0)} - 20)", f"Math.min(432, {X(t1)} + 20)"
    # the power toward the arc's middle, so near a foot it stays off the start's or the end's label, and at a foot
    # above the base line (user, 2026-11-07: "überlagert die Texte")
    right_side = f"({xn} > {cx})"
    kids = [svg("path", d=f"={done} + ' L' + {f1(xn)} + ' 96 Z'", fill="#ffb300", **{"fill-opacity": "0.12"},
                visible=f"={ok(start)}"),
            svg("path", d=f"={done}", fill="none", stroke="#ffb300", **{"stroke-width": "2.5", "stroke-linecap": "round"},
                visible=f"={ok(start)}"),
            svg("path", d=rest, fill="none", stroke="#ffb300",
                **{"stroke-opacity": "0.5", "stroke-width": "2", "stroke-dasharray": "3 4"}, visible=f"={ok(start)}"),
            svg("line", x1=14, y1=96, x2=446, y2=96, stroke="currentColor", **{"stroke-opacity": "0.2",
                                                                             "stroke-width": "1.5"}),
            *[svg_text(round(14 + 432 * (h * 60 - SUN_LO) / (SUN_HI - SUN_LO), 1), 114,
                       f"{h}" + (" Uhr" if h == hours[-1] else ""), 11, opacity="0.5") for h in hours],
            # start and end outside the arc's feet, the word over the time: inside them the steep curve crossed
            # the text (user, 2026-10-07); 20 off the feet, as the sun's halo (r 13) reached the text in the last
            # minutes before the end and the first after the start
            svg_text(f"={f1(sx)}", 81, "Start", 11, anchor="end", opacity="0.6"),
            svg_text(f"={f1(sx)}", 94, f"={hm_(t0)}", 12.5, weight="700", anchor="end", opacity="0.9"),
            svg_text(f"={f1(ex)}", 81, f"={ok(stop)} ? 'Ende' : 'Ende ≈'", 11, anchor="start",
                     opacity="0.6"),
            svg_text(f"={f1(ex)}", 94, f"={hm_(t1)}", 12.5, weight="700", anchor="start",
                     opacity=f"={ok(stop)} ? '0.9' : '0.7'"),
            svg("circle", cx=f"={f1(xn)}", cy=f"={f1(yn)}", r=13, fill="#ffb300", **{"fill-opacity": "0.22"},
                visible=f"={up}"),
            svg("circle", cx=f"={f1(xn)}", cy=f"={f1(yn)}", r=8, fill="#ffb300", visible=f"={up}"),
            svg_text(f"={f1(f'{xn} + ({right_side} ? -18 : 18)')}", f"={f1(f'Math.min({yn} + 4, 88)')}",
                       f"={dash(disp(power_item))}", 13, weight="700", anchor=f"={right_side} ? 'end' : 'start'")]
    kids[-1]["config"]["visible"] = f"={up}"
    word = vt_chip(f"='Spitze ' + {dash(disp(peak))}", "'neutral'")
    return vt_tile([vt_head(title, word), svg("svg", kids, viewBox="0 0 470 118",
                                        style={"display": "block", "width": "100%", "height": "auto",
                                               "max-width": "560px", "margin": "4px auto 0"}),
                    page_link({"position": "absolute", "inset": "0", "display": "block", "border-radius": "12px"},
                              SUN_POPUP)], wide=True)


SUN_POPUP = "pv_sun"


def sun_popup_blocks():
    """The sun arc's popup (user, 2026-10-22: the start time's item popup was "komplett sinnlos", the popup could
    show something useful, "nicht so kompliziert, keine neuen Items oder Regeln"): the inverter's run today against
    the daylight, the daylight and how it changed since yesterday, the sun's highest point today and over the year, and
    the next solstice, all from the inverter's start and end times and sun_js()."""
    start, stop = "huawei_inverter_startup_time", "huawei_inverter_shutdown_time"
    today = lambda i: f"(!['NULL', 'UNDEF'].includes(items.{i}.state) && dayjs(items.{i}.state).isSame(dayjs(), 'day'))"
    mins = lambda i: f"(dayjs(items.{i}.state).hour() * 60 + dayjs(items.{i}.state).minute())"
    up, ended = today(start), f"({today(stop)} && {mins(stop)} > {mins(start)})"
    # without a reported end as the sun arc: the run lasts at most until 15 minutes after sunset (the inverter stays on
    # the grid at night with the battery), after that the end an estimate (user, 2026-11-07)
    now_m, late = "(dayjs().hour() * 60 + dayjs().minute())", f"(({sun_js()}).set + 15)"
    over = f"(!{ended} && {now_m} >= {late})"
    run = f"(({ended} ? {mins(stop)} : Math.min({now_m}, {late})) - {mins(start)})"
    with_sun = lambda body, day="dayjs()": f"=((s) => {body})({sun_js(day)})"
    yesterday = sun_js("dayjs().subtract(1, 'day')")
    change = (f"((x) => (Math.abs(x)).toLocaleString('de-AT', {{minimumFractionDigits: 1, maximumFractionDigits: 1}}) "
              f"+ ' min ' + (x < 0 ? 'kürzer' : 'länger') + ' als gestern')")
    lat = (openhab_location() or (45.0, 15.0))[0]
    # the solstices on 21 June and 21 December, a day off in some years
    solstice = ("[dayjs().month(5).date(21), dayjs().month(11).date(21), dayjs().add(1, 'year').month(5).date(21)]"
                ".find((x) => !x.isBefore(dayjs(), 'day'))")
    days = f"({solstice}.diff(dayjs().startOf('day'), 'day'))"

    def tile(title, value, *lines):
        return vt_tile([vt_title(title), vt_value(value), *[label(line, **VT_SUB) for line in lines]])
    tiles = [tile("Laufzeit heute", f"={up} ? ({over} ? '≈ ' : '') + {hm_js(run)} + ' h' : '–'",
                  f"={up} ? {hm_js(mins(start))} + ' – ' + ({ended} ? {hm_js(mins(stop))} : {over} ? "
                  f"'≈ ' + {hm_js(late)} : 'jetzt') : 'noch nicht gestartet'",
                  with_sun(f"{up} ? ({ended} || {over} ? '' : 'bisher ') + "
                           f"Math.round(100 * {run} / (s.set - s.rise)) + ' % des Tageslichts' : ''")),
             tile("Tageslicht", with_sun(f"{hm_js('s.set - s.rise')} + ' h'"),
                  with_sun(f"'Aufgang ' + {hm_js('s.rise')} + ' · Untergang ' + {hm_js('s.set')}"),
                  with_sun(f"((y) => {change}((s.set - s.rise) - (y.set - y.rise)))({yesterday})")),
             tile("Sonne am höchsten", with_sun(f"{hm_js('s.noon')} + ' Uhr'"),
                  with_sun("Math.round(s.elev) + '° über dem Horizont'"),
                  f"im Juni bis {round(90 - lat + 23.44)}°, im Dezember {round(90 - lat - 23.44)}°"),
             tile("Sonnenwende", f"={days} === 0 ? 'heute' : 'in ' + {days} + ({days} === 1 ? ' Tag' : ' Tagen')",
                  f"={solstice}.format('D.M.') + ({solstice}.month() === 11 ? ', kürzester Tag' : ', längster Tag')",
                  with_sun(f"{hm_js('s.set - s.rise')} + ' h Tageslicht'", solstice))]
    return [block(row(full(card("Heute", [vt_grid(tiles)]))))]


def price_strip(title, price, cheap_hour, dear_hour):
    """The hourly prices ahead as bars in the price colours, the present dashed, the cheapest and dearest hours
    named with how long until them."""
    track_history(price, f=[2, 40])
    rows = f"((({vt_hv(price, 'f')}) || []))"
    n = 42
    count = f"Math.max(1, {rows}.length)"
    slot = f"(432 / {count})"
    bars = []
    for i in range(n):
        r_ = f"({rows}[{i}] || [0, 0])"
        v = f"({r_}[1])"
        h = f"({vt_clamp(f'{v} / 0.55 * 50', 1, 50)})"
        bars.append(svg("rect", x=f"=(14 + {i} * {slot} + 0.6).toFixed(2)", y=f"=(66 - {h}).toFixed(1)",
                        width=f"=Math.max(1, {slot} - 1.2).toFixed(2)", height=f"=({h}).toFixed(1)", rx=1.5,
                        fill=f"={v} < 0.2 ? '#43a047' : {v} < 0.3 ? '#fb8c00' : '#e53935'",
                        **{"fill-opacity": f"=dayjs.unix({r_}[0]).add(1, 'hour').isBefore(dayjs()) ? 0.4 : 1"},
                        visible=f"={rows}.length > {i}"))
    t0 = f"({rows}.length ? {rows}[0][0] : 0)"
    X = lambda unix: f"(14 + 432 * (({unix}) - {t0}) / ({count} * 3600))"
    now_x = X("dayjs().unix()")
    def mark(item, color, word):
        x = f"Math.max(30, Math.min(430, {X(f'dayjs(items.{item}.state).unix() + 1800')}))"
        shown = f"={rows}.length > 0 && dayjs(items.{item}.state).unix() >= {t0}"
        icon = glyph(f"=({x} - 15).toFixed(1)", 8, word, 13, color)
        icon["config"]["visible"] = shown
        return svg("g", [icon, svg("text", x=f"=({x} - 7).toFixed(1)", y=12,
                                   content=f"=dayjs(items.{item}.state).format('HH:mm')", fill=color,
                                   **{"font-size": "12", "font-weight": "700"})], visible=shown)
    midnight = X("dayjs().add(1, 'day').startOf('day').unix()")
    kids = [*bars,
            svg("line", x1=f"={midnight}.toFixed(1)", x2=f"={midnight}.toFixed(1)", y1=16, y2=68,
                stroke="currentColor", **{"stroke-opacity": "0.25"}),
            svg_text(f"=({midnight} + 4).toFixed(1)", 82, "=dayjs().add(1, 'day').format('dddd')", 11,
                       anchor="start", opacity="0.6"),
            svg_text(14, 82, "heute", 11, anchor="start", opacity="0.6"),
            svg("line", x1=f"={now_x}.toFixed(1)", x2=f"={now_x}.toFixed(1)", y1=16, y2=68, stroke="currentColor",
                **{"stroke-width": "1.2", "stroke-dasharray": "3 2"}),
            mark(cheap_hour, "#43a047", "arrow_downward"), mark(dear_hour, "#e53935", "arrow_upward")]
    def until(item, word):
        left = f"Math.max(0, dayjs(items.{item}.state).diff(dayjs(), 'minute'))"
        return label(f"='{word} ' + dayjs(items.{item}.state).format('dd HH:mm') + (({left}) > 0 ? ' · in ' + "
                     f"Math.floor(({left}) / 60) + ':' + ('0' + ({left}) % 60).slice(-2) + ' h' : ' · jetzt')",
                     **{"font-size": "12px"})
    return vt_tile([vt_title(title),
                 svg("svg", kids, viewBox="0 0 460 88", style={"display": "block", "width": "100%", "height": "auto",
                                                               "max-width": "560px", "margin": "6px auto 0"}),
                 div([until(cheap_hour, "Günstigste Stunde"), until(dear_hour, "Teuerste Stunde")],
                     **{"display": "flex", "flex-wrap": "wrap", "gap": "4px 20px", "opacity": "0.85"})],
                price, title, wide=True)


def program_tile(title, p):
    """A Miele programme from its start to its end as a bar, the present as a dot, its start and the elapsed and
    remaining time below, its end large (only there, user 2026-11-20)."""
    running = f"(['NULL', 'UNDEF'].includes(items.{p}_program_finished_time.state) === false && {num(p + '_program_remaining_time')} > 0)"
    el, rest = num(p + "_program_elapsed_time"), num(p + "_program_remaining_time")
    share = f"({vt_clamp(f'{el} / Math.max(1, {el} + {rest}) * 100')})"
    d = lambda s: (f"(({s}) >= 3600 ? Math.floor(({s}) / 3600) + ':' + ('0' + Math.floor(({s}) % 3600 / 60)).slice(-2) "
                   f"+ ' h' : Math.ceil(({s}) / 60) + ' min')")
    bar_ = div([fill_bar(share, "#42a5f5", height=10),
                div([], **{"position": "absolute", "top": "-3px", "width": "16px", "height": "16px",
                           "margin-left": "-8px", "border-radius": "50%", "box-sizing": "border-box",
                           "background": "#42a5f5", "border": "2px solid var(--f7-card-bg-color, #fff)",
                           "left": f"={share} + '%'"})],
               **{"position": "relative", "height": "10px", "margin": "12px 4px 6px",
                  "background": "rgba(127, 127, 127, 0.18)", "border-radius": "5px"})
    ends = div([label(f"='Start ' + dayjs().subtract({el}, 'second').format('HH:mm')"),
                label(f"='seit ' + {d(el)} + ' · noch ' + {d(rest)}")],
               **{"display": "flex", "justify-content": "space-between", "gap": "8px", **VT_SUB})
    kids = [vt_head(title, vt_chip(f"=Math.round({share}) + ' %'", "'info'")),
            vt_value(f"='fertig um ' + dayjs(items.{p}_program_finished_time.state).format('HH:mm')"), bar_, ends]
    idle = [vt_title(title), vt_value("kein Programm", **{"font-size": "16px", "opacity": "0.6"})]
    return [vt_tile(kids, p + "_program_progress", title, wide=True, visible=f"={running}"),
            vt_tile(idle, p + "_program_progress", title, visible=f"=!{running}")]


# ---------------------------------------------------------------- 14 · phases


def direction_rows(vals, names, top, unit, digits, one_sided=False):
    """Values per phase as bars around a middle line: export (negative) to the left in green, import to the right in
    red; one_sided: amounts only, to the right in the neutral colour."""
    rows = []
    for v, n in zip(vals, names):
        share = f"({vt_clamp(f'Math.abs({v}) / {top} * 100')}).toFixed(1)"
        right = div([div([], **{"height": "14px", "border-radius": "0 4px 4px 0",
                                "background": "#7986cb" if one_sided else "#e57373",
                                "width": f"={share} + '%'" if one_sided else f"={v} > 0 ? {share} + '%' : '0%'"})],
                    **{"border-left": "1.5px solid rgba(127, 127, 127, 0.7)"})
        shown = f"={fixed(f'Math.abs({v})', digits)} + ' {unit}'" if one_sided else f"={vt_signed(v, digits, unit)}"
        cells = [label(n, **{"font-size": "11px", "opacity": "0.65"})]
        if not one_sided:
            cells.append(div([div([], **{"height": "14px", "border-radius": "4px 0 0 4px", "background": "#81c784",
                                         "width": f"={v} < 0 ? {share} + '%' : '0%'"})],
                             **{"display": "flex", "justify-content": "flex-end"}))
        cells += [right, label(shown, **{"font-size": "11px", "font-weight": "600", "text-align": "right",
                                         "white-space": "nowrap"})]
        rows += cells
    columns = "24px 1fr 64px" if one_sided else "24px 1fr 1fr 64px"
    return div(rows, **{"display": "grid", "grid-template-columns": columns, "align-items": "center",
                        "gap": "6px 0", "column-gap": "6px"})


def direction_words():
    return div([div([vt_icon("arrow_back"), label("Einspeisung")],
                    **{"display": "flex", "align-items": "center", "gap": "3px", "color": "=" + cls_color("'good'")}),
                div([label("Bezug"), vt_icon("arrow_forward")],
                    **{"display": "flex", "align-items": "center", "gap": "3px", "color": "=" + cls_color("'bad'")})],
               **{"display": "flex", "justify-content": "space-around", "font-size": "10.5px", "margin": "6px 0 2px"})


def phase_power(title, items_, names):
    """Power per phase around a middle line, its sum beside the title: values only, the currents judge imbalance."""
    vals = [num(i) for i in items_]
    top = f"(Math.max(50, {', '.join(f'Math.abs({v})' for v in vals)}) * 1.15)"
    total = " + ".join(vals)
    return vt_tile([vt_head(title, vt_chip(f"='Σ ' + {vt_signed(f'({total})', 0, 'W')}")), direction_words(),
                 direction_rows(vals, names, top, "W", 0)], items_[0], title, second=phases_popup(items_, names))


def phase_volts(title, items_, names):
    lo, hi = 200, 260
    y = lambda e: f"(110 - {vt_clamp(f'(({e}) - {lo}) / {hi - lo} * 100', 0, 100)})"
    kids = [svg("rect", x=14, y=21.7, width=100, height=76.6, rx=4, fill="#66bb6a", **{"fill-opacity": "0.12"}),
            svg("line", x1=14, y1=60, x2=114, y2=60, stroke="currentColor",
                **{"stroke-opacity": "0.4", "stroke-dasharray": "3 3"}),
            svg_text(117, 63, "230", 8.5, anchor="start", opacity="0.6"),
            svg_text(117, 25, "253", 8, anchor="start", opacity="0.6"),
            svg_text(117, 101, "207", 8, anchor="start", opacity="0.6")]
    ok = []
    for k, (item, n) in enumerate(zip(items_, names)):
        x = 28 + 32 * k
        v = num(item)
        ok.append(f"({v} >= 207 && {v} <= 253)")
        kids += [svg("rect", x=x, y=f"={y(v)}.toFixed(1)", width=22, height=f"=(110 - {y(v)}).toFixed(1)", rx=3,
                     fill="#7986cb"),
                 svg_text(x + 11, f"=({y(v)} - 5).toFixed(1)", f"={fixed(v, 1)}", 9),
                 svg_text(x + 11, 122, n, 9, opacity="0.65")]
    inside = " && ".join(ok)
    return vt_tile([vt_head(title, vt_chip(f"={inside} ? 'im Band ± 10 %' : 'außerhalb'", f"{inside} ? 'good' : 'bad'")),
                 svg("svg", kids, viewBox="0 0 140 126", style={"display": "block", "width": "100%", "height": "auto",
                                                               "max-width": "220px", "margin": "4px auto 0"})],
                items_[0], title, second=phases_popup(items_, names, scale=True))


def phase_amps(title, items_, names, neutral=None, powers=None):
    """Current per phase. With the phases' active powers (a meter) each current carries their direction, |I| with
    the sign of P (the Huawei meter signs currents, SmartPi gives amounts; the sign of SmartPi's cos φ contradicts its
    power's in 5-8 % of readings), drawn around a middle line like the power; imbalance is the spread of these signed
    currents: below 10 A even, below 20 A raised, from 20 A (about 4.6 kVA) an imbalance. Without powers (the PV
    inverter, which only feeds in) amounts to one side and their spread without a verdict."""
    if powers:
        vals = [f"(Math.abs({num(i)}) * ({num(p_)} < 0 ? -1 : 1))" for i, p_ in zip(items_, powers)]
    else:
        vals = [f"Math.abs({num(i)})" for i in items_]
    top = f"(Math.max(1, {', '.join(f'Math.abs({v})' for v in vals)}) * 1.15)"
    spread_ = f"(Math.max({', '.join(vals)}) - Math.min({', '.join(vals)}))"
    spread_text = f"'Spanne ' + {fixed(spread_, 2 if not powers else 1)} + ' A'"
    if powers:
        word = vt_chip(f"={spread_} < 10 ? 'ausgeglichen' : {spread_} < 20 ? 'erhöht' : 'Schieflast'",
                    f"{spread_} < 10 ? 'good' : {spread_} < 20 ? 'warn' : 'bad'")
        kids = [vt_head(title, word), direction_words(), direction_rows(vals, names, top, "A", 2)]
    else:
        kids = [vt_head(title, vt_chip(f"={spread_text}")), direction_rows(vals, names, top, "A", 2, one_sided=True)]
    foot = [f"={spread_text}"] if powers else []
    if neutral:
        foot.append(f"='N ' + {fixed(num(neutral), 2)} + ' A'")
    if foot:
        kids.append(div([label(t) for t in foot], **{"display": "flex", "justify-content": "space-between",
                                                     **VT_SUB, "margin-top": "8px"}))
    return vt_tile(kids, items_[0], title, second=phases_popup(items_, names, neutral=neutral))


def pill_text(x, y, text, fill="#48484a", color="#ffffff", weight="normal"):
    """A value in a dark grey pill: the pill as wide as its text (about 5.5 units a character at 10)."""
    w = f"((({text}).length * 5.5 + 12))"
    return svg("g", [svg("rect", x=f"=({x} - {w} / 2).toFixed(1)", y=round(y - 10.5, 1), width=f"={w}.toFixed(1)",
                         height=14, rx=SVG_PILL_RX[14], fill=fill),
                     svg("text", x=x, y=y, fill=color, content=f"={text}",
                         **{"font-size": "10", "font-weight": weight, "text-anchor": "middle"})])


def phase_load(title, items_, names, neutral=None):
    """How much current each line carries, as a triangle of the amounts (direction does not matter to a wire), each
    value in a dark grey pill at its outer corner, the measured neutral (SmartPi) as a dashed circle on the same scale,
    warned where it carries more than the most loaded phase. The scale follows the largest current, so a strong
    imbalance draws a spike towards its phase and the neutral's circle grows with it."""
    import math
    cx, cy, R = 85, 70, 50
    vals = [f"Math.abs({num(i)})" for i in items_]
    n = f"Math.abs({num(neutral)})" if neutral else None
    top = f"(Math.max(1, {', '.join(vals + ([n] if n else []))}) * 1.12)"
    angles = (90, -30, 210)
    def xy(v, ang, r=R):
        c, s_ = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        return f"({cx} + {c:.4f} * {r} * {v} / {top})", f"({cy} - {s_:.4f} * {r} * {v} / {top})"
    grid_ = []
    for k in (1, 2 / 3, 1 / 3):
        pts = " ".join(f"{cx + math.cos(math.radians(ang)) * R * k:.1f},{cy - math.sin(math.radians(ang)) * R * k:.1f}"
                       for ang in angles)
        grid_.append(svg("polygon", points=pts, fill="none", stroke="currentColor", **{"stroke-opacity": "0.14"}))
    corners = [xy(v, ang) for v, ang in zip(vals, angles)]
    poly = "=" + " + ' ' + ".join(f"{x}.toFixed(1) + ',' + {y}.toFixed(1)" for x, y in corners)
    hi = f"Math.max({', '.join(vals)})"
    def corner_label(k, dy):
        # at the grid's outer corner, where no corner of the triangle and no circle can reach past it
        ang = math.radians(angles[k])
        return pill_text(round(cx + math.cos(ang) * R, 1), round(cy - math.sin(ang) * R + dy, 1),
                         f"'{names[k]} ' + {fixed(vals[k], 2)} + ' A'")
    kids = [*grid_]
    if n:
        over = f"({n} > {hi} * 1.1)"
        kids.append(svg("circle", cx=cx, cy=cy, r=f"=({R} * {n} / {top}).toFixed(1)", fill="none",
                        stroke="=" + cls_color(f"{over} ? 'warn' : 'neutral'"),
                        **{"stroke-width": "1.6", "stroke-dasharray": "3 3", "stroke-opacity": "0.9"}))
    kids += [svg("polygon", points=poly, fill="#7986cb", stroke="#9fa8da",
                 **{"fill-opacity": "0.32", "stroke-width": "1.8", "stroke-linejoin": "round"}),
             corner_label(0, -6), corner_label(1, 15), corner_label(2, 15)]
    if n:
        kids.append(pill_text(cx, cy + R + 18, f"'N ' + {fixed(n, 2)} + ' A'", weight="700",
                              fill=f"={over} ? '#a35200' : '#48484a'"))
    most = " : ".join(f"{v} === {hi} ? '{nm}'" for v, nm in zip(vals[:-1], names[:-1])) + f" : '{names[-1]}'"
    word = vt_chip(f"='max. ' + ({most}) + ' ' + {fixed(hi, 2)} + ' A'")
    if n:
        word = vt_chip(f"={n} > {hi} * 1.1 ? 'N über allen Phasen' : 'max. ' + ({most}) + ' ' + {fixed(hi, 2)} + ' A'",
                    f"{n} > {hi} * 1.1 ? 'warn' : 'neutral'")
    if n:
        # the neutral's pill reaches down to cy + R + 21.5 (141.5): the drawing ends a little below it
        drawing = svg("svg", kids, viewBox="0 4 170 142", style={"display": "block", "width": "100%", "height": "auto",
                                                                 "max-width": "240px", "margin": "4px auto 0"})
        return vt_tile([vt_head(title, word), drawing], items_[0], title,
                       second=phases_popup(items_, names, neutral=neutral, abs_=True))
    # without a neutral (the Huawei meter) the drawing grows into the height its row gives the tile, so no empty
    # space stays under it (user, 2026-10-06)
    drawing = div([svg("svg", kids, viewBox="0 4 170 118",
                       style={"position": "absolute", "inset": "0", "width": "100%", "height": "100%"})],
                  **{"position": "relative", "flex": "1 1 auto", "min-height": "160px", "margin-top": "4px"})
    return vt_tile([vt_head(title, word), drawing], items_[0], title, second=phases_popup(items_, names, abs_=True),
                   **{"display": "flex", "flex-direction": "column"})


def phase_cos(title, items_, names):
    import math
    kids = []
    for k, (item, n) in enumerate(zip(items_, names)):
        cx = 27 + 53 * k
        c = f"Math.max(-1, Math.min(1, {num(item)}))"
        kids += [svg("path", d=f"M{cx - 18} 32 A18 18 0 0 1 {cx + 18} 32", fill="none", stroke="currentColor",
                     **{"stroke-opacity": "0.22", "stroke-width": "2"}),
                 svg("line", x1=cx, y1=32, x2=f"=({cx} + 17 * {c}).toFixed(1)",
                     y2=f"=(32 - 17 * Math.sqrt(1 - Math.pow({c}, 2))).toFixed(1)", stroke="#9fa8da",
                     **{"stroke-width": "2", "stroke-linecap": "round"}),
                 svg("circle", cx=cx, cy=32, r=2.5, fill="currentColor"),
                 svg_text(cx, 45, f"='{n} ' + {fixed(num(item), 2)}", 8.5, opacity="0.75")]
    return vt_tile([vt_title(title), svg("svg", kids, viewBox="0 0 160 48",
                                            style={"display": "block", "width": "100%", "height": "auto",
                                                   "max-width": "260px", "margin-top": "6px"})], items_[0], title,
                   # amounts in the popup: SmartPi's sign flips with every reading near no load, its course was a
                   # band from -1 to 1; the direction is the power's popup's
                   second=phases_popup(items_, names, abs_=True))


PHASE_NEUTRAL = {"smartpi_i1": "smartpi_i4"}


def phase_table(heads, rows):
    """Phases as pictures: power by direction, voltages in their band, currents as a triangle (Schieflast), cos φ as
    needles, frequency on its band; two PV strings side by side."""
    tiles = []
    if len(heads) == 2:  # the PV strings
        by = dict(rows)
        tiles.append(strings_tile("Leistung je String", by["Leistung"], heads, by["Spannung"], by["Strom"],
                             ["#ffca28", "#ff8f00"]))
    else:
        for title, items_ in rows:
            if title in ("Leistung", "Wirkleistung"):
                tiles.append(phase_power("Leistung je Phase", items_, heads))
            elif title == "Spannung":
                tiles.append(phase_volts("Spannung", items_, heads))
            elif title == "Strom":
                by = dict(rows)
                powers = by.get("Leistung") or by.get("Wirkleistung")
                # with the meters' powers the currents get their direction; the triangle shows what the lines
                # carry, as amounts (user, 2026-10-06), the neutral there
                tiles.append(phase_amps("Strom je Phase", items_, heads, None if powers else PHASE_NEUTRAL.get(items_[0]),
                                        powers))
                if powers:
                    tiles.append(phase_load("Leitungsbelastung", items_, heads, PHASE_NEUTRAL.get(items_[0])))
            elif title == "Frequenz":
                tiles.append(band_bar("Frequenz", items_[0], 49.8, 50.2, 49.9, 50.1, "#7986cb", nominal=50))
            elif title.startswith("cos"):
                tiles.append(phase_cos("cos φ", items_, heads))
            else:
                tiles += [vtile(f"{title} {h}", i) for i, h in zip(items_, heads)]
    return vt_grid(tiles)


# ---------------------------------------------------------------- the electric card: power triangle


def triangle_tile(title, prefix):
    """Active, reactive and apparent power as a right triangle centred in its tile, its angle φ, the power factor
    named."""
    P, Q, S, pf = (num(f"{prefix}_power"), num(f"{prefix}_reactive_power"), num(f"{prefix}_apparent_power"),
                   num(f"{prefix}_power_factor"))
    phi = f"Math.acos(Math.max(0, Math.min(1, Math.abs({pf}))))"
    L = f"Math.min(200 / Math.max(Math.cos({phi}), 0.05), 58 / Math.max(Math.sin({phi}), 0.05))"
    w, h = f"({L} * Math.cos({phi}))", f"({L} * Math.sin({phi}))"
    x0 = f"(140 - {w} / 2)"
    xp, yq = f"({x0} + {w})", f"(72 - {h})"
    f1 = lambda e: f"({e}).toFixed(1)"
    loaded = f"({S} > 1)"
    kids = [svg("path", d=f"='M' + {f1(x0)} + ' 72 L' + {f1(xp)} + ' 72 L' + {f1(xp)} + ' ' + {f1(yq)} + ' Z'",
                fill="#7986cb", stroke="#9fa8da", **{"fill-opacity": "0.2", "stroke-width": "1.6",
                                                     "stroke-linejoin": "round"}),
            svg("line", x1=f"={f1(x0)}", y1=72, x2=f"={f1(xp)}", y2=72, stroke="#fb8c00", **{"stroke-width": "3"}),
            svg("line", x1=f"={f1(xp)}", y1=72, x2=f"={f1(xp)}", y2=f"={f1(yq)}", stroke="#90a4ae",
                **{"stroke-width": "3"}),
            svg_text(f"={f1(f'{x0} + {w} / 2')}", 88, f"='P ' + {fixed(P, 0)} + ' W'", 11, weight="700"),
            svg_text(f"={f1(f'{xp} + 7')}", f"={f1(f'72 - {h} / 2 + 4')}", f"='Q ' + {fixed(Q, 0)} + ' var'", 11,
                       anchor="start"),
            svg_text(f"={f1(f'{x0} + {w} / 2 - 8')}", f"={f1(f'72 - {h} / 2 - 4')}",
                       f"='S ' + {fixed(S, 0)} + ' VA'", 11, anchor="end", opacity="0.8")]
    lo, hi, segs = VT_SCALES["power_factor"]
    word, _ = rating_parts(f"Math.abs({pf})", lo, hi, segs)
    # without load the drawing's place stays, "keine Last" in its middle, so the electrical card keeps its height
    # beside the plug card whether the device draws or not (user, 2026-10-08: the two side by side)
    drawing = div([svg("svg", kids, viewBox="0 0 280 94", style={"display": "block", "width": "100%", "height": "auto"},
                       visible=f"={loaded}"),
                   label("keine Last", visible=f"=!{loaded}",
                         **{**VT_SUB, "position": "absolute", "inset": "0", "display": "flex",
                            "align-items": "center", "justify-content": "center"})],
                  **{"position": "relative", "width": "100%", "max-width": "380px", "aspect-ratio": "280 / 94"})
    # without load cos φ is 0 and no rating applies: the head keeps its title only (2026-10-07)
    head = div([label(f"='cos φ ' + {fixed(f'Math.abs({pf})', 2)}", **{"font-size": "13px", "font-weight": "700"}),
                word], f"={loaded}", **{"display": "flex", "align-items": "center", "gap": "8px"})
    # where the tile is given more height than it needs (plug_electric_card()), the drawing stands in its middle
    return vt_tile([vt_head(title, head),
                    div([drawing], **{"flex": "1 1 auto", "display": "flex", "align-items": "center",
                                      "justify-content": "center", "padding-top": "4px"})],
                   f"{prefix}_power_factor", title, wide=True, **{"display": "flex", "flex-direction": "column"})


# ---------------------------------------------------------------- the grids


def vt_grid(tiles):
    return div(tiles, **{"display": "grid", "grid-template-columns": "repeat(auto-fill, minmax(220px, 1fr))",
                         "gap": "10px", "padding": "4px 16px 16px"})


def vt_plain(t):
    return t["tile"]


VT_DROP = object()


def value_grid(tiles):
    """The proposal's grid of a device page's tiles: each item's renderer, consumed items left out."""
    present = [t["config"].get("item") for t in tiles]
    out, used = [], set()
    for t in tiles:
        item = t["config"].get("item")
        if item in used:
            continue
        rule = VALUE_RENDER.get(item)
        if isinstance(rule, list):
            n = VT_SEEN.get(item, 0)
            VT_SEEN[item] = n + 1
            rule = rule[min(n, len(rule) - 1)]
        if rule is VT_DROP:
            continue
        if rule is None:
            out.append(t)
            continue
        made, consumed = rule(dict(title=t["config"]["title"], item=item, tile=t, present=present))
        used |= set(consumed)
        out += made if isinstance(made, list) else [made]
    return vt_grid(out)


VT_SEEN = {}


def vt_r(fn, *consumes):
    """A renderer from a function of the tile's title and item that consumes the items named (from this grid)."""
    return lambda t: (fn(t["title"], t["item"]), consumes)


# ---------------------------------------------------------------- what each value becomes

W, O = "netatmo_weatherstation_", "netatmo_outdoor_"
HP_POWER_ALL = HPX["power"]  # the heat pump's electrical power, incl. its heaters
kw_text = lambda item: "=" + power_fmt(num(item))
STORAGE_ = "huawei_inverter_energy_storage_"
STORAGE_UNIT1_ = STORAGE_ + "unit_1_"
# the strings' generation, as the inverter's yield (huawei_inverter_e_day) counts the battery's discharge (2026-10-19)
PV_DAY, PV_OWN = "photovoltaics_generation_day", "photovoltaics_own_ec_day"


def absolute_humidity(temp, rh):
    """Grams of water per cubic metre of air at a temperature (°C) and relative humidity (%), Magnus formula."""
    return (f"(6.112 * Math.exp(17.67 * {num(temp)} / ({num(temp)} + 243.5)) * {num(rh)} * 2.1674 / "
            f"(273.15 + {num(temp)}))")


def airing_line(inside=(W + "temperature", W + "atmospheric_humidity")):
    """Whether outdoor air brought in dries or dampens the rooms: its absolute humidity against the indoor air's;
    inside: the indoor temperature and humidity, a pair from one device, as a humidity is relative to its own
    temperature (the Netatmo station's on its own page, the Apollo AIR-1's on the temperatures card)."""
    out = absolute_humidity(O + "temperature", O + "atmospheric_humidity")
    inn = absolute_humidity(*inside)
    d = f"({out} - {inn})"
    cls = f"({d} < -1 ? 'good' : {d} > 1 ? 'warn' : 'neutral')"
    word = vt_chip(f"={d} < -1 ? 'Lüften trocknet' : {d} > 1 ? 'Lüften befeuchtet' : 'Lüften neutral'", cls)
    text = label(f"='absolut ' + {fixed(out, 1)} + ' g/m³ · innen ' + {fixed(inn, 1)} + ' g/m³'",
                 **{**VT_SUB, "flex": "1 1 auto"})
    return div([text, word], **{"display": "flex", "flex-wrap": "wrap", "align-items": "center",
                                "justify-content": "space-between", "gap": "4px 8px", "margin-top": "6px"})


def battery_power(title, item):
    return balance_tile(title, item, ("Entladen", f"Math.max(0, {num(item)})", "#c5e1a5"),
                        ("Laden", f"Math.max(0, -{num(item)})", "#7cb342"), net_words=("lädt", "entlädt"), least=10,
                        text=power_fmt)


def battery_day(title, item, other):
    return balance_tile("Heute", item, ("Entladen", num(other), "#c5e1a5"), ("Geladen", num(item), "#7cb342"),
                   net_words=("in den Akku", "aus dem Akku"))


def battery_totals(title, item, other):
    eff = f"({num(other)} / Math.max({num(item)}, 0.001) * 100)"
    return counters_tile("Seit Inbetriebnahme", item, other, "geladen", "entladen", 5, 1, "kWh",
                    f"='Wirkungsgrad ' + {fixed(eff, 1)} + ' %'")


def grid_day(ec, ep):
    def make(title, item):
        def cmp_chip(i, better):
            return vt_chip(*day_change(i, better))
        chips_ = div([cmp_chip(ec, "less"), cmp_chip(ep, "more")],
                     **{"display": "flex", "justify-content": "space-between", "margin-top": "8px"})
        return balance_tile("Netz heute", ec, ("Bezug", num(ec), "#e57373"), ("Einspeisung", num(ep), "#81c784"),
                       extra=[chips_])
    return lambda t: (make(t["title"], t["item"]), {ep})


def price_mix(title, item):
    """The gross price split into what it consists of: market, the rest of the net price, VAT."""
    market, net, gross = num("epex_spot_awattar"), num("epex_spot_awattar_total_net"), num(PRICE)
    parts = [("Markt", market, "#fb8c00"), ("Netz & Abgaben", f"Math.max(0, {net} - {market})", "#7986cb"),
             ("USt.", f"Math.max(0, {gross} - {net})", "#90a4ae")]
    return vt_tile([vt_head("Zusammensetzung brutto", vt_value(f"={price_fmt(gross)}", **{"font-size": "16px"})),
                 split_bar(parts, gross, 18), split_legend(parts, lambda e: price_fmt(e, " ct")),
                 label(f"='netto ' + {price_fmt(net, ' ct')} + ' · Markt brutto ' + "
                       f"{price_fmt(num('epex_spot_awattar_market_gross'), ' ct')}",
                       **{**VT_SUB, "margin-top": "6px"})], item, title, wide=True)


def price_now(title, item):
    return rating_tile("Strompreis jetzt", PRICE, "price", value_expr=f"={price_fmt(num(PRICE))}")


def ec_now(title, item):
    """The community's running quarter hour: its balance large, the level (and how certain it is) as a pill,
    production and consumption below."""
    level_ok = f"!['NULL', 'UNDEF'].includes(items.{EC}level.state)"
    cert_ok = f"!['NULL', 'UNDEF'].includes(items.{EC}certainty.state)"
    pill = f"={disp(EC + 'level')} + ({cert_ok} ? ' · ' + {disp(EC + 'certainty')}.toLowerCase() : '')"
    return vt_tile([vt_head("EEG jetzt", vt_chip(pill, EC_LEVEL_CLS, visible=f"={level_ok}")),
                    vt_value(f"={ec_kw(EC + 'balance', True)}"),
                    label(f"='Erzeugung ' + {ec_kw(EC + 'production')} + ' · Verbrauch ' + {ec_kw(EC + 'consumption')}",
                          **VT_SUB)], EC + "balance", "EEG Bilanz")


def ec_window(title, item):
    """The community's next surplus window (or the running one): when, how much energy, how certain. A time today
    as hours, another day with its weekday."""
    below = (f"({EC_HAS_WINDOW} ? {fixed(num(EC + 'window_energy'), 0)} + ' kWh erwartet' : "
             f"({EC_FRESH} ? 'in den nächsten Tagen' : 'keine aktuelle Prognose'))")
    return vt_tile([vt_head("EEG-Überschuss", vt_chip(f"={disp(EC + 'window_certainty')}", EC_CERT_CLS,
                                                      visible=f"={EC_HAS_WINDOW}")),
                    vt_value(f"={ec_when()}"), label(f"={below}", **VT_SUB)], EC + "balance", "EEG Bilanz")


def cop_row(total, space, dhw):
    """The COPs in one line under a conversion's bands, each with its ring and icon: heating, hot water, total (the
    heating card's green with its leaf) last, so it sits on the right and on a phone wraps alone into the second line
    (user, 2026-10-07: under the drawing, not beside the title; 2026-10-13: total last)."""
    return div([cop_badge("COP Heizung", space, SPACE_C, "material:local_fire_department"),
                cop_badge("COP WW", dhw, DHW_C, "material:water_drop"),
                cop_badge("COP gesamt", total, COP_C, "material:eco")],
               **{"display": "flex", "flex-wrap": "wrap", "justify-content": "space-around", "gap": "6px 14px",
                  "margin-top": "8px"})


def hp_flow(title, item):
    # only while it runs: the day's conversion stands right under Jetzt anyway
    return flow_cop("Strom → Wärme jetzt", HP_POWER_ALL, HPX["heat"], hide_idle=True,
                    footer=cop_row(HPX["cop"], "espaltherma_cop_space", "espaltherma_cop_dhw"))


def cop_badge(name, item, color, icon, full=6):
    """A part's COP: a small ring filled to COP / full in the part's colour, its icon inside, the value beside."""
    ring_ = div([ring_svg(f"{num(item)} / {full} * 100", color, size=26, width=8),
                 comp("oh-icon", {"icon": icon, "width": 12, "height": 12,
                                  "style": {"position": "absolute", "left": "50%", "top": "50%", "width": "12px",
                                            "height": "12px", "transform": "translate(-50%, -50%)", "color": color}})],
                **{"position": "relative", "width": "26px", "height": "26px", "flex": "0 0 auto"})
    return div([ring_, label(f"='{name} ' + ({num(item)} > 0 ? {fixed(num(item), 2)} : '–')",
                             **{"font-size": "12px", "font-weight": "600", "white-space": "nowrap"})],
               **{"display": "flex", "align-items": "center", "gap": "6px"})


def hp_day_flow(title, item):
    return flow_cop("Strom → Wärme heute", "espaltherma_energy_today", "espaltherma_heating_energy_today", unit="kWh",
                    factor=1, still="noch kein Betrieb heute",
                    footer=cop_row("espaltherma_dcop", "espaltherma_dcop_space", "espaltherma_dcop_dhw"))


def hp_heat_flow():
    return flow_split("Wärme heute: wohin", "espaltherma_heating_energy_today",
                      [("Heizung", num("espaltherma_heating_energy_space_today"), SPACE_C),
                       ("Warmwasser", num("espaltherma_heating_energy_dhw_today"), DHW_C)], source_name="Wärme")


def hp_energy(title, item):
    parts = [("Heizung", num("espaltherma_energy_space_today"), SPACE_C),
             ("Warmwasser", num("espaltherma_energy_dhw_today"), DHW_C),
             ("Standby", num("espaltherma_energy_standby_today"), STANDBY_C)]
    return compare_tile("Strom heute", item, "#ffa726", better="less", extra=[donut_split(parts, num(item))])


def hp_heat(title, item):
    parts = [("Heizung", num("espaltherma_heating_energy_space_today"), SPACE_C),
             ("Warmwasser", num("espaltherma_heating_energy_dhw_today"), DHW_C)]
    return compare_tile("Wärme heute", item, "#e53935", extra=[donut_split(parts, num(item))])


def hp_split_power(title, item):
    parts = [("Heizung", num("espaltherma_electrical_power_space"), SPACE_C),
             ("Warmwasser", num("espaltherma_electrical_power_dhw"), DHW_C),
             ("Standby", num("espaltherma_electrical_power_standby"), STANDBY_C)]
    total = " + ".join(e for _, e, _ in parts)
    return split_tile("Strom nach Zweck jetzt", item, parts, total, f"={power_fmt(total)}")


def hp_split_heat(title, item):
    parts = [("Heizung", num("espaltherma_heating_power_space"), SPACE_C),
             ("Warmwasser", num("espaltherma_heating_power_dhw"), DHW_C)]
    total = " + ".join(e for _, e, _ in parts)
    return split_tile("Wärme nach Zweck jetzt", item, parts, total, f"={power_fmt(total)}", "#e53935")


def hp_heat_source(title, item):
    """The water's heat now by its source, as the purposes beside it (user, 2026-10-07): the backup heater's, what it
    adds between the two sensors while it runs (else the sensors' noise read as some 0.2 kW), and the heat pump's, the
    rest; a defrost's negative heat counts as none."""
    water = num("espaltherma_heating_power_after_buh")
    after = f"Math.max(0, {water})"
    heater = f"({num(HPX['buh_power'])} > 0 ? Math.min({after}, Math.max(0, {after} - {num(item)})) : 0)"
    parts = [("Wärmepumpe", f"({after} - {heater})", HP_ORANGE), ("Heizstab", heater, HEATER_RED)]
    total = " + ".join(e for _, e, _ in parts)
    return split_tile("Wärme nach Quelle jetzt", item, parts, total, f"={power_fmt(water)}", "#e53935")


def hp_cop_split(title, item):
    """The COPs of space heating and hot water now as bars on one scale, the total large (user, 2026-10-07)."""
    cop = num(HPX["cop"])
    return bars_tile("COP nach Zweck jetzt", item, [("Heizung", num(item), SPACE_C),
                                                    ("Warmwasser", num("espaltherma_cop_dhw"), DHW_C)],
                     f"={cop} > 0 ? {fixed(cop, 2)} : '–'", COP_C, least=5)


def pump_tile(title, item):
    return ring_tile("Umwälzpumpe", item, "#42a5f5", pct_expr=num("espaltherma_water_pump_signal"),
                value_expr=f"={dash(disp(item))}", sub=f"='Signal ' + {dash(disp('espaltherma_water_pump_signal'))}")


def water_today(title, item):
    liters = f"({num('water_meter_value_day')} * 1000)"
    return compare_tile("Verbrauch heute", "water_meter_value_day", "#42a5f5", factor=1000, digits=0, unit="l",
                   value_expr=f"=Math.round({liters}) + ' l'",
                   extra=[tubs(liters), label(f"='≈ ' + {fixed(f'{liters} / 150', 1)} + ' Badewannen à 150 l'",
                                              **{**VT_SUB, "margin-top": "4px"})])


def own_use(title, item):
    """Where today's generation went: into the house straight, into the battery (the inverter's losses with it, the
    rest after the house and the grid) and into the grid (user, 2026-10-19)."""
    gen, house, export = num(PV_DAY), num("home_from_pv_day"), num("huawei_inverter_power_meter_ep_day")
    parts = [("ins Haus", f"Math.min({house}, {gen})", SELF_C),
             ("in den Akku", f"Math.max(0, {gen} - {export} - {house})", BATTERY_C),
             ("ins Netz", export, "#90a4ae")]
    return donut_tile("Ertrag heute: wohin", item, parts, gen, fixed(gen, 1), "kWh")


def pv_power(title, item):
    """The strings' peak of the day (rule photovoltaics_energy_day; the inverter's own peak counts the battery's
    discharge, user 2026-10-19) and their input power now against it: the bar to now, the peak as a tick."""
    top = f"Math.max({num(item)}, {num(PV)}, 1)"
    bars = track_bar([fill_bar(vt_clamp(f"{num(PV)} / {top} * 100"), "#ffb300", height=10),
                      div([], **{"position": "absolute", "right": "0", "top": "-5px", "height": "20px", "width": "2px",
                                 "background": "currentColor"})], height=10, **{"margin": "12px 0 4px"})
    sub = div([label("0"), label(f"='jetzt ' + {kw_text(PV)[1:]}")],
              **{"display": "flex", "justify-content": "space-between", **VT_SUB, "margin-top": "6px"})
    return vt_tile([vt_head(title, vt_chip(f"='jetzt ' + Math.round({num(PV)} / {top} * 100) + ' % der Spitze'")),
                 vt_value(kw_text(item)), bars, sub], item, title, "#ffb300")


def pv_forecast_tile(title, item):
    """The house's own PV forecast (pv_forecast_ml): today's total with how much of it the strings have generated,
    tomorrow's under it (user, 2026-10-19)."""
    today = num(item)
    chip = vt_chip(f"={today} > 0 ? Math.round(100 * {num(PV_DAY)} / {today}) + ' % erzeugt' : 'keine Prognose'")
    sub = label(f"='morgen ' + {dash(disp('pv_forecast_energy_tomorrow'))}", **VT_SUB)
    return vt_tile([vt_head(title, chip), vt_value(f"={dash(disp(item))}"), sub], item, title, "#ffb300")


def plug_energy(title, item):
    return compare_tile(title, item, "#ffa726")


def plug_total(title, item):
    return counter_tile(title, item, 5, 1, "kWh")


A1 = "apollo_air_1_"
UG_M3 = "µg/m³"


def particle_sizes_tile(title, item):
    """The particulate matter by size (AIR-1): how the mass up to 10 µm splits into the bands below 1 µm, 1–2.5,
    2.5–4 and 4–10 µm, the AIR-1's PM values being cumulative, as a donut with PM10 inside (user, 2026-11-11: a
    pie instead of the bar), PM1 and PM4 below."""
    pm = {k: num(A1 + k) for k in ("pm1", "pm2_5", "pm4", "pm10")}
    # light enough to stand out on the dark card, darkest for the smallest
    parts = [("unter 1 µm", pm["pm1"], "#8d6e63"), ("1–2,5 µm", f"Math.max(0, {pm['pm2_5']} - {pm['pm1']})", "#a1887f"),
             ("2,5–4 µm", f"Math.max(0, {pm['pm4']} - {pm['pm2_5']})", "#bcaaa4"),
             ("4–10 µm", f"Math.max(0, {pm['pm10']} - {pm['pm4']})", "#d7ccc8")]
    pm14 = label(f"='PM1 ' + {fixed(pm['pm1'], 1)} + ' · PM4 ' + {fixed(pm['pm4'], 1)} + ' {UG_M3}'", **VT_SUB)
    return donut_tile(title, item, parts, pm["pm10"], fixed(pm["pm10"], 1), UG_M3, "#8d6e63", pm14, digits=1,
                      wide=False, size=84)


def wifi_level(item):
    """A Wi-Fi signal in dBm as a level of 1 to 4, as the Netatmo's: from −55 very good, −67 good, −75 fair."""
    v = num(item)
    return (f"(['NULL', 'UNDEF'].includes(items.{item}.state) ? 0 : {v} >= -55 ? 4 : {v} >= -67 ? 3 : "
            f"{v} >= -75 ? 2 : 1)")


def uptime_text(item):
    """Seconds since a start as '3 d 4 h', '5 h 12 min' or '7 min'."""
    s_ = num(item)
    return (f"=['NULL', 'UNDEF'].includes(items.{item}.state) ? '–' : {s_} >= 86400 ? Math.floor({s_} / 86400) + ' d ' "
            f"+ Math.floor({s_} % 86400 / 3600) + ' h' : {s_} >= 3600 ? Math.floor({s_} / 3600) + ' h ' + "
            f"Math.floor({s_} % 3600 / 60) + ' min' : Math.floor({s_} / 60) + ' min'")


def socket_volt(title, item):
    return band_bar(title, item, 200, 260, 207, 253, "#7986cb", nominal=230, ok_text="230 V ± 10 %")


VALUE_RENDER = {
    # Netatmo
    W + "atmospheric_humidity": vt_r(lambda t, i: rating_tile(t, i, "humidity", spark_of=("#29b6f6", 10, "%", 0, None))),
    W + "co2": vt_r(lambda t, i: rating_tile("CO₂", i, "co2", spark_of=("#90a4ae", 200, "ppm", 0, 1000))),
    W + "noise": vt_r(lambda t, i: rating_tile(t, i, "noise", spark_of=("#9575cd", 10, "dB", 0, None))),
    W + "barometric_pressure": vt_r(lambda t, i: rating_tile(t, i, "air_pressure", spark_of=("#7986cb", 6, "hPa", 1, None, 3))),
    O + "atmospheric_humidity": vt_r(lambda t, i: rating_tile(t, i, "humidity_out", spark_of=("#80deea", 10, "%", 0, None),
                                                      extra=[airing_line()])),
    O + "battery_level": vt_r(lambda t, i: cells_tile(t, i, "#90a4ae", 5, sub="Außenmodul")),
    W + "last_seen": vt_r(lambda t, i: age_tile(t, i, 10)), O + "last_seen": vt_r(lambda t, i: age_tile(t, i, 10)),
    W + "measures_timestamp": vt_r(lambda t, i: age_tile(t, i, 10)),
    O + "measures_timestamp": vt_r(lambda t, i: age_tile(t, i, 10)),
    W + "signal": vt_r(lambda t, i: levels_tile("Funksignal", W + "signal_strength",
                                        [("1", "schwach"), ("2", "mittel"), ("3", "gut"), ("4", "sehr gut")],
                                        "#7986cb", sub=f"={dash(disp(i))}"), W + "signal_strength"),
    O + "signal": vt_r(lambda t, i: levels_tile("Funksignal", O + "signal_strength",
                                        [("1", "schwach"), ("2", "mittel"), ("3", "gut"), ("4", "sehr gut")],
                                        "#7986cb", sub=f"={dash(disp(i))}"), O + "signal_strength"),
    W + "dewpoint": vt_r(lambda t, i: dew_tile("Taupunktabstand", i, W + "temperature", "Raum")),
    O + "dewpoint": vt_r(lambda t, i: dew_tile("Taupunktabstand", i, O + "temperature", "Luft", inside=False)),
    W + "heat_index": vt_r(lambda t, i: rating_tile(t, i, "heat_index")),
    O + "heat_index": vt_r(lambda t, i: rating_tile(t, i, "heat_index")),
    W + "min_temp": vt_r(lambda t, i: day_range("Temperatur heute", i, W + "max_temp", W + "temperature", "#fb8c00"),
                      W + "max_temp"),
    O + "min_temp": vt_r(lambda t, i: day_range("Temperatur heute", i, O + "max_temp", O + "temperature", "#29b6f6"),
                      O + "max_temp"),
    # Apollo AIR-1: the courses in the page's charts, so its tiles rate without a sparkline; its pressure, which no
    # chart draws, with its course
    # the change of the last hour and the day's course as Netatmo's (user, 2026-11-11), on its page and on Lüftung's
    A1 + "co2": vt_r(lambda t, i: rating_tile(t, i, "co2", spark_of=("#90a4ae", 200, "ppm", 0, 1000))),
    A1 + "humidity": vt_r(lambda t, i: rating_tile(t, i, "humidity", spark_of=("#29b6f6", 10, "%", 0, None))),
    A1 + "pressure": vt_r(lambda t, i: spark_tile(t, i, "#7986cb", "hPa", 1, span=6, trend_h=3, wide=True)),
    # the pollutants with trend and course as CO₂ (user, 2026-11-11), the dashed line where "good" ends
    A1 + "pm2_5": vt_r(lambda t, i: rating_tile(t, i, "pm2_5", expr=f"({num(i)} - 0.5)",
                                                spark_of=("#8d6e63", 10, UG_M3, 1, 15))),
    A1 + "pm10": vt_r(lambda t, i: rating_tile(t, i, "pm10", expr=f"({num(i)} - 0.5)",
                                               spark_of=("#bcaaa4", 10, UG_M3, 1, 27))),
    A1 + "pm1": vt_r(particle_sizes_tile),
    A1 + "aqi": vt_r(lambda t, i: rating_tile(t, i, "aqi_us", expr=f"({num(i)} - 0.5)",
                                              spark_of=("#a1887f", 20, "", 0, 50))),
    A1 + "voc_index": vt_r(lambda t, i: rating_tile(t, i, "voc", spark_of=("#9575cd", 50, "", 0, 150))),
    A1 + "nox_index": vt_r(lambda t, i: rating_tile(t, i, "nox", spark_of=("#ba68c8", 5, "", 0, 20))),
    A1 + "last_seen": vt_r(lambda t, i: age_tile(t, i, 1)),
    A1 + "rssi": vt_r(lambda t, i: levels_tile(t, i, [("1", "schwach"), ("2", "mittel"), ("3", "gut"),
                                                      ("4", "sehr gut")],
                                               "#7986cb", sub=f"={dash(disp(i))}", idx=wifi_level(i))),
    A1 + "uptime": vt_r(lambda t, i: vt_tile([vt_title(t), vt_value(uptime_text(i))], i, t)),
    A1 + "firmware_version": vt_r(lambda t, i: vt_tile([vt_title(t), vt_value(f"={dash(disp(i))}"),
                                                        label(f"='ESPHome ' + (items.{A1}esphome_version.state || '')"
                                                              f".split(' ')[0]", **VT_SUB)], i, t)),
    # Tado: the course in the page's chart, so its humidity rates without a sparkline, in whole per cent (the zone
    # reports two decimals)
    # with trend and course as the AIR-1's (user, 2026-11-11), across the card as the page's only tile
    "tado_humidity": vt_r(lambda t, i: rating_tile(t, i, "humidity", value_expr=f"={percent(i)}",
                                                  spark_of=("#29b6f6", 10, "%", 0, None), wide=True)),
    # SmartPi and the Huawei power meter
    "smartpi_ecday": grid_day("smartpi_ecday", "smartpi_epday"),
    "smartpi_i4": VT_DROP,  # in the current triangle
    "huawei_inverter_power_meter_ec_day": grid_day("huawei_inverter_power_meter_ec_day",
                                                   "huawei_inverter_power_meter_ep_day"),
    "huawei_inverter_power_meter_power_factor": vt_r(lambda t, i: rating_tile(t, i, "power_factor")),
    "huawei_inverter_power_meter_frequency": vt_r(lambda t, i: band_bar(t, i, 49.8, 50.2, 49.9, 50.1, "#7986cb",
                                                                     nominal=50)),
    # photovoltaics
    "photovoltaics_peak_day": vt_r(pv_power),
    "pv_forecast_energy": vt_r(pv_forecast_tile),
    # at night the inverter reports 100 % with nothing coming in: no value then (user, 2026-10-07)
    "huawei_inverter_efficiency": vt_r(lambda t, i: ring_tile(
        t, i, "#ffb300", pct_expr=f"({num(PV)} > 0.01 ? {num(i)} : 0)",
        value_expr=f"={num(PV)} > 0.01 ? {dash(disp(i))} : '–'", sub="Wechselrichter")),
    PV_DAY: vt_r(lambda t, i: compare_tile("Ertrag heute", i, "#ffb300", better="more")),
    PV_OWN: vt_r(own_use),
    # the inverter's lifetime output, the battery's discharge in it (user, 2026-10-19: named so)
    "huawei_inverter_e_total": vt_r(lambda t, i: counter_tile("Wechselrichter gesamt", i, 6, 1, "kWh")),
    "huawei_inverter_startup_time": vt_r(lambda t, i: sun_tile("Sonnenbogen des Wechselrichters", i,
                                                       "huawei_inverter_shutdown_time",
                                                       "photovoltaics_peak_day", PV),
                                      "huawei_inverter_shutdown_time"),
    "huawei_inverter_internal_temperature": vt_r(lambda t, i: spark_tile(t, i, "#ff7043", "K", 1, span=6)),
    "huawei_inverter_error_code": vt_r(lambda t, i: ok_tile(t, i, f"{num(i)} === 0")),
    "huawei_inverter_optimizers_online": vt_r(lambda t, i: dots_tile("Optimierer online", i, "huawei_inverter_optimizers_total",
                                                             "#ffb300"), "huawei_inverter_optimizers_total"),
    # battery
    STORAGE_ + "power": vt_r(battery_power),
    STORAGE_ + "day_charge": vt_r(lambda t, i: battery_day(t, i, STORAGE_ + "day_discharge"), STORAGE_ + "day_discharge"),
    STORAGE_ + "soc": vt_r(lambda t, i: cells_tile(t, i, "#7cb342",
                                        sub=f"={fixed(f'Math.max(0, {num(i)} - 3) * 0.07', 1)} + ' kWh nutzbar'")),
    STORAGE_ + "total_charge": vt_r(lambda t, i: battery_totals(t, i, STORAGE_ + "total_discharge"), STORAGE_ + "total_discharge"),
    STORAGE_UNIT1_ + "soc": vt_r(lambda t, i: cells_tile(t, i, "#7cb342")),
    STORAGE_UNIT1_ + "power": vt_r(battery_power),
    STORAGE_UNIT1_ + "day_charge": vt_r(lambda t, i: battery_day(t, i, STORAGE_UNIT1_ + "day_discharge"), STORAGE_UNIT1_ + "day_discharge"),
    STORAGE_UNIT1_ + "total_charge": vt_r(lambda t, i: battery_totals(t, i, STORAGE_UNIT1_ + "total_discharge"), STORAGE_UNIT1_ + "total_discharge"),
    STORAGE_UNIT1_ + "temperature": vt_r(lambda t, i: rating_tile(t, i, "battery_temp")),
    # air conditioner
    "air_conditioning_unit_power": vt_r(lambda t, i: spark_tile(t, i, AC_BLUE, "W", 0, span=200)),
    "faikout_perfera_outdoor_temperature": vt_r(lambda t, i: inout_tile("Raum und außen", "faikout_perfera_temperature", i)),
    "faikout_perfera_temperature_setpoint": vt_r(lambda t, i: setpoint_tile("Raum gegen Soll", "faikout_perfera_temperature",
                                                                   num(i), dash(disp(i)), 16, 30, AC_BLUE,
                                                                   tol=0.5, set_item=i)),
    "faikout_perfera_compressor_frequency": vt_r(lambda t, i: spark_tile(t, i, "#78909c", "Hz", 0, span=20)),
    # the liquid line and the indoor fan with their day's course too, as the compressor (user, 2026-10-06)
    "faikout_perfera_liquid_temperature": vt_r(lambda t, i: spark_tile(t, i, "#29b6f6", "K", 1, span=4)),
    "faikout_perfera_fan_speed": vt_r(lambda t, i: spark_tile(t, i, "#26a69a", "Hz", 1, span=5)),
    # heat pump
    HPX["heat"]: vt_r(hp_flow, HPX["cop"]),
    HPX["supply"]: vt_r(lambda t, i: spread_tile("Vorlauf → Rücklauf", i, HPX["return"], "Vorlauf", "Rücklauf",
                                        sub=f"='Durchfluss ' + {dash(disp(HPX['flow']))}"), HPX["return"]),
    HPX["tank"]: [vt_r(lambda t, i: tank_tile("Warmwasserspeicher", i, HPX["tank_set"])),
                 vt_r(lambda t, i: spark_tile(t, i, "#ef5350", "K", 1, span=4, threshold=num(HPX["tank_set"]),
                                      threshold_label="Soll"))],
    # with the mean the heating curve works with as a dashed line (user, 2026-10-09)
    HPX["outdoor"]: vt_r(lambda t, i: spark_tile(t, i, "#26a69a", "K", 1, span=4, ref=HPX["outdoor_avg"],
                                                 ref_name=HP_AVG_NAME)),
    HPX["hz"]: vt_r(lambda t, i: spark_tile(t, i, "#fb8c00", "Hz", 0, span=20)),
    HPX["flow"]: vt_r(pump_tile, "espaltherma_water_pump_signal"),
    "espaltherma_water_pressure": vt_r(lambda t, i: rating_tile(t, i, "pressure")),
    "espaltherma_energy_today": vt_r(hp_energy, "espaltherma_energy_space_today", "espaltherma_energy_dhw_today",
                                  "espaltherma_energy_standby_today"),
    "espaltherma_heating_energy_today": vt_r(hp_heat, "espaltherma_heating_energy_space_today",
                                          "espaltherma_heating_energy_dhw_today"),
    # the day's conversion, and right under it where its heat went (user, 2026-10-06)
    "espaltherma_dcop": vt_r(lambda t, i: [hp_day_flow(t, i), hp_heat_flow()], "espaltherma_dcop_space",
                          "espaltherma_dcop_dhw"),
    "espaltherma_electrical_power_space": vt_r(hp_split_power, "espaltherma_electrical_power_dhw",
                                            "espaltherma_electrical_power_standby"),
    "espaltherma_heating_power_space": vt_r(hp_split_heat, "espaltherma_heating_power_dhw"),
    "espaltherma_heating_power_before_buh": vt_r(hp_heat_source, "espaltherma_heating_power_after_buh"),
    "espaltherma_cop_space": vt_r(hp_cop_split, "espaltherma_cop_dhw"),
    HPX["indoor"]: vt_r(lambda t, i: spark_tile(t, i, "#ff8a65", "K", 1, span=2)),
    "espaltherma_outdoor_air_temp": vt_r(lambda t, i: pair_tile("Außen · zwei Fühler", HPX["outdoor"], i, "Außentemperatur",
                                                        "Außenluft", digits=1, unit="K", a_color="#26a69a",
                                                        b_color="#90a4ae", spark=4), HPX["outdoor"]),
    "espaltherma_leaving_water_temp_before_buh": vt_r(lambda t, i: pair_tile("Vorlauf vor · nach Heizstab", i, HPX["supply"],
                                                                     "vor", "nach", digits=1, unit="K",
                                                                     a_color="#ffb74d", b_color=SUPPLY, spark=4,
                                                                     delta_text=f"'Heizstab ' + {vt_signed(f'{num(HPX['supply'])} - {num(i)}', 1, 'K')}"),
                                                   HPX["supply"]),
    HPX["return"]: vt_r(lambda t, i: spark_tile(t, i, "#64b5f6", "K", 1, span=4)),
    "espaltherma_leaving_water_setpoint": vt_r(lambda t, i: setpoint_tile("Vorlauf gegen Soll", HPX["supply"], num(i),
                                                                 dash(disp(i)), 20, 50, "#e57373", set_item=i)),
    "espaltherma_room_temp_setpoint": vt_r(lambda t, i: setpoint_tile("Raum gegen Soll", HPX["indoor"], num(i), dash(disp(i)),
                                                             18, 26, "#ff8a65", tol=0.5, set_item=i)),
    HPX["tank_set"]: vt_r(lambda t, i: setpoint_tile("Warmwasser gegen Soll", HPX["tank"], num(i), dash(disp(i)), 20, 60,
                                            "#ef5350", tol=2, set_item=i)),
    # the target spread in K as the measured one: its item is a temperature in °C (as K, openHAB would convert it as an
    # absolute temperature), whose formatted state read "3 °C" beside "0,9 K"
    "espaltherma_target_delta_t_heating": vt_r(lambda t, i: pair_tile("Spreizung Soll · Ist", i, None, "Soll", "Ist",
                                                              digits=1, unit="K", a_expr=num(i),
                                                              b_expr=f"({num(HPX['supply'])} - {num(HPX['return'])})",
                                                              value_unit=" K")),
    "espaltherma_target_discharge_temp": vt_r(lambda t, i: setpoint_tile("Heißgas gegen Soll", HPX["hot_gas"], num(i),
                                                                dash(disp(i)), 0, 100, "#ba68c8", tol=3,
                                                                valid=f"{num(i)} > 0", set_item=i),
                                           HPX["hot_gas"]),
    HPX["pressure"]: vt_r(lambda t, i: spark_tile(t, i, "#ba68c8", "bar", 1, span=2)),
    "espaltherma_error_code": vt_r(lambda t, i: ok_tile(t, i, f"['0', '', 'NULL', 'UNDEF'].includes(items.{i}.state)")),
    "heatpump_cycle_lock": vt_r(cycle_tile),
    # ventilation
    "ventilation_power": vt_r(lambda t, i: spark_tile(t, i, VENT_TEAL, "W", 1, span=20)),
    "ventilation_energy_today": vt_r(lambda t, i: compare_tile("Energie heute", i, VENT_TEAL)),
    # water meter
    "water_meter_value": vt_r(lambda t, i: [water_today(t, i),
                                         # black rollers, the fraction on the meter's four red pointers, the
                                         # flow left out, as its own tile stands beside (user, 2026-10-08)
                                         counter_tile("Zählerstand", i, 5, 0, "m³", below=[meter_dials(num(i), 4)])]),
    "water_meter_rate": vt_r(lambda t, i: spark_tile("Durchfluss", i, "#42a5f5", "l/min", 1, span=2, factor=1000,
                                             value_expr=f"={fixed(f'{num(i)} * 1000', 1)} + ' l/min'")),
    "water_meter_timestamp": vt_r(lambda t, i: age_tile("Letzte Ablesung", i, 5)),
    "water_meter_error": vt_r(lambda t, i: ok_tile(t, i, f"['no error', '', 'NULL', 'UNDEF'].includes(items.{i}.state)")),
    # electricity price
    "epex_spot_awattar_total_net": vt_r(lambda t, i: [price_now(t, i), price_mix(t, i)], "epex_spot_awattar_market_gross",
                                     "epex_spot_awattar"),
    "epex_spot_awattar_cheapest_hour": vt_r(lambda t, i: price_strip("Preise der nächsten Stunden", PRICE, i,
                                                                  "epex_spot_awattar_priciest_hour"),
                                         "epex_spot_awattar_cheapest", "epex_spot_awattar_priciest_hour",
                                         "epex_spot_awattar_priciest"),
    # the energy community
    "energy_community_level": vt_r(ec_now, "energy_community_certainty", "energy_community_balance",
                                   "energy_community_production", "energy_community_consumption"),
    "energy_community_window_end": vt_r(ec_window, "energy_community_window_start", "energy_community_window_energy",
                                        "energy_community_window_certainty"),
    # plugs (the widgets' placeholders)
    "zzpfx_energy_today": vt_r(plug_energy),
    "zzpfx_energy_total": vt_r(plug_total),
    "zzpfx_voltage": vt_r(socket_volt),
    "zzpfx_current": vt_r(lambda t, i: socket_load(t, i)),
    "zzpfx_power_factor": vt_r(lambda t, i: triangle_tile("Leistungsdreieck", "zzpfx"), "zzpfx_apparent_power",
                            "zzpfx_reactive_power"),
}
for miele in ("miele_washing_machine_wwg360", "miele_tumble_dryer_twc560wp", "miele_dishwasher_g7465"):
    VALUE_RENDER[miele + "_program_progress"] = (lambda p: (lambda t: (program_tile("Programmablauf", p), {
        p + "_program_elapsed_time", p + "_program_remaining_time", p + "_program_finished_time"})))(miele)
    VALUE_RENDER[miele + "_delayed_start_time_absolute"] = vt_r(lambda t, i: countdown_tile("Startvorwahl", i))



def range_tile(prefix):
    """What the energy charged today means in kilometres at props.range kWh per 100 km: a road with the car where
    the charge takes it, the total since the meter started below."""
    per = "(Number(props.range) || 20)"
    km = f"({num(prefix + '_energy_today')} / {per} * 100)"
    total_km = f"({num(prefix + '_energy_total')} / {per} * 100)"
    top = f"Math.max(50, Math.ceil({km} * 1.25 / 50) * 50)"
    X = lambda e: f"(12 + 276 * {vt_clamp(f'({e}) / {top}', 0, 1)})"
    car = svg("g", [svg("path", d="M-9 -9 L-5 -16 H6 L10 -9 Z", fill="#26a69a", stroke="#26a69a",
                        **{"fill-opacity": "0.35", "stroke-width": "1.4", "stroke-linejoin": "round"}),
                    svg("rect", x=-16, y=-9.5, width=32, height=9, rx=3, fill="#26a69a"),
                    svg("circle", cx=-9, cy=0, r=3.6, fill="#26a69a", style={"stroke": "var(--f7-card-bg-color, #fff)"},
                        **{"stroke-width": "1.6"}),
                    svg("circle", cx=9, cy=0, r=3.6, fill="#26a69a", style={"stroke": "var(--f7-card-bg-color, #fff)"},
                        **{"stroke-width": "1.6"})],
              transform=f"='translate(' + Math.max(28, {X(km)}).toFixed(1) + ' 30)'")
    ticks = [svg_text(f"={X(f'{top} * {k} / 5')}.toFixed(1)", 54, f"=Math.round({top} * {k} / 5) + ({k} === 5 ? ' km' : '')",
                        10, opacity="0.55", anchor="start" if k == 0 else "end" if k == 5 else "middle") for k in range(6)]
    road = svg("svg", [svg("line", x1=12, y1=38, x2=288, y2=38, stroke="currentColor",
                           **{"stroke-opacity": "0.14", "stroke-width": "6", "stroke-linecap": "round"}),
                       svg("line", x1=12, y1=38, x2=f"={X(km)}.toFixed(1)", y2=38, stroke="#26a69a",
                           **{"stroke-width": "6", "stroke-linecap": "round"}),
                       svg("line", x1=16, y1=38, x2=f"=Math.max(16, {X(km)} - 4).toFixed(1)", y2=38,
                           style={"stroke": "var(--f7-card-bg-color, #fff)"},
                           **{"stroke-width": "1.5", "stroke-dasharray": "6 6"}),
                       car, *ticks],
               viewBox="0 0 300 58", style={"display": "block", "width": "100%", "height": "auto", "max-width": "460px",
                                            "margin-top": "4px"})
    return vt_tile([vt_head("Reichweite der Ladung heute", vt_chip(f"={per} + ' kWh / 100 km'")),
                 vt_value(f"='≈ ' + Math.round({km}) + ' km'", "#26a69a"), road,
                 label(f"='seit Zählerbeginn ' + {fixed(num(prefix + '_energy_total'), 0)} + ' kWh ≈ ' + "
                       f"Math.round({total_km}).toLocaleString('de-DE') + ' km'", **{**VT_SUB, "margin-top": "4px"})],
                wide=True, visible="=Number(props.range) > 0")


def plug_refs(prefix, icon, color, title="Nous Steckdose", controllable=True, note=None, switch=None,
              electric_prefix=None, meter=None, kind=None, threshold=None, active=None, frequency=None,
              progress=None, range_=None, plugged=None):
    """The cards every metered plug gets, as widgets: now with switch, power today, energy per day, electrical.
    A device behind a shared meter takes its switch and its electrical values from the meter's items. meter: what
    measures, where the title names the device instead (the E-Auto's, a Shelly EM's derived values). kind,
    threshold, active, frequency, progress: the device's drawing and when it works (plug_icon(); active, frequency
    and progress expressions, as the energy flow or the device's head has them); range_: kWh per 100 km of a car;
    plugged: whether a car's charging cable is plugged in (an expression), drawn on the e-car.
    Returns (now, power, energy per day, electrical)."""
    PLUG_PREFIXES.add(prefix)
    # the first card is titled after what measures and switches: a Nous A1T socket, a Shelly EM on a circuit
    now = {"prefix": prefix, "icon": icon, "color": color, "title": title, "history": TILE_HISTORY}
    if kind:
        now["kind"] = kind
    threshold = STANDBY_ABOVE.get(prefix, threshold)
    if threshold is not None:
        now["threshold"] = threshold
    for key, expr in (("active", active), ("frequency", frequency), ("progress", progress), ("plugged", plugged)):
        if expr is not None:
            now[key] = f"={expr}"
    if not controllable:
        now["controllable"] = False
    if note:
        now["note"] = note
    if switch:
        now["switch"] = switch
    if range_:
        now["range"] = range_
    # the electrical values are titled after the meter too, "Elektrisch · Nous Steckdose" (user, 2026-10-08: as the
    # air conditioner's "Elektrisch · Shelly EM" everywhere)
    electric = {"prefix": electric_prefix or prefix, "title": f"Elektrisch · {meter or title}"}
    return (widget_ref("plug-card", **now), widget_ref("plug-power-card", prefix=prefix, color=color),
            widget_ref("plug-energy-days-card", prefix=prefix, color=color), widget_ref("plug-electric-card", **electric))


def plug_cards(*args, **kw):
    """The plug's cards in two rows: the plug now beside its electrical values, which belong together (user,
    2026-10-08: side by side where that leaves little empty space, else one above the other, on a phone always so),
    the day's power beside the energy per day. A plug card with a note or a car's range is far taller than the
    electrical values: there the two stand one above the other, the day's power taking the height that leaves over
    the energy per day."""
    now, power, days, electric = plug_refs(*args, **kw)
    if kw.get("note") or kw.get("range_"):
        return [two(widget_stack(now, electric), widget_stack(power, days, grow=1))]
    return [two(now, electric), two(power, days)]


# from how many watts a metered device counts as working, its icon's ring pulsing (plug_icon(); 10 W otherwise),
# above its standby as measured over a week (2026-10-05): the receiver and TV ~14 W (on 120-150 W), office 1 ~18 W
# (on 75-100 W), office 2 ~22 W (on 50-85 W); the E-Car's and the ventilation's are the energy flow's, and heat
# pump, air conditioner and the Miele machines pass how the energy flow or their head decides it (user, 2026-10-05:
# as in the energy flow)
STANDBY_ABOVE = {"living_room_entertainment": 50, "office_1": 30, "office_2": 30}


def plug_page(prefix, icon, color, **kw):
    return lambda: plug_cards(prefix, icon, color, **kw)


# ---- appliances with a Miele connection


def miele_page(uid, title, front, p, plug, extra, icon, color):
    def blocks():
        running = miele_state(p)[0]
        program = value_grid([
            vtile("Status", f"{p}_operation_state"), vtile("Programm", f"{p}_active_program"),
            vtile("Programmphase", f"{p}_program_phase"),
            *[vtile(t, f"{p}_{s}") for t, s in extra],
            vtile("Fortschritt", f"{p}_program_progress"), vtile("Laufzeit", f"{p}_program_elapsed_time"),
            vtile("Restzeit", f"{p}_program_remaining_time"), vtile("Fertig um", f"{p}_program_finished_time"),
            vtile("Startvorwahl", f"{p}_delayed_start_time_absolute"),
            vtile("Energie Programm", f"{p}_current_energy_consumption"),
            *([vtile("Wasser Programm", f"{p}_current_water_consumption")] if uid != "tumble_dryer" else []),
            vtile("Betriebszustand", f"{p}_power_state", action="options")])
        states = status_grid([status_tile("Fertig (Miele)", f"{p}_finished", "#43a047"),
                              status_tile("Tür offen", f"{p}_door_signal", "#fb8c00"),
                              status_tile("Fertig (Steckdose)", f"{plug}_finished", "#43a047")])
        now = [appliance_header(front, p), progress_bar(p), states]
        return [two(card("Jetzt", now), card("Programm", [program])),
                *plug_cards(plug, icon, color, kind=front_kind(front), active=running,
                            progress=num(f"{p}_program_progress"))]
    return blocks


# ---- the individual devices


# Heizbetrieb heute and Temperaturen heute beside it as high
HP_DAY_H = 700


def hp_run_panels():
    """The heat pump's day on the page, every value once (user, 2026-10-07): the valve, the defrosts and the two
    electric heaters as bands (user, 2026-10-18: their power's panel stood empty on most days), electricity against
    heat, whose gap the COP under them puts in a number, and the compressor; the water's flow is left to its tile."""
    heaters = [band_panel("Heizstab", HPX["buh1"], [("ON", "An", HEATER_RED)], "Aus",
                          extra=[on_off_series("Heizstab", HPX["buh_power"], HEATER_RED)]),
               band_panel("Zusatzheizung", HPX["bsh"], [("ON", "An", HP_ORANGE)], "Aus",
                          extra=[on_off_series("Zusatzheizung", HPX["bsh_power"], HP_ORANGE)])]
    return hp_bands() + heaters + [
        ([("Strom", ELECTRIC_C), ("Wärme", "#e53935")],
         [area("Wärme", HPX["heat"], "#e53935"), area("Strom", HPX["power"], ELECTRIC_C)], value_axis("W")),
        ("COP", [area("COP", HPX["cop"], COP_C)], value_axis("COP", min=0)),
        ("Verdichter", [line("Verdichter", HPX["hz"], "#78909c")], value_axis("Hz", min=0))]


def hp_temp_panels():
    """The water's and the air's temperatures on the page, each with what it is read against: leaving and inlet
    water with the leaving water's setpoint (user, 2026-10-18), the tank and its setpoint, the outdoor air with the mean
    the heating curve works with and the heat exchanger drawing heat from it."""
    return [([("Vorlauf", SUPPLY), ("Rücklauf", RETURN), ("Soll gestrichelt", SUPPLY)],
             [line("Vorlauf", HPX["supply"], SUPPLY), line("Rücklauf", HPX["return"], RETURN),
              line("Soll", "espaltherma_leaving_water_setpoint", SUPPLY, dashed=True)], span_axis("°C")),
            ([("Warmwasser", DHW_C), ("Soll gestrichelt", DHW_C)],
             [line("Warmwasser", HPX["tank"], DHW_C), line("Soll", HPX["tank_set"], DHW_C, dashed=True)],
             span_axis("°C")),
            ([("Außen", "#26a69a"), (f"{HP_AVG_NAME} gestrichelt", "#26a69a"), ("Wärmetauscher", "#4fc3f7")],
             [line("Außen", HPX["outdoor"], "#26a69a"), line(HP_AVG_NAME, HPX["outdoor_avg"], "#26a69a", dashed=True),
              line("Wärmetauscher", HPX["exchanger"], "#4fc3f7")],
             span_axis("°C"))]


HP_ERROR = "espaltherma_error_code"
HP_NO_ERROR = f"['0', '', 'NULL', 'UNDEF'].includes(items.{HP_ERROR}.state)"
hp_on = lambda item: f"items.{item}.state === 'ON'"
# what the head of the heat pump's page says only while it happens, as a chip beside the valve's purpose (user,
# 2026-10-18: the cards of the units' operation words and modes made the page overloaded): (text, while, colour)
HP_SPECIAL = [("'Abtauen'", hp_on(HPX["defrost"]), "#4fc3f7"),
              (f"'Heizstab ' + {power_fmt(num(HPX['buh_power']))}", f"{num(HPX['buh_power'])} > 0", HEATER_RED),
              (f"'Zusatzheizung ' + {power_fmt(num(HPX['bsh_power']))}", f"{num(HPX['bsh_power'])} > 0", HP_ORANGE),
              (f"'Taktschutz −' + {fixed(num('heatpump_cycle_lock'), 0)} + ' K'", f"{num('heatpump_cycle_lock')} > 0",
               "#78909c"),
              (f"'Fehler ' + items.{HP_ERROR}.state", f"!{HP_NO_ERROR}", "#e53935"),
              ("'Flüstermodus'", hp_on("espaltherma_silent_mode"), "#7e57c2"),
              ("'Geräuscharm'", hp_on("espaltherma_low_noise_control"), "#7e57c2"),
              ("'Frostschutz'", hp_on("espaltherma_freeze_protection"), "#29b6f6"),
              ("'Notbetrieb'", hp_on("espaltherma_emergency_active"), "#e53935"),
              ("'System aus'", hp_on("espaltherma_system_off"), "#78909c"),
              ("'Ölrückführung'", hp_on("espaltherma_oil_return_operation"), "#78909c"),
              ("'Druckausgleich'", hp_on("espaltherma_pressure_equalizing_operation"), "#78909c")]
# every mode of the heat pump, in Diagnose; soft hyphens where a name's one long word met its pill two abreast on a
# phone
HP_MODES = [("Umwälzpumpe", HPX["pump"]), ("Heizstab Stufe 1", HPX["buh1"]), ("Heizstab Stufe 2", HPX["buh2"]),
            ("Warmwasser-Boost", "espaltherma_powerful_dhw_operation"),
            ("Zusatz­heizung Speicher", HPX["bsh"]), ("Heizbetrieb", "espaltherma_space_heating_operation"),
            ("Flüstermodus", "espaltherma_silent_mode"),
            ("Speicher Komfort­modus", "espaltherma_storage_comfort_mode"),
            ("Speicher Eco-Modus", "espaltherma_storage_eco_mode"), ("Nachheizen", "espaltherma_reheat"),
            ("System aus", "espaltherma_system_off"), ("Thermostat­schalter", "espaltherma_thermostat_switch"),
            ("Frostschutz", "espaltherma_freeze_protection"),
            ("Thermoschutz Heizstab", "espaltherma_thermal_protector_buh"),
            ("Thermoschutz Zusatz­heizung", "espaltherma_thermal_protector_bsh"),
            ("Notbetrieb", "espaltherma_emergency_active"), ("Abtauen", HPX["defrost"]),
            ("Geräusch­armer Betrieb", "espaltherma_low_noise_control"),
            ("Anforderungs­signal", "espaltherma_demand_signal"),
            ("Neustart-Standby", "espaltherma_restart_standby"),
            ("Anlauf­steuerung", "espaltherma_startup_control"),
            ("Öl­rück­führung", "espaltherma_oil_return_operation"),
            ("Druck­ausgleich", "espaltherma_pressure_equalizing_operation")]


def hp_head():
    """The head of the heat pump's page: its node from the energy flow large, its operation badge on the ring, the
    tank's charge as the arc filling towards its expected end; its power, the valve's purpose and HP_SPECIAL as
    chips; while the tank charges the time left, the end large and the charge as a bar (user, 2026-10-05: as
    Waschmaschine 1)."""
    icon = node_icon("heat-pump-split", HP_ORANGE, flowing(num(HP), HP_FLOW), share=DHW_PROGRESS,
                     badges=hp_mode_badges(0, 0), power=num(HP), frequency=num(HPX["hz"]))
    specials = []
    for text, while_, color in HP_SPECIAL:
        specials.append(chip(f"={text}", color))
        specials[-1]["config"]["visible"] = f"={while_}"
    row_ = chips(chip(f"={disp(HPX['valve'])}", "#ffa726"),
                 timer_chip(f"={hm(DHW_LEFT)}", f"={DHW_ETA_OK}", tint=HP_ORANGE), *specials)
    row_["config"]["style"]["justify-content"] = "flex-start"
    since = f"Math.max(0, dayjs().diff(dayjs(items.{DHW_SINCE}.state), 'minute'))"
    return [hero("material:heat_pump", "#fb8c00", "Elektrische Leistung", f"={disp(HPX['power'])}",
                 [row_, label(f"='fertig um ' + {DHW_DONE}", f"={DHW_ETA_OK}", **{"font-size": "22px",
                                                                               "font-weight": "700"})],
                 picture=icon),
            bar(f"100 * {DHW_PROGRESS}", HP_ORANGE, f"={hm(since)} + ' vergangen'", f"={hm(DHW_LEFT)} + ' übrig'",
                f"={DHW_ETA_OK}")]


def hp_circuit_tile():
    """The heating circuit in one tile (user, 2026-10-18): leaving and inlet water with their spread between them, as
    spread_tile(), the leaving water against its setpoint in the head, the setpoint, the target spread, the flow and
    the pump's signal under the pipe; a tap shows the leaving water, its setpoint dashed and the inlet water."""
    sup, ret, setp = HPX["supply"], HPX["return"], "espaltherma_leaving_water_setpoint"
    d, off = f"({num(sup)} - {num(ret)})", f"({num(sup)} - {num(setp)})"
    side = lambda name, item, color, align: div([label(name, **{**VT_SUB, "text-align": align}),
                                                 vt_value(f"={fixed(num(item), 1)} + ' °C'", color, ident=True,
                                                          **{"text-align": align})], **{"min-width": "0"})
    delta = vt_chip(f"='ΔT ' + {fixed(d, 1)} + ' K'")
    delta["config"]["style"].update({"justify-self": "center", "margin-bottom": "4px"})
    delta["config"]["class"] = "spread-delta"
    row_ = div([side("Vorlauf", sup, SUPPLY, "left"), delta, side("Rücklauf", ret, RETURN, "right")],
               **{"display": "grid", "grid-template-columns": "1fr auto 1fr", "align-items": "end", "gap": "4px 8px",
                  "margin-top": "4px"})
    row_["config"]["class"] = "spread-row"
    narrow = div([row_], **{"container-type": "inline-size"})
    narrow["config"]["stylesheet"] = (
        "@container (max-width: 235px) { .spread-row { grid-template-columns: 1fr 1fr !important; }\n"
        "  .spread-delta { grid-column: 1 / -1; grid-row: 2; margin: 0 !important; } }")
    pipe = div([vt_icon("chevron_right", 12) for _ in range(3)],
               **{"display": "flex", "justify-content": "space-around", "align-items": "center", "color": "#ffffff",
                  "height": "10px", "border-radius": "5px", "margin-top": "8px", "overflow": "hidden",
                  "background": f"linear-gradient(90deg, {SUPPLY}, {RETURN})"})
    head = vt_head("Heizkreis", vt_chip(f"={vt_signed(off, 1, 'K')} + ' zum Soll'",
                                        f"(Math.abs({off}) <= 1 ? 'good' : 'warn')"))
    lines = [label(f"='Vorlauf-Soll ' + {fixed(num(setp), 1)} + ' °C · ΔT-Soll ' + "
                   f"{fixed(num('espaltherma_target_delta_t_heating'), 1)} + ' K'", **{**VT_SUB, "margin-top": "8px"}),
             label(f"='Durchfluss ' + {dash(disp(HPX['flow']))} + ' · Pumpe ' + "
                   f"{dash(disp('espaltherma_water_pump_signal'))}", **{**VT_SUB, "margin-top": "2px"})]
    return vt_tile([head, narrow, pipe, *lines], sup, "Heizkreis",
                   second={"item2": setp, "name": "Vorlauf", "name2": "Soll", "color": SUPPLY, "color2": SUPPLY,
                           "dashed2": True, "item3": ret, "name3": "Rücklauf", "color3": RETURN, "scale": True})


def plain_tile(title, item):
    """A value as it is, without its renderer's form (a course a chart on the same page draws already)."""
    return vt_tile([vt_head(title), vt_value(f"={dash(disp(item))}")], item, title)


def mode_tile(title, item):
    """status_tile() whose name wraps instead of being cut, for two abreast on a phone."""
    t = status_tile(title, item)
    t["slots"]["default"][0]["config"]["style"].update({"white-space": "normal", "overflow": "visible",
                                                         "line-height": "1.25"})
    return t


def two_on_phone(grid, least):
    """A grid of tiles two abreast on a phone; on a wider screen as wide as least px each, as many as fit."""
    grid["config"]["style"]["grid-template-columns"] = (f"={NARROW} ? 'repeat(2, minmax(0, 1fr))' : "
                                                        f"'repeat(auto-fill, minmax({least}px, 1fr))'")
    return grid


def heatpump_blocks():
    """The heat pump's page (user, 2026-10-18, from the proposal page: "noch sehr überladen"): every value once.
    Jetzt is the present, actual against setpoint: the heating circuit in one tile, the tank, the room, outdoors with
    both sensors, the compressor, the water pressure and the heating curve; Heute the day's electricity and heat
    against yesterday's, by purpose, and its COPs. Under them the same per day of the month, then the day's courses,
    then Diagnose for when something seems off: the refrigerant, the units' operation words, the cycle guard, the
    error code, the leaving water before the backup heater, the second setpoint, every mode and the refrigerant's
    day; the Shelly EM at the foot."""
    P = HPX
    controls = controls_box(
        smart_grid_section(row=True),
        operation_section(row=True),
        dhw_setpoint(row=True),
        dhw_boost(),
        lw_offset(row=True),
        day_heating_offset(row=True))
    now = hp_head() + [value_grid([
        vtile("Heizleistung", P["heat"], color="#e53935"),  # Strom → Wärme jetzt, only while it runs
        hp_circuit_tile(),
        vtile("Warmwasser", P["tank"]),  # the tank against its setpoint
        vtile("Raum Sollwert", "espaltherma_room_temp_setpoint"),  # Raum gegen Soll
        pair_tile("Außen", P["outdoor"], "espaltherma_outdoor_air_temp", "Außentemperatur", "Außenluft", digits=1,
                  unit="K", a_color="#26a69a", b_color="#90a4ae"),
        ring_tile("Verdichter", P["hz"], "#fb8c00", pct_expr=f"{num(P['hz'])} / {HZ_FULL} * 100",
                  sub=f"='von {HZ_FULL} Hz · Inverter ' + {dash(disp('espaltherma_inv_primary_current'))}"),
        vtile("Wasserdruck", "espaltherma_water_pressure"),
        # the heating curve learnt from the last year's heating, with its input and output now: the outdoor mean it
        # works with, the leaving water setpoint it makes of it (user, 2026-10-09)
        heating_curve_tile("Heizkurve", P["outdoor_avg"], "espaltherma_leaving_water_setpoint",
                           f"Außen {HP_AVG_NAME}", "Vorlauf-Soll", "#26a69a", SUPPLY)])]
    # the day's two flows are gone: they repeated these tiles' numbers (user, 2026-10-18)
    today = value_grid([vtile("Elektrisch heute", "espaltherma_energy_today"),
                        vtile("Heizung", "espaltherma_energy_space_today"),
                        vtile("Warmwasser", "espaltherma_energy_dhw_today"),
                        vtile("Standby", "espaltherma_energy_standby_today"),
                        vtile("Wärme heute", "espaltherma_heating_energy_today", color="#e53935"),
                        vtile("Wärme Heizung", "espaltherma_heating_energy_space_today"),
                        vtile("Wärme Warmwasser", "espaltherma_heating_energy_dhw_today"),
                        vt_tile([vt_head("COP heute"),
                                 cop_row("espaltherma_dcop", "espaltherma_dcop_space", "espaltherma_dcop_dhw")],
                                "espaltherma_dcop", "Tages-COP", wide=True)])
    before = "espaltherma_leaving_water_temp_before_buh"
    checks = value_grid([
        plain_tile("Wärmetauscher Mitte", "espaltherma_heat_exchanger_mid_temp"),
        plain_tile("Kältemittel flüssig", "espaltherma_refrig_temp_liquid_side"),
        vtile("Soll-Heißgas", "espaltherma_target_discharge_temp"),  # Heißgas gegen Soll
        plain_tile("Kältemitteldruck", P["pressure"]),
        plain_tile("Drucksensor-Temp.", "espaltherma_pressure_sensor_temp"),
        # the leaving water before and after the backup heater, what it adds as the chip; short titles, as two
        # abreast on a phone cut the longer ones
        pair_tile("Heizstab", before, P["supply"], "Vorlauf vor", "nach", digits=1, unit="K", a_color="#ffb74d",
                  b_color=SUPPLY, delta_text=vt_signed(f"{num(P['supply'])} - {num(before)}", 1, "K")),
        plain_tile("Vorlauf-Soll Zusatz", "espaltherma_leaving_water_setpoint_add"),
        plain_tile("Außengerät Betrieb", "espaltherma_operation_mode"),
        plain_tile("Innengerät Betrieb", "espaltherma_i_u_operation_mode"),
        vtile("Taktschutz", "heatpump_cycle_lock"),
        vtile("Fehler", HP_ERROR)])
    sub = lambda text: label(text, **{"font-size": "13px", "font-weight": "600", "opacity": "0.6",
                                      "padding": "8px 16px 4px"})
    diagnose = [two_on_phone(checks, 220), sub("Modi"),
                two_on_phone(status_grid([mode_tile(t, i) for t, i in HP_MODES]), 210), sub("Kältemittel heute"),
                stacked_chart([pn for pn in hp_refrigerant_panels() if pn[0] != "Wärmetauscher"], 420)]
    plug, _, _, electric = plug_refs("heatpump", "material:heat_pump", "#fb8c00", title="Shelly EM",
                                     kind="heat-pump-split", active=flowing(num(HP), HP_FLOW), frequency=num(P["hz"]))
    # the values on top, the controls over today beside the present; the days of the month right under today, whose
    # days they are (user, 2026-10-18: Wärmepumpe pro Tag up, no longer last); the day's courses; the Shelly EM's
    # cards side by side at the foot (user, 2026-10-08: they belong together; 2026-10-18: "ganz runter"). The Shelly
    # EM's power and energy per day, the outdoor air sensor and the water pressure have no chart: Heizbetrieb heute and
    # Wärmepumpe pro Tag show the electricity with the heaters, every value tile opens its own history, and the
    # electricity by purpose per day is the heat pump card's Elektrisch popup's
    return [two(stack(card("Steuerung", [controls]), card("Heute", [today])), card("Jetzt", now)),
            two(card("Wärmepumpe pro Tag", [hp_days()]),
                card("COP nach Zweck pro Tag", [hp_cop_month(total=False, height="300px")])),
            # the mean powers per day across under them (user, 2026-11-28)
            one(card("Ø Leistung pro Tag", [hp_day_means()])),
            two(card("Heizbetrieb heute", [stacked_chart(hp_run_panels(), HP_DAY_H)]),
                card("Temperaturen heute", [stacked_chart(hp_temp_panels(), HP_DAY_H)])),
            one(card("Diagnose", diagnose)),
            two(plug, electric)]


def air_conditioning_blocks():
    controls = controls_box(
        *ac_control_rows(),
        div([comp("oh-icon", {"icon": "material:restart_alt", "width": 22, "height": 22}),
             label("Faikout neu starten", **{"flex": "1", "font-size": "14px"}),
             comp("oh-button", {"text": "Neu starten", "action": "command", "actionItem": "faikout_perfera_restart",
                                "actionCommand": "ON", "actionConfirmation": "Faikout Perfera neu starten?",
                                "actionFeedback": "Neustart gesendet", "outline": True, "small": True})],
            **{"display": "flex", "align-items": "center", "gap": "10px", "padding": "5px 2px"}), top=6)
    on = AC_ON_STATE
    # its node from the energy flow large, its mode badge on the ring, the timer's time left as the arc; while the
    # timer runs the time left, when it switches the unit off, large, and the timer as a bar (user, 2026-10-05: as
    # Waschmaschine 1)
    full = timer_full("air_conditioning_timer", 720)
    icon = node_icon("air-conditioner", AC_BLUE, flowing(AC_FLOW, AC_ON), share=f"{M_AC} / {full}",
                     badges=[ring_badge(round(-ON_RING, 1), round(-ON_RING, 1), AC_MODE_ICON, AC_BLUE, AC_ON_STATE)],
                     power=AC_FLOW)
    now = [hero("material:ac_unit", AC_BLUE, "Raumtemperatur", f"={disp('faikout_perfera_temperature')}",
                [chips(chip(f"={on} ? 'An · ' + {disp('faikout_perfera_mode')} : 'Aus'",
                            f"={on} ? '{AC_BLUE}' : '#9e9e9e'"),
                       timer_chip(f"={hm(M_AC)}", f"={M_AC} > 0", tint=AC_BLUE)),
                 label(f"='aus um ' + {clock_in(M_AC)}", f"={M_AC} > 0",
                       **{"font-size": "22px", "font-weight": "700"})],
                picture=icon),
           timer_bar(M_AC, full, AC_BLUE),
           value_grid([vtile("Geräteleistung", "air_conditioning_unit_power", color=AC_BLUE),
                      vtile("Außengerät", "faikout_perfera_power"), vtile("Außentemperatur", "faikout_perfera_outdoor_temperature"),
                      vtile("Flüssigkeitstemperatur", "faikout_perfera_liquid_temperature"),
                      vtile("Solltemperatur", "faikout_perfera_temperature_setpoint"),
                      vtile("Lüfterdrehzahl", "faikout_perfera_fan_speed"),
                      vtile("Verdichterfrequenz", "faikout_perfera_compressor_frequency")])]
    # its power with the compressor and the room with the outdoor air, each pair overlapping in one grid (user,
    # 2026-10-05), over the liquid line, on one time pointer
    temps = stacked_chart([
        ((("Leistung", AC_BLUE), ("Verdichter", "#78909c")),
         [area("Leistung", "air_conditioning_unit_power", AC_BLUE),
          line("Verdichter", "faikout_perfera_compressor_frequency", "#78909c", y=1)],
         [value_axis("W", min=0), value_axis("Hz", min=0, minInterval=1)]),
        ((("Raum", "#fb8c00"), ("Außen", "#26a69a")),
         [line("Raum", "faikout_perfera_temperature", "#fb8c00"),
          line("Außen", "faikout_perfera_outdoor_temperature", "#26a69a")], span_axis("°C")),
        ("Flüssigkeit", [line("Flüssigkeit", "faikout_perfera_liquid_temperature", "#29b6f6")], span_axis("°C"))],
        720)  # the power of the day beside it takes what its energy per day leaves of this height
    plug, power, days, electric = plug_refs("air_conditioning_unit", "material:ac_unit", AC_BLUE, title="Shelly EM",
                                            switch="air_conditioning_switch", electric_prefix="air_conditioning",
                                            kind="air-conditioner",
                                            active=flowing(AC_FLOW, AC_ON))
    # in its two-column grid without empty card space (user, 2026-10-06): the controls beside Jetzt, the Shelly EM
    # beside its electrical values (user, 2026-10-08: they belong together), the day's operation beside the plug's
    # power of the day, which takes the height left over its energy per day
    return [two(card("Steuerung", [controls]), card("Jetzt", now)),
            two(plug, electric),
            two(card("Betrieb heute", [temps]), widget_stack(power, days, grow=1))]


VENT_LEVELS = [("1", "Niedrig"), ("2", "Mittel"), ("3", "Hoch")]


def ventilation_blocks():
    controls = controls_box(
        section("material:air", "Stufe", VENT_TEAL, [state_bar("esplyfterl_level", VENT_LEVELS, VENT_TEAL)], row=True),
        vent_timer(row=True),
        switch_row("Automatik", "material:tune", "ventilation_management", VENT_TEAL),
        switch_row("CO2-Automatik", "material:co2", "ventilation_co2_management", VENT_TEAL),
        switch_row("Feuchte-Automatik", "material:water_drop", "ventilation_humidity_management", VENT_TEAL),
        switch_row("Temperatur-Automatik", "material:thermostat", "ventilation_temperature_management", VENT_TEAL))
    # the level (a text item of 1 to 3, which MainUI's series reads as numbers) over the air the automations act on,
    # CO2 and humidity overlapping in one grid, so their reactions read on one time pointer (user, 2026-10-05: without
    # the plug's power); the Apollo AIR-1's since the rule takes them from it (user, 2026-11-11)
    names = [(int(v), t) for v, t in VENT_LEVELS]
    air = stacked_chart([
        ("Stufe", [text_values(line("Stufe", "esplyfterl_level", VENT_TEAL, step="end"), names)],
         value_axis("", min=0, max=3, interval=1, splitLine={"show": False},
                    axisLabel={"formatter": "=(v) => ['', " + ", ".join(f"'{t}'" for _, t in names) + "][v]"})),
        ((("CO₂", "#78909c"), ("Luftfeuchtigkeit", "#29b6f6")),
         [line("CO₂", "apollo_air_1_co2", "#78909c"),
          line("Luftfeuchtigkeit", "apollo_air_1_humidity", "#29b6f6", y=1)],
         [value_axis("ppm", scale=True), span_axis("%")], 2)], 480)  # across the page's whole width
    # Jetzt (user, 2026-10-05: as Waschmaschine 1): its node from the energy flow large, its level badge on the ring,
    # the timer's time left as the arc; while the timer holds the level the time left, when the automations take over
    # again (or the timer ends, with them off), large, and the timer as a bar
    full = timer_full("ventilation_timer", 360)
    icon = node_icon("ventilation", VENT_TEAL, flowing(VENT_POWER, 5), share=f"{M_VENT} / {full}",
                     badges=[vent_level_badge(0, 0)], power=VENT_POWER)
    level = "=" + " : ".join(f"items.esplyfterl_level.state === '{v}' ? '{t}'" for v, t in VENT_LEVELS) + " : '–'"
    auto = "items.ventilation_management.state === 'ON'"
    now = [hero("material:air", VENT_TEAL, "Stufe", level,
                [chips(chip(f"={power_fmt(VENT_POWER)}", VENT_TEAL),
                       timer_chip(f"={hm(M_VENT)}", f"={M_VENT} > 0", tint=VENT_TEAL)),
                 label(f"=({auto} ? 'Automatik ab ' : 'Timer bis ') + {clock_in(M_VENT)}", f"={M_VENT} > 0",
                       **{"font-size": "22px", "font-weight": "700"})], picture=icon),
           timer_bar(M_VENT, full, VENT_TEAL),
           value_grid([vtile("CO₂", "apollo_air_1_co2"),
                      vtile("Luftfeuchtigkeit", "apollo_air_1_humidity"),
                      vtile("Leistung", "ventilation_power"), vtile("Energie heute", "ventilation_energy_today")])]
    # the controls on the left beside Jetzt, on a phone on top (user, 2026-10-05), as on the heat pump's page; the day
    # below across the whole width
    return [two(card("Steuerung", [controls]), card("Jetzt", now)),
            one(card("Lüftung heute", [air])),
            *plug_cards("ventilation", "material:air", VENT_TEAL, kind="ventilation", threshold=5)]


# The battery holds about 7 kWh (charged from 3 to 100 % with 6.98 kWh net on 2026-10-03) and discharges down to
# 3 %: its page shows the energy above that floor and the room left. Its estimate of when it would be full or
# empty next (from the PV forecast's hours less the house's habit) was removed on 2026-12-16 at the user's word,
# as it was rarely right.
BATT_KWH_PER_PERCENT, BATT_FLOOR = 0.07, 3


def clock_in(minutes):
    """The clock time so many minutes (an expression) from now, with the weekday before it beyond today."""
    return ("((m) => dayjs().add(m, 'minute').isSame(dayjs(), 'day') ? dayjs().add(m, 'minute').format('HH:mm') : "
            f"dayjs().add(m, 'minute').format('dd HH:mm'))({minutes})")


def energy_storage_blocks():
    # the power's direction, as the meter's head names Bezug or Einspeisung; at rest within 10 W either way, as the
    # energy flow draws no dots below that
    direction = f"{num(BATT)} < -10 ? 'Ladeleistung' : {num(BATT)} > 10 ? 'Entladeleistung' : 'Ruht'"
    soc = f"Math.max(0, Math.min(100, {num(SOC)}))"
    # as Waschmaschine 1 in the battery's green (user, 2026-10-05): its node from the energy flow large, the charge
    # on its ring and in it, pulsing while power flows; beside it, built as the meter's head, the power large with its
    # sign (negative while charging) under its direction (user, 2026-12-16: the charge in % there only repeated the
    # icon); the charge as a bar under it, the energy above the floor and the room left at its ends
    icon = node_icon("battery", BATTERY_GREEN, flowing(num(BATT), 10), share=f"{num(SOC)} / 100", soc=num(SOC))
    now = [hero("material:battery_charging_full", BATTERY_GREEN, f"={direction}", kw_signed(BATT), picture=icon),
           bar(soc, BATTERY_GREEN,
               f"={fixed(f'Math.max(0, {soc} - {BATT_FLOOR}) * {BATT_KWH_PER_PERCENT}', 1)} + ' kWh nutzbar'",
               f"={fixed(f'(100 - {soc}) * {BATT_KWH_PER_PERCENT}', 1)} + ' kWh frei'"),
           value_grid([vtile("Leistung", BATT, kw_signed(BATT)),
                      vtile("Status", "huawei_inverter_energy_storage_running_status"),
                      vtile("Geladen heute", "huawei_inverter_energy_storage_day_charge"),
                      vtile("Entladen heute", "huawei_inverter_energy_storage_day_discharge")])]
    control_items = [
        comp("oh-label-item", {"action": "options", "actionItem": "huawei_inverter_energy_storage_forcible_charge_discharge",
                               "icon": "material:battery_charging_full", "item": "huawei_inverter_energy_storage_forcible_charge_discharge",
                               "title": "Zwangsladen/-entladen"}),
        comp("oh-label-item", {**(item_modal("huawei_inverter_energy_storage_remaining_charge_discharge_time",
                                             "Restzeit Laden/Entladen")
                                  if item_kind("huawei_inverter_energy_storage_remaining_charge_discharge_time")[0]
                                  != "none" else {}),
                               "icon": "material:hourglass_bottom", "item": "huawei_inverter_energy_storage_remaining_charge_discharge_time",
                               "title": "Restzeit Laden/Entladen"})]
    # 8 px above: the first row's content 32 px under the title's line, as from the card's edges
    controls = [comp("f7-list", {"style": {"margin": "8px 0"}}, default=control_items),
                controls_box(battery_power_slider("huawei_inverter_energy_storage_forcible_charge_power",
                                                  "Zwangsladeleistung", "beim Zwangsladen"),
                             battery_power_slider("huawei_inverter_energy_storage_forcible_discharge_power",
                                                  "Zwangsentladeleistung", "beim Zwangsentladen"),
                             battery_period_slider()),
                value_grid([vtile("Zwangsladestatus", "huawei_inverter_energy_storage_forcible_status")])]
    totals = value_grid([vtile("Ladestand", SOC), vtile("Geladen gesamt", "huawei_inverter_energy_storage_total_charge"),
                        vtile("Entladen gesamt", "huawei_inverter_energy_storage_total_discharge"),
                        vtile("Busspannung", "huawei_inverter_energy_storage_bus_voltage"),
                        vtile("Busstrom", "huawei_inverter_energy_storage_bus_current")])
    u = "huawei_inverter_energy_storage_unit_1_"
    unit = value_grid([vtile("Status", u + "running_status"), vtile("Ladestand", u + "soc"), vtile("Leistung", u + "power"),
                      vtile("Geladen heute", u + "day_charge"), vtile("Entladen heute", u + "day_discharge"),
                      vtile("Geladen gesamt", u + "total_charge"), vtile("Entladen gesamt", u + "total_discharge"),
                      vtile("Busspannung", u + "bus_voltage"), vtile("Busstrom", u + "bus_current"),
                      vtile("Temperatur", u + "temperature")])
    # the power (negative while charging) and the charge overlapping in one grid (user, 2026-10-05)
    chart_ = stacked_chart([((("Leistung", "#7cb342"), ("Ladestand", "#2e7d32")),
                             [area("Leistung", BATT, "#7cb342"), line("Ladestand", SOC, "#2e7d32", y=1)],
                             [value_axis("W"), value_axis("%", min=0, max=100)])], 400)
    # the controls beside Jetzt, the storage over the day's power beside unit 1, the chart taking the height unit 1
    # leaves, at least 250 px, so no card stands with empty space (user, 2026-10-06)
    return [two(card("Jetzt", now), card("Steuerung", controls)),
            two(stack(card("Speicher", [totals]), card("Leistung heute", [fill_stacked(chart_, "250px")], fill=True)),
                card("Einheit 1", [unit]))]


# ---- the E-Auto: what the Škoda Enyaq reports itself through the MyŠkoda Public API (rule skoda_enyaq_status, items
# skoda_enyaq_*), above its charging at home as the air conditioner's Shelly EM measures it


def skoda(suffix):
    return "skoda_enyaq_" + suffix


SKODA_CHARGING = f"items.{skoda('charging_state')}.state === 'CHARGING'"
# the charge while the car charges, between its reports (user, 2026-11-02: at 2 kW at home it reports only every few
# hours): the rule's estimate from its last reported charge power, shown where it lies a percent above what
# the car last reported; SOC_NOW is the charge to draw
SOC_EST = skoda("soc_estimate")
SOC_ESTIMATED = f"({ok(SOC_EST)} && Math.round({num(SOC_EST)}) > Math.round({num(skoda('soc'))}))"
SOC_NOW = f"({SOC_ESTIMATED} ? {num(SOC_EST)} : {num(skoda('soc'))})"
# minutes since the car last reported, beside "hochgerechnet" (user, 2026-11-02); MainUI works an expression out again
# only when an item it reads changes, here the estimate, every 5 minutes while it rises
SINCE_REPORT = f"Math.max(0, dayjs().diff(dayjs(items.{skoda('updated')}.state), 'minute'))"


def clock_of(item):
    """A coming point in time as its clock (18:40), with the weekday before it beyond today (Mo 06:06)."""
    return (f"((t) => t.isSame(dayjs(), 'day') ? t.format('HH:mm') : t.format('dd HH:mm'))"
            f"(dayjs(items.{item}.state))")


def when_short(item):
    """A point in time of the last days as weekday and clock (So 15:56), an older one with its date (18.10. 15:56):
    absolute, as MainUI does not re-evaluate an expression as time passes."""
    return (f"({ok(item)} ? ((t) => dayjs().diff(t, 'day') < 6 ? t.format('dd HH:mm') : t.format('DD.MM. HH:mm'))"
            f"(dayjs(items.{item}.state)) : '–')")


def target_bar(pct, target, color, left, right):
    """bar() with a mark at target (an item, per cent): a car's charge and the charge target set in it."""
    mark = div([], visible=f"={num(target)} > 0",
               **{"position": "absolute", "top": "-3px", "bottom": "-3px", "width": "2px", "border-radius": "1px",
                  "background": "var(--f7-text-color)", "opacity": "0.55",
                  "left": f"='calc(' + {vt_clamp(num(target))} + '% - 1px)'"})
    track = div([div([div([], **{"width": f"=Math.min(100, {pct}) + '%'", "height": "100%", "background": color,
                                 "border-radius": "4px"})],
                     **{"height": "100%", "border-radius": "4px", "overflow": "hidden"}), mark],
                **{"position": "relative", "height": "8px", "border-radius": "4px",
                   "background": "rgba(127, 127, 127, 0.18)"})
    return div([track, bar_ends(left, right)], **{"padding": "0 16px 16px"})


def bar_ends(left, right):
    """The small texts under a bar's two ends."""
    return div([label(left), label(right)],
               **{"display": "flex", "justify-content": "space-between", "font-size": "12px", "opacity": "0.7",
                  "margin-top": "4px"})


# The car in Škoda's own renders of it (user, 2026-11-13/14, variant A of three previews): its side with what it
# reports drawn on it, and the cockpit over the climate's controls. The pictures are the user's and not the
# repository's: applied by hand to openHAB's html folder (/static/enyaq/), four WebP files, side.webp (the right
# side, where the charge port is, 1680 x 700 px of the render with 120 px of room above the roof), trunk.webp (the
# open boot), dash.webp (the cockpit, the whole 1920 x 1080 render) and port.webp (the charge port open with the plug
# in it, cut from the MyŠkoda app's picture of the car charging; user, 2026-11-15). Without them the page draws the
# car as the energy flow does. openHAB serves /static/ with a year's cache, so each address carries its file's
# checksum.
ENYAQ_PHOTO_DIR = os.environ.get("ENYAQ_PHOTOS", "/etc/openhab/html/enyaq")
# the pictures' pixels, the renders' as drawn on
ENYAQ_SIZE = {"side": (1680, 700), "trunk": (1653, 1080), "dash": (1920, 1080), "port": (98, 56)}


def enyaq_photos():
    """name: address of each of the car's pictures, or nothing while one is missing."""
    found = {}
    for name in ENYAQ_SIZE:
        try:
            with open(os.path.join(ENYAQ_PHOTO_DIR, name + ".webp"), "rb") as f:
                found[name] = f"/static/enyaq/{name}.webp?v=" + hashlib.sha256(f.read()).hexdigest()[:8]
        except OSError:
            return {}
    return found


ENYAQ_PHOTO = enyaq_photos()
ENYAQ_OPEN = "#fb8c00"  # what stands open or unlocked
ENYAQ_BRIGHT = "#2fd6c3"  # the car's colour, lighter: on the dark sill the charge has to stand out
ENYAQ_DY = 120  # the side view's room above the car in the file; the outlines below count from under it
# the part of the side view the page shows: 40 px of that room, for the boot's picture (user, 2026-11-14: less room
# above the car)
ENYAQ_SIDE_VIEW = (0, 80, 1680, 620)
# the charge's bar at the sill's lower edge, clear of the doors, in the side view's pixels
ENYAQ_BAR = (552, 572, 580, 34)
# The charge port's picture where it lies on the side view (x, y, width, height), in the side view's pixels without
# the room above: the recess's middle above the rear wheel at the tail light's height, the line from the tail light
# through its upper third as on the car, scaled 1.3 by the rear wheel's size in the app's picture; the cable leaves
# the plug at ENYAQ_PLUG.
ENYAQ_PORT = (281, 175, 127, 73)
ENYAQ_PLUG = (338, 220)
# The flap closed, a rectangle with equally rounded corners around the open port's recess (x, y, width, height,
# corner radius; user, 2026-11-16: the trapezium of the app's picture is its perspective, and every corner is
# rounded alike): its shut line drawn as the render's own seams are, black and about 1.6 px wide.
ENYAQ_FLAP = (289, 189, 69, 52, 8)
# The body parts as the side view shows them, in its pixels without the room above. The doors with their window
# frames: seams and the paint's lower edge, which falls towards the front, snapped to the photo (the darkest pixel
# across a seam, the strongest step at the paint's edge), the tops along the chrome traced at 4x; the small fixed
# pane before the mirror is the body's. The dark cladding under the paint belongs to the doors too, but is left to
# the charge's bar.
ENYAQ_REAR_DOOR = [
    (472, 54), (550, 48), (625, 44), (675, 43), (731, 43), (750, 172), (760, 200), (762, 211), (763, 229), (768, 268),
    (769, 285), (770, 314), (769, 338), (769, 355), (775, 384), (776, 401), (547, 391), (542, 372), (538, 360),
    (528, 338), (522, 328), (508, 311), (492, 295), (469, 279), (464, 276), (451, 263), (443, 247), (427, 199),
    (420, 177), (416, 155), (420, 149), (421, 143), (424, 131), (427, 126), (455, 73), (462, 63), (467, 59)]
ENYAQ_FRONT_DOOR = [
    (732, 44), (795, 45), (850, 51), (900, 61), (945, 72), (995, 90), (1045, 112), (1090, 136), (1103, 144),
    (1120, 184), (1120, 187), (1136, 214), (1140, 227), (1139, 239), (1142, 273), (1142, 310), (1139, 357),
    (1135, 419), (776, 401), (775, 384), (769, 355), (769, 338), (770, 314), (769, 285), (768, 268), (763, 229),
    (762, 211), (760, 200), (750, 172)]
ENYAQ_REAR_GLASS = [(474, 60), (525, 57), (600, 51), (675, 49), (710, 50), (718, 170), (625, 166), (525, 161),
                    (429, 154)]
ENYAQ_FRONT_GLASS = [(755, 51), (800, 51), (850, 55), (900, 66), (950, 81), (1000, 101), (1037, 119), (1042, 137),
                     (1022, 146), (1014, 160), (1015, 186), (900, 180), (784, 173), (776, 137)]
# The tailgate, from the side its spoiler and fin with the car's rear edge below, and the bonnet between its upper
# outline and its shut line to the wing: the outlines against the background from the photo's alpha, the fin's seam
# and the headlight's upper edge from its brightness, the shut line by hand at 4x.
ENYAQ_TAILGATE = [(303, 51), (231, 62), (180, 71), (180, 77), (193, 91), (198, 100), (192, 101), (189, 104),
                  (157, 141), (147, 148), (143, 155), (141, 162), (149, 163), (205, 123), (253, 89), (268, 78),
                  (284, 68), (304, 53)]
ENYAQ_TAIL_EDGE = [(141, 159), (120, 173), (123, 187), (123, 200), (114, 250), (114, 257), (124, 300)]
ENYAQ_BONNET = [(1178, 182), (1212, 180), (1253, 179), (1330, 188), (1377, 196), (1400, 201), (1453, 218),
                (1500, 237), (1524, 250), (1524, 258), (1501, 252), (1473, 245), (1432, 238), (1383, 234),
                (1360, 233), (1275, 227), (1260, 221), (1217, 217), (1210, 211), (1200, 203)]
# The cockpit: the part of the render to show, the windscreen and the dashboard without the doors, and what the
# climate tints: the windscreen from its lower rim, read from the render's transparent glass between the A-pillars,
# level from the pillars' feet to the picture's sides, up to the picture's top.
ENYAQ_DASH_VIEW = (250, 30, 1420, 560)
ENYAQ_WINDSCREEN = [
    (250, 30), (1670, 30), (1670, 333), (1470, 333), (1430, 330), (1390, 328), (1350, 325), (1310, 323), (1270, 322),
    (1230, 320), (1190, 319), (1150, 318), (1110, 317), (1070, 316), (1030, 315), (990, 315), (950, 315), (910, 315),
    (870, 316), (830, 316), (790, 317), (750, 318), (710, 319), (670, 321), (630, 322), (590, 324), (550, 326),
    (510, 329), (470, 331), (440, 332), (250, 332)]


def photo_stage(name, overlays=(), extra=(), visible=None, view=None, **style):
    """One of the car's pictures as wide as its place, an svg in the picture's own pixels over it, and further boxes
    (extra) over both; view: the part of the picture to show (x, y, width, height), else all of it."""
    pw, ph = ENYAQ_SIZE[name]
    x, y, w, h = view or (0, 0, pw, ph)
    kids = [svg("svg", list(overlays) or [svg("g")], viewBox=f"{x} {y} {w} {h}",
                style={"position": "absolute", "inset": "0", "width": "100%", "height": "100%", "overflow": "hidden"}),
            *extra]
    place = f"{100 * x / (pw - w) if pw > w else 0:.2f}% {100 * y / (ph - h) if ph > h else 0:.2f}%"
    return div(kids, visible, **{"position": "relative", "width": "100%", "aspect-ratio": f"{w} / {h}",
                                 "background-image": f"url({ENYAQ_PHOTO[name]})",
                                 "background-size": f"{100 * pw / w:.2f}% {100 * ph / h:.2f}%",
                                 "background-position": place, "background-repeat": "no-repeat", **style})


def photo_poly(points, visible, **attrs):
    return svg("polygon", points=" ".join(f"{x},{y}" for x, y in points), visible=f"={visible}", **attrs)


def photo_pin(x, y, icon, color, visible, r=38):
    """A round badge with a Material icon; icon and color may be expressions."""
    return svg("g", [svg("circle", cx=x, cy=y, r=r, fill=color, stroke="#ffffff", **{"stroke-width": 5}),
                     glyph(x, y, icon, round(r * 1.25), "#ffffff")], visible=f"={visible}")


def enyaq_climate_color(state):
    """Red while the climate heats, blue while it cools, else the car's colour; state: an expression."""
    return (f"({state} === 'COOLING' ? '#1e88e5' : ['HEATING', 'HEATING_AUXILIARY'].includes({state}) ? '#e53935' : "
            f"'{ECAR_COLOR}')")


def enyaq_side():
    """The car's right side with what it reports drawn on it: the charge as a bar at the sill, where the battery
    lies, paler up to the charge target, which is a white mark with its value on a flag under the car, the mark
    always over the flag's middle; the lights' glow; a lock at the doors; doors, windows, tailgate and bonnet
    coloured along their shut lines while open, the open boot also as its own picture in the corner; while the
    cable is plugged in the charge port open with the plug in it and the cable, and while it charges a bolt above
    the port, else the port's flap closed as its shut line; the climate with its target on the front door's pane."""
    def is_(suffix, state):
        return f"items.{skoda(suffix)}.state === '{state}'"

    def down(points):
        return [(x, y + ENYAQ_DY) for x, y in points]
    bx, by, bw, bh = ENYAQ_BAR
    port_x, port_y, port_w, port_h = ENYAQ_PORT
    plug_x, plug_y = ENYAQ_PLUG
    flap_x, flap_y, flap_w, flap_h, flap_r = ENYAQ_FLAP
    dy = ENYAQ_DY
    locked, unlocked = is_("locked", "ON"), is_("locked", "OFF")
    plugged = f"({is_('plug', 'ON')} || {SKODA_CHARGING})"
    cable = f"({SKODA_CHARGING} ? '{ECAR_COLOR}' : '#9e9e9e')"
    climate, state = is_("climate", "ON"), f"items.{skoda('climate_state')}.state"
    soc, goal = vt_clamp(SOC_NOW), vt_clamp(num(skoda("charge_target")))
    goal_x = f"({bx} + {bw} * {goal} / 100)"
    flag = f"('Ziel ' + Math.round({goal}) + ' %')"
    flag_w = f"(({flag}).length * 23 + 38)"
    target = climate_degrees(skoda("climate_target"))
    pill_w = f"(({target}).length * 22.4 + 92)"
    opened = {"fill": ENYAQ_OPEN, "stroke": ENYAQ_OPEN, "stroke-linejoin": "round"}
    over = [
        # the charge: a dark body with a light edge, the charge in it, paler what is still to be charged
        svg("rect", x=bx - 8, y=by - 6, width=bw + 16, height=bh + 12, rx=12, fill="#101214", stroke="#ffffff",
            **{"stroke-width": 5}),
        svg("rect", x=bx, y=by, width=f"=({bw} * {soc} / 100).toFixed(0)", height=bh, rx=7, fill=ENYAQ_BRIGHT),
        svg("rect", x=f"=({bx} + {bw} * {soc} / 100).toFixed(0)", y=by,
            width=f"=({bw} * Math.max(0, {goal} - {soc}) / 100).toFixed(0)", height=bh, fill=ENYAQ_BRIGHT,
            **{"fill-opacity": "0.3"}),
        svg("g", [
            # as far above the bar as down to the flag (user, 2026-11-14)
            svg("rect", x=f"=({goal_x} - 6).toFixed(0)", y=by - 24, width=12, height=bh + 52, rx=6, fill="#ffffff",
                stroke="#101214", **{"stroke-width": 3}),
            svg("rect", x=f"=({goal_x} - {flag_w} / 2).toFixed(0)", y=by + bh + 24, width=f"=({flag_w}).toFixed(0)",
                height=56, rx=28, fill="#ffffff", stroke="#101214", **{"stroke-width": 3}),
            svg("text", x=f"=({goal_x}).toFixed(0)", y=by + bh + 66, fill="#101214", content=f"={flag}",
                **{"font-size": 40, "font-weight": "700", "text-anchor": "middle"}),
        ], visible=f"={num(skoda('charge_target'))} > 0"),
        # the lights
        svg("ellipse", cx=1500, cy=268 + dy, rx=120, ry=48, fill="#fff3b0", visible=f"={is_('lights', 'ON')}",
            style={"filter": "blur(24px)"}),
        photo_poly([(1530, 248 + dy), (1680, 205 + dy), (1680, 345 + dy), (1530, 292 + dy)], is_("lights", "ON"),
                   fill="#fff3b0", style={"filter": "blur(14px)"}, **{"fill-opacity": "0.55"}),
        svg("ellipse", cx=170, cy=216 + dy, rx=80, ry=36, fill="#ff3b30", visible=f"={is_('lights', 'ON')}",
            style={"filter": "blur(20px)"}),
        # what stands open; the API tells doors and windows only all together
        *[photo_poly(down(p), is_("doors", "OPEN"), **opened, **{"fill-opacity": "0.22", "stroke-width": 6})
          for p in (ENYAQ_REAR_DOOR, ENYAQ_FRONT_DOOR)],
        *[photo_poly(down(p), is_("windows", "OPEN"), fill=ENYAQ_OPEN, **{"fill-opacity": "0.6"})
          for p in (ENYAQ_REAR_GLASS, ENYAQ_FRONT_GLASS)],
        *[photo_poly(down(p), is_(part, "OPEN"), **opened, **{"fill-opacity": "0.55", "stroke-width": 5})
          for p, part in ((ENYAQ_TAILGATE, "trunk"), (ENYAQ_BONNET, "bonnet"))],
        svg("polyline", points=" ".join(f"{x},{y}" for x, y in down(ENYAQ_TAIL_EDGE)),
            visible=f"={is_('trunk', 'OPEN')}", fill="none", stroke=ENYAQ_OPEN,
            **{"stroke-width": 9, "stroke-linecap": "round", "stroke-linejoin": "round"}),
        # the charge port open with the plug in it, from the app's picture of the car (user, 2026-11-15), and the
        # cable out of the plug, behind the rear wheel on this side: one curve, down and out level along the ground
        # (user, 2026-11-14: a curve and a straight piece met in a corner)
        svg("image", href=ENYAQ_PHOTO["port"], x=port_x, y=port_y + dy, width=port_w, height=port_h,
            preserveAspectRatio="none", visible=f"={plugged}"),
        # without the cable the flap is closed: its shut line (user, 2026-11-16: the closed flap should show)
        svg("rect", x=flap_x, y=flap_y + dy, width=flap_w, height=flap_h, rx=flap_r, fill="none", stroke="#000000",
            visible=f"=!{plugged}", **{"stroke-width": 1.6}),
        svg("path", d=f"M {plug_x} {plug_y + dy} C {plug_x - 4} {400 + dy}, 230 {548 + dy}, 0 {548 + dy}",
            visible=f"={plugged}", fill="none", stroke=f"={cable}", **{"stroke-width": 10, "stroke-linecap": "round"}),
        # the bolt over the recess, clear of the open flap
        photo_pin(port_x + 43, 125 + dy, "bolt", ECAR_COLOR, SKODA_CHARGING),
        # locked or not, at the doors
        photo_pin(790, 300 + dy, f"={locked} ? 'lock' : 'lock_open'", f"={locked} ? '{ECAR_COLOR}' : '{ENYAQ_OPEN}'",
                  f"({locked} || {unlocked})"),
        # the climate on the front door's pane (over the roof until the room above the car went; user, 2026-11-14):
        # one pill, a snowflake while it cools, else a thermometer, and its target
        svg("g", [
            svg("rect", x=f"=(885 - {pill_w} / 2).toFixed(0)", y=220, width=f"=({pill_w}).toFixed(0)", height=64,
                rx=32, fill=f"={enyaq_climate_color(state)}", stroke="#ffffff", **{"stroke-width": 4}),
            glyph(f"=(885 - {pill_w} / 2 + 40).toFixed(0)", 252,
                  f"=({state} === 'COOLING' ? 'ac_unit' : 'thermostat')", 44, "#ffffff"),
            svg("text", x=f"=(885 + 24).toFixed(0)", y=266, fill="#ffffff", content=f"={target}",
                **{"font-size": 40, "font-weight": "700", "text-anchor": "middle"}),
        ], visible=f"={climate}"),
    ]
    # the open boot's picture where the photo is empty, over the windscreen's foot and the bonnet, reaching above
    # the picture into the card's room (user, 2026-11-14: further up and further left)
    boot = photo_stage("trunk", visible=f"={is_('trunk', 'OPEN')}", **{
        "position": "absolute", "right": "10%", "top": "-11%", "width": "20%", "border-radius": "10px",
        "border": f"2px solid {ENYAQ_OPEN}", "background-color": TILE_BG, "box-sizing": "border-box"})
    return photo_stage("side", over, [boot], view=ENYAQ_SIDE_VIEW)


def enyaq_dash():
    """The cockpit over the climate's controls: the display black with the target temperature, Aus while the climate
    is off; while it runs the windscreen tinted up to the picture's top and sides, red with three waves while it
    heats, blue with three snowflakes while it cools, else in the car's colour. While a window's heating is on
    (user, 2026-11-14), its sign as on the car's own button stands in the windscreen, three arrows rising through a
    pane: the windscreen's, a pane wider below, in the right half, the rear window's, a rectangle, in the left."""
    climate, state = f"items.{skoda('climate')}.state === 'ON'", f"items.{skoda('climate_state')}.state"

    def defrost(cx, cy, rear=False, k=1.4):
        """A window's heating sign around (cx, cy): three wavy arrows through a pane, the windscreen's wider below,
        the rear window's a rectangle."""
        def at(x, y):
            return f"{cx + k * x:.0f} {cy + k * y:.0f}"
        outline = (f"M {at(-58, -48)} L {at(58, -48)} Q {at(68, -48)} {at(68, -38)} L {at(68, 28)} Q {at(68, 38)} "
                   f"{at(58, 38)} L {at(-58, 38)} Q {at(-68, 38)} {at(-68, 28)} L {at(-68, -38)} Q {at(-68, -48)} "
                   f"{at(-58, -48)} Z" if rear else
                   f"M {at(-70, 34)} Q {at(0, 58)} {at(70, 34)} L {at(50, -46)} Q {at(0, -62)} {at(-50, -46)} Z")
        pane = svg("path", d=outline,
                   fill=ENYAQ_OPEN, stroke=ENYAQ_OPEN, **{"fill-opacity": "0.18", "stroke-width": round(7 * k),
                                                         "stroke-linejoin": "round"})
        arrows = [svg("path", d=f"M {at(x, 72)} Q {at(x - 13, 58)} {at(x, 44)} T {at(x, 16)} T {at(x, -12)} "
                                f"M {at(x - 11, 0)} L {at(x, -16)} L {at(x + 11, 0)}",
                      fill="none", stroke=ENYAQ_OPEN, **{"stroke-width": round(6 * k), "stroke-linecap": "round",
                                                         "stroke-linejoin": "round"}) for x in (-30, 0, 30)]
        return [pane, *arrows]

    def wave(x, bottom=300, step=62):
        return svg("path", d=f"M {x} {bottom} c {-step * 0.36:.0f} {-step * 0.34:.0f}, {step * 0.36:.0f} "
                             f"{-step * 0.66:.0f}, 0 {-step} c {-step * 0.36:.0f} {-step * 0.34:.0f}, "
                             f"{step * 0.36:.0f} {-step * 0.66:.0f}, 0 {-step}",
                   fill="none", stroke=ENYAQ_OPEN, **{"stroke-width": 13, "stroke-linecap": "round"})
    over = [
        photo_poly(ENYAQ_WINDSCREEN, climate, fill=f"={enyaq_climate_color(state)}", **{"fill-opacity": "0.28"}),
        svg("g", [wave(x) for x in (860, 960, 1060)],
            visible=f"=({climate} && ['HEATING', 'HEATING_AUXILIARY'].includes({state}))"),
        svg("g", [glyph(x, 238, "ac_unit", 96, "#e3f2fd") for x in (850, 960, 1070)],
            visible=f"=({climate} && {state} === 'COOLING')"),
        svg("g", defrost(1340, 196), visible=f"=items.{skoda('window_heating_front')}.state === 'ON'"),
        svg("g", defrost(620, 196, rear=True), visible=f"=items.{skoda('window_heating_rear')}.state === 'ON'"),
        svg("rect", x=824, y=336, width=312, height=158, rx=10, fill="#000000"),
        svg("text", x=980, y=436, fill="#ffffff",
            content=f"=({climate} ? {climate_degrees(skoda('climate_target'))} : 'Aus')",
            **{"font-size": 70, "font-weight": "700", "text-anchor": "middle"}),
    ]
    return photo_stage("dash", over, view=ENYAQ_DASH_VIEW, **{"border-radius": "12px", "overflow": "hidden"})


def trip_tiles(place_popup):
    """Two tiles from the trips the rule keeps for the last 30 days (skoda_enyaq_trips, days and their trips newest
    first): the last trip with its km, its day and its times, a tap opening that trip; and the 30 days' km with the
    number of trips and what they took per 100 km, "~" as the trips' energy is estimated from the charge, a tap
    opening the place's popup with all trips. No address stands on the tiles."""
    trips = skoda("trips")
    days = f"(((s) => (s || '').charAt(0) === '[' ? JSON.parse(s) : [])(items.{trips}.state))"
    newest = f"(({days}[0] || {{}}).t || [])[0]"
    last = vt_tile([
        vt_head("Letzte Fahrt"),
        vt_value(f"=((t) => !t ? '–' : t.km === null || t.km === undefined || !t.e ? 'unterwegs' : t.km + ' km')"
                 f"({newest})"),
        label(f"=((d, t) => !t ? '' : dayjs(d.d).format('dd DD.MM.') + ' · ' + (t.x ? '~ ' : '') + t.s + "
              f"(t.e ? '–' + t.e : ''))({days}[0], {newest})", **{**VT_SUB, "white-space": "normal"}),
        comp("oh-link", {"action": "popup", "actionModal": "widget:trip-popup", "visible": f"=!!{newest}",
                         "actionModalConfig": {"trips": trips, "id": f"=({newest} || {{}}).id"},
                         "style": TILE_LINK})])
    all_ = f"{days}.flatMap((d) => d.t)"
    measured = f"{all_}.filter((t) => t.kwh !== null && t.kwh !== undefined && t.km > 0)"
    per_100 = (f"((m) => ((km) => km > 0 ? ' · ~ ' + (100 * m.reduce((a, t) => a + t.kwh, 0) / km).toFixed(1)"
               f".replace('.', ',') + ' kWh/100 km' : '')(m.reduce((a, t) => a + t.km, 0)))({measured})")
    month = vt_tile([
        vt_head("30 Tage"),
        vt_value(f"={days}.reduce((a, d) => a + (d.km || 0), 0).toLocaleString('de-DE') + ' km'"),
        label(f"=((n) => n + (n === 1 ? ' Fahrt' : ' Fahrten'))({all_}.length) + {per_100}",
              **{**VT_SUB, "white-space": "normal"})],
        skoda("at_home"), "Standort", ECAR_COLOR, popup=place_popup)
    return [last, month]


def e_car_now():
    """The car as it last reported itself (user, 2026-10-25): its drawing from the energy flow with the charge on its
    ring, the charge and the range large, beside it its charging state and where it stands as chips and when it
    reported (the API does not wake the car, so the time says how current all of it is); the charge as a bar marked at
    the charge target (Ladeziel), while it charges when it will be done and always the target at its ends; then the
    locks with what stands
    open, the place, the odometer, the climate, the charging cable and the plug's lock (user, 2026-10-25: cable and
    plug up here, under odometer and climate).
    With the car's pictures (ENYAQ_PHOTO; user, 2026-11-14) the head is its side view, enyaq_side(), which draws the
    charge with its target, the lock, what stands open, the lights, the cable and the climate: the texts stand
    under it, while it charges the time left and when it is done at the right end of the charge's line, the charge
    target at the right end of the report's line; the charge's bar and the cable's and the
    plug's tiles are left out, two tiles from the trips (trip_tiles()) follow the other four, and the tiles reach
    down to the card's end, which is the end of the two control cards beside it on a desktop. Between the texts and the
    tiles the reads, e_car_reads() (user, 2026-12-04)."""
    soc, state, plug = skoda("soc"), skoda("charging_state"), skoda("plug")
    # charging at home shows on the circuit at once, elsewhere only in what the car reports
    power = f"Math.max({num(ECAR)}, {SKODA_CHARGING} ? {num(skoda('charge_power'))} * 1000 : 0)"
    icon = node_icon("e-car", ECAR_COLOR, flowing(power, ECAR_CHARGING), share=f"{SOC_NOW} / 100", power=power,
                     plugged=ecar_plugged(power))
    charge_type = skoda("charge_type")
    # while it charges with its type and power; plugged in and unlocked without charging the API names no state. The
    # car reports its power in 0.5 kW steps, below what reaches the battery (user, 2026-10-30: 1.5 kW shown while the
    # circuit's meter read 2.0 kW; 1.5 and 2 alternating overnight), so it is marked "~" like the trips' estimates
    state_text = (f"({SKODA_CHARGING} ? 'Lädt' + (['AC', 'DC'].includes(items.{charge_type}.state) ? ' ' + "
                  f"items.{charge_type}.state : '') + ' · ~ ' + {power_fmt(f"1000 * {num(skoda('charge_power'))}")} + "
                  # and the range a charging hour adds, the car's own figure (user, 2026-10-26)
                  f"({ok(skoda('charge_rate'))} && {num(skoda('charge_rate'))} > 0 ? ' · ' + "
                  f"Math.round({num(skoda('charge_rate'))}) + ' km/h' : '') : "
                  f"{ok(state)} ? {disp(state)} : items.{plug}.state === 'ON' ? 'Eingesteckt' : "
                  f"items.{plug}.state === 'OFF' ? 'Nicht eingesteckt' : '–')")
    plugged = f"(items.{plug}.state === 'ON' || {SKODA_CHARGING})"
    where = (f"(items.{skoda('parking_state')}.state === 'IN_MOTION' ? 'Fährt' : "
             f"items.{skoda('at_home')}.state === 'ON' ? 'Zu Hause' : "
             f"items.{skoda('at_home')}.state === 'OFF' ? 'Unterwegs' : '–')")
    # the charge and the range it gives as the main value (user, 2026-10-25: charge / range); while the estimate holds
    # both, the range scaled from the car's to the estimated charge, to 5 km, without "~" (user, 2026-11-02: the line
    # under it says hochgerechnet)
    rng = skoda("range")
    est_range = f"Math.round({num(rng)} / {num(soc)} * {num(SOC_EST)} / 5) * 5"
    head = ("Ladestand",
            f"=({SOC_ESTIMATED} ? Math.round({num(SOC_EST)}) + ' %' + ({ok(rng)} && {num(soc)} > 0 ? "
            f"' / ' + {est_range} + ' km' : '') : {disp(soc)} + ' / ' + {disp(rng)})",
            [chips(chip(f"={state_text}", f"={plugged} ? '{ECAR_COLOR}' : '#9e9e9e'"),
                   chip(f"={where}", "#78909c")),
             # where it wraps (a phone), after the report's time: the rest holds non-breaking spaces
             label(f"='Stand ' + {when_short(skoda('updated'))} + ({SOC_ESTIMATED} ? ' · ' + ('vor ' + "
                   f"{hm(SINCE_REPORT)} + ' · hochgerechnet').split(' ').join('\u00a0') : '')",
                   **{"font-size": "14px"})])
    # the mark at the charge target, the value set in the car that it charges to (user, 2026-10-25); under the bar on
    # the left, while it charges, the time left and when it reaches the target as in the Laden card ("noch 1:35 h ·
    # fertig 21:59", user, 2026-11-04; it said "fertig ca." before), each part breaking only after its "·", on
    # the right the target and, while battery care is on, "Akkuschonung" (user, 2026-10-26: the target stays as set
    # with battery care on, a 50 % target stayed 50 %; without "aktiv" since 2026-11-04, user)
    target, reached_at = skoda("charge_target"), skoda("target_reached_at")
    left = f"Math.max(0, Math.round(dayjs(items.{reached_at}.state).diff(dayjs(), 'minute', true)))"
    ends = (f"={SKODA_CHARGING} && {ok(reached_at)} ? ['noch ' + {hm(left)}, 'fertig ' + "
            f"{clock_of(reached_at)}].map((s) => s.split(' ').join('\u00a0')).join('\u00a0· ') : ''",
            f"='Ladeziel ' + {disp(target)} + (items.{skoda('battery_care')}.state === 'ON' ? "
            f"' · Akkuschonung' : '')")
    # the locks, and below them what stands open; the lights only while on
    locked = skoda("locked")
    lock_text = (f"(items.{locked}.state === 'ON' ? 'Verriegelt' : items.{locked}.state === 'OFF' ? 'Entriegelt' : "
                 "'–')")
    parts = ", ".join(f"items.{skoda(suffix)}.state === 'OPEN' ? '{name}' : ''" for suffix, name in
                      (("doors", "Tür"), ("windows", "Fenster"), ("trunk", "Kofferraum"), ("bonnet", "Motorhaube")))
    open_text = (f"((o) => (o ? 'offen: ' + o : 'alles zu') + (items.{skoda('lights')}.state === 'ON' ? ' · Licht an' : "
                 f"''))([{parts}].filter((s) => s !== '').join(', '))")
    lock_tile = vt_tile([vt_head("Verriegelung"),
                         label(f"={lock_text}", **{**VT_VALUE,
                                                    "color": f"=items.{locked}.state === 'OFF' ? '#fb8c00' : ''"}),
                         label(f"={open_text}", **VT_SUB)], locked, "Verriegelung", ECAR_COLOR)
    # the address only where the car is parked away from home
    address = skoda("parking_address")
    away = (f"items.{skoda('at_home')}.state === 'OFF' && items.{skoda('parking_state')}.state === 'PARKED' && "
            f"{ok(address)}")
    # "Standort und Fahrten", as its popup holds the trips too (user, 2026-10-26)
    # its popup with a map of where the car stands and its trips (user, 2026-10-26)
    place_popup = {"map": skoda("parking_position"), "trips": skoda("trips")}
    place_tile = vt_tile([vt_head("Standort und Fahrten"), vt_value(f"={where}"),
                          label(f"=items.{address}.state", f"={away}", **{**VT_SUB, "white-space": "normal"})],
                         skoda("at_home"), "Standort", ECAR_COLOR, popup=place_popup)
    climate, target = skoda("climate_state"), skoda("climate_target")
    climate_tile = vt_tile([vt_head("Klimatisierung"), vt_value(f"={disp(climate)}"),
                            label(f"='Ziel ' + {climate_degrees(target)}", **VT_SUB)], climate, "Klimatisierung",
                           ECAR_COLOR)
    if ENYAQ_PHOTO:
        # the charge target at the right end of the report's line (user, 2026-11-14), under it where the two do not
        # fit beside each other; while it charges the time left and when it is done at the right end of the charge's
        # line, as the MyŠkoda app has it (user, 2026-11-16: back in this card, as in the Laden pill beside)
        caption, value, (state_chips, stand) = head
        time_left = label(ends[0], f"={SKODA_CHARGING} && {ok(reached_at)}",
                          **{"font-size": "14px", "margin-left": "auto"})
        stand_row = div([stand, label(ends[1], **{"font-size": "12px", "opacity": "0.7", "margin-left": "auto",
                                                   "white-space": "nowrap"})],
                        **{"display": "flex", "flex-wrap": "wrap", "align-items": "baseline", "gap": "2px 12px",
                           "align-self": "stretch"})
        # with two tiles from the trips, two abreast at every width, the card is about as high as the climate's and
        # the charging's cards beside it, whose cockpit grows with the width as this card's picture does; the tiles
        # take what is left, so both columns end level on a desktop
        tiles = value_grid([lock_tile, place_tile, km_tile(), climate_tile, *trip_tiles(place_popup)])
        tiles["config"]["style"].update({"flex": "1 1 auto", "grid-template-columns": "repeat(2, minmax(0, 1fr))"})
        return [div([enyaq_side()], **{"padding": "8px 12px 0"}),
                # a little room between the picture and the charge (user, 2026-11-14)
                div([hero_texts(caption, value, [state_chips, stand_row], aside=time_left)],
                    **{"padding": "14px 16px 10px"}),
                e_car_reads(), tiles]
    tiles = two_on_phone(value_grid([lock_tile, place_tile,
                        km_tile(),
                        climate_tile,
                        vtile("Ladekabel", skoda("plug"), color=ECAR_COLOR),
                        vtile("Ladestecker", skoda("plug_locked"), color=ECAR_COLOR)]), 200)
    return [hero("material:electric_car", ECAR_COLOR, *head, picture=icon),
            target_bar(vt_clamp(SOC_NOW), skoda("charge_target"), ECAR_COLOR, *ends), e_car_reads(), tiles]


KM_POPUP = "e_car_km"
KM_MONTH_VALUE = "=(v) => v == null ? '–' : Math.round(Number(v)).toLocaleString('de-AT') + ' km'"


def km_tile():
    """The odometer with today's km under it, a tap opening the km popup (KM_POPUP)."""
    odometer, today = skoda("odometer"), skoda("km_today")
    return vt_tile([vt_head("Kilometerstand"),
                    vt_value(f"={ok(odometer)} ? Math.round({num(odometer)}).toLocaleString('de-DE') + ' km' : '–'"),
                    label(f"={ok(today)} ? 'heute ' + Math.round({num(today)}) + ' km' : ''", **VT_SUB),
                    page_link({"position": "absolute", "inset": "0", "display": "block", "border-radius": "12px"},
                              KM_POPUP)])


def km_popup_blocks():
    """The car's odometer and the km it drove (user, 2026-11-09: the odometer's own course, a nearly flat line, said
    nothing): the reading large with today's km, the km per day of a month, per month of a year and per year of five
    (skoda_enyaq_km_today, one point per day as the daily totals have it), the arrows paging back."""
    odometer, today = skoda("odometer"), skoda("km_today")
    now = [hero("material:speed", ECAR_COLOR, "Kilometerstand",
                f"={ok(odometer)} ? Math.round({num(odometer)}).toLocaleString('de-DE') + ' km' : '–'",
                [chip(f"='heute ' + ({ok(today)} ? Math.round({num(today)}) : 0) + ' km'", ECAR_COLOR)])]
    days = day_sums([("Gefahren", today, ECAR_COLOR)], "km", unit="km")
    months = month_sums([("Gefahren", today, ECAR_COLOR, {})], unit="km", value_formatter=KM_MONTH_VALUE)
    # and per year, five a page (user, 2026-11-09)
    years = year_sums([("Gefahren", today, ECAR_COLOR)], "km", KM_MONTH_VALUE)
    for one_chart in (days, months):
        one_chart["slots"].pop("legend", None)  # one series needs no legend
    return [one(card("Jetzt", now)), one(card("Pro Tag", [days])), one(card("Pro Monat", [months])),
            one(card("Pro Jahr", [years]))]


def climate_degrees(item):
    """The car's target temperature as the MyŠkoda app names it: LO at 15.5 °C, HI at 30 °C, else in degrees."""
    n = num(item)
    return f"(!{ok(item)} ? '–' : {n} <= 15.5 ? 'LO' : {n} >= 30 ? 'HI' : {degrees(item)})"


# the charging currents the car takes, as the MyŠkoda app names them (user, 2026-12-07)
E_CAR_CURRENTS = [("MAXIMUM", "Maximal"), ("REDUCED", "Reduziert")]
# the box of a control card on the e-car page: each action over its setting, with a little room between them
E_CAR_BOX = {"display": "flex", "flex-direction": "column", "gap": "6px", "min-width": "0", "padding": "16px 16px 12px"}


def e_car_last_slider(slider):
    """A slider closing its card: the room of a slider row (pill-slider's row) without the row's line under it."""
    return div([slider], **{"padding": "4px 2px 10px"})


def e_car_result(where):
    """The last command's result (skoda_enyaq_command_result, the German texts of the rule skoda_enyaq_status) in the
    card whose control sent it (user, 2026-12-04, the controls in cards of their own): Laden and Ladeziel in the
    charging's, a read's (Abfrage ...) in the car's under the reads, the others, Klimatisierung and Zieltemperatur, in
    the climate's. The words tested are none the English export translates."""
    last = skoda("command_result")
    text = f"('' + items.{last}.state)"
    charging, reads = f"{text}.startsWith('Lade')", f"{text}.startsWith('Abfrage')"
    test = {"charging": charging, "reads": reads, "climate": f"!{charging} && !{reads}"}[where]
    return label(f"=items.{last}.state", f"={ok(last)} && {test}",
                 **{"font-size": "12px", "opacity": "0.65", "padding": "6px 2px 0"})


def e_car_climate():
    """The air conditioning as the API takes it (user, 2026-10-25), in a card of its own on top of the page (user,
    2026-12-04: the controls grouped in cards, the climate first; they were one card Steuerung): with the car's
    pictures (ENYAQ_PHOTO) the cockpit, enyaq_dash(), then Klima as a boost pill, Starten and Stoppen, on with the
    target temperature below or off, directly over its setting (user, 2026-10-25): the target temperature as a pill
    slider, LO, 16 to 29.5 °C in steps of 0.5 and HI, sent with the start or, while the air conditioning runs, at
    once; last how its last command went. The rule skoda_enyaq_status sends the commands; their items change once
    Škoda accepted them. While the car estimates it the pill's line also says when the cabin reaches the target,
    warm um while it heats, kühl um while it cools (user, 2026-12-07)."""
    climate, climate_target = skoda("climate"), skoda("climate_target")
    # its line the state, the target temperature and, while the car estimates it, when the cabin reaches the target
    # (user, 2026-12-07); where it wraps it breaks only after a "·"
    climate_state, reached = skoda("climate_state"), skoda("climate_reached_at")
    heats = f"['HEATING', 'HEATING_AUXILIARY'].includes(items.{climate_state}.state)"
    reach = (f"{ok(reached)} && dayjs(items.{reached}.state).isAfter(dayjs()) ? ({heats} ? 'warm um ' : "
             f"items.{climate_state}.state === 'COOLING' ? 'kühl um ' : 'Ziel um ') + {clock_of(reached)} : ''")
    climate_pill = boost_pill(climate, "material:thermostat", ECAR_COLOR, "Klima",
                              f"[{disp(climate_state)}, {climate_degrees(climate_target)}, {reach}]"
                              f".filter((s) => s !== '').map((s) => s.split(' ').join('\u00a0')).join('\u00a0· ')")
    climate_context = (f"items.{climate}.state === 'ON' ? 'das Auto klimatisiert auf diesen Wert' : "
                       f"'gilt beim nächsten Start'")
    # LO, 16 to 29.5 °C and HI as the MyŠkoda app offers them (user, 2026-10-25), LO and HI sent as 15.5 and 30 °C
    climate_slider = pill_slider(climate_target, ECAR_COLOR, 15.5, 30, 0.5, "Zieltemperatur",
                                 climate_degrees(climate_target), climate_context,
                                 [(15.5, "LO"), (20, "20 °C"), (25, "25 °C"), (30, "HI")], "°C",
                                 icon="material:device_thermostat")
    # with the car's pictures the cockpit over the climate's controls (user, 2026-11-14), the card's first part
    cockpit = [div([enyaq_dash()], **{"margin": "0 0 4px"})] if ENYAQ_PHOTO else []
    return div([*cockpit, climate_pill, e_car_last_slider(climate_slider), e_car_result("climate")], **E_CAR_BOX)


def e_car_charging():
    """Charging as the API takes it (user, 2026-10-25), in a card of its own under the climate's (user, 2026-12-04):
    Laden as a boost pill, Starten and Stoppen, while a cable is plugged in or it charges, a hint without, under it a
    charging error with its cause while the car reports one, then the charging current (Ladestrom, Maximal or
    Reduziert; user, 2026-12-07), then the charge target set in the car (Ladeziel) as a pill slider, the value it
    charges to, 50 to 100 % in steps of 10, whose line gives the estimated range at the target; last how its last
    command went. Each action stands over its setting, the cards one under the other at every width (user,
    2026-11-01: side by side their detail lines were cut on a desktop)."""
    plug, charging, target = skoda("plug"), skoda("charging"), skoda("charge_target")
    plugged = f"(items.{plug}.state === 'ON' || items.{charging}.state === 'ON' || {SKODA_CHARGING})"
    # while it charges the time left until the charge target and the clock it will be reached at (user, 2026-10-25); the
    # time left follows the car's reports, every 5 minutes while charging, as MainUI does not re-evaluate it as time passes
    reached_at = skoda("target_reached_at")
    left = f"Math.max(0, Math.round(dayjs(items.{reached_at}.state).diff(dayjs(), 'minute', true)))"
    # with the charge power in front and the clock written out as "fertig" (user, 2026-10-26)
    power = skoda("charge_power")
    # the car's, in steps of 500 W
    kw = f"({ok(power)} && {num(power)} > 0 ? '~ ' + {power_fmt(f'1000 * {num(power)}')} : '')"
    # where the line wraps (a narrow card) it breaks only after a "·", each part's spaces non-breaking
    parts = (f"[{kw}, {ok(reached_at)} ? 'noch ' + {hm(left)} : '', {ok(reached_at)} ? 'fertig ' + "
             f"{clock_of(reached_at)} : '']")
    pill = boost_pill(charging, "material:ev_station", ECAR_COLOR, "Laden",
                      f"({parts}.filter((s) => s !== '').map((s) => s.split(' ').join('\u00a0'))"
                      f".join('\u00a0· ') || 'lädt')")
    pill["config"]["visible"] = f"={plugged}"
    hint = label("Zum Laden das Ladekabel einstecken", f"=!{plugged}",
                 **{"font-size": "13px", "opacity": "0.7", "padding": "10px 2px"})
    # its line the range the car would have at the target (user, 2026-10-25): the range now scaled from the charge now
    # to the target, rounded to 5 km as an estimate
    soc, rng = skoda("soc"), skoda("range")
    context = (f"({ok(soc)} && {ok(rng)} && {num(soc)} > 0 ? '≈ ' + Math.round({num(rng)} / {num(soc)} * "
               f"{num(target)} / 5) * 5 + ' km Reichweite' : '–')")
    slider = pill_slider(target, ECAR_COLOR, 50, 100, 10, "Ladeziel", f"Math.round({num(target)}) + ' %'", context,
                         [(50, "50 %"), (60, "60"), (70, "70"), (80, "80"), (90, "90"), (100, "100 %")], "%",
                         icon="material:battery_charging_full")
    # a charging error with its cause as the car reports it (user, 2026-12-07), under the pill in the orange of an
    # unlocked car; the rule pushes it too
    reason = skoda("charging_error")
    error = label(f"='Ladefehler' + ({ok(reason)} ? ': ' + {disp(reason)} : '')",
                  f"=items.{skoda('charging_state')}.state === 'CHARGING_ERROR'",
                  **{"font-size": "13px", "font-weight": "600", "color": "#fb8c00", "padding": "2px 2px 0"})
    # the charging current a charge uses (user, 2026-12-07), a segmented bar as the air conditioner's mode and fan
    # have, between the pill and the charge target; it changes once Škoda accepted the command
    current = section("material:bolt", "Ladestrom", ECAR_COLOR,
                      [state_bar(skoda("charge_current"), E_CAR_CURRENTS, ECAR_COLOR)])
    return div([pill, hint, error, current, e_car_last_slider(slider), e_car_result("charging")], **E_CAR_BOX)


def e_car_reads():
    """The reads, in the car's card under the report's time (user, 2026-12-04: out of the controls, which command the
    car, to the data a read renews): a button reading the API at once (skoda_enyaq_refresh; user, 2026-11-14: a
    button "jetzt aktualisieren"), beside it when the API was last read and when the rule reads next, under them
    the requests used of the hour's quota; under the row a read's failure from the last command's result."""
    # a read at once, a row as the air conditioner's restart: the rule reads the API on the command and reports a
    # failure under it
    left, reset = skoda("api_requests_left"), skoda("api_quota_reset_at")
    quota = (f"=((over, limit) => {ok(left)} ? 'API-Kontingent ' + (over ? 0 : Math.max(0, limit - "
             f"Math.round({num(left)}))) + ' von ' + limit : '')"
             f"({ok(reset)} && !dayjs(items.{reset}.state).isAfter(dayjs()), {skoda_quota_limit()})")
    refresh = div([comp("oh-icon", {"icon": "material:refresh", "width": 22, "height": 22}),
                   div([label("Fahrzeugdaten", **{"font-size": "13px", "line-height": "16px"}),
                        # when the API was last read, by the rule or at once, and when the rule reads next by
                        # itself (user, 2026-11-14), each a clock, with the weekday beyond today; the line breaks
                        # only between the two
                        label(f"=[{ok(skoda('last_read'))} ? 'abgefragt ' + {clock_of(skoda('last_read'))} : '', "
                              f"{ok(skoda('next_read'))} ? 'nächster Abruf ' + {clock_of(skoda('next_read'))} : '']"
                              f".filter((s) => s !== '').map((s) => s.split(' ').join('\u00a0')).join('\u00a0· ')",
                              **{"font-size": "11px", "opacity": "0.7", "line-height": "14px",
                                 "white-space": "normal"}),
                        # under it the requests used of the hour's quota (user, 2026-11-14)
                        label(quota, **{"font-size": "11px", "opacity": "0.7", "line-height": "14px"})],
                       **{"flex": "1", "min-width": "0", "display": "flex", "flex-direction": "column"}),
                   comp("oh-button", {"text": "Jetzt aktualisieren", "action": "command",
                                      "actionItem": skoda("refresh"), "actionCommand": "ON",
                                      "actionFeedback": "Abfrage gesendet", "outline": True, "small": True,
                                      "style": {"flex": "0 0 auto", "width": "auto", "padding": "0 10px",
                                                "color": ECAR_COLOR, "border-color": ECAR_COLOR}})],
                  **{"display": "flex", "align-items": "center", "gap": "8px", "padding": "0 2px"})
    return div([refresh, e_car_result("reads")], **{"padding": "4px 14px 16px"})


E_CAR_CHART_H = 300
# the MyŠkoda Public API's hourly quota per vehicle until the rule has read it from an answer (RateLimit-Limit into
# skoda_enyaq_api_requests_limit): 20 until December 2026, 50 since (user, 2026-12-06: the page counted against 20)
SKODA_REQUESTS_PER_HOUR = 50


def skoda_quota_limit():
    """The hour's quota as the API's last answer told it, else SKODA_REQUESTS_PER_HOUR."""
    limit = skoda("api_requests_limit")
    return f"({ok(limit)} && {num(limit)} > 0 ? Math.round({num(limit)}) : {SKODA_REQUESTS_PER_HOUR})"


def e_car_charge_chart():
    """The charge with the charge target set in the car (dashed, Ladeziel) on the left axis, the charge power the car reports on the
    right, over the week (a car's charges and drives span days), as the battery's power and charge in one grid. The
    target holds until it is changed, so it is drawn in steps that jump at the change (user, 2026-11-03)."""
    # short names over the plot, where the period buttons leave a phone little room; the tooltip's are the series'
    return stacked_chart([((("Ladestand", ECAR_COLOR), ("Ziel", ECAR_COLOR), ("Leistung", ELECTRIC_C)),
                           [area("Ladeleistung", skoda("charge_power"), ELECTRIC_C, y=1),
                            line("Ladestand", skoda("soc"), ECAR_COLOR),
                            line("Ladeziel", skoda("charge_target"), ECAR_COLOR, dashed=True, step="end")],
                           [value_axis("%", min=0, max=100), value_axis("W", min=0, axisLabel=W_LABELS)])],
                         E_CAR_CHART_H, period="W")


def e_car_blocks():
    """The E-Auto's page (user, 2026-10-25): on top the controls, the climate's card over the charging's (user,
    2026-12-04), beside the car's own report, under them the charge of
    the week across the page; below the charging at home as the Shelly EM of the air conditioner's circuit measures it (plug_refs()):
    the plug card over its electrical values on the left, the day's power over the energy per day on the right at
    their own heights (the day's power had stretched to the plug card's), and the Diagnose card under them (the API's
    state, the requests used of its hourly quota, the key's expiry, battery care)."""
    left, reset = skoda("api_requests_left"), skoda("api_quota_reset_at")
    diagnose = two_on_phone(value_grid([vtile("API", skoda("api_status")),
                           # the requests used of the hour's quota (its limit from the API's answers; user, 2026-10-25:
                           # "API-Kontingent", as the tile's old title said little; used instead of left, "belegt",
                           # user, 2026-11-04)
                           vt_tile([vt_head("API-Kontingent"),
                                    # once the hour has run out nothing is used any more, though the item keeps the
                                    # last answer's count until the next request opens a new hour (user, 2026-10-25)
                                    vt_value(f"=((over, limit) => {ok(left)} ? (over ? 0 : Math.max(0, "
                                             f"limit - Math.round({num(left)}))) + ' von ' + limit + "
                                             f"' belegt' : '–')"
                                             f"({ok(reset)} && !dayjs(items.{reset}.state).isAfter(dayjs()), "
                                             f"{skoda_quota_limit()})"),
                                    # and when it is full again, while that lies ahead (user, 2026-10-25)
                                    label(f"='pro Stunde' + ((m) => m > 0 ? ' · Reset in ' + m + ' min' : '')"
                                          f"({ok(reset)} ? Math.ceil(dayjs(items.{reset}.state).diff(dayjs(), "
                                          f"'minute', true)) : 0)", **VT_SUB)],
                                   left, "API-Kontingent", ECAR_COLOR),
                           vtile("Schlüssel gültig bis", skoda("api_key_expiry")),
                           vtile("Akkuschonung", skoda("battery_care"))]), 200)
    # the controls beside the car's report, about as high as each other, the week's charge across the page under them;
    # on a phone the controls, the car's report and the chart in this order (user, 2026-10-25); the controls in two
    # cards, the climate's over the charging's (user, 2026-12-04: they were one card, Steuerung)
    top = [two(stack(card("Klimatisierung", [e_car_climate()]), card("Laden", [e_car_charging()])),
               card("Škoda Enyaq", e_car_now(), fill=bool(ENYAQ_PHOTO))),
           one(card("Ladestand", [e_car_charge_chart()]))]
    now, power, days, electric = plug_refs(
        "e_car", "material:electric_car", ECAR_COLOR, title="E-Auto", meter="Shelly EM", controllable=False, range_=20,
        kind="e-car", threshold=ECAR_ON, plugged=ecar_plugged(num(ECAR)),
        note=ECAR_CALC + " Der Schalter spiegelt nur das Relais des Shelly EM, das mit nichts verbunden ist.")
    return [*top, two(widget_stack(now, electric), widget_stack(power, days, card("Diagnose", [diagnose]), grow=3))]


def month_combo(bars, lines, left, right, right_axis=None):
    """Values per day of the current month: bars (name, item, colour) on the left axis in left, lines (name, item,
    colour) on an axis on the right in right; the arrows page through months. Grafana's per-day panels rebuilt (user,
    2026-10-07: rebuilt, not embedded)."""

    def line(name, item, color):
        return daily(name, item, color, type="line", yAxisIndex=1, symbol="circle", symbolSize=5,
                     lineStyle={"width": 2, "color": color})
    return chart({"chartType": "month", "periodVisible": True, "height": "300px"},
                 grid=[comp("oh-chart-grid", {"top": "40", "bottom": "70", "left": "45", "right": "50"})],
                 # a blank axis name: Tag stood right of the right axis's 0 and read "0 Tag", and without a name
                 # MainUI writes "day" there
                 xAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "month", "name": " ",
                                                  "axisTick": {"show": False}})],
                 yAxis=[value_axis(left), value_axis(right, position="right", nameTextStyle=RIGHT_AXIS_NAME,
                                                     splitLine={"show": False}, **(right_axis or {}))],
                 series=[daily(name, item, color, itemStyle={"color": color, "borderRadius": [4, 4, 0, 0]})
                         for name, item, color in bars] + [line(*spec) for spec in lines],
                 tooltip=tooltip(trigger="axis", smartFormatter=True), legend=legend())


def self_use_days():
    """PV self-consumption per day of the month as bars, the self-consumption ratio (of the yield) and the
    self-sufficiency (of the house) as lines in per cent (Grafana's "PV-Eigenverbrauch pro Tag")."""
    return month_combo([("PV-Eigenverbrauch", "energy_daily_self_use", SELF_C)],
                       [("Eigenverbrauchsquote", "energy_daily_self_use_share", "#64b5f6"),
                        ("Autarkiegrad", "energy_daily_self_sufficiency", "#ba68c8")], "kWh", "%", {"min": 0, "max": 100})


def hp_days():
    """The heat pump's electricity and heat per day of the month as bars beside each other, the day's COP as a line
    that leaves out a day at 0 (cop_day_line(); it plunged to today's 0 after midnight) (Grafana's "Wärmepumpe pro
    Tag"), in the heat pump card's colours."""
    chart_ = month_combo([("Strom", "espaltherma_energy_today", ELECTRIC_C),
                          ("Wärme", "espaltherma_heating_energy_today", "#e53935")], [], "kWh", "COP", {"min": 0})
    chart_["slots"]["series"].append(cop_day_line("COP", "espaltherma_dcop", COP_C, yAxisIndex=1))
    chart_["slots"]["tooltip"][0]["config"]["texts"] = {"COP": COP_TIP}
    return chart_


# the forecast's mark on the yield bars, in the text's tone of each theme
FORECAST_TICK = "(themeOptions.dark === 'dark' ? '#eeeeee' : '#424242')"
PHONE_BUTTONS_ABOVE = """@media (max-width: 599px) { .oh-chart-container { height: 560px !important; }
  .oh-chart { top: 40px !important; height: 520px !important; } }"""


# the optimizers on string 2 (rule huawei_optimizers, user, 2026-10-20): the planes' colours, the reference palette's
# first two of PHASE_COLORS (west the evening's orange, north blue)
WEST_C, NORTH_C = PHASE_COLORS[1], PHASE_COLORS[0]
OPT = "huawei_optimizers_"
OPT_PLANES = {"west": ("West", WEST_C, range(7, 15)), "north": ("Nord", NORTH_C, range(1, 7))}
# the modules in the arrangement of FusionSolar's physical layout, north up (user, 2026-10-20, a screenshot of it):
# (address, x, y, width, height), shifted down by the margin ROOF_TOP; north 1.0.1 to 1.0.6 above
# (a pair upright on the left, one upright on the right, three across below them), west 1.0.7 to 1.0.14 below on the
# left, east on the right (string 1, without optimizers: address None). Each group keeps FusionSolar's shape, the
# gaps between them are closed up (user: "die Abstände sind ohnehin nicht real"), so the modules come out larger
ROOF_TOP = 4
_L, _P = (117, 88), (87, 116)  # a module across, upright
_WX, _EX, _Y0, _NY = 4, 381, 356, 7  # the west, east and lower blocks' origins, the north group's top
# the north group's left: its lowest module, 1.0.4, midway between the west and the east block (user, 2026-10-20)
_NX = (_WX + 2 * 118 + _L[0] + _EX) / 2 - 234 - _L[0] / 2


def _block(x0, cells):
    return [(a, x0 + c * 118, _Y0 + r, *_L) for a, c, r in cells]


# 1.0.2 starts one unit after the second row ends, as 1.0.5 ends one unit before it begins (user, 2026-10-20)
ROOF = ([(3, _NX, _NY, *_P), (5, _NX + 89, _NY, *_P), (2, _NX + 413, _NY, *_P),
         (1, _NX + 177, _NY + 128, *_L), (6, _NX + 295, _NY + 128, *_L), (4, _NX + 234, _NY + 218, *_L)]
        + _block(_WX, [(14, 0, 0), (13, 0, 89), (12, 1, 89), (9, 0, 178), (10, 1, 178), (7, 0, 267), (11, 1, 267),
                       (8, 2, 245)])
        + _block(_EX, [(None, 2, 0), (None, 1, 89), (None, 2, 89), (None, 1, 178), (None, 2, 178), (None, 0, 245),
                       (None, 1, 267), (None, 2, 267)]))
ROOF_VB = (0, 0, _EX + 2 * 118 + 117 + 4, _Y0 + 267 + 88 + ROOF_TOP + 4)


def opt_item(a, what):
    return f"huawei_optimizer_{a:02d}_{what}"


def roof_box(x, y, w, h):
    """A module's place over the roof drawing, in percent of its viewBox."""
    x0, y0, vw, vh = ROOF_VB
    return {"position": "absolute", "display": "block", "border-radius": "6px",
            "left": f"{(x - x0) / vw * 100:.2f}%", "top": f"{(y + ROOF_TOP - y0) / vh * 100:.2f}%",
            "width": f"{w / vw * 100:.2f}%", "height": f"{h / vh * 100:.2f}%"}


# string 1's colour, as in Leistung heute, for the east modules' estimate
EAST_C = "#ffca28"
EAST_N = 8


# the roof drawing shrinks to about 0.66 in a half-width card and 0.4 on a phone: its texts in viewBox units large
# enough for that (user, 2026-10-20: the first ones, 11 to 24, came out at 7 to 14 px); the power in one size in all
# modules (user: "auch bei den quer Modulen gleich"), the one with which 3 digits fit the narrow upright ones (up to the
# optimizer's 450 W); on a phone all three lines larger still and moved apart to make room for that, the power up, the
# lifetime yield down (user: the lifetime yield on the phone too)
# on a desktop a size smaller again than first set (user, 2026-10-20: "am desktop kann die schrift wieder etwas kleiner
# werden"); the phone's sizes are the stylesheet's
ROOF_W, ROOF_DAY, ROOF_SUM = 21, 17, 16
# the planes' labels: 22 on a phone, a step smaller on the desktop (user, 2026-10-20: "wieder etwas kleiner")
ROOF_PLANE = 18
ROOF_CSS = ("@media (max-width: 599px) { .roof-w { font-size: 25px; transform: translateY(-4px); } "
            ".roof-day { font-size: 23px; transform: translateY(4px); } "
            ".roof-sum { font-size: 21px; transform: translateY(9px); } .roof-plane { font-size: 22px; } }")


def roof_map():
    """The modules where they lie on the roof, as FusionSolar's physical layout draws them: each optimizer's module
    with its power, today's energy and its lifetime yield (Σ, its optimizer's counter since the plant started), the
    small lines without their units, which the line under the drawing names, filled in its plane's colour the more,
    the closer its power comes to the strongest module of its plane, so that a shaded or failing module shows; a tap
    opens its power's course, under FusionSolar's name 1.0.<address>, which hovering shows as a tooltip. East, on
    string 1, has no optimizers: string 1's power, today's energy and estimated lifetime yield split evenly over its 8
    modules, a fictitious split that shows as such (user, 2026-10-20): hatched in string 1's colour and dashed, in the
    light theme in the west modules' colour (user, 2026-10-25), the values in italics, without an ≈ since then, on a
    plate in the card's colour, so that they read over the hatching; a tap opens
    string 1's power. Over each plane its power and today's energy; under the drawing the optimizers' status, the
    hottest one and the reading's time."""
    parts = [svg("defs", [svg("pattern", [svg("path", d="M 0 0 L 0 12", stroke=EAST_C, **{"stroke-width": "3",
                                                                                           "stroke-opacity": "0.35"})],
                              id="roof-east-hatch", width=12, height=12, patternUnits="userSpaceOnUse",
                              patternTransform="rotate(45)")])]

    def text(x, y, content, size, cls, weight="normal", opacity="1", italic=False, anchor="middle"):
        return svg("text", x=x, y=y, content=content, fill="currentColor", **{
            "class": cls, "font-size": size, "font-weight": weight, "text-anchor": anchor, "opacity": opacity,
            **({"font-style": "italic"} if italic else {})})
    total = lambda expr: f"Math.round({expr}).toLocaleString('de-AT')"
    pv1_day, east_total = num("photovoltaics_pv1_generation_day"), num(OPT + "east_energy_total")
    for a, x, y, w, h in ROOF:
        y += ROOF_TOP
        # the three lines' block centred in the module (user, 2026-10-20: "zu tief"): from the power's cap to the
        # lifetime line's baseline 15 + 38 units, so the power's baseline 11.5 above the module's middle
        cx, top = x + w / 2, y + h / 2 - 11.5
        if a is None:
            parts += [svg("rect", x=x + 3, y=y + 3, width=w - 6, height=h - 6, rx=6, fill="url(#roof-east-hatch)",
                          stroke=f"=themeOptions.dark === 'dark' ? '{EAST_C}' : '{WEST_C}'",
                          **{"stroke-opacity": "0.9", "stroke-dasharray": "6 4"}),
                      svg("rect", x=x + 9, y=y + 6, width=w - 18, height=h - 12, rx=6,
                          style={"fill": "var(--f7-card-bg-color, #fff)", "fill-opacity": "0.85"}),
                      text(cx, top, f"=Math.round({num('huawei_inverter_pv1_power')} / {EAST_N}) + ' W'",
                           ROOF_W, "roof-w", weight="700", italic=True),
                      text(cx, top + 20, f"={fixed(f'{pv1_day} / {EAST_N}', 2)}", ROOF_DAY, "roof-day",
                           opacity="0.85", italic=True),
                      text(cx, top + 38, f"='Σ ' + {total(f'{east_total} / {EAST_N}')}", ROOF_SUM, "roof-sum",
                           opacity="0.85", italic=True)]
            continue
        _, color, members = OPT_PLANES["west" if a >= 7 else "north"]
        peak = "Math.max(1, " + ", ".join(num(opt_item(m, "power")) for m in members) + ")"
        parts += [svg("rect", x=x + 3, y=y + 3, width=w - 6, height=h - 6, rx=6, fill=color, stroke=color,
                      **{"fill-opacity": f"=(0.1 + 0.6 * {num(opt_item(a, 'power'))} / {peak}).toFixed(2)",
                         "stroke-opacity": "0.9"}),
                  text(cx, top, f"=Math.round({num(opt_item(a, 'power'))}) + ' W'", ROOF_W, "roof-w", weight="700"),
                  text(cx, top + 20, f"={fixed(num(opt_item(a, 'energy_day')), 2)}", ROOF_DAY, "roof-day",
                       opacity="0.85"),
                  text(cx, top + 38, f"='Σ ' + {total(num(opt_item(a, 'energy')))}", ROOF_SUM, "roof-sum",
                       opacity="0.85")]
    # each plane's name, power in W (as string 1's) and today's energy one under the other, where the drawing has room
    # (user, 2026-10-20): north in the gap of its upper row, west and east above their blocks, 34 units off them,
    # centred over the upper module below like its texts (beside it they looked like panels of their own); bottom is
    # the last line's baseline
    def plane_label(x, bottom, anchor, name, power_item, energy_item):
        lines = [(name, "700"), (f"={kw(power_item)}", "normal"),
                 (f"={fixed(num(energy_item), 1)} + ' kWh'", "normal")]
        return [text(x, bottom - 25 * (len(lines) - 1 - k), content, ROOF_PLANE, "roof-plane", weight=weight,
                     anchor=anchor) for k, (content, weight) in enumerate(lines)]
    above_blocks = _Y0 + ROOF_TOP - 34
    parts += [*plane_label(_NX + (176 + 413) / 2, _NY + ROOF_TOP + 89, "middle", "Nord", OPT + "north_power",
                           OPT + "north_energy_day"),
              *plane_label(_WX + 117 / 2, above_blocks, "middle", "West", OPT + "west_power",
                           OPT + "west_energy_day"),
              *plane_label(_EX + 2 * 118 + 117 / 2, above_blocks, "middle", "Ost", "huawei_inverter_pv1_power",
                           "photovoltaics_pv1_generation_day"),
              # north up; no inverter, which FusionSolar draws in the middle (user, 2026-10-20: "unnütze information")
              svg("path", d=f"M {ROOF_VB[2] - 24} 8 l 8 22 l -8 -5 l -8 5 Z", fill="currentColor", opacity="0.6"),
              svg_text(ROOF_VB[2] - 24, 50, "N", 18, weight="700", opacity="0.6")]
    # each module's name, the popup's title, also as a tooltip on hover (user, 2026-10-21: the optimizers' numbers
    # "vielleicht als tooltip"; the face has no room for them)
    links = []
    for a, x, y, w, h in ROOF:
        if a is None:
            title, item, color = "String 1 (Ost)", "huawei_inverter_pv1_power", EAST_C
        else:
            name, color, _ = OPT_PLANES["west" if a >= 7 else "north"]
            title, item = f"Modul {name} 1.0.{a}", opt_item(a, "power")
        links.append(comp("oh-link", {**item_modal(item, title, color), "tooltip": title,
                                      "style": roof_box(x, y, w, h)}))
    drawing = div([svg("svg", parts, viewBox=" ".join(map(str, ROOF_VB)), width="100%", style={"display": "block"}),
                   *links], **{"position": "relative", "padding": "4px 16px 0"})
    small = {"font-size": "12px", "opacity": "0.7", "text-align": "center"}
    # no legend of the lines and the east modules under it (user, 2026-10-20: "den text unten lass einfach weg")
    foot = div([label(f"={dash(disp(OPT + 'status'))} + ' · max. ' + {fixed(num(OPT + 'temperature_max'), 1)} + "
                      f"' °C · ' + {dash(disp(OPT + 'updated'))}", **small)], **{"padding": "8px 16px 16px"})
    return [comp("div", {"stylesheet": ROOF_CSS, "style": {"padding-top": "12px"}}, default=[drawing, foot])]


def shade(hex_, f):
    """A colour mixed toward white (f > 0) or black (f < 0) by |f|."""
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    t = 255 if f > 0 else 0
    return "#" + "".join(f"{round(c + (t - c) * abs(f)):02x}" for c in (r, g, b))


MODULES_H = 488
PLANES_H = 320


def plot_below_buttons(height):
    """On a phone the day button leaves the first grid's title too little room beside it, as in Leistung heute: the
    plot of a day chart height high begins below the buttons, its container 40 px taller."""
    return (f"@media (max-width: 599px) {{ .oh-chart-container {{ height: {height + 40}px !important; }} "
            f".oh-chart {{ top: 40px !important; height: {height}px !important; }} }}")


def planes_chart():
    """The three directions' power over the day in one grid, so that they compare: east string 1, which has no
    optimizers, west and north string 2's planes by their optimizers (user, 2026-10-20: a chart of their own, not
    in Leistung heute). Over each its forecast dashed in its colour, as over the strings in Leistung heute: east
    string 1's, west and north string 2's split by pv_forecast_ml's planes' models (user, 2026-11-07); the title
    without them, and the present a dashed line."""
    forecasts = [line("Prognose Ost", "pv_forecast_pv1_power", EAST_C, dashed=True, markLine=now_mark()),
                 *(line(f"Prognose {name}", f"pv_forecast_{key}_power", color, dashed=True)
                   for key, (name, color, _) in OPT_PLANES.items())]
    # noBoundary: the reading MainUI adds before the day may be weeks old while a gap is filled
    return stacked_chart([((("Ost", EAST_C), *((name, color) for name, color, _ in OPT_PLANES.values())),
                           [line("Ost", "huawei_inverter_pv1_power", EAST_C),
                            *(line(name, OPT + key + "_power", color, noBoundary=True)
                              for key, (name, color, _) in OPT_PLANES.items()), *forecasts],
                           value_axis("W"))], PLANES_H, chartType="day")


def modules_chart():
    """Each module's power over the day, west and north in a grid each, a line per module in shades of its plane's
    colour, so that one falling short of the others shows; the tooltip names them as FusionSolar does."""
    panels = []
    for key in ("west", "north"):
        name, color, members = OPT_PLANES[key]
        n = len(members)
        # noBoundary: the reading MainUI adds before the day may be weeks old while a gap is filled
        series = [time_series(f"1.0.{a}", opt_item(a, "power"), symbol="none", noBoundary=True,
                              lineStyle={"width": 1.2, "color": shade(color, 0.5 * k / (n - 1) - 0.25)},
                              itemStyle={"color": shade(color, 0.5 * k / (n - 1) - 0.25)})
                  for k, a in enumerate(members)]
        panels.append((((name, color),), series, value_axis("W")))
    # about as high as the roof beside it in a half-width card
    return stacked_chart(panels, MODULES_H, chartType="day")


def photovoltaics_blocks():
    now = [hero("material:solar_power", "#ffb300", "Eingangsleistung", kwc(PV),
                picture=node_icon("pv", "#ffb300", flowing(num(PV), 10), power=num(PV))),
           value_grid([vtile("Wirkleistung", "huawei_inverter_active_power", kwc("huawei_inverter_active_power")),
                      vtile("Spitze heute", "photovoltaics_peak_day", kwc("photovoltaics_peak_day")),
                      vtile("Blindleistung", "huawei_inverter_reactive_power"),
                      vtile("Wirkungsgrad", "huawei_inverter_efficiency"),
                      vtile("Energie heute", PV_DAY, color="#ffb300"),
                      vtile("Prognose", "pv_forecast_energy", color="#ffb300"),
                      vtile("Eigenverbrauch heute", "photovoltaics_own_ec_day", color="#43a047"),
                      vtile("Energie gesamt", "huawei_inverter_e_total")])]
    # input and output overlapping in one panel, the two strings in the other, so a shaded string shows (user,
    # 2026-10-04); two panels, not four, as four were too low to read (user, 2026-10-07). Over the input the house's
    # PV forecast dashed (pv_forecast_ml, each hour's mean at its middle), over the calendar day, so the rest of
    # today shows what is still to come and the arrows page to tomorrow's (user, 2026-10-19); over each string its
    # own forecast dashed in its colour, the house's the sum of the two (a model per string, user, 2026-10-20), the
    # title without it: a grey word there would stand for no line; string 2's planes not here but in a chart of their
    # own, Himmelsrichtungen heute (user, 2026-10-20); the present a dashed line in both grids, as on the prices (user,
    # 2026-10-24), one per grid
    forecast = line("Prognose", "pv_forecast_power", f"={NEUTRAL_LINE}", dashed=True, markLine=now_mark())
    string_forecasts = [line(f"Prognose PV{n}", f"pv_forecast_pv{n}_power", color, dashed=True,
                             **({"markLine": now_mark()} if n == 1 else {}))
                        for n, color in ((1, "#ffca28"), (2, "#ff8f00"))]
    chart_ = stacked_chart([((("Eingang", "#ffb300"), ("Wirkleistung", "#5c6bc0"), ("Prognose", f"={NEUTRAL_LINE}")),
                             [area("Eingang", PV, "#ffb300"), area("Wirkleistung", "huawei_inverter_active_power", "#5c6bc0"),
                              forecast], value_axis("W")),
                            ((("PV1", "#ffca28"), ("PV2", "#ff8f00")),
                             [area("PV1", "huawei_inverter_pv1_power", "#ffca28"),
                              area("PV2", "huawei_inverter_pv2_power", "#ff8f00"), *string_forecasts],
                             value_axis("W"))],
                           520, chartType="day")  # as high as the inverter's card beside it
    # on a phone the calendar day's date button leaves the first grid's title too little room beside it (it ran under
    # the button): there the plot begins below the buttons, the chart 40 px taller
    chart_ = comp("div", {"stylesheet": PHONE_BUTTONS_ABOVE}, default=[chart_])
    strings = phase_table(["PV1", "PV2"], [("Leistung", ["huawei_inverter_pv1_power", "huawei_inverter_pv2_power"]),
                                           ("Spannung", ["huawei_inverter_pv1_voltage", "huawei_inverter_pv2_voltage"]),
                                           ("Strom", ["huawei_inverter_pv1_current", "huawei_inverter_pv2_current"])])
    grid_ = phase_table(["L1", "L2", "L3"], [("Spannung", [f"huawei_inverter_l{n}_voltage" for n in "123"]),
                                              ("Strom", [f"huawei_inverter_l{n}_current" for n in "123"])])
    inverter = value_grid([vtile("Gerätestatus", "huawei_inverter_device_status"),
                          vtile("Startzeit", "huawei_inverter_startup_time"),
                          vtile("Abschaltzeit", "huawei_inverter_shutdown_time"),
                          vtile("Innentemperatur", "huawei_inverter_internal_temperature"),
                          vtile("Fehlercode", "huawei_inverter_error_code"),
                          vtile("Optimierer online", "huawei_inverter_optimizers_online"),
                          vtile("Optimierer gesamt", "huawei_inverter_optimizers_total")])
    # the strings' generation per day against the forecast (user, 2026-10-19): the inverter's yield (energy_daily_pv)
    # counts the battery's discharge and leaves out what the strings charge it with, so it is no measure of what the
    # modules made; each day's forecast a short bar across its bar in the text's tone (an outline was too faint on
    # the bars in the dark and striped the narrow bars of a phone), above a bar that fell short, inside one that beat it
    days = month_bars("Erzeugung", "energy_daily_pv_generation", "#ffb300")
    forecast = copy.deepcopy(days["slots"]["series"][0])
    forecast["config"].update(name="Prognose", item="pv_forecast_energy", type="line", symbol="rect",
                              symbolSize="=[screen.width < 600 ? 9 : 16, 3]", showAllSymbol=True, z=3,
                              lineStyle={"opacity": 0}, itemStyle={"color": f"={FORECAST_TICK}"})
    days["slots"]["series"].append(forecast)
    days["slots"]["title"] = [stack_title((("Erzeugung", "#ffb300"), ("Prognose", f"={FORECAST_TICK}")), 15)]
    days["config"]["height"] = "100%"
    # strings and grid top right beside Jetzt, the yield per day under them filling the rest of that column; below
    # the day's power as high as the inverter beside it (user, 2026-10-06: no empty card space, the grid kept)
    return [two(card("Jetzt", now), stack(card("Strings (DC)", [strings]), card("Netz (AC)", [grid_]),
                                          card("Ertrag pro Tag", [fill_chart(days, "180px")], fill=True))),
            # the inverter first, the day's power beside it (user, 2026-10-07)
            two(card("Wechselrichter", [inverter]), card("Leistung heute", [chart_])),
            # the directions against each other, the full width (user, 2026-10-20: a chart of their own)
            one(card("Himmelsrichtungen heute", [comp("div", {"stylesheet": plot_below_buttons(PLANES_H)},
                                                      default=[planes_chart()])])),
            # string 2's modules one by one, by their optimizers (user, 2026-10-20: "Ansicht pro Modul"): where they lie
            # on the roof, now, and their day beside it
            two(card("Module", roof_map()),
                card("Module heute", [comp("div", {"stylesheet": plot_below_buttons(MODULES_H)},
                                           default=[modules_chart()])])),
            one(card("PV-Eigenverbrauch pro Tag", [self_use_days()]))]


def peak_color():
    """The colour of a consumer group (loop.part[0]) as the consumption card gives it; what no meter counts in a darker
    grey on the light theme's box, where the card's light grey vanishes."""
    tone = lambda n, c: f"{VT_DARK} ? '{c}' : '#9e9e9e'" if n == "Nicht gemessen" else f"'{c}'"
    pairs = "[" + ", ".join(f"[{js_str(n)}, {tone(n, c)}]" for n, c in PEAK_COLORS.items()) + "]"
    return f"((c) => c ? c[1] : '#bdbdbd')({pairs}.find((c) => c[0] === loop.part[0]))"


def peak_quarter(t):
    """A quarter-hour by its start in ms: So 01.11. · 21:15–21:30."""
    return (f"((d) => d.format('dd DD.MM.') + ' · ' + d.format('HH:mm') + '–' + d.add(15, 'minute').format('HH:mm'))"
            f"(dayjs({t}))")


def peak_key(role):
    """The class of a group's segment or chip (loop.part[0]) in a peak box's hover highlight: its index in
    PEAK_COLORS, -1 for a group the generator does not know."""
    names = "[" + ", ".join(js_str(n) for n in PEAK_COLORS) + "]"
    return f"='{role} k k-' + {names}.indexOf(loop.part[0])"


def peak_hover_css():
    """Hovering a group's segment or chip lifts both and fades the rest of the box, as the consumption card's bar and
    list (hover_group()); where a pointer hovers, bar and chips lie above the box's tap link (F7 gives it z-index 1),
    which opens the month from the rest of the box (a phone taps the whole box as before)."""
    css = [".k { transition: opacity 0.15s, transform 0.15s, background-color 0.15s; }",
           ".pchip { border-radius: 6px; padding: 1px 5px; margin: -1px -5px; }",
           ":host:has(.k:hover) .k { opacity: 0.3; }",
           "@media (hover: hover) and (pointer: fine) { .lift { position: relative; z-index: 2; } }"]
    for i, (name, color) in enumerate(PEAK_COLORS.items()):
        tint = rgba("#9e9e9e" if name == "Nicht gemessen" else color, 0.4)
        css += [f":host:has(.k-{i}:hover) .k-{i} {{ opacity: 1; }}",
                f":host:has(.k-{i}:hover) .pchip.k-{i} {{ background-color: {tint}; font-weight: 700; }}",
                f":host:has(.k-{i}:hover) .seg.k-{i} {{ transform: scaleY(1.5); }}"]
    return "\n".join(css)


def peak_box(title, sub, q, scale, tap=None):
    """A strong quarter-hour (q: its JSON object, {t, kw, pv, p: [[group, kW], ...]}) as a box: a title and a line
    under it, its mean import on the right, a bar of what the house drew then by consumer group (its length against
    scale, the strongest draw of the list) and the main groups with their watts and what PV covered; tap: a link over
    it. A segment's or a chip's tooltip names the group with its watts and its share of the draw, hovering lifts the
    pair (user, 2026-11-20: as Verbrauch heute)."""
    total = f"{q}.p.reduce((a, x) => a + x[1], 0)"
    tip = (f"=loop.part[0] + ' · ' + {power_fmt('1000 * loop.part[1]')} + ' · ' + "
           f"Math.round(100 * loop.part[1] / Math.max(0.001, {total})) + ' %'")
    head = div([div([label(f"={title}", **{"font-weight": "700"}),
                     *([label(f"={sub}", **{**VT_SUB, "font-size": "12px"})] if sub else [])],
                    **{"min-width": "0"}),
                label(f"={power_fmt(f'1000 * {q}.kw')}",
                      **{"font-weight": "700", "font-size": "17px", "color": "#e53935", "white-space": "nowrap"})],
               **{"display": "flex", "justify-content": "space-between", "align-items": "baseline", "gap": "8px"})
    segment_ = keyed(peak_key("seg"), [], title=tip, style={
        "width": f"=(100 * loop.part[1] / Math.max(0.001, {total})).toFixed(2) + '%'",
        "height": "100%", "background": f"={peak_color()}", "border-radius": "3px"})
    bar = keyed("lift", [comp("oh-repeater", {"for": "part", "sourceType": "array", "in": f"={q}.p",
                                              "fragment": True}, default=[segment_])],
                style={"display": "flex", "gap": "2px", "height": "12px", "margin": "8px 0 6px",
                       "width": f"=(100 * {total} / Math.max(0.001, {scale} || 0)).toFixed(1) + '%'"})
    dot = div([], **{"width": "8px", "height": "8px", "border-radius": "50%", "flex": "0 0 auto",
                     "background": f"={peak_color()}"})
    chip_ = keyed(peak_key("pchip"), [dot, label(f"=loop.part[0] + ' ' + {power_fmt('1000 * loop.part[1]')}")],
                  title=tip,
                  style={"display": "flex", "align-items": "center", "gap": "5px", "white-space": "nowrap"})
    legend = keyed("lift", [comp("oh-repeater", {"for": "part", "sourceType": "array", "fragment": True,
                                                 "in": f"={q}.p.filter((x) => x[1] >= 0.1).slice(0, 4)"},
                                 default=[chip_]),
                            label(f"='PV deckte ' + {power_fmt(f'1000 * {q}.pv')}", f"={q}.pv >= 0.1",
                                  **{"white-space": "nowrap"})],
                   style={**VT_SUB, "display": "flex", "flex-wrap": "wrap", "align-items": "center",
                          "gap": "4px 12px"})
    return comp("div", {"stylesheet": peak_hover_css(), "style": {
        "background": "rgba(127, 127, 127, 0.12)", "border-radius": "12px", "padding": "10px 12px",
        "margin-bottom": "8px", "position": "relative"}}, default=[head, bar, legend, *([tap] if tap else [])])


def peak_month_name(m):
    """A month by its key (2026-11) as November 2026."""
    return f"({WX_MONTHS})[Number({m}.slice(5, 7)) - 1] + ' ' + {m}.slice(0, 4)"


def grid_peaks_card():
    """The grid's strongest quarter-hours by month (user, 2026-11-02: the grid operator charges for a month's strongest
    quarter-hour mean of the import; which consumers cause it): the last 6 months of grid_peak_breakdown, the running
    one first (worked out every quarter-hour), each with its strongest quarter-hour, its mean import, a bar of what
    the house drew then by consumer group and the main groups with their watts and what PV covered; a tap opens the
    month's 7 strongest days (widget grid-peaks-month). Ältere anzeigen opens the older months in the same form. The
    bars measure against the strongest draw of the months shown, closed or open."""
    data = f"(((s) => (s || '').charAt(0) === '{{' ? JSON.parse(s) : {{}})(items.{GRID_PEAK_BREAKDOWN}.state))"
    shown = "(vars.olderPeaks === 'on')"
    recent = f"(({data}.months || []).slice(0, 6))"
    older = f"(({data}.months || []).slice(6))"
    closed = f"{recent}.reduce((a, m) => Math.max(a, m.d[0].p.reduce((b, x) => b + x[1], 0)), 0)"
    scale = f"({shown} ? ({data}.max || 0) : {closed})"

    def month_box(m):
        tap = comp("oh-link", {"action": "popup", "actionModal": "widget:grid-peaks-month",
                               "actionModalConfig": {"peaks": GRID_PEAK_BREAKDOWN, "month": f"={m}.m"},
                               "style": {"position": "absolute", "inset": "0", "display": "block",
                                         "border-radius": "12px"}})
        title = f"{peak_month_name(m + '.m')} + ({m}.cur ? ' · bisher' : '')"
        return peak_box(title, peak_quarter(f"{m}.d[0].t"), f"{m}.d[0]", scale, tap)
    rows = [comp("oh-repeater", {"for": "month", "sourceType": "array", "in": f"={recent}", "fragment": True},
                 default=[month_box("loop.month")])]
    olders = div([comp("oh-repeater", {"for": "old", "sourceType": "array", "in": f"={older}", "fragment": True},
                       default=[month_box("loop.old")])], f"={shown}")
    toggle = comp("oh-link", {"text": f"={shown} ? 'Weniger anzeigen' : 'Ältere anzeigen (' + {older}.length + ')'",
                              "iconF7": f"={shown} ? 'chevron_up' : 'chevron_down'", "iconSize": 16,
                              "action": "variable", "actionVariable": "olderPeaks",
                              "actionVariableValue": f"={shown} ? '' : 'on'", "visible": f"={older}.length > 0",
                              "style": {"display": "flex", "justify-content": "center", "gap": "4px",
                                        "padding": "4px 0 6px", "font-weight": "600", "font-size": "14px"}})
    note = label("Stärkste Viertelstunde je Monat (mittlerer Netzbezug), die letzten 6 Monate. Tippen zeigt die 7 "
                 "stärksten Tage des Monats.", **{**VT_SUB, "padding": "0 2px 8px"})
    content = comp("oh-context", {"variables": {"olderPeaks": ""}},
                   default=[div([note, *rows, olders, toggle], **{"padding": "12px 12px 8px"})])
    return card("Spitzen-Viertelstunden", [content])


def grid_peaks_month_popup():
    """A month of the Stromzähler's strongest quarter-hours (prop peaks: the item, month: its key, 2026-11): its 7
    strongest days by their strongest quarter-hour, strongest first, each as the card's months, the bars against the
    month's strongest draw (user, 2026-11-02)."""
    # the month's JSON object, undefined while the item holds none for it
    month = ("(((s) => ((s || '').charAt(0) === '{' ? JSON.parse(s).months || [] : [])"
             ".find((x) => x.m === props.month))(props.peaks ? items[props.peaks].state : ''))")
    head = div([label(f"={peak_month_name("(props.month || '')")}", **{"font-size": "20px", "font-weight": "700"}),
                label("Die 7 stärksten Tage, je mit ihrer stärksten Viertelstunde",
                      **{**VT_SUB, "font-size": "14px"})], **{"padding": "6px 10px 10px"})
    box = peak_box(peak_quarter("loop.day.t"), None, "loop.day", f"((x) => x ? x.max : 0)({month})")
    days = comp("oh-repeater", {"for": "day", "sourceType": "array", "in": f"=((x) => x ? x.d : [])({month})",
                                "fragment": True}, default=[box])
    return div([head, div([days], **{"padding": "0 4px"})], **{"padding": "8px 6px"})


def meter_blocks(title_item, color_expr, today, phases, heads, extra, chart_item, peaks=False):
    """SmartPi and the Huawei power meter: signed power, today's energies, the phases side by side; with peaks the
    grid's strongest quarter-hours under them (the Huawei meter, user 2026-11-02)."""
    def blocks():
        # the energy flow's pylon large, red on import, green on export, pulsing while power flows (user, 2026-10-05)
        icon = node_icon("grid", color_expr, flowing(num(title_item), 10), power=num(title_item))
        now = [hero("material:electric_meter", "#5c6bc0", f"={num(title_item)} < 0 ? 'Einspeisung' : 'Bezug'",
                    kw_signed(title_item), value_color=color_expr, picture=icon),
               value_grid([vtile(t, i, color=c) for t, i, c in today] + [vtile(t, i) for t, i in extra])]
        # sampled, a day of 5-second readings is too much to draw
        chart_ = day_chart([time_series("Leistung", chart_item, symbol="none", sampling="lttb", lineStyle={"width": 1.5},
                                        areaStyle={"opacity": 0.25})], height="100%", visualMap=sign_colors())
        return [two(card("Jetzt", now), card("Leistung heute", [fill_chart(chart_, "260px")], fill=True)),
                *([one(grid_peaks_card())] if peaks else []),
                one(card("Phasen", [phase_table(heads, phases)]))]
    return blocks


def netatmo_blocks():
    w, o = "netatmo_weatherstation_", "netatmo_outdoor_"
    # the station's two modules side by side, as they stand, each card's own drawn fully (user, 2026-10-05: icons after
    # the real devices); the indoor module's top in the CO₂'s colour
    inside = [hero("material:thermostat", "#fb8c00", "Innen", f"={disp(w + 'temperature')}",
                   [hero_trend(w + "temperature")], picture=device_icon(netatmo_parts("#fb8c00", "indoor", num(w + "co2")), "#fb8c00")),
              value_grid([vtile("Luftfeuchtigkeit", w + "atmospheric_humidity"), vtile("CO2", w + "co2"),
                         vtile("Lärm", w + "noise"), vtile("Luftdruck", w + "barometric_pressure")])]
    outside = [hero("material:wb_sunny", "#29b6f6", "Außen", f"={disp(o + 'temperature')}",
                    [hero_trend(o + "temperature")], picture=device_icon(netatmo_parts("#29b6f6", "outdoor", num(w + "co2")), "#29b6f6")),
               value_grid([vtile("Luftfeuchtigkeit", o + "atmospheric_humidity"), vtile("Batteriestand", o + "battery_level")])]
    panel = lambda name, item, color, unit: (name, [line(name, item, color)],
                                             span_axis(unit) if unit in LEAST_SPAN else value_axis(unit, scale=True))
    # inside and outside overlapping in one grid, the temperatures and the humidity (user, 2026-10-05)
    temps = stacked_chart([((("Innen", "#fb8c00"), ("Außen", "#29b6f6")),
                            [line("Innen", w + "temperature", "#fb8c00"), line("Außen", o + "temperature", "#29b6f6")],
                            span_axis("°C"))], 420)
    air = stacked_chart([panel("CO₂", w + "co2", "#78909c", "ppm"),
                         ((("Luftfeuchtigkeit innen", "#29b6f6"), ("außen", "#80deea")),
                          [line("Luftfeuchtigkeit innen", w + "atmospheric_humidity", "#29b6f6"),
                           line("Luftfeuchtigkeit außen", o + "atmospheric_humidity", "#80deea")], span_axis("%"))], 420)

    def details(p, extra):
        return value_grid([vtile("Zuletzt gesehen", p + "last_seen"), vtile("Messzeitpunkt", p + "measures_timestamp"),
                          vtile("Signal", p + "signal"), vtile("Signalstärke", p + "signal_strength"), *extra,
                          vtile("Taupunkt", p + "dewpoint"), vtile("Hitzeindex", p + "heat_index"),
                          vtile("Min. Temperatur", p + "min_temp"), vtile("Max. Temperatur", p + "max_temp")])
    return [two(card("Wetterstation", inside), card("Außenmodul", outside)),
            two(card("Temperaturen heute", [temps]), card("Raumluft heute", [air])),
            two(card("Wetterstation Details", [details(w, [vtile("Absoluter Luftdruck", w + "absolute_pressure")])]),
                card("Außenmodul Details", [details(o, [])]))]


def air1_blocks():
    """The Apollo AIR-1's page, under Netatmo's in the sidebar and built as Netatmo's (user, 2026-11-10): the room's
    air with the device drawn at its head, its LED in the CO₂'s colour, beside the pollutants; their courses today
    below; the device's state at the foot."""
    a = A1
    offline = div([chip("offline", "#9e9e9e")], f"=items.{a}online.state === 'OFF'")
    air = [hero("material:thermostat", "#fb8c00", "Temperatur", f"={disp(a + 'temperature')}",
                [hero_trend(a + "temperature"), offline],
                picture=device_icon(air1_parts("#fb8c00", num(a + "co2")), "#fb8c00")),
           value_grid([vtile("CO₂", a + "co2"), vtile("Luftfeuchtigkeit", a + "humidity"),
                       vtile("Luftdruck (absolut)", a + "pressure")])]
    pollutants = [value_grid([vtile("Feinstaub PM2,5", a + "pm2_5"), vtile("Feinstaub PM10", a + "pm10"),
                              vtile("Partikelgrößen", a + "pm1"), vtile("US-AQI", a + "aqi"),
                              vtile("VOC-Index", a + "voc_index"), vtile("NOx-Index", a + "nox_index")])]
    panel = lambda name, item, color, unit: (name, [line(name, item, color)],
                                             span_axis(unit) if unit in LEAST_SPAN else value_axis(unit, scale=True))
    room = stacked_chart([panel("CO₂", a + "co2", "#90a4ae", "ppm"),
                          panel("Temperatur", a + "temperature", "#fb8c00", "°C"),
                          panel("Luftfeuchtigkeit", a + "humidity", "#29b6f6", "%")], 420)
    dust = stacked_chart([((("PM2,5", "#8d6e63"), ("PM10", "#bcaaa4")),
                           [line("PM2,5", a + "pm2_5", "#8d6e63"), line("PM10", a + "pm10", "#bcaaa4")],
                           value_axis(UG_M3, min=0)),
                          ("VOC-Index", [line("VOC-Index", a + "voc_index", "#9575cd")],
                           value_axis("Index", scale=True)),
                          ("NOx-Index", [line("NOx-Index", a + "nox_index", "#ba68c8")], value_axis("Index", min=0))],
                         420)
    device = value_grid([vtile("Zuletzt gemeldet", a + "last_seen"), vtile("WLAN-Signal", a + "rssi"),
                         vtile("Laufzeit", a + "uptime"), vtile("Chiptemperatur", a + "esp_temperature"),
                         vtile("Firmware", a + "firmware_version"), vtile("IP-Adresse", a + "ip_address")])
    # three of the device's settings (user, 2026-11-10): the SEN55's fan in intervals or all the time, what the LED
    # shows and how bright; each control sends its command over MQTT and shows the state the device answers with
    led = a + "led_source"
    settings = controls_box(
        switch_row("Lüfter-Intervall", "material:air", a + "fan_interval", "#fb8c00", off_text="Dauerbetrieb"),
        section("material:lightbulb", "LED-Anzeige", "#fb8c00",
                [state_bar(led, [("Off", "Aus"), ("CO2", "CO₂"), ("NowCast AQI", "US-AQI"), ("VOC Index", "VOC")],
                           "#fb8c00", by_text=True)], row=True),
        pill_slider(a + "led_brightness", "#fb8c00", 5, 100, 5, "LED-Helligkeit",
                    f"Math.round({num(a + 'led_brightness')}) + ' %'",
                    f"items.{led}.state === 'Off' ? 'LED aus' : 'zeigt ' + {disp(led)}",
                    [(5, "5 %"), (50, "50 %"), (100, "100 %")], "%", icon="material:brightness_6", row=True),
        # the CO2 sensor's calibration to the local outdoor air (user, 2026-11-11): its target, then the button with
        # the device's last outcome; the device itself refuses unless its last three minutes are steady and near the
        # target, and the button asks first, as the A/C's restart does
        pill_slider(a + "co2_calibration_target", "#fb8c00", 400, 500, 5, "CO₂-Kalibrierziel",
                    f"Math.round({num(a + 'co2_calibration_target')}) + ' ppm'", "'Außenluft am Standort'",
                    [(400, "400"), (440, "440"), (500, "500")], "ppm", icon="material:tune", row=True),
        div([div([comp("oh-icon", {"icon": "material:co2", "width": 15, "height": 15})],
                 **{"width": "26px", "height": "26px", "flex": "0 0 auto", "border-radius": "50%",
                    "background": "color-mix(in srgb, #fb8c00 20%, transparent)", "display": "flex",
                    "align-items": "center", "justify-content": "center"}),
             div([label("CO₂ kalibrieren", **{"font-size": "13px", "line-height": "16px"}),
                  label(f"=['NULL', 'UNDEF'].includes(items.{a}co2_calibration.state) ? "
                        f"'Am offenen Fenster, nach 3 Minuten stabiler Werte' : "
                        f"'Zuletzt: ' + (items.{a}co2_calibration.displayState || items.{a}co2_calibration.state)",
                        **{"font-size": "11px", "opacity": "0.7", "line-height": "14px", "white-space": "normal"})],
                 **{"flex": "1", "min-width": "0", "display": "flex", "flex-direction": "column"}),
             comp("oh-button", {"text": "Kalibrieren", "action": "command", "actionItem": a + "co2_calibrate",
                                "actionCommand": "PRESS",
                                "actionConfirmation": "Steht der AIR-1 seit mindestens 3 Minuten am offenen Fenster? "
                                                      "Sein CO₂-Sensor wird dann auf den Zielwert kalibriert.",
                                "actionFeedback": "Kalibrierung gesendet", "outline": True, "small": True})],
            **{"display": "flex", "align-items": "center", "gap": "8px", "padding": "8px 2px 4px"}), top=8)
    return [two(card("Raumluft", air), card("Schadstoffe", pollutants)),
            two(card("Raumluft heute", [room]), card("Schadstoffe heute", [dust])),
            two(card("Gerät", [device]), card("Einstellungen", [settings]))]


def tado_blocks():
    """Tado's page, under the Apollo AIR-1's in the sidebar (user, 2026-11-11): its zone's room climate in the upper
    floor, the temperature at the head with the device drawn, its LED matrix showing it, the humidity beside; their
    course today beside it, temperature over humidity."""
    t, h = "tado_temperature", "tado_humidity"
    now = [hero("material:thermostat", "#fb8c00", "Temperatur", f"={disp(t)}", [hero_trend(t)],
                picture=device_icon(tado_parts("#fb8c00", num(t)), "#fb8c00")),
           value_grid([vtile("Luftfeuchtigkeit", h)])]
    room = stacked_chart([("Temperatur", [line("Temperatur", t, "#fb8c00")], span_axis("°C")),
                          ("Luftfeuchtigkeit", [line("Luftfeuchtigkeit", h, "#29b6f6")], span_axis("%"))], 420)
    return [two(card("Raumklima", now), card("Raumklima heute", [room]))]


def water_meter_blocks():
    now = [hero("material:water", "#1e88e5", "Verbrauch heute", f"={disp('water_meter_value_day')}",
                # a classic dial water meter with the reading on its counter, its pointer turning while water flows
                picture=device_icon(water_meter_parts("#1e88e5", num("water_meter_rate"), num("water_meter_value")),
                                    "#1e88e5", f"{num('water_meter_rate')} > 0")),
           value_grid([vtile("Zählerstand", "water_meter_value"), vtile("Durchfluss", "water_meter_rate"),
                      vtile("Status", "water_meter_status"), vtile("Zeitstempel", "water_meter_timestamp"),
                      text_tile("Fehler", "water_meter_error")])]
    image = comp("oh-image-card", {"action": "url", "actionUrl": "http://water-meter.domotics.lan", "lazy": True,
                                   "lazyFadeIn": True, "refreshInterval": 10000.0, "url": "/water-meter/img_tmp/alg_roi.jpg",
                                   "noShadow": True, "noBorder": True})
    rate = water_rate_chart()
    return [two(card("Jetzt", now), card("Zählerbild", [image])),
            two(card("Durchfluss heute", [rate]), card("Verbrauch pro Tag", [month_bars("Verbrauch", "water_meter_value_day", "#1e88e5", "l", 1000)]))]


def living_room_blocks():
    vu = [hero("material:tv", "#ec407a", "Vu+ Uno 4k", f"={disp('vuuno4k_channel')}",
               [chip(f"=items.vuuno4k_power.state === 'ON' ? 'An' : 'Aus'",
                     f"=items.vuuno4k_power.state === 'ON' ? '#ec407a' : '#9e9e9e'")],
               # the media as they stand, the receiver's display lit while it is on, the TV's screen while the TV is
               picture=device_icon(media_node(0, 0, None, tv_on=f"{num('living_room_entertainment_power')} > "
                                                                 f"{STANDBY_ABOVE['living_room_entertainment']}",
                                              receiver_on="items.vuuno4k_power.state === 'ON'"),
                                   "#ec407a", "items.vuuno4k_power.state === 'ON'")),
          controls_box(power_pill("vuuno4k_power", "#ec407a", "'An'")),  # the same on/off pill as the plugs'
          value_grid([vtile("Sender", "vuuno4k_channel"), text_tile("Titel", "vuuno4k_title"),
                     text_tile("Beschreibung", "vuuno4k_description")])]
    blocks = plug_cards("living_room_entertainment", "material:tv", "#ec407a", kind="media")
    return [one(card("Receiver", vu)), *blocks]


def epex_spot_blocks():
    now = [hero("material:euro", "#fb8c00", "Gesamtpreis brutto", f"={disp(PRICE)}", value_color=price_color,
                picture=device_icon(price_coin(price_color), "#fb8c00")),
           value_grid([vtile("Gesamt netto", "epex_spot_awattar_total_net"),
                      vtile("Markt brutto", "epex_spot_awattar_market_gross"),
                      vtile("Markt netto", "epex_spot_awattar"),
                      vtile("Günstigste Stunde", "epex_spot_awattar_cheapest_hour"),
                      vtile("Günstigster Preis", "epex_spot_awattar_cheapest"),
                      vtile("Teuerste Stunde", "epex_spot_awattar_priciest_hour"),
                      vtile("Teuerster Preis", "epex_spot_awattar_priciest"),
                      vtile("EEG jetzt", "energy_community_level"),
                      vtile("EEG-Überschuss", "energy_community_window_end")])]

    def price(name, gross, net, color, now=False):
        """A price, gross, its net riding along invisibly on the same hours, so the tooltip lists both; with now a
        dashed line at the present."""
        mark = {"markLine": {"symbol": ["none", "none"], "silent": True, "label": {"show": False},
                             "lineStyle": {"color": "#888", "type": "dashed"},
                             "data": [{"xAxis": "=dayjs().valueOf()"}]}} if now else {}
        # the area a silent series of its own under the EEG bars, the lines above them (z), so the bars keep their
        # colour and the lines stay readable (2026-10-16)
        return [time_series(f"{name} brutto", gross, step="end", symbol="none", lineStyle={"opacity": 0},
                            itemStyle={"color": color}, areaStyle={"opacity": 0.12}, silent=True,
                            tooltip={"show": False}, z=1),
                time_series(f"{name} brutto", gross, step="end", symbol="none", lineStyle={"width": 2.5, "color": color},
                            itemStyle={"color": color}, z=3, **mark),
                time_series(f"{name} netto", net, step="end", symbol="none", lineStyle={"opacity": 0},
                            itemStyle={"color": color}, z=3)]
    # the EEG's balance per quarter hour as bars on an axis of their own on the right, teal for a surplus, grey for
    # a deficit, under the price lines: when the community has power to spare beside what it costs (2026-10-16)
    community = ec_bars("EEG Bilanz", 1)
    # both prices overlapping in one grid again (user, 2026-10-05); the EEG only as 'EEG' in the legend, which otherwise runs
    # under the period buttons on a phone (the card title and the tooltip name the balance)
    prices = stacked_chart([((("Gesamtpreis", "#e53935"), ("Marktpreis", "#fb8c00"), ("EEG", EC_COLOR)),
                             [community,
                              *price("Gesamt", PRICE, "epex_spot_awattar_total_net", "#e53935", now=True),
                              *price("Markt", "epex_spot_awattar_market_gross", "epex_spot_awattar", "#fb8c00")],
                             [value_axis("ct/kWh", axisLabel=CT_LABELS), value_axis("W")])], 400, period="2D",
                           future="0.75")
    # as high as Jetzt beside it, at least 300 px (user, 2026-10-05: 400 px left Jetzt with 100 px of empty card)
    return [two(card("Jetzt", now),
                card("Preise und EEG-Bilanz, 12 h zurück, 36 h voraus", [fill_stacked(prices, "300px")], fill=True))]


GRID_SIGN = f"={num(GRID)} < 0 ? '#43a047' : '#e53935'"
SMARTPI_SIGN = f"={num('smartpi_ptot')} < 0 ? '#43a047' : '#e53935'"
def below_controls(builder):
    def build():
        VT_SEEN.clear()  # a value's forms by occurrence count per page
        return plots_below_controls(builder())
    return build


# the label, icon and sidebar order of a page the generator adds, until the UI changes them
NEW_PAGES = {"weather": {"label": "Wetter", "icon": "material:wb_sunny", "order": "1"},
             # under Netatmo (3), the pages below it moved down by one when it came (user, 2026-11-10)
             "apollo_air_1": {"label": "Apollo AIR-1", "icon": "material:co2", "order": "4"},
             # under Apollo AIR-1 (4), the pages below it moved down by one when it came (user, 2026-11-11)
             "tado": {"label": "Tado", "icon": "material:thermostat", "order": "5"}}
DEVICE_PAGES = {
    # uid: builder of the blocks; label, icon and sidebar order stay those of the existing page
    "weather": weather_blocks,
    "netatmo": netatmo_blocks,
    "apollo_air_1": air1_blocks,
    "tado": tado_blocks,
    "smartpi": meter_blocks("smartpi_ptot", SMARTPI_SIGN,
                            [("Bezug heute", "smartpi_ecday", "#e53935"), ("Einspeisung heute", "smartpi_epday", "#43a047")],
                            [("Leistung", ["smartpi_p1", "smartpi_p2", "smartpi_p3"]),
                             ("Spannung", ["smartpi_v1", "smartpi_v2", "smartpi_v3"]),
                             ("Strom", ["smartpi_i1", "smartpi_i2", "smartpi_i3"]),
                             ("Frequenz", ["smartpi_f1", "smartpi_f2", "smartpi_f3"]),
                             ("cos φ", ["smartpi_cos1", "smartpi_cos2", "smartpi_cos3"])],
                            ["L1", "L2", "L3"], [("Strom N", "smartpi_i4")], "smartpi_ptot"),
    "power_meter": meter_blocks(GRID, GRID_SIGN,
                                [("Bezug heute", "huawei_inverter_power_meter_ec_day", "#e53935"),
                                 ("Einspeisung heute", "huawei_inverter_power_meter_ep_day", "#43a047")],
                                [("Wirkleistung", [f"huawei_inverter_power_meter_l{n}_active_power" for n in "123"]),
                                 ("Spannung", [f"huawei_inverter_power_meter_l{n}_voltage" for n in "123"]),
                                 ("Strom", [f"huawei_inverter_power_meter_l{n}_current" for n in "123"])],
                                ["L1", "L2", "L3"],
                                [("Blindleistung", "huawei_inverter_power_meter_reactive_power"),
                                 ("Leistungsfaktor", "huawei_inverter_power_meter_power_factor"),
                                 ("Frequenz", "huawei_inverter_power_meter_frequency")], GRID, peaks=True),
    "photovoltaics": photovoltaics_blocks,
    "energy_storage": energy_storage_blocks,
    "e_car": e_car_blocks,
    "air_conditioning": air_conditioning_blocks,
    "heatpump": heatpump_blocks,
    "ventilation": ventilation_blocks,
    "water_meter": water_meter_blocks,
    # working while switched on: idle it draws about 2 W, its boiler heats in bursts of 1.4 kW
    "coffee_machine": plug_page("coffee_machine", "material:coffee", "#8d6e63", kind="coffee-machine",
                                active="items.coffee_machine_switch.state === 'ON'"),
    "washing_machine_1": miele_page("washing_machine_1", "Waschmaschine 1", washer_front, "miele_washing_machine_wwg360",
                                    "washing_machine_1", [("Zieltemperatur", "target_temperature"),
                                                          ("Schleuderdrehzahl", "spinning_speed")],
                                    "material:local_laundry_service", "#42a5f5"),
    "washing_machine_2": plug_page("washing_machine_2", "material:local_laundry_service", "#42a5f5", kind="washer",
                                   progress=WM2_PROGRESS),
    "tumble_dryer": miele_page("tumble_dryer", "Wäschetrockner", dryer_front, "miele_tumble_dryer_twc560wp",
                               "tumble_dryer", [("Trocknungsziel", "drying_target")], "material:dry_cleaning", "#ffa726"),
    "refrigerator": plug_page("refrigerator", "material:kitchen", "#78909c", kind="refrigerator"),
    "dishwasher": miele_page("dishwasher", "Geschirrspüler", dishwasher_front, "miele_dishwasher_g7465",
                             "dishwasher", [], "material:flatware", "#26c6da"),
    "living_room_entertainment": living_room_blocks,
    "network": plug_page("network", "material:router", "#5c6bc0", kind="network-rack"),
    "office_1": plug_page("office_1", "material:computer", "#ab47bc", kind="office"),
    "office_2": plug_page("office_2", "material:computer", "#ab47bc", kind="office"),
    "terrace_light": plug_page("terrace_light", "material:light", "#fbc02d", kind="terrace-light"),
    "bicycle_batteries": plug_page("bicycle_batteries", "material:electric_bike", "#7cb342", kind="e-bike"),
    "epex_spot": epex_spot_blocks,
}
DEVICE_PAGES = {uid: below_controls(builder) for uid, builder in DEVICE_PAGES.items()}


# ---------------------------------------------------------------- the pages' order

# Every device page in one order under small headings (user, 2026-11-15, from the proposal pages of that day): what
# is now, with the controls at the left; today; the course over days; the technical cards last. A page's builder
# makes its cards as before and ORDER[uid] places them. Cards side by side end level: the shorter one's content
# grows, or cards are stacked beside the one that is as high as they are together.


class PageCards:
    """The cards of a built page by their title, a card widget by its uid; a second of a name as (name, 1)."""

    def __init__(self, blocks):
        self.found, self.used = [], set()

        def walk(node):
            if isinstance(node, dict):
                if self.name(node):
                    self.found.append(node)
                    return
                for v in node.get("slots", {}).values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(blocks)

    @staticmethod
    def name(node):
        kind = node.get("component", "")
        if kind == "oh-card":
            return node["config"].get("title", "?")
        return kind[len("widget:"):] if kind.startswith("widget:") and kind.endswith("-card") else None

    def __getitem__(self, key):
        name, nth = key if isinstance(key, tuple) else (key, 0)
        hits = [i for i, c in enumerate(self.found) if self.name(c) == name]
        assert len(hits) > nth, (name, nth, [self.name(c) for c in self.found])
        self.used.add(hits[nth])
        node = copy.deepcopy(self.found[hits[nth]])
        if node["component"] == "oh-card":  # as a card of its own, not as it stood in a stack
            node["config"].setdefault("style", {})["height"] = "calc(100% - 2 * var(--f7-card-margin-vertical))"
            node["config"]["style"].pop("flex", None)
        return node

    def unused(self):
        return [self.name(c) for i, c in enumerate(self.found) if i not in self.used]


def renamed(node, title):
    node["config"]["title"] = title
    return node


def filled(node, part=-1):
    """A card whose content takes the height its row gives it: its part (the last by default) grows."""
    if node["component"] != "oh-card":
        return node
    node["config"]["style"].update({"display": "flex", "flex-direction": "column"})
    node["config"]["contentStyle"] = {"flex": "1 1 auto", "display": "flex", "flex-direction": "column",
                                      **node["config"].get("contentStyle", {})}
    node["slots"]["content"][part].setdefault("config", {}).setdefault("style", {})["flex"] = "1 1 auto"
    return node


def split_card(node, titled):
    """A card's content as cards of their own: titled = (title, index of the part) each."""
    return [card(title, [copy.deepcopy(node["slots"]["content"][i])]) for title, i in titled]


def heading(title):
    """A small heading over a group of rows."""
    return row(full(label(title, **{"display": "block", "font-size": "12px", "font-weight": "700",
                                    "letter-spacing": "0.09em", "text-transform": "uppercase", "opacity": "0.55",
                                    "margin": "14px calc(var(--f7-card-margin-horizontal) + 6px) -4px"})))


def abreast(a, b):
    return row(col([a]), col([b]))


def across(a):
    return row(full(a))


def share_card(prefix, color):
    """What a metered device takes of the house, now (power) and today (energy), each as a ring with its values;
    from the items the pages show already."""
    home_w, home_kwh = num(HOME), num("home_ec_day")
    w, kwh = num(f"{prefix}_power"), num(f"{prefix}_energy_today")

    def tile(name, part, whole, text):
        pct = f"({whole} > 0 ? 100 * {part} / {whole} : 0)"
        return div([ring_svg(pct, color),
                    div([label(name, **VT_TITLE),
                         label(f"=Math.round({vt_clamp(pct)}) + ' %'", **{"font-size": "20px", "font-weight": "700",
                                                                        "line-height": "1.3"}),
                         label(f"={text}", **{**VT_SUB, "white-space": "normal"})], **{"min-width": "0"})],
                   **{"display": "flex", "align-items": "center", "gap": "12px", "padding": "10px 12px",
                      "border-radius": "12px", "background": TILE_BG, "min-width": "0"})
    now = tile("jetzt", w, home_w, f"{power_fmt(w)} + ' von ' + {power_fmt(home_w)}")
    today = tile("heute", kwh, home_kwh, f"{fixed(kwh, 1)} + ' von ' + {fixed(home_kwh, 1)} + ' kWh'")
    grid = div([now, today], **{"display": "grid", "gap": "8px", "padding": "0 16px 16px",
                                "grid-template-columns": "repeat(2, minmax(0, 1fr))", "flex": "1 1 auto"})
    return filled(card("Anteil am Hausverbrauch", [grid]))


def plug_of(cards):
    """The prefix and the colour of the page's plug card."""
    cfg = next(c for c in cards.found if c["component"] == "widget:plug-card")["config"]
    return cfg["prefix"], cfg["color"]


def plug_rows(cards):
    """The cards every metered device has: now beside today's power, then the days over the device's share of the
    house beside the meter's electrical values."""
    return [abreast(cards["plug-card"], widget_stack(cards["plug-power-card"], grow=1)),
            abreast(widget_stack(cards["plug-energy-days-card"], share_card(*plug_of(cards)), grow=2),
                    cards["plug-electric-card"])]


def order_plug(c):
    now, course = plug_rows(c)
    return [heading("Jetzt und heute"), now, heading("Verlauf und Technik"), course]


def order_miele(c):
    # Jetzt over the share of the house ends level with the programme; the plug last, as with the ventilation
    return [heading("Jetzt"),
            abreast(widget_stack(c["Jetzt"], share_card(*plug_of(c)), grow=2), filled(c["Programm"])),
            heading("Strom heute und pro Tag"), abreast(c["plug-power-card"], c["plug-energy-days-card"]),
            heading("Technik"), abreast(c["plug-card"], c["plug-electric-card"])]


def order_living_room(c):
    now, course = plug_rows(c)
    return [heading("Jetzt"), across(c["Receiver"]), heading("Strom heute"), now,
            heading("Verlauf und Technik"), course]


def order_weather(c):
    # the weather now as the overview's bar on top; the warnings only while there are any
    return [heading("Jetzt"), across(widget_ref("weather-card", **overview_widget_props()["weather-card"])),
            wx_warnings_row(c["Warnungen"]), heading("Vorhersage"),
            abreast(c["Vorhersage"], widget_stack(c["Meteoblue · 5 Tage"], c["Weitere Quellen"], grow=1))]


def order_epex_spot(c):
    return [heading("Jetzt und heute"), abreast(c["Jetzt"], c["Preise und EEG-Bilanz, 12 h zurück, 36 h voraus"])]


def order_netatmo(c):
    return [heading("Jetzt"), abreast(c["Wetterstation"], filled(c["Außenmodul"])),
            heading("Heute"), abreast(c["Temperaturen heute"], c["Raumluft heute"]),
            heading("Technik"), abreast(renamed(c["Wetterstation Details"], "Gerät · Wetterstation"),
                                        filled(renamed(c["Außenmodul Details"], "Gerät · Außenmodul")))]


def order_air1(c):
    return [heading("Jetzt"), abreast(filled(c["Raumluft"]), c["Schadstoffe"]),
            heading("Heute"), abreast(c["Raumluft heute"], c["Schadstoffe heute"]),
            heading("Technik"), abreast(filled(c["Gerät"]), c["Einstellungen"])]


def order_tado(c):
    return [heading("Jetzt und heute"), abreast(filled(renamed(c["Raumklima"], "Jetzt")), c["Raumklima heute"])]


def order_smartpi(c):
    return [heading("Jetzt und heute"), abreast(c["Jetzt"], c["Leistung heute"]),
            heading("Technik"), across(c["Phasen"])]


def order_power_meter(c):
    return [heading("Jetzt und heute"), abreast(c["Jetzt"], c["Leistung heute"]),
            heading("Verlauf"), across(c["Spitzen-Viertelstunden"]), heading("Technik"), across(c["Phasen"])]


def order_photovoltaics(c):
    return [heading("Jetzt"),
            abreast(c["Jetzt"], widget_stack(c["Strings (DC)"], c["Netz (AC)"], c["Ertrag pro Tag"], grow=3)),
            heading("Heute"), abreast(c["Leistung heute"], filled(c["Module heute"])),
            across(c["Himmelsrichtungen heute"]),
            heading("Verlauf"), across(c["PV-Eigenverbrauch pro Tag"]),
            heading("Technik"), abreast(filled(c["Wechselrichter"]), c["Module"])]


def order_energy_storage(c):
    return [heading("Jetzt"), abreast(filled(c["Jetzt"]), c["Steuerung"]),
            heading("Heute und Technik"),
            abreast(widget_stack(c["Leistung heute"], renamed(c["Speicher"], "Zähler"), grow=1), c["Einheit 1"])]


def order_e_car(c):
    return [heading("Jetzt"), abreast(widget_stack(c["Klimatisierung"], c["Laden"]), c["Škoda Enyaq"]),
            heading("Verlauf"), across(c["Ladestand"]),
            heading("Laden zu Hause"),
            abreast(widget_stack(c["plug-card"], share_card(*plug_of(c)), grow=2),
                    widget_stack(c["plug-power-card"], c["plug-energy-days-card"], grow=1)),
            heading("Technik"), abreast(c["plug-electric-card"], filled(c["Diagnose"]))]


def order_air_conditioning(c):
    return [heading("Jetzt"), abreast(c["Steuerung"], filled(c["Jetzt"])),
            heading("Heute"),
            abreast(c["Betrieb heute"], widget_stack(c["plug-power-card"], c["plug-energy-days-card"], grow=1)),
            heading("Technik"),
            abreast(widget_stack(c["plug-card"], share_card(*plug_of(c)), grow=2), c["plug-electric-card"])]


def order_heatpump(c):
    # the diagnosis as three cards: its values beside the modes, the refrigerant's day across
    diagnosis, modes, refrigerant = split_card(c["Diagnose"], [("Diagnose", 0), ("Modi", 2),
                                                               ("Kältemittel heute", 4)])
    return [heading("Jetzt"), abreast(widget_stack(c["Steuerung"], c["Heute"], grow=2), filled(c["Jetzt"])),
            heading("Heute"), abreast(c["Heizbetrieb heute"], c["Temperaturen heute"]),
            heading("Verlauf"), abreast(c["Wärmepumpe pro Tag"], c["COP nach Zweck pro Tag"]),
            across(c["Ø Leistung pro Tag"]),
            heading("Technik"), abreast(filled(diagnosis), filled(modes)), across(refrigerant),
            abreast(widget_stack(c["plug-card"], share_card(*plug_of(c)), grow=2), c["plug-electric-card"])]


def order_ventilation(c):
    return [heading("Jetzt"),
            abreast(widget_stack(c["Steuerung"], share_card(*plug_of(c)), grow=2), c["Jetzt"]),
            heading("Heute"), across(c["Lüftung heute"]),
            abreast(c["plug-power-card"], c["plug-energy-days-card"]),
            heading("Technik"), abreast(c["plug-card"], c["plug-electric-card"])]


def order_water_meter(c):
    return [heading("Jetzt"), abreast(c["Jetzt"], c["Zählerbild"]),
            heading("Heute und Verlauf"), abreast(c["Durchfluss heute"], c["Verbrauch pro Tag"])]


ORDER = {"weather": order_weather, "epex_spot": order_epex_spot, "netatmo": order_netatmo,
         "apollo_air_1": order_air1, "tado": order_tado, "smartpi": order_smartpi, "power_meter": order_power_meter,
         "photovoltaics": order_photovoltaics, "energy_storage": order_energy_storage, "e_car": order_e_car,
         "air_conditioning": order_air_conditioning, "heatpump": order_heatpump, "ventilation": order_ventilation,
         "water_meter": order_water_meter, "washing_machine_1": order_miele, "tumble_dryer": order_miele,
         "dishwasher": order_miele, "living_room_entertainment": order_living_room}


def in_order(uid, build):
    def rows():
        cards = PageCards(build())
        placed = ORDER.get(uid, order_plug)(cards)
        assert not cards.unused(), (uid, cards.unused())  # a card nobody placed
        return [block(*placed)]
    return rows


DEVICE_PAGES = {uid: in_order(uid, build) for uid, build in DEVICE_PAGES.items()}



def tile_history_track():
    """What the rule tile_history has to keep (applied/tile_history.py): the items whose history the tiles of the
    device pages, the energy flow's popups and the plug widgets read, built as the pages and widgets are."""
    TRACK.clear()
    for build in DEVICE_PAGES.values():
        build()
    for _, build in FLOW_POPUPS.values():
        build()
    widgets()
    return {k: v for k, v in sorted(TRACK.items()) if not k.startswith(PLUG_PLACEHOLDERS["prefix"])}


# ---------------------------------------------------------------- German texts of the generated pages

GEN_DE = {
    # page and card titles
    "Overview": "Übersicht", "Controls": "Steuerung", "Energy Flow": "Energiefluss", "Appliances": "Haushaltsgeräte",
    "Switches": "Schalter",
    "Heating & Hot Water": "Heizung & Warmwasser", "Electricity Price": "Strompreis", "Heatpump": "Wärmepumpe", "Energy per Day": "Energie pro Tag",
    "PV Production per Day": "PV-Ertrag pro Tag", "Temperatures": "Temperaturen", "Now": "Jetzt", "Today": "Heute",
    "Power": "Leistung", "Home": "Haus", "Washing Machine 1": "Waschmaschine 1", "Washing Machine 2": "Waschmaschine 2",
    "Tumble Dryer": "Wäschetrockner", "Dishwasher": "Geschirrspüler",
    # energy flow and heat pump drawing
    "Self-consumption": "Eigenverbrauch", "Self-sufficiency": "Autarkie", "today": "heute", "Defrosting": "Abtauen",
    "Upper Floor": "Obergeschoss", "Ground Floor": "Erdgeschoss", "Radiators": "Heizkörper", "Basement": "Keller",
    # heat pump panel and controls
    "Electrical": "Elektrisch", "Heat": "Wärme", "COP": "COP", "COP Space": "COP Heizung", "COP DHW": "COP Warmwasser",
    "COP Total": "COP gesamt", "Electricity": "Strom", "Electricity Today": "Strom heute", "Heat Today": "Wärme heute", "Heizung": "Heizung", "Warmwasser": "Warmwasser",
    "Standby": "Standby", "Smart Grid": "Smart Grid", "Ventilation": "Lüftung", "Fan": "Lüfter", "Mode": "Modus",
    "Timer": "Timer", "Auto": "Auto",
    # price
    "per kWh all-in": "pro kWh gesamt", "EUR/kWh": "EUR/kWh", "All-in price": "Gesamtpreis",
    "Community balance": "EEG Bilanz", "kW": "kW",
    "Total Net": "Gesamt netto", "Market Gross": "Markt brutto", "Market Net": "Markt netto",
    # consumption, daily energy, calendar, temperatures
    "Consumers": "Verbraucher", "From PV": "Aus PV", "From Battery": "Aus dem Akku", "From Grid": "Aus dem Netz", "PV Production": "PV-Ertrag",
    "Average per Day": "Ø pro Tag", "kWh": "kWh",
    "Peak Quarter-Hour per Day": "Spitzen-Viertelstunde pro Tag", "Daily Peak": "Tagesspitze",
    "Monthly Peak": "Monatsspitze", "Average Daily Peak": "Ø Tagesspitze",
    "Tag": "Tag", "Indoor": "Innen", "Outdoor": "Außen",
    "Heatpump sensor": "Fühler der Wärmepumpe", "°C": "°C", "W": "W",
    # energy flow popups and the controls
    "Total": "Gesamt", "Consumption": "Verbrauch", "Climate Control": "Heizung",
    "DHW Management": "Warmwasser-Automatik", "DHW Setpoint": "Warmwasser Soll",
    "Leaving Water Offset": "Vorlauf-Offset", "Eco": "Eco", "Quiet": "Leise", "Comfort": "Komfort",
    "Streamer": "Streamer", "Swing Horizontal": "Schwenken horizontal", "Swing Vertical": "Schwenken vertikal",
    "Swing H": "Schwenken H", "Swing V": "Schwenken V", "Status": "Status",
}

# classic icons in the generated pages become material ones
ICONS = {
    "oh:heating": "material:heat_pump", "oh:snow": "material:ac_unit", "oh:fan": "material:air",
    "oh:water": "material:shower", "oh:settings": "material:tune", "oh:temperature_hot": "material:device_thermostat",
    "oh:temperature": "material:device_thermostat", "oh:climate": "material:tune", "oh:time": "material:timer",
    "oh:fire": "material:whatshot", "oh:energy": "material:eco", "oh:soundvolume_mute": "material:volume_off",
    "oh:sofa": "material:weekend", "oh:flow": "material:air", "oh:movecontrol": "material:swap_vert",
    "oh:oil": "material:coffee", "oh:lowbattery": "material:electric_bike", "oh:office": "material:computer",
    "oh:light": "material:light", "oh:switch": "material:toggle_on",
}


def germanize(node, missing):
    """Translate plain texts and classic icons in a component tree in place; collect texts without translation."""
    if isinstance(node, list):
        for x in node:
            germanize(x, missing)
        return
    if not isinstance(node, dict):
        return
    cfg = node.get("config", {})
    for key in ("text", "title", "label", "name", "content"):
        val = cfg.get(key)
        if isinstance(val, str) and val and not val.startswith("=") and any(c.isalpha() for c in val):
            if val in GEN_DE:
                cfg[key] = GEN_DE[val]
            elif val not in GEN_DE.values() and val.isascii():
                missing.add(val)
    if isinstance(cfg.get("icon"), str) and cfg["icon"] in ICONS:
        cfg["icon"] = ICONS[cfg["icon"]]
    for key in ("xAxis", "yAxis"):
        pass
    for slot in node.get("slots", {}).values():
        germanize(slot, missing)


MISSING_DE = set()


# ---------------------------------------------------------------- page


def timestamp(now):
    hour = now.hour % 12 or 12
    return f"{now:%b} {now.day}, {now.year}, {hour}:{now:%M:%S} {'AM' if now.hour < 12 else 'PM'}"


# A chart's period menu is hidden by opacity alone and stays in the layout: under a chart low on a page it
# stretches the page, or a popup, by its full length. Out of the layout while closed, it opens as before. Its buttons
# stand 6 to 42 px from the chart's top instead of Framework7's 16 to 52 px, clear of the axis names below them;
# Framework7 sets the padding class's padding as important.
PERIOD_MENU = "\n".join([".menu-item-dropdown:not(.menu-item-dropdown-opened) .menu-dropdown { display: none; }",
                         ".oh-chart-container > .menu.padding { padding-top: 6px !important; }"])


def one_block(blocks):
    """The rows of all blocks in one block: the cards keep a card's gap of 20 px between them, not a block's 36."""
    assert all(b["component"] == "oh-block" and not b["config"] for b in blocks), "a block with a config of its own"
    return [block(*[c for b in blocks for c in b["slots"]["default"]])]


# A device page opened as a popup (from the overview's controls, energy flow, appliances, heat pump drawing or
# weather bar), and the energy flow's own popups, take nearly the whole window instead of Framework7's 630 × 630 px,
# so their two columns keep their width. MainUI puts a popup page's config.style on the popup's page element; the mark
# there tells such a popup from the item popups opened over it. ":root" keeps the rule unscoped, it holds while the page is shown; a
# phone shows every popup full screen anyway.
WIDE_POPUP_MARK = {"--page-popup": "wide"}
WIDE_POPUP = (':root .popup:has(> .oh-popup[style*="--page-popup"]) { --f7-popup-tablet-width: min(1240px, '
              'calc(100vw - 64px)); --f7-popup-tablet-height: calc(100vh - 64px); }')


def layout_page(uid, config, blocks, now):
    blocks = tooltips_designed(own_time_axes(one_block(blocks)))
    germanize(blocks, MISSING_DE)
    if config.get("label") in GEN_DE:
        config = {**config, "label": GEN_DE[config["label"]]}
    config = {**config, "stylesheet": "\n".join(filter(None, [ANIM_PLACEHOLDER, config.get("stylesheet"), CARD_STYLE,
                                                              PHONE_EDGES, PERIOD_MENU]))}
    return {
        "class": "org.openhab.core.ui.components.RootUIComponent",
        "value": {"uid": uid, "tags": [], "props": {"parameters": [], "parameterGroups": []},
                  "timestamp": timestamp(now), "component": "oh-layout-page", "config": config,
                  "slots": {"canvas": [], "default": blocks}},
    }


def full(card_):
    return col([card_], medium="100", large="100", xlarge="100")


# MainUI hides the scrollbar on its home page (.page-home .page-content::-webkit-scrollbar { width: 0 }); the
# standard properties override that in Chrome and Firefox, the thumb rule in Safari. ":root" keeps the rules
# unscoped, they apply while the overview is shown.
SCROLLBAR = """:root .page-home .page-content { scrollbar-width: thin; scrollbar-color: rgba(127, 127, 127, 0.5) transparent; }
:root .page-home .page-content::-webkit-scrollbar { width: 8px; }
:root .page-home .page-content::-webkit-scrollbar-thumb { background: rgba(127, 127, 127, 0.5); border-radius: 4px; }"""
# On phones the cards of every generated page come closer to the screen edges, 10 px instead of 26 (block
# padding plus card margin), and hold less padding themselves: Framework7's 16 px comes on top of the 16 px of
# the tiles and grids inside, so it shrinks to 4 px at the sides and the title lines up with the content.
# Scoped to the page, so the rules win over Framework7's; the card content also carries Framework7's
# utility class "padding", whose 16 px are !important.
PHONE_EDGES = """@media (max-width: 599px) { .block { padding-left: 4px; padding-right: 4px; }
  .card { margin-left: 6px; margin-right: 6px; }
  .card-content-padding { padding: 12px 4px !important; }
  .card-header { padding-left: 20px; padding-right: 20px; } }"""


def overview_cards():
    """The overview's cards; each is a widget of its own."""
    return {
        "weather-card": weather_card(),
        "energy-flow-card": card("Energy Flow", energy_flow(), fill=True),
        "switches-card": card("Switches", [div([switch_tiles()], **{"padding": "12px 16px 16px"})]),
        "appliances-card": card("Appliances", appliance_strip()),
        "heating-card": card("Heating & Hot Water", heating(), fill=True),
        "electricity-price-card": card("Electricity Price", [price_card()], fill=True),
        "heatpump-card": card("Heatpump", heatpump_content(), fill=True),
        "consumption-card": card("='Verbrauch heute · ' + " + disp("home_ec_day"), consumption_content()),
        "energy-days-card": card("Energy per Day", [fill_chart(energy_days, "340px")], fill=True),
        "pv-days-card": card("PV Production per Day", [pv_days()]),
        "peak-days-card": card("Peak Quarter-Hour per Day", [peak_days()]),
        "temperatures-card": card("Temperatures", temps_content()),
    }


def widget_stack(*cards, grow=None):
    """Card widgets one above the other in a column, as stack() does with cards: MainUI renders a widget without a
    wrapper, so the column's stylesheet sets the heights: all at their own, one taking what the row leaves, the
    last or the grow-th (from 1)."""
    column = div(list(cards), **{"display": "flex", "flex-direction": "column", "height": "100%"})
    which = f":nth-child({grow})" if grow else ":last-child"
    column["config"]["stylesheet"] = (":host > .card { height: auto !important; flex: 0 0 auto; }\n"
                                      f":host > .card{which} {{ flex: 1 1 auto; }}")
    return column


# below 1390 px window width the overview's cards stand in one column (user, 2026-10-05): two columns there are
# too narrow for the heat pump drawing and the consumers, and one card had to stretch to even the columns out
ONE_COLUMN = ("@media (max-width: 1389px) { .row > .oh-col { --f7-cols-per-row: 1 !important; "
              "width: 100% !important; } }")


def page(now):
    props = overview_widget_props()
    w = lambda uid: widget_ref(uid, **props[uid])  # every item a widget reads comes in as a prop
    return layout_page(PAGE_UID, {"label": "Overview", "stylesheet": SCROLLBAR + "\n" + ONE_COLUMN}, [
        # the weather bar over the energy flow over the switches beside the appliances over the heat pump (on a phone
        # the weather stays on top), the flow taking the height the row leaves; heating and hot water beside today's
        # consumption over the energy per day, which fills the column down to the row's height (user, 2026-12-02: the
        # heat pump and heating and hot water swapped); the price beside the temperatures, on one line (user,
        # 2026-10-05: back from two stacked columns); the PV calendar across the bottom, the grid's daily peak in the
        # same views under it (user, 2026-11-02). The consumers stay in two columns from 1390 px on and the page is
        # one column below
        block(row(col([widget_stack(w("weather-card"), w("energy-flow-card"), w("switches-card"), grow=2)]),
                  col([widget_stack(w("appliances-card"), w("heatpump-card"))])),
              row(col([w("heating-card")]), col([widget_stack(w("consumption-card"), w("energy-days-card"))])),
              row(col([w("electricity-price-card")]), col([w("temperatures-card")])),
              row(full(w("pv-days-card"))),
              row(full(w("peak-days-card")))),
    ], now)


# ---------------------------------------------------------------- 11. widgets

# The plug widgets are built by the same card builders from placeholders, then every placeholder becomes an
# expression on the widget's props; the colour's rgba shades are worked out from props.color in the widget.
PLUG_PLACEHOLDERS = {"prefix": "zzpfx", "icon": "zzicon", "color": "#010203", "title": "zztitle", "note": "zznote",
                     "switch": "zzswitch", "item": "zzitem", "history": "zzhist",
                     # the item popup's second item, for a tile of two values
                     "item2": "zzsecond", "name": "zzname1", "name2": "zzname2", "color2": "#040506",
                     # its third and fourth, for a tile of three phases and the neutral conductor
                     "item3": "zzthird", "name3": "zzname3", "color3": "#070809",
                     "item4": "zzfourth", "name4": "zzname4", "color4": "#0a0b0c"}
SWITCH_JS = "(props.switch || props.prefix + '_switch')"  # the switch item: its own prop, else the prefix's
PROPS_RGB = ("Number.parseInt(props.color.slice(1, 3), 16) + ', ' + Number.parseInt(props.color.slice(3, 5), 16)"
             " + ', ' + Number.parseInt(props.color.slice(5, 7), 16)")
PLACEHOLDER_JS = [("rgba(1, 2, 3, ", "rgba(' + " + PROPS_RGB + " + ', "), ("#010203", "' + props.color + '"),
                  ("zzicon", "' + props.icon + '"), ("zztitle", "' + props.title + '"), ("zznote", "' + props.note + '"),
                  ("zzswitch", "' + " + SWITCH_JS + " + '"), ("zzitem", "' + props.item + '"),
                  ("zzhist", "' + props.history + '"), ("#040506", "' + props.color2 + '"),
                  ("zzsecond", "' + props.item2 + '"), ("zzname1", "' + (props.name || props.title) + '"),
                  ("zzname2", "' + props.name2 + '"), ("zzthird", "' + props.item3 + '"),
                  ("zzfourth", "' + props.item4 + '"), ("zzname3", "' + props.name3 + '"),
                  ("zzname4", "' + props.name4 + '"), ("#070809", "' + (props.color3 || '#78909c') + '"),
                  ("#0a0b0c", "' + (props.color4 || " + NEUTRAL_LINE + ") + '"),
                  ("zzpfx", "' + props.prefix + '")]


def has_placeholder(v):
    return isinstance(v, str) and any(t in v for t, _ in PLACEHOLDER_JS)


def tidy(expr):
    """Drop the empty string pieces the substitution leaves around a prop."""
    expr = expr.replace("'' + " + SWITCH_JS + " + ''", SWITCH_JS)
    return re.sub(r"(props\.\w+) \+ ''", r"\1", re.sub(r"'' \+ (props\.\w+)", r"\1", expr))


def js_literal(text):
    """A plain text as a JavaScript string expression, its placeholders turned into props."""
    lit = "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"
    for token, js in PLACEHOLDER_JS:
        lit = lit.replace(token, js)
    return tidy(lit)


def templated(v):
    """A component tree built from placeholders, with every placeholder read from the widget's props."""
    if isinstance(v, dict):
        return {k: templated(x) for k, x in v.items()}
    if isinstance(v, list):
        if any(has_placeholder(x) for x in v):  # a list with placeholders, e.g. the state band's category
            return "=[" + ", ".join(js_literal(x) for x in v) + "]"
        return [templated(x) for x in v]
    if has_placeholder(v):
        if v.startswith("="):
            expr = re.sub(r"items\.zzpfx_(\w+)", r"items[props.prefix + '_\1']", v[1:])
            expr = expr.replace("items.zzswitch", "items[" + SWITCH_JS + "]").replace("items.zzitem", "items[props.item]")
            expr = expr.replace("items.zzsecond", "items[props.item2]").replace("items.zzthird", "items[props.item3]")
            expr = expr.replace("items.zzfourth", "items[props.item4]")
            expr = expr.replace("items.zzhist", "items[props.history]")
            for token, js in PLACEHOLDER_JS:  # what is left sits inside string literals
                expr = expr.replace(token, js)
            return "=" + tidy(expr)
        return "=" + js_literal(v)
    return v


# the band of an item's states reads its labels from props.states, value=label pairs; switches read An and Aus
STATE_LABEL = ("=(s) => ((props.states || 'ON=An,OFF=Aus').split(',').map((o) => o.trim().split('='))"
               ".find((o) => o[0] === s) || [s, s])[1]")


def heating_curve_card(color, now_color):
    """The item popup's heating curve on top (prop curve, user 2026-10-09): the curve the rule heatpump_heating_curve
    learnt as a chart, the setpoint over the outdoor mean in the setpoint's colour, solid where the year's heating
    reached and dashed beyond, the bins it was fitted to as grey points, the present point (props item and item2) in
    the outdoor mean's colour; under it what it was learnt from. The tooltip flows along the curve (user, 2026-10-09):
    an unseen series samples it every 0.1 K, the axis pointer follows the mouse, a dot runs on the curve, and the
    tooltip names the outdoor mean and the setpoint there, a fitted bin or the present point where they lie near."""
    c = "(((s) => (s || '').charAt(0) === '{' ? JSON.parse(s) : null)(props.curve ? items[props.curve].state : ''))"
    fmt = "((v) => (Math.round(v * 10) / 10).toString().replace('.', ',').replace('-', '−'))"
    common = {"xAxisIndex": 0, "yAxisIndex": 0}
    # the drawn series take no part in the tooltip and do not light up under the pointer
    quiet = {"silent": True, "emphasis": {"disabled": True}, **common}
    dashed = {"type": "line", "symbol": "none", "itemStyle": {"color": color},
              "lineStyle": {"color": color, "width": 1.6, "type": "dashed", "opacity": 0.7}, **quiet}
    # the curve every 0.1 K over the whole axis, [x, setpoint, 1 where beyond the data]: the polyline interpolated
    # (MainUI's expressions know no Array, so a string of blanks gives the steps)
    at = ("(x) => c.p.reduce((y, q, i, a) => i > 0 && a[i - 1][0] < q[0] && x >= a[i - 1][0] && x <= q[0] ? "
          "a[i - 1][1] + (x - a[i - 1][0]) * (q[1] - a[i - 1][1]) / (q[0] - a[i - 1][0]) : y, null)")
    samples = (f"=((c) => c ? ((f) => ' '.repeat(Math.round((c.p[5][0] - c.p[0][0]) * 10) + 1).split('').map((s, i) => "
               f"((x) => [x, Math.round(f(x) * 100) / 100, x < c.p[1][0] || x > c.p[4][0] ? 1 : 0])"
               f"(Math.round(c.p[0][0] * 10 + i) / 10)))({at}) : [])({c})")
    series = [
        comp("oh-data-series", {"name": "Gemessen", "type": "scatter", "symbolSize": 6, "data": f"=(({c}) || {{b: []}}).b",
                                "itemStyle": {"color": "rgba(127, 127, 127, 0.65)"}, **common}),
        comp("oh-data-series", {"name": "Heizkurve", "type": "line", "symbol": "circle", "symbolSize": 5,
                                "data": f"=((c) => c ? c.p.slice(1, 5) : [])({c})", "itemStyle": {"color": color},
                                "lineStyle": {"color": color, "width": 2.5}, **quiet}),
        comp("oh-data-series", {"name": "Heizkurve", "data": f"=((c) => c ? c.p.slice(0, 2) : [])({c})", **dashed}),
        comp("oh-data-series", {"name": "Heizkurve", "data": f"=((c) => c ? c.p.slice(4, 6) : [])({c})", **dashed}),
        comp("oh-data-series", {"name": "Jetzt", "type": "scatter", "symbolSize": 12, "z": 5,
                                "data": "=((x, y) => Number.isNaN(x) || Number.isNaN(y) ? [] : [[x, y]])"
                                        "(Number(items[props.item].numericState), Number(items[props.item2].numericState))",
                                "itemStyle": {"color": now_color, "borderColor": "#ffffff", "borderWidth": 1.5},
                                **common}),
        comp("oh-data-series", {"name": "Kurve", "type": "line", "data": samples, "symbol": "circle",
                                "showSymbol": False, "symbolSize": 9, "z": 4, "itemStyle": {"color": color},
                                "lineStyle": {"opacity": 0, "width": 0}, **common})]
    # laid out as the other tooltips (grid_boxes()): the outdoor mean as the head, then a row per series, its marker,
    # its name and its value bold on the right. The bins and the present point are scatter series, which an axis tooltip
    # leaves out: the formatter finds them itself, a bin within a quarter kelvin of the pointer, the present point
    # within 0.3 K, and draws their markers as ECharts does
    one = "((v) => v.toFixed(1).replace('.', ',').replace('-', '−'))"
    dot = lambda col: ("'<span style=\"display:inline-block;margin-right:4px;border-radius:10px;width:10px;height:10px;"
                       f"background-color:{col};\"></span>'")
    row = lambda mark, name, value: (f"{mark} + ' ' + {name} + '<span style=\"float: right; margin-left: 20px\"><b>' + "
                                     f"{value} + ' °C</b></span><br/>'")
    tip = (f"=((c, jx, jy) => (ps) => ((F, k) => k ? ((x, m) => " + tip_head("F(x) + ' °C außen'") + " + "
           + row("k.marker", "(k.value[2] ? 'Heizkurve (fortgesetzt)' : 'Heizkurve')", "F(k.value[1])")
           + " + (m ? " + row(dot("rgba(127, 127, 127, 0.65)"), "'Gemessen (' + Math.round(m[2] / 4) + ' h)'", "F(m[1])")
           + " : '') + (!Number.isNaN(jx) && !Number.isNaN(jy) && Math.abs(jx - x) < 0.3 ? "
           + row(dot(now_color), "'Jetzt'", "F(jy)") + " : ''))"
           f"(k.value[0], ((c && c.b) || []).filter((b) => Math.abs(b[0] - k.value[0]) < 0.25)[0])"
           f" : '')({one}, ps.filter((p) => p.seriesName === 'Kurve')[0]))"
           f"({c}, Number(items[props.item].numericState), Number(items[props.item2].numericState))")
    # the axes at the plot's edges, not crossing at 0 °C
    split = {"splitLine": {"lineStyle": {"type": "dashed", "opacity": 0.4}}, "axisLine": {"onZero": False}}
    chart_ = chart({"height": "300px"},
                   grid=[comp("oh-chart-grid", {"top": "35", "bottom": "75", "left": "45", "right": "20"})],
                   xAxis=[comp("oh-value-axis", {"gridIndex": 0, "name": "°C außen", "nameLocation": "middle",
                                                 "nameGap": 26, "min": "=(v) => v.min", "max": "=(v) => v.max",
                                                 "interval": 5, **split})],
                   yAxis=[value_axis("°C", min="=(v) => Math.floor((v.min - 1) / 2) * 2",
                                     max="=(v) => Math.ceil((v.max + 1) / 2) * 2", interval=2,
                                     axisLine={"onZero": False})],
                   # MainUI's smart formatter, on unless switched off, would override the formatter
                   series=series, tooltip=tooltip(trigger="axis", axisPointer={"type": "line", "snap": True},
                                                  smartFormatter=False, formatter=tip),
                   legend=legend(data=["Gemessen", "Heizkurve", "Jetzt"]))
    learnt = label(f"=((c) => c ? Math.round(c.n / 4).toLocaleString('de-DE') + ' Heizstunden, ' + "
                   f"dayjs(c.from).format('DD.MM.YY') + '–' + dayjs(c.to).format('DD.MM.YY') + ' · mittlere Abweichung ' + "
                   f"c.rms.toFixed(2).replace('.', ',') + ' K' : 'noch keine Heizperiode erfasst')({c})",
                   **{**VT_SUB, "padding": "0 16px 14px"})
    out = card("Heizkurve", [chart_, learnt])
    out["config"]["visible"] = "=!!props.curve"
    return out


def osm_credit(**style):
    """OpenStreetMap's credit beside a map, which carries none of its own (user, 2026-10-26: no badges on the map;
    OpenStreetMap's guidelines allow the credit adjacent to the map), linked to its copyright page; by default a line
    of its own, right-aligned."""
    return comp("oh-link", {"text": "Kartendaten © OpenStreetMap", "action": "url",
                            "actionUrl": "https://www.openstreetmap.org/copyright", "actionUrlSameWindow": False,
                            "style": {**VT_SUB, "display": "block", "text-align": "right", "padding-top": "4px",
                                      "color": "inherit", **style}})


def map_frame(src, height):
    """A map page in a frame, for map_card()."""
    return comp("oh-webframe", {"src": src, "height": height, "frameborder": "0", "scrolling": "no",
                                "style": {"width": "100%", "border": "0", "display": "block"}})


def map_card(content, radius="14px"):
    """A card a map fills to its edges (user, 2026-10-29: no padding beside and below the map): oh-card always gives
    its content f7's class padding, whose padding is !important, so the card's own stylesheet takes it away with a
    more specific rule. The card is cut to its corners (radius: its own, CARD_STYLE's or f7's) by clip-path, the map
    with it: overflow hidden left the map's corners square on a desktop. Its edge line lies inside it, under the map
    (user, 2026-10-29: outside it drew a grey rim around the map's rounded corners), so it shows only where the map
    does not reach."""
    out = card("", content)
    out["config"]["style"].update({"clip-path": f"inset(0 round {radius})", "box-shadow": f"inset {CARD_RING}"})
    out["config"]["stylesheet"] = ".card-content { padding: 0 !important; }"
    return out


def location_map_card():
    """The item popup's map on top (prop map, user 2026-10-26): where a Location item stands on the trip map's page
    (TRIP_MAP, a single plain mark), about the street it stands in (zoom 17; user: two levels closer than first shown),
    filling the card beside and below it, its title and OpenStreetMap's credit in one line above it. The position
    comes from the item when the popup opens, so no coordinates are in the widget; the browser loads the tiles from
    openstreetmap.org. With me=1 the page adds the viewer's own position live where the browser gives it (user,
    2026-10-31; not in the openHAB Android app, whose web view answers no location request)."""
    pos = "((items[props.map] ? items[props.map].state : '') || '').split(',').slice(0, 2).map(Number)"
    valid = "((p) => p.length === 2 && p.every(Number.isFinite))"
    url = (f"=((p) => {valid}(p) ? '{TRIP_MAP}&p=' + p[0] + ',' + p[1] + ',0&z=17&me=1&col={ECAR_COLOR[1:]}&dark=' + "
           f"(themeOptions.dark === 'dark' ? 1 : 0) : 'about:blank')({pos})")
    # the card's title drawn as CARD_STYLE draws a card header, with the credit at its right: below the map, which
    # now reaches the card's bottom edge, there is no room for it
    head = div([label("Parkposition", **{"font-size": "13px", "font-weight": "700", "line-height": "18px",
                                         "letter-spacing": "0.01em"}),
                osm_credit(**{"padding-top": "0", "display": "inline"})],
               **{"display": "flex", "justify-content": "space-between", "align-items": "baseline", "gap": "12px",
                  "padding": "8px 16px", "background": tone(8), "border-bottom": f"1px solid {tone(16)}"})
    out = map_card([head, map_frame(url, "300px")])
    out["config"]["visible"] = f"=!!props.map && {valid}({pos})"
    return out


def trips_card():
    """The item popup's trips (prop trips, user 2026-10-26): a String item holding the last days' trips by day as JSON
    (rule skoda_enyaq_status), listed as the MyŠkoda app's Reiseverlauf lists them: a month's name over its newest day,
    each day with its weekday, date and km, each trip in a box with its start and end ("~" where the rule estimated
    the start; a trip on its way has no end yet), from where to where and its km, and under them the energy it took,
    the charge before and after and its charging stops. The addresses come from the item when the popup opens."""
    days = "(((s) => (s || '').charAt(0) === '[' ? JSON.parse(s) : [])(props.trips ? items[props.trips].state : ''))"
    d = "dayjs(loop.day.d)"
    month = label(f"=({WX_MONTHS})[{d}.month()] + ' ' + {d}.year()", "=!!loop.day.m",
                  **{"font-size": "17px", "font-weight": "700", "padding": "10px 2px 2px"})
    head = div([label(f"=({WX_WEEKDAYS_LONG})[{d}.day()] + ', ' + {d}.date() + '.'", **{"font-weight": "700"}),
                label("=loop.day.km + ' km'", **{"font-weight": "600"})],
               **{"display": "flex", "justify-content": "space-between", "align-items": "baseline",
                  "padding": "8px 2px 6px", "font-size": "15px"})
    t = "loop.trip"
    times = div([label(f"=({t}.x ? '~ ' : '') + {t}.s"), label(f"={t}.e || 'unterwegs'")],
                **{"flex": "0 0 auto", "min-width": "44px", "padding-right": "10px", "margin-right": "10px",
                   "border-right": "1px solid rgba(127, 127, 127, 0.4)", "text-align": "right",
                   "line-height": "21px", "white-space": "nowrap"})
    places = div([label(f"={t}.a"), label(f"={t}.b || '…'")],
                 **{"flex": "1", "min-width": "0", "line-height": "21px", "font-size": "14px",
                    "overflow-wrap": "anywhere"})
    km = label(f"={t}.km === null || {t}.km === undefined ? '' : {t}.km + ' km'",
               **{"flex": "0 0 auto", "font-weight": "700", "padding-left": "10px", "white-space": "nowrap"})
    # energy, the charge before and after with the arrow as an icon (user, 2026-10-26: text arrows sat misshapen and
    # out of line), the charging stops
    kwh = f"({t}.kwh === null || {t}.kwh === undefined ? '' : {t}.kwh.toFixed(1).replace('.', ',') + ' kWh')"
    s0 = f"({t}.s0 === null || {t}.s0 === undefined ? '' : {t}.s0)"
    s1 = f"({s0} === '' || {t}.s1 === null || {t}.s1 === undefined ? '' : {t}.s1)"
    stops = (f"({t}.c > 0 ? {t}.c + ({t}.c === 1 ? ' Ladestopp' : ' Ladestopps') + "
             f"({t}.g > 0 ? ' (+' + {t}.g + ' %)' : '') : '')")
    before = f"[{kwh}, {s0}].filter((x) => x !== '').join(' · ') + ({s0} !== '' && {s1} === '' ? ' %' : '')"
    after = f"({s1} !== '' ? {s1} + ' %' : '') + ({stops} !== '' ? ({before} !== '' ? ' · ' : '') + {stops} : '')"
    arrow = vt_icon("arrow_forward", 11)
    arrow["config"]["visible"] = f"={s1} !== ''"
    detail = div([label(f"={before}"), arrow, label(f"={after}")],
                 **{**VT_SUB, "display": "flex", "align-items": "center", "gap": "3px", "flex-wrap": "wrap",
                    "padding-top": "6px"})
    # a tap opens the trip with its map (user, 2026-10-26)
    tap = comp("oh-link", {"action": "popup", "actionModal": "widget:trip-popup",
                           "actionModalConfig": {"trips": "=props.trips", "id": f"={t}.id"},
                           "style": {"position": "absolute", "inset": "0", "display": "block", "border-radius": "12px"}})
    box = div([div([times, places, km], **{"display": "flex", "align-items": "center"}), detail, tap],
              **{"background": "rgba(127, 127, 127, 0.12)", "border-radius": "12px", "padding": "10px 12px",
                 "margin-bottom": "8px", "position": "relative"})
    trips = comp("oh-repeater", {"for": "trip", "sourceType": "array", "in": "=loop.day.t", "fragment": True},
                 default=[box])
    listed = comp("oh-repeater", {"for": "day", "sourceType": "array", "in": f"={days}", "fragment": True},
                  default=[div([month, head, trips])])
    # "~" marks what the rule estimated, as the app's own estimates (user, 2026-10-29: "~" instead of "ca.")
    note = label("Fahrten mit weniger als 2 Stunden Abstand sind eine Sitzung, „~“: aus den Abfragen geschätzt",
                 **{**VT_SUB, "padding": "0 2px 4px"})
    out = card("Fahrten", [div([note, listed], **{"padding": "0 8px 10px"})])
    out["config"]["visible"] = f"=!!props.trips && {days}.length > 0"
    return out


# a trip's popup (user, 2026-10-26: as the MyŠkoda app shows a trip): the trip from the list's item by its id
TRIP = ("(((s) => ((s || '').charAt(0) === '[' ? JSON.parse(s) : []).flatMap((d) => d.t)"
        ".find((t) => t.id === Number(props.id)) || {})(props.trips ? items[props.trips].state : ''))")
# applied/trip_map.py puts the page into openHAB's html folder, with Leaflet beside it; openHAB serves /static/ with a
# year's cache, so the address carries the page's checksum and a changed page reaches every browser at once
TRIP_MAP_PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "trip-map.html")
TRIP_MAP = "/static/trip-map.html?v=" + hashlib.sha256(open(TRIP_MAP_PAGE, "rb").read()).hexdigest()[:8]


def trip_minutes(expr):
    """Minutes as the app writes them: 2 h 56 min, 45 min."""
    return f"((m) => m == null ? '–' : (m >= 60 ? Math.floor(m / 60) + ' h ' : '') + (m % 60) + ' min')({expr})"


def trip_popup():
    """A trip of the location popup's list (prop trips: its item, id: the trip's start in ms), as the MyŠkoda app
    shows one (user, 2026-10-26): the day and the times, a map of its places numbered in order and joined by a dashed
    line (the static page TRIP_MAP with Leaflet; only places where the car stood: the API reports none on the way, the
    app's export only start and end), the places with their time, then Übersicht (from where to where, travel time and
    km, energy, average consumption, distance, driving time, average speed, charging stops), Batterie and
    Kilometerzähler, each with its start and end. A trip found from the reads has its start, driving time and speed
    estimated from the reads and marked "~" (user, 2026-10-29)."""
    t = TRIP
    day = (f"((d) => ({WX_WEEKDAYS_LONG})[d.day()] + ', ' + d.date() + '. ' + ({WX_MONTHS})[d.month()])"
           f"(dayjs(Number(props.id)))")
    times = f"(({t}.x ? '~ ' : '') + ({t}.s || '') + ({t}.e ? ' – ' + {t}.e : ' · unterwegs'))"
    head = div([label(f"={day}", **{"font-size": "20px", "font-weight": "700"}),
                label(f"={times}", **{**VT_SUB, "font-size": "14px"})], **{"padding": "6px 10px 10px"})
    points = (f"({t}.p || []).map((q) => q[0] + ',' + q[1] + ',' + (q[4] > 0 ? 1 : 0)).join(';')")
    color = "((props.color || '" + ECAR_COLOR + "').replace('#', ''))"
    # the map fills the card above and beside it (no title), the credit and the places below it keep their margins
    frame = map_frame(f"='{TRIP_MAP}&p=' + {points} + '&col=' + {color} + '&dark=' + "
                      f"(themeOptions.dark === 'dark' ? 1 : 0)", "320px")
    badge_ = label("=loop.pt_idx + 1", **{"flex": "0 0 auto", "width": "24px", "height": "24px", "line-height": "24px",
                                          "border-radius": "50%", "text-align": "center", "font-size": "12px",
                                          "font-weight": "700", "color": "#fff",
                                          "background": "=props.color || '" + ECAR_COLOR + "'"})
    place = div([badge_, label("=loop.pt[2]", **{"flex": "0 0 auto", "min-width": "44px", "font-weight": "600"}),
                 label("=loop.pt[3] || 'Zwischenstopp'",
                       **{"flex": "1", "min-width": "0", "overflow-wrap": "anywhere"}),
                 label("=loop.pt[4] > 0 ? '⚡ +' + loop.pt[4] + ' %' : ''", **{"flex": "0 0 auto", **VT_SUB})],
                **{"display": "flex", "align-items": "center", "gap": "10px", "padding": "6px 2px",
                   "font-size": "14px"})
    places = comp("oh-repeater", {"for": "pt", "sourceType": "array", "in": f"={t}.p || []", "fragment": True},
                  default=[place])
    # the trip popup has no CARD_STYLE: its cards keep f7's 8 px corners
    trip_map = map_card([frame, div([osm_credit(), div([places], **{"padding": "4px 2px 0"})],
                                    **{"padding": "2px 14px 12px"})], "8px")

    def row(name, value, visible=None):
        return div([label(name), label(f"={value}", **{"font-weight": "700", "text-align": "right",
                                                         "white-space": "nowrap"})], visible,
                   **{"display": "flex", "justify-content": "space-between", "gap": "12px", "padding": "11px 4px",
                      "border-bottom": "1px solid rgba(127, 127, 127, 0.2)", "font-size": "15px"})

    num1 = lambda v: f"({v}).toFixed(1).replace('.', ',')"
    per100 = (f"({t}.k1 != null ? '~ ' + {num1(t + '.k1')} + ' kWh/100 km' : {t}.kwh != null && {t}.km > 0 ? "
              f"'~ ' + {num1(t + '.kwh / ' + t + '.km * 100')} + ' kWh/100 km' : '–')")
    overview = card("Übersicht", [div([
        label(f"=({t}.a || '') + ({t}.b ? ' – ' + {t}.b : '')", **{"font-size": "17px", "font-weight": "700"}),
        label(f"={trip_minutes(t + '.tr')} + ' · ' + ({t}.km == null ? '–' : {t}.km + ' km')",
              **{**VT_SUB, "font-size": "14px", "padding": "2px 0 6px"}),
        row("Gesamtverbrauch", f"{t}.kwh == null ? '–' : '~ ' + {num1(t + '.kwh')} + ' kWh'"),
        row("Ø Verbrauch", per100),
        row("Entfernung", f"{t}.km == null ? '–' : {t}.km + ' km'"),
        row("Fahrzeit", f"({t}.x && {t}.dr != null ? '~ ' : '') + {trip_minutes(t + '.dr')}"),
        row("Ø Geschwindigkeit", f"{t}.sp == null ? '–' : '~ ' + {t}.sp + ' km/h'"),
        row("Ladestopps", f"{t}.c + ({t}.g > 0 ? ' (+' + {t}.g + ' %)' : '')", f"={t}.c > 0")],
        **{"padding": "0 14px 8px"})])
    pair_card = lambda title, a, b: card(title, [div([row("Start", a), row("Ende", b)], **{"padding": "0 14px 8px"})])
    pct = lambda v: f"{v} == null ? '–' : {v} + ' %'"
    km = lambda v: f"{v} == null ? '–' : {v}.toLocaleString('de-AT') + ' km'"
    return div([head, trip_map, overview, pair_card("Batterie", pct(f"{t}.s0"), pct(f"{t}.s1")),
                pair_card("Kilometerzähler", km(f"{t}.o0"), km(f"{t}.o1"))], **{"padding": "8px 6px"})


def item_popup():
    """The popup a tile of a device page opens: the item's value large, its course over the day as a line, or as a
    band of its states for switches, texts and numbers with state options. With a second item (a tile of two values,
    such as Vorlauf and Rücklauf; user, 2026-10-08) both values side by side under their names, in their colours, and
    their courses as two lines of one chart; so with a third and a fourth (the phases and the neutral conductor of a
    phase tile, phases_popup(); user, 2026-10-10), four of them two by two on a phone. With stacked each course in a
    grid of its own, one under the other on one time axis with one pointer and a tooltip box per grid, all on the
    same scale (user, 2026-10-10: three or four lines in one plot were a blot of colour). With abs their amounts, with
    scale an axis fitted to the values."""
    ph = PLUG_PLACEHOLDERS
    item, title = ph["item"], ph["title"]
    slots = [(ph["item"], ph["name"], ph["color"], None), (ph["item2"], ph["name2"], ph["color2"], "dashed2"),
             (ph["item3"], ph["name3"], ph["color3"], None), (ph["item4"], ph["name4"], ph["color4"], "dashed4")]
    one, two = "=!props.item2", "=!!props.item2"
    shown = lambda v: f"(props.abs ? {v}.replace('-', '') : {v})"  # an amount: its state without the sign
    big = {**HERO, "font-size": f"=props.item3 ? ({NARROW} ? '20px' : '22px') : ({NARROW} ? '26px' : '28px')",
           "line-height": f"=props.item3 ? '28px' : ({NARROW} ? '32px' : '34px')"}
    side = lambda n, it, c, align, vis=None: div([label(n, **{**VT_SUB, "text-align": align}),
                                                 label(f"={dash(shown(disp(it)))}",
                                                       **{**big, "color": c, "white-space": "nowrap",
                                                          "text-align": align})], vis, **{"min-width": "0"})
    # four values two by two on a phone, each column's value flush with its edge, the middle ones centred
    cols = f"='repeat(' + (props.item4 ? ({NARROW} ? 2 : 4) : props.item3 ? 3 : 2) + ', minmax(0, 1fr))'"
    aligns = ["left", f"=props.item3 && !({NARROW} && props.item4) ? 'center' : 'right'",
              f"=props.item4 ? ({NARROW} ? 'left' : 'center') : 'right'", "right"]
    sides = [side(n, it, c, a, None if k < 2 else f"=!!props.item{k + 1}")
             for k, ((it, n, c, _), a) in enumerate(zip(slots, aligns))]
    # with ring the value large inside a ring, as a device page's head, filled in the colour up to the value /
    # props.ring, the caption small under it (a day's COP, as its tile; user, 2026-10-17: beside the facts it stood
    # lost); beside it what the value comes of, fact1 and fact2 (a COP's heat and electricity today) with one
    # decimal, and with history its whole day yesterday in the item's decimals
    val = f"(props.positive && {num(item)} <= 0 ? '–' : {dash(disp(item))})"
    centre = lambda y, content, size, **extra: svg("text", x=0, y=y, content=content, fill="currentColor", **{
        "font-size": size, "text-anchor": "middle", "dominant-baseline": "central", **extra})
    inside = [centre("=props.caption ? -4 : 0", f"={val}", f"=({val}).length > 4 ? 14 : 18", **{"font-weight": "700"}),
              centre(11.5, "=props.caption || ''", 7.5, opacity="0.6", visible="=!!props.caption")]
    amount = lambda it: (f"((s) => !s || s.numericState === undefined || s.numericState === null ? '–' : "
                         f"{fixed('s.numericState', 1)} + ((u) => u ? ' ' + u : '')"
                         f"(s.unit || (s.displayState || '').split(' ').slice(1).join(' ')))(items[{it}])")
    yday = (f"((((s) => (s || '').charAt(0) === '{{' ? JSON.parse(s) : {{}})(items[props.history].state))"
            f"[props.item] || {{}}).d")
    places = "(((items[props.item].displayState || '').match(/[.,](\\d+)/) || ['', ''])[1].length)"
    has_yday = f"!!props.history && {vt_has(yday)} && (!props.positive || Number({yday}) > 0)"
    name_ = {"font-size": "12px", "opacity": "0.65"}
    big_ = {"font-size": "15px", "font-weight": "600", "white-space": "nowrap"}
    facts = div([*[x for k in (1, 2) for x in (label(f"=props.factName{k} || ''", f"=!!props.fact{k}", **name_),
                                               label(f"={amount(f'props.fact{k}')}", f"=!!props.fact{k}", **big_))],
                 label("Gestern", f"={has_yday}", **name_),
                 label(f"=Number({yday}).toLocaleString('de-AT', {{minimumFractionDigits: {places}, "
                       f"maximumFractionDigits: {places}}})", f"={has_yday}", **big_)],
                **{"display": "grid", "grid-template-columns": "auto auto", "align-items": "baseline",
                   "gap": "4px 14px", "min-width": "0"})
    # the value card no taller than the popup's 630 px leave beside the course below it: no scrollbar
    ringed = div([device_icon([ring(0, 0, ph["color"]), *inside], ph["color"], share=f"{num(item)} / Number(props.ring)"),
                  facts], one + " && !!props.ring",
                 **{"display": "flex", "align-items": "center", "gap": "18px", "padding": "4px 16px 14px"})
    # with a heating curve, the values' card is the present beside it
    now = card(f"=props.curve ? 'Jetzt' : '{title}'", [label(f"={dash(disp(item))}", one + " && !props.ring",
                                                            **{**HERO, "overflow-wrap": "anywhere",
                                                            "padding": "4px 16px 18px"}), ringed,
                       div(sides, two, **{"display": "grid", "grid-template-columns": cols, "align-items": "end",
                                          "gap": "10px 12px", "padding": "4px 16px 18px"})])
    # with positive, values near 0 and below are no reading (a day's COP before the day's first run): its line runs
    # unseen there and the tooltip gives a dash. The map's colour step lies at 0.05, not 0: a line along 0 sat on the
    # step and kept its colour. The pieces must be finite (see sign_colors()) and wide enough for every item this
    # popup shows, a meter's reading in Wh too: outside them ECharts greys the line
    c1 = ph["color"]
    hide = comp("oh-chart-visualmap", {"show": False, "type": "piecewise", "dimension": 1, "seriesIndex": 0, "pieces":
                f"=props.positive ? [{{min: -1e12, max: 0.05, color: 'rgba(0,0,0,0)'}},{{gt: 0.05, lte: 1e12, "
                f"color: '{c1}'}}] : [{{min: -1e12, max: 1e12, color: '{c1}'}}]"})

    def single(today):
        """The one item's course: over the last 24 hours, or with today over the calendar day from midnight with
        arrows a day each and without the reading before midnight that MainUI would add at its start (a value that
        starts again at midnight). Two cards, as the chart's period button shows its chartType unevaluated."""
        one_line = area(title, item, c1, **({"noBoundary": True} if today else {}))
        # the line takes its colour from the visual map alone: a colour of its own would win over the map's
        del one_line["config"]["lineStyle"]["color"], one_line["config"]["itemStyle"]
        out = card("Verlauf", [day_chart([one_line], [value_axis("")], visualMap=[hide])])
        chart_ = out["slots"]["content"][0]
        if today:
            chart_["config"]["chartType"] = "day"
        chart_["slots"]["tooltip"][0]["config"]["valueFormatter"] = (
            "=(x) => props.positive && Number(x) <= 0 ? '–' : " + unit_text("Number(x)", SERIES_UNIT))
        out["config"]["visible"] = ("=!props.item2 && (!props.kind || props.kind === 'number') && "
                                    + ("!!props.today" if today else "!props.today"))
        return out
    course, course_today = single(False), single(True)

    def course_of(k):
        """Slot k's course: a line, sampled (a meter's phases persist about 15,000 readings a day each), dashed for
        a reference such as the first one's mean or the neutral conductor (dashed2, dashed4; user, 2026-10-09); with
        abs its amounts, which ECharts can not take of a value: then a custom series that draws the whole line at
        its last reading, the points from a string of as many spaces (MainUI's expressions know no loop and no
        Array). Stacked, a line has its grid to itself and stays solid: dashes only grained a noisy course."""
        it, n, c, d = slots[k]
        d = f"(props.{d} && !props.stacked)" if d else "false"
        pts = ("' '.repeat(params.dataInsideLength).split('').map((s, i) => "
               "api.coord([api.value(0, i), Math.abs(api.value(1, i))]))")
        render = (f"=(params, api) => params.dataIndexInside === params.dataInsideLength - 1 ? ({{type: 'polyline', "
                  f"shape: {{points: {pts}}}, style: {{fill: 'none', stroke: '{c}', lineWidth: {d} ? 1.5 : 2, "
                  f"lineDash: {d} ? [6,4] : null}}}}) : null")
        return time_series(n, it, type="=props.abs ? 'custom' : 'line'", symbol="none", sampling="lttb",
                           lineStyle={"color": c, "type": f"={d} ? 'dashed' : 'solid'", "width": f"={d} ? 1.5 : 2"},
                           itemStyle={"color": c}, renderItem=render, encode={"x": 0, "y": 1}, silent=True,
                           progressive=0, clip=True)

    # amounts from 0 to a round number just above the largest (9.7 A to 10, 10.3 to 12, 14.2 to 15), on which
    # ECharts' steps end, so the axis' last label keeps its gap
    top = ("=props.abs ? ((v) => ((m) => ((p) => [1,1.2,1.5,2,2.5,3,4,5,6,8,10].map((f) => f * p)"
           ".filter((x) => x >= m)[0])(Math.pow(10, Math.floor(Math.log10(Math.max(m, 0.001))))))"
           "(Math.max(-v.min, v.max))) : null")
    axis = lambda **extra: value_axis("", scale="=!!props.scale", min="=props.abs ? 0 : null", max=top, **extra)
    # the tooltip names amounts with abs; the unit, as MainUI's smart formatter, from the series' id (the formatter
    # stands inside grid_boxes()' rows, where p is the series)
    amounts = "=(x) => " + unit_text("props.abs ? Math.abs(Number(x)) : Number(x)", SERIES_UNIT)
    courses = card("Verlauf", [day_chart([course_of(k) for k in range(4)], [axis()])])
    courses["config"]["visible"] = "=!!props.item2 && !props.stacked"
    chart_ = courses["slots"]["content"][0]
    chart_["slots"]["legend"][0]["config"]["data"] = "=['zzname1', 'zzname2', props.name3, props.name4].filter((n) => n)"
    chart_["slots"]["tooltip"][0]["config"]["valueFormatter"] = amounts

    def stack(n, height):
        """The first n courses one under the other. Each grid also holds the other courses, unseen and without a
        tooltip, so every grid's axis spans all of them: one scale for all."""
        def unseen(k):
            it, nm, _, _ = slots[k]
            return time_series(nm, it, symbol="none", sampling="minmax", lineStyle={"opacity": 0}, silent=True,
                               tooltip={"show": False})
        # a grid of 80 to 120 px takes about three steps, more stood label on label
        panels = [([(slots[k][1], slots[k][2])], [course_of(k)] + [unseen(j) for j in range(n) if j != k],
                   axis(splitNumber=3)) for k in range(n)]
        chart_ = stacked_chart(panels, height, gap=36)
        chart_["slots"]["tooltip"][0]["config"]["valueFormatter"] = amounts
        out = card("Verlauf", [chart_])
        out["config"]["visible"] = "=!!props.stacked && " + {2: "!props.item3", 3: "!!props.item3 && !props.item4",
                                                             4: "!!props.item4"}[n]
        return out
    stacks = [stack(2, 360), stack(3, 450), stack(4, 520)]
    band = card("Verlauf", [chart({"period": "D", "periodVisible": True, "height": "150px"},
                                  grid=[comp("oh-chart-grid", {"top": "35", "bottom": "35", "left": "20", "right": "20"})],
                                  xAxis=[comp("oh-time-axis", {"gridIndex": 0})],
                                  yAxis=[comp("oh-category-axis", {"gridIndex": 0, "categoryType": "values", "data": [title],
                                                                   "show": False})],
                                  series=[comp("oh-state-series", {"name": title, "item": item, "xAxisIndex": 0,
                                                                   "yAxisIndex": 0, "yValue": 0, "mapState": STATE_LABEL})],
                                  tooltip=[comp("oh-chart-tooltip", {"show": True, "confine": True})])])
    band["config"]["visible"] = "=props.kind === 'state'"
    root = div([heating_curve_card(ph["color2"], ph["color"]), location_map_card(), trips_card(), now, course,
                course_today, courses,
                *stacks, band],
               **{"padding": "8px 6px"})
    root["config"]["stylesheet"] = "\n".join([CARD_STYLE, PERIOD_MENU])  # the cards' look; the chart's period menu, out of the layout while closed
    return root


def param(name, label_, description, type_="TEXT", default=None, required=False):
    p = {"name": name, "label": label_, "description": description, "type": type_, "required": required}
    if default is not None:
        p["default"] = default
    return p


PREFIX = param("prefix", "Item prefix", "Name prefix of the plug's items: <prefix>_power, _switch, _energy_today, "
               "_energy_total, _voltage, _current, _power_factor, _apparent_power, _reactive_power", required=True)
COLOR = param("color", "Colour", "Device colour as #rrggbb", default="#8d6e63")
PLUG_PARAMS = [PREFIX, param("title", "Title", "Card title, the device's name where the card is not a plug",
                             default="Steckdose"),
               param("icon", "Icon", "Device icon, e.g. material:coffee", default="material:power"), COLOR,
               param("controllable", "Switchable", "Show the plug's switch", "BOOLEAN", default="true"),
               param("note", "Note", "Small print under the energies, hidden when empty"),
               dict(param("switch", "Switch item", "The switch's item where it is not <prefix>_switch, e.g. a "
                          "shared meter's"), context="item"),
               dict(param("kind", "Drawing", "The device drawn in its icon: an energy-flow node or an appliance; "
                          "empty: the icon above"), limitToOptions=True,
                    options=[{"value": k, "label": k} for k in [*FLOW_KINDS, *(k for k, _ in APPLIANCE_FRONTS)]]),
               param("threshold", "Active from", "Watts above which the icon's ring pulses", "INTEGER", default="10"),
               param("active", "Active", "Whether the device works, instead of the threshold; usually an expression",
                     "BOOLEAN"),
               param("frequency", "Frequency", "The heat pump's compressor frequency, turning its drawing's fan; "
                     "usually an expression", "DECIMAL"),
               param("progress", "Progress", "An appliance's programme progress in %, filling its ring; usually an "
                     "expression", "DECIMAL"),
               param("plugged", "Plugged in", "Whether a car's charging cable is plugged in, drawn on the e-car; "
                     "usually an expression", "BOOLEAN"),
               param("range", "Range", "kWh per 100 km of a car: today's charge shown as the kilometres it drives",
                     "DECIMAL"),
               dict(param("history", "History item", "The String item the rule tile_history writes the tiles' "
                          "history into (comparison with yesterday)"), context="item")]


_ITEMS = None


def known_items():
    """name: (label, type, state options as value=label pairs) of openHAB's items, from the JSONDB on homepi, else a
    REST export beside the script."""
    global _ITEMS
    if _ITEMS is None:
        _ITEMS = {}
        db, export = m.DB + "org.openhab.core.items.Item.json", os.path.join(HERE, "items_all.json")
        if os.access(db, os.R_OK):
            meta = m.json.load(open(m.DB + "org.openhab.core.items.Metadata.json"))
            options = {k.split(":", 1)[1]: v["value"].get("configuration", {}).get("options", "")
                       for k, v in meta.items() if k.startswith("stateDescription:")}
            _ITEMS = {k: (v["value"].get("label", k), v["value"]["itemType"], options.get(k, ""))
                      for k, v in m.json.load(open(db)).items()}
        elif os.path.exists(export):
            import json as _json
            _ITEMS = {i["name"]: (i.get("label", i["name"]), i["type"],
                                  ",".join(f"{o['value']}={o['label']}" for o in i.get("stateDescription", {}).get("options", [])))
                      for i in _json.load(open(export))}
    return _ITEMS


INFLUXDB_URL = os.environ.get("INFLUXDB_URL", "http://127.0.0.1:8086")
INFLUXDB_DB = os.environ.get("INFLUXDB_DB", "openhab")
RULE_WRITTEN_DAYS = 60  # how recent a point a rule wrote must be for its item to count as charted
_CHARTED = {}


def influx_persisted():
    """The items openHAB's InfluxDB persistence stores by its configuration, or None where the JSONDB the generator
    reads lacks it: per configuration its plain names and group* for the members of a group, of its member groups
    too, * for all items, less the !-prefixed exclusions of either."""
    path, items_path = (m.DB + f for f in ("org.openhab.core.persistence.PersistenceServiceConfiguration.json",
                                           "org.openhab.core.items.Item.json"))
    if not (os.access(path, os.R_OK) and os.access(items_path, os.R_OK)):
        return None
    configs = m.json.load(open(path)).get("influxdb", {}).get("value", {}).get("configs", [])
    raw = {k: v["value"] for k, v in m.json.load(open(items_path)).items()}
    members = {}
    for name, value in raw.items():
        for group in value.get("groupNames", []):
            members.setdefault(group, []).append(name)

    def expand(entry):
        if entry == "*":
            return {k for k, v in raw.items() if v.get("itemType") != "Group"}
        if not entry.endswith("*"):
            return {entry}
        out, todo, seen = set(), [entry[:-1]], set()
        while todo:
            group = todo.pop()
            for name in members.get(group, []):
                if raw[name].get("itemType") == "Group":
                    if name not in seen:
                        seen.add(name)
                        todo.append(name)
                else:
                    out.add(name)
        return out

    stored = set()
    for config in configs:
        entries = config.get("items", [])
        stored |= (set().union(*(expand(e) for e in entries if not e.startswith("!")))
                   - set().union(*(expand(e[1:]) for e in entries if e.startswith("!"))))
    return stored


def influx_recent(item):
    """Whether InfluxDB holds a point of the item from the last RULE_WRITTEN_DAYS days, for the items rules write
    there themselves (persistence.persist), which no persistence configuration names; None where it does not answer.
    Old points of an item no longer stored do not count."""
    import urllib.parse
    import urllib.request
    query = f'SELECT last(value) FROM "{item}" WHERE time > now() - {RULE_WRITTEN_DAYS}d'
    url = f"{INFLUXDB_URL}/query?" + urllib.parse.urlencode({"db": INFLUXDB_DB, "q": query})
    try:
        result = m.json.load(urllib.request.urlopen(url, timeout=10))["results"][0]
    except (OSError, ValueError, KeyError, IndexError):
        return None
    if "error" in result:
        return None
    return bool(result.get("series"))


def charted(item):
    """Whether InfluxDB has a course of the item for its popup to draw: its persistence configuration stores the item,
    or a rule wrote a point lately (user, 2026-11-09: the API quota's popup, of an item only MapDB restores, showed an
    empty chart). True where neither can be told, as the generator then knows no better than before."""
    if "stored" not in _CHARTED:
        _CHARTED["stored"], _CHARTED["recent"] = influx_persisted(), {}
        if _CHARTED["stored"] is None:
            print("note: no persistence configuration in the JSONDB, every item counts as charted", file=sys.stderr)
    stored, recent = _CHARTED["stored"], _CHARTED["recent"]
    if stored is None or item in stored:
        return True
    if item not in recent:
        answer = influx_recent(item)
        if answer is None and not _CHARTED.get("warned"):
            _CHARTED["warned"] = True
            print(f"note: InfluxDB at {INFLUXDB_URL} does not answer, items it may hold count as charted",
                  file=sys.stderr)
        recent[item] = answer is not False
    return recent[item]


def item_kind(item):
    """How an item's popup shows its course: a line (number), a band of its states (state), or not at all (none),
    as for a point in time or where InfluxDB has no course of it (charted())."""
    if item.startswith("zzpfx"):  # the plug cards' items are all measurements
        return "number", ""
    _, type_, options = known_items().get(item, (item, "", ""))
    if type_.startswith("Number") or type_ == "Dimmer":
        kind = "state" if options else "number"
    elif type_ in ("Switch", "Contact", "String"):
        kind = "state"
    else:
        return "none", options
    return (kind if charted(item) else "none"), options


# the overview's card widgets' props beyond their items
CARD_PARAMS = {"consumption-card": [param("selfRow", "Self-consumption row", "Show today's self-consumption, "
                                          "self-sufficiency, and the power's origin on top; off where a page has them",
                                          "BOOLEAN", default="true")]}


def overview_widget_props():
    """uid: {prop: item} the overview passes to each of its card widgets."""
    return {uid: {item_prop(i): i for i in items_in(card_)} for uid, card_ in overview_cards().items()}


ITEM_POPUP_PARAMS = [
    dict(param("item", "Item", "The item to show", required=True), context="item"),
    param("title", "Title", "Title of the popup, the tile's"),
    param("color", "Colour", "Colour of the course as #rrggbb", default=POPUP_COLOR),
    param("kind", "Kind", "number: its course as a line; state: a band of its states; none: only the value",
          default="number"),
    param("states", "State labels", "value=label pairs, comma-separated, for the band of states"),
    dict(param("item2", "Second item", "A second item, shown beside the first and as a second line"), context="item"),
    param("name", "Name", "The first item's name beside a second item; empty: the title"),
    param("name2", "Second name", "The second item's name"),
    param("color2", "Second colour", "Colour of the second item's value and line as #rrggbb", default=POPUP_COLOR2),
    param("dashed2", "Second dashed", "Draw the second item's line dashed, for a reference such as the first one's "
          "mean", "BOOLEAN", default="false"),
    dict(param("item3", "Third item", "A third item, such as a meter's third phase, beside the others and as a third "
               "line"), context="item"),
    param("name3", "Third name", "The third item's name"),
    param("color3", "Third colour", "Colour of the third item's value and line as #rrggbb", default="#78909c"),
    dict(param("item4", "Fourth item", "A fourth item, such as the neutral conductor; four values stand two by two on "
               "a phone"), context="item"),
    param("name4", "Fourth name", "The fourth item's name"),
    param("color4", "Fourth colour", "Colour of the fourth item's value and line as #rrggbb; empty: a grey of the "
          "theme"),
    param("dashed4", "Fourth dashed", "Draw the fourth item's line dashed, for a reference such as the neutral "
          "conductor", "BOOLEAN", default="false"),
    param("stacked", "Stacked", "Each item's course in a chart of its own, one under the other on one time axis "
          "and one scale, with one pointer and tooltip; otherwise the lines overlap in one chart", "BOOLEAN",
          default="false"),
    param("abs", "Amounts", "Show the values without their sign and draw their amounts from 0, e.g. the load of "
          "lines whose meter signs the direction", "BOOLEAN", default="false"),
    param("scale", "Fitted axis", "Fit the value axis to the values instead of starting it at 0, e.g. for voltages",
          "BOOLEAN", default="false"),
    param("positive", "Positive only", "Values of 0 and below are no reading: the course leaves them out and the "
          "tooltip gives a dash, e.g. a day's COP before the day's first run", "BOOLEAN", default="false"),
    param("today", "Calendar day", "The course over the calendar day from midnight, its arrows a day each, instead "
          "of the last 24 hours, for a value that starts again at midnight", "BOOLEAN", default="false"),
    param("ring", "Ring full at", "Show the value large inside a ring, as a device page's head, the ring filled in "
          "the colour up to the value / this, e.g. 6 for a COP; empty: the value alone", "DECIMAL"),
    param("caption", "Caption", "Small text under the value inside the ring, e.g. the day the value covers"),
    dict(param("fact1", "First fact", "An item shown beside the ring with one decimal, e.g. the heat a COP is the "
               "ratio of"), context="item"),
    param("factName1", "First fact's name", "The first fact's name"),
    dict(param("fact2", "Second fact", "A second item beside the ring, e.g. the electricity a COP is the ratio of"),
         context="item"),
    param("factName2", "Second fact's name", "The second fact's name"),
    dict(param("history", "History item", "The String item the rule tile_history writes the tiles' history into: "
               "beside the ring the value's whole day yesterday"), context="item"),
    dict(param("map", "Location", "A Location item: a map (OpenStreetMap) around where it stands, on top"),
         context="item"),
    dict(param("trips", "Trips", "A String item holding trips by day as JSON (rule skoda_enyaq_status), listed under "
               "the map as the MyŠkoda app's travel history"), context="item"),
    dict(param("curve", "Heating curve", "A String item holding a learnt heating curve as JSON (rule "
               "heatpump_heating_curve), drawn as a chart on top with item (outdoor) and item2 (setpoint) as the "
               "present point"), context="item")]

# the props a link opening the item popup passes items in, which a widget placing that link takes as its own props
ITEM_PARAMS["item-popup"] = {p["name"] for p in ITEM_POPUP_PARAMS if p.get("context") == "item"}

TRIP_POPUP_PARAMS = [
    dict(param("trips", "Trips", "The String item holding trips by day as JSON (rule skoda_enyaq_status)",
               required=True), context="item"),
    param("id", "Trip", "The trip's id, its start in ms", required=True),
    param("color", "Colour", "Colour of the map's places and line as #rrggbb", default=ECAR_COLOR)]

GRID_PEAKS_POPUP_PARAMS = [
    dict(param("peaks", "Peaks", "The String item holding the grid's strongest quarter-hours by month as JSON (rule "
               "grid_peaks)", required=True), context="item"),
    param("month", "Month", "The month's key, as 2026-11", required=True)]

VALUE_TILE_PARAMS = [
    param("title", "Title", "Title above the value", required=True),
    param("value", "Value", "The text to show, usually an expression on an item", required=True),
    param("color", "Colour", "Colour of the item popup's course as #rrggbb"),
    dict(param("item", "Item", "The item whose popup a tap opens; empty: no tap"), context="item"),
    param("action", "Action", "popup: the item popup (widget item-popup); options: the item's command options",
          default="popup"),
    param("kind", "Kind", "What the item popup shows: number, state, or none for no popup", default="number"),
    param("states", "State labels", "value=label pairs, comma-separated, for the item popup's band of states"),
    param("wrap", "Wrap", "A long text wraps across the whole row of the grid instead of being cut", "BOOLEAN"),
    param("fontSize", "Font size", "The tile's base size, e.g. 1.1em to grow with its card; default 14px")]

PILL_SLIDER_PARAMS = [
    dict(param("item", "Item", "The number item the slider sets", required=True), context="item"),
    param("color", "Colour", "Device colour as #rrggbb", default="#78909c"),
    param("min", "Minimum", "The slider's lowest value", "DECIMAL", default="0"),
    param("max", "Maximum", "The slider's highest value", "DECIMAL", default="100"),
    param("step", "Step", "The slider's step", "DECIMAL", default="1"),
    param("unit", "Unit", "Unit on the label while dragging and of the command sent; must be the item's own (a "
          "difference in K sent to a °C item is taken as an absolute temperature)"),
    param("title", "Title", "Title above the slider", required=True),
    param("icon", "Icon", "The badge's icon, e.g. material:thermostat", default="material:tune"),
    param("ring", "Timer ring", "A ring around a timer icon instead of the icon, emptying as the item runs down to 0",
          "BOOLEAN"),
    param("ringFull", "Full ring", "What a full timer ring stands for, e.g. an expression on the minutes the timer was "
          "last set to; empty: the maximum"),
    param("value", "Value", "The value to show, usually an expression on the item", required=True),
    param("valueColor", "Value colour", "Colour of the value where it is not the device colour; empty: the text colour"),
    param("context", "Context", "A line under the title saying what the setting does, usually an expression"),
    param("marks", "Marks", "value=label pairs below the bar, separated by semicolons, e.g. 0=0;60=1 h;120=2 h"),
    param("opacity", "Opacity", "e.g. 0.6 while the device is off"),
    param("row", "Row", "A row of a page's or popup's controls, with their divider", "BOOLEAN")]

SWITCH_ITEM = dict(param("item", "Item", "The switch item", required=True), context="item")
POWER_PILL_PARAMS = [SWITCH_ITEM,
                     param("color", "Colour", "Device colour as #rrggbb, of the pill while on", default="#78909c"),
                     param("onText", "Text while on", "What the pill says while on, e.g. An · Lüften; usually an "
                           "expression", default="An")]
BOOST_PILL_PARAMS = [SWITCH_ITEM, param("title", "Title", "Name of the boost", default="Boost"),
                     param("icon", "Icon", "Icon, e.g. material:rocket_launch; a classic openHAB icon follows the "
                           "item's state", default="material:bolt"),
                     param("color", "Colour", "Device colour as #rrggbb", default="#fb8c00"),
                     param("running", "Text while on", "The line under the title while the boost runs; usually an "
                           "expression", default="läuft")]
STATE_BAR_PARAMS = [
    dict(param("item", "Item", "The item whose states the segments send", required=True), context="item"),
    param("options", "Options", "value=label pairs separated by semicolons, e.g. 1=Niedrig;2=Mittel;3=Hoch",
          required=True),
    param("color", "Colour", "Colour of the current segment as #rrggbb; may be an expression", default="#78909c"),
    param("byText", "Sized by text", "Segments as wide as their labels instead of equal widths", "BOOLEAN"),
    param("flex", "Flex", "CSS flex of the bar in a row, e.g. 1 1 240px"),
    param("width", "Width", "CSS width of the bar", default="100%")]
SWITCH_TILE_PARAMS = [SWITCH_ITEM, param("title", "Title", "Name of the plug or device", required=True),
                      param("icon", "Icon", "Icon, e.g. material:coffee (its state follows the item)"),
                      param("color", "Colour", "Colour of the tile while on as #rrggbb", default="#78909c"),
                      param("value", "Value", "A line under the name, e.g. the power; usually an expression"),
                      param("energy", "Second value", "A line under the value, e.g. today's energy; usually an "
                            "expression; empty: none"),
                      param("share", "Share", "A share in a pill beside the value, e.g. the device's share of the "
                            "house's power as 12 %; usually an expression; empty: none"),
                      param("shareOn", "Share lit", "Whether the share's pill is filled in a light shade of the "
                            "colour (else grey), e.g. while the device draws power; usually an expression")]
SWITCH_ROW_PARAMS = [
    dict(param("item", "Item", "The switch item", required=True), context="item"),
    param("title", "Title", "Name of the switch", required=True),
    param("icon", "Icon", "The icon, e.g. material:eco", default="material:power_settings_new"),
    param("color", "Colour", "The card's colour as #rrggbb, of the switch while on", default="#78909c"),
    param("offText", "Text while off", "Shown instead of Aus while off, e.g. when a pause ends")]

PILL_SWITCH_PARAMS = [
    dict(param("item", "Item", "The switch item", required=True), context="item"),
    param("title", "Title", "Name of the switch, in the pill", required=True),
    param("icon", "Icon", "Icon on the knob, of what it switches, e.g. material:shower",
          default="material:power_settings_new"),
    param("color", "Colour", "The card's colour as #rrggbb, of the pill while on", default="#78909c")]

FLOW_POWER = param("power", "Power", "The power in W; usually an expression on an item", required=True)
FLOW_LINK_PARAMS = [
    *[param(k, k, f"{'Start' if k[1] == '1' else 'End'} point's {k[0]} in the flow's viewBox", "DECIMAL", required=True)
      for k in ("x1", "y1", "x2", "y2")],
    param("color", "Colour", "The link's colour as #rrggbb; may be an expression", default="#78909c"), FLOW_POWER,
    param("forward", "Forward", "The dots run from (x1, y1) to (x2, y2) while it holds, else back; usually an "
          "expression", "BOOLEAN"),
    param("threshold", "Threshold", "The power in W above which the dots run", "DECIMAL", default="10")]
FLOW_NODE_PARAMS = [
    dict(param("kind", "Kind", "The device drawn", required=True), limitToOptions=True,
         options=[{"value": k, "label": k} for k in FLOW_KINDS]),
    param("x", "x", "Centre's x in the flow's viewBox", "DECIMAL", required=True),
    param("y", "y", "Centre's y in the flow's viewBox", "DECIMAL", required=True),
    dict(FLOW_POWER, required=False),
    param("soc", "State of charge", "The battery's state of charge in %; usually an expression", "DECIMAL"),
    param("frequency", "Compressor frequency", "The heat pump's compressor frequency in Hz, which turns its fan; "
          "usually an expression", "DECIMAL"),
    param("plugged", "Plugged in", "Whether the E-Car's charging cable is plugged in, which draws the cable; usually "
          "an expression", "BOOLEAN")]
WEATHER_ICON_PARAMS = [
    param("symbol", "Symbol", "The weather drawn: " + ", ".join(k for k, _ in WX_SYMBOLS) + "; usually an "
          "expression", required=True),
    param("day", "Day", "Whether the sun is up; false draws the moon; usually an expression", "BOOLEAN",
          default="true"),
    param("size", "Size", "Width and height in px", "INTEGER", default="36")]
APPLIANCE_KIND = dict(param("kind", "Kind", "The appliance drawn", required=True), limitToOptions=True,
                      options=[{"value": k, "label": k} for k, _ in APPLIANCE_FRONTS])
APPLIANCE_ICON_PARAMS = [
    APPLIANCE_KIND,
    param("running", "Running", "Whether it runs; usually an expression", "BOOLEAN"),
    param("progress", "Progress", "Program progress in %, filling the ring while it runs; empty: the ring pulses",
          "DECIMAL"),
    param("color", "Colour", "Colour of the ring as #rrggbb", default="#1e88e5"),
    param("size", "Size", "Width and height in px", "INTEGER", default="72")]
APPLIANCE_TILE_PARAMS = [
    APPLIANCE_KIND, param("title", "Title", "The appliance's name", required=True),
    param("popup", "Popup", "The uid of the page a tap opens as a popup", required=True),
    *[dict(param(key, key[:1].upper() + key[1:], f"Miele item {suffix}, e.g. "
                 f"miele_washing_machine{suffix}; set for a Miele machine"), context="item")
      for key, suffix in APPLIANCE_TILE_ITEMS.items()],
    dict(param("power", "Power item", "The plug's power item, for a machine without program data"), context="item"),
    dict(param("done", "Finished item", "Switch item that is on while the plug machine is finished"), context="item"),
    dict(param("since", "Running since item", "DateTime item holding since when the plug machine runs (UNDEF at rest)"),
         context="item")]


def widgets():
    """uid: (card, props parameters, tags) of every generated widget."""
    global TILE_HISTORY_REF
    ph = PLUG_PLACEHOLDERS
    TILE_HISTORY_REF = ph["history"]  # the plug widgets read the history item from their prop
    plug = {"plug-card": (plug_now_card(ph["prefix"], ph["icon"], ph["color"], ph["title"], ph["note"], ph["switch"]),
                          PLUG_PARAMS),
            "plug-power-card": (plug_power_card(ph["prefix"], ph["color"]), [PREFIX, COLOR]),
            "plug-energy-days-card": (plug_days_card(ph["prefix"], ph["color"]), [PREFIX, COLOR]),
            "plug-electric-card": (plug_electric_card(ph["prefix"], ph["title"]),
                                   [PREFIX, param("title", "Title", "Card title", default="Elektrisch")])}
    TILE_HISTORY_REF = TILE_HISTORY
    out = {}
    names = known_items()
    for uid, card_ in overview_cards().items():
        # the overview's charts start below their period buttons too, as the pages' do
        card_ = plots_below_controls(card_)
        props = {i: item_prop(i) for i in items_in(card_)}
        assert len(set(props.values())) == len(props), f"{uid}: two items share a prop name"
        params = [dict(param(p, names.get(i, (p, ""))[0], f"{names.get(i, ('', 'Item'))[1]} item", required=True),
                       context="item") for i, p in props.items()]
        out[uid] = (itemized(card_, props), params + CARD_PARAMS.get(uid, []), ["overview"])
    for uid, (card_, params) in plug.items():
        # the plug cards stand on the device pages, whose charts start below their period buttons
        out[uid] = (templated(plots_below_controls(card_)), params, ["plug"])
    out["item-popup"] = (templated(plots_below_controls(item_popup())), ITEM_POPUP_PARAMS, ["popup"])
    out["trip-popup"] = (trip_popup(), TRIP_POPUP_PARAMS, ["popup"])
    out["grid-peaks-month"] = (grid_peaks_month_popup(), GRID_PEAKS_POPUP_PARAMS, ["popup"])
    out["value-tile"] = (value_tile_widget(), VALUE_TILE_PARAMS, ["tile"])
    out["pill-slider"] = (pill_slider_widget(), PILL_SLIDER_PARAMS, ["slider"])
    out["switch-row"] = (switch_row_widget(), SWITCH_ROW_PARAMS, ["switch"])
    out["power-pill"] = (power_pill_widget(), POWER_PILL_PARAMS, ["switch"])
    out["boost-pill"] = (boost_pill_widget(), BOOST_PILL_PARAMS, ["switch"])
    out["state-bar"] = (state_bar_widget(), STATE_BAR_PARAMS, ["controls"])
    out["switch-tile"] = (switch_tile_widget(), SWITCH_TILE_PARAMS, ["switch"])
    out["flow-link"] = (flow_link_widget(), FLOW_LINK_PARAMS, ["flow"])
    out["flow-node"] = (flow_node_widget(), FLOW_NODE_PARAMS, ["flow"])
    out["appliance-icon"] = (appliance_icon_widget(), APPLIANCE_ICON_PARAMS, ["appliance"])
    out["appliance-tile"] = (appliance_tile_widget(), APPLIANCE_TILE_PARAMS, ["appliance"])
    out["weather-icon"] = (weather_icon_widget(), WEATHER_ICON_PARAMS, ["weather"])
    weather_day_ref()  # the forecast's day popup, a role widget like the quick popups
    for uid, (tree, props) in ROLE_WIDGETS.items():
        params = [dict(param(p, names.get(i, (p, ""))[0], f"{names.get(i, ('', 'Item'))[1]} item", required=True),
                       context="item") for i, p in props.items()]
        out[uid] = (itemized(tree, props), params, ["controls"])
    out["pill-switch"] = (pill_switch_widget(), PILL_SWITCH_PARAMS, ["switch"])
    for uid, (card_, _, _) in out.items():
        # the animations' stylesheet on every widget whose root takes one, for those shown outside a page (a popup);
        # an svg root (flow-node, flow-link, appliance-icon, weather-icon) is always inside a page or a widget with one
        if card_["component"] not in ("svg", "g"):
            with_anim_css(card_)
        assert not has_placeholder(str(card_)) and "1, 2, 3" not in str(card_), uid
        # references to other widgets carry names such as flow-node, which a group item may share, and the pages
        # a tap opens and the energy flow's node kinds are named after their device, as its group item is (weather,
        # heatpump, ventilation)
        text = re.sub(r'"(widget:[a-z0-9-]+|page:[a-z0-9_]+)"', '""', m.json.dumps(card_))
        text = re.sub(r'"(popup|kind)": "[a-z0-9_-]+"', '""', text)  # a node's kind is an option, not an item
        text = re.sub(r"props\.kind === '[a-z-]+'|\{\"value\": \"[a-z-]+\", \"label\": \"[a-z-]+\"\}", "", text)
        left = [n for n in names if re.search(r"(?<![A-Za-z0-9_])" + re.escape(n) + r"(?![A-Za-z0-9_])", text)]
        assert not left, f"{uid} still names items: {left[:5]}"
    return out


def has_chart(v):
    """Whether a component tree holds an oh-chart."""
    if isinstance(v, dict):
        return v.get("component") == "oh-chart" or any(has_chart(x) for x in v.values())
    if isinstance(v, list):
        return any(has_chart(x) for x in v)
    return False


def widget_entries(now):
    entries = {}
    for uid, (card_, params, tags) in widgets().items():
        tree = tooltips_designed(own_time_axes(copy.deepcopy(card_)))
        germanize(tree, MISSING_DE)
        if has_chart(tree) and PERIOD_MENU not in tree["config"].get("stylesheet", ""):
            tree["config"]["stylesheet"] = "\n".join(filter(None, [tree["config"].get("stylesheet"), PERIOD_MENU]))
        entries[uid] = {"class": "org.openhab.core.ui.components.RootUIComponent",
                        "value": {"uid": uid, "tags": ["generated", *tags],
                                  "props": {"parameters": params, "parameterGroups": []},
                                  "timestamp": timestamp(now), "component": tree["component"], "config": tree["config"],
                                  "slots": tree.get("slots", {})}}
    return entries


def migrate_widgets(d):
    """The generated widgets replace the ones generated before; widgets made in the UI stay."""
    d = {uid: w for uid, w in d.items() if "generated" not in w["value"].get("tags", [])}
    for uid, entry in widget_entries(datetime.datetime.now()).items():
        d = m.insert(d, uid, entry)
    return d


# ---------------------------------------------------------------- JSONDB edits

# pages that no longer exist, removed on every update
OBSOLETE_PAGES = ["dashboard",  # became the overview page
                  "flow_water_meter",  # the water meter left the energy flow
                  "proposals",  # control variants, decided
                  # overview design proposals, B2 adopted on every page (2026-10-08)
                  "harmony_a", "harmony_b", "harmony_b2", "harmony_c", "harmony_d", "harmony_e",
                  "widget_gallery",  # the widget repository's screenshots, put up by widget_gallery.py while they are taken
                  # the car's pictures in three variants, A built on the E-Auto's page (2026-11-14)
                  "preview_enyaq_a", "preview_enyaq_b", "preview_enyaq_c",
                  # the proposals of 2026-11-15 (order, frames, the title's band), adopted on every page
                  "vorschlag_overview", *(f"vorschlag_{uid}" for uid in DEVICE_PAGES),
                  "dashboard_smart_meter", "dashboard_battery", "dashboard_hot_water", "dashboard_pv", "dashboard_home",
                  "dashboard_power_meter", "dashboard_energy_storage", "dashboard_pv_days", "dashboard_energy_days",
                  "dashboard_outdoor", "dashboard_indoor", "dashboard_heatpump_dhw",
                  # popups of their own, replaced by the device pages they now open
                  "flow_photovoltaics", "flow_power_meter", "flow_heatpump", "flow_air_conditioning",
                  "flow_energy_storage", "flow_e_car", "hp_outdoor_unit", "hp_indoor_unit", "hp_valve", "hp_dhw_tank",
                  "hp_space_heating", "appliance_washing_machine_1", "appliance_washing_machine_2",
                  "appliance_tumble_dryer", "appliance_dishwasher", "forecast"]
def migrate_pages(d):
    now = datetime.datetime.now()
    if not sys.argv[1].startswith("update"):
        assert PAGE_UID not in d
    d = m.insert(d, PAGE_UID, page(now))
    for uid in OBSOLETE_PAGES:
        d.pop(uid, None)
    for uid, (title, blocks) in FLOW_POPUPS.items():
        config = {"label": title, "sidebar": False, "style": WIDE_POPUP_MARK, "stylesheet": WIDE_POPUP}
        d = m.insert(d, uid, layout_page(uid, config, plots_below_controls(blocks()), now))
    # the sun arc's popup, at MainUI's usual popup width
    d = m.insert(d, SUN_POPUP, layout_page(SUN_POPUP, {"label": "Sonnenbogen", "sidebar": False}, sun_popup_blocks(),
                                           now))
    # the e-car's km per day and month, opened by the odometer's tile (user, 2026-11-09)
    d = m.insert(d, KM_POPUP, layout_page(KM_POPUP, {"label": "Kilometer", "sidebar": False}, km_popup_blocks(), now))
    for uid, blocks in DEVICE_PAGES.items():  # the device pages, label, icon and sidebar order kept
        old = d[uid]["value"]["config"] if uid in d else NEW_PAGES[uid]
        config = {"label": old["label"], "icon": old.get("icon"), "order": old.get("order"), "sidebar": True,
                  "style": WIDE_POPUP_MARK, "stylesheet": WIDE_POPUP}
        d = m.insert(d, uid, layout_page(uid, config, blocks(), now))
    # the home page shows the overview alone: with all three model tabs hidden MainUI drops the tab bar
    d["home"]["value"]["config"]["hiddenModelTabs"] = ["locations", "equipment", "properties"]
    return d


def migrate_items(d):
    for item, lbl, _ in DAILY:
        assert item not in d, item
        d = m.insert(d, item, {"class": "org.openhab.core.items.ManagedItemProvider$PersistedItem",
                               "value": {"groupNames": [], "itemType": "Number:Energy", "tags": [],
                                         "label": lbl, "category": "energy"}})
    return d


def migrate_metadata(d):
    for item, *_ in DAILY:
        for ns, value, cfg in (("unit", "kWh", {}), ("stateDescription", " ", {"pattern": "%.2f %unit%"})):
            key = f"{ns}:{item}"
            assert key not in d, key
            d = m.insert(d, key, {"class": "org.openhab.core.items.Metadata",
                                  "value": {"key": {"segments": [ns, item], "uid": key}, "value": value,
                                            "configuration": dict(cfg)}})
    return d


def migrate_rules(d):
    assert RULE_UID not in d
    return m.insert(d, RULE_UID, {
        "class": "org.openhab.core.automation.dto.RuleDTO",
        "value": {
            "triggers": [
                {"id": "1", "configuration": {"cronExpression": "0 0/5 * * * ? *"}, "type": "timer.GenericCronTrigger"},
                {"id": "2", "configuration": {"cronExpression": "50 59 23 * * ? *"}, "type": "timer.GenericCronTrigger"},
            ],
            "conditions": [],
            "actions": [{"inputs": {}, "id": "3",
                         "configuration": {"script": RULE_SCRIPT, "type": "application/javascript"},
                         "type": "script.ScriptAction"}],
            "configuration": {},
            "configDescriptions": [],
            "templateState": "no-template",
            "uid": RULE_UID,
            "name": "Energy Daily Totals",
            "tags": [],
            "visibility": "VISIBLE",
            "description": "Keeps one point per day for PV yield, home consumption, grid import and grid export, for charts over weeks and years.",
        },
    })


FILES = {
    "uicomponents_ui_page.json": migrate_pages,
    "org.openhab.core.items.Item.json": migrate_items,
    "org.openhab.core.items.Metadata.json": migrate_metadata,
    "automation_rules.json": migrate_rules,
}


WIDGET_TEXT = {}  # widget uid: its json with that of the widgets it places, for the bent paths a stylesheet needs


def placed_text(text, data, seen=()):
    """text with the json of every widget it places (widget:<uid>), and theirs, from data (this file's widgets) or
    WIDGET_TEXT (the widgets' file, written before the pages')."""
    for uid in set(re.findall(r'"widget:([a-z0-9-]+)"', text)) - set(seen):
        own = WIDGET_TEXT.get(uid) or (m.json.dumps(data[uid]["value"]) if uid in data else "")
        text += placed_text(own, data, (*seen, uid))
    return text


def anim_css_in(data):
    """The stylesheets' placeholder replaced by the animations' stylesheet, complete once everything is built, each
    with the bent paths its own tree and the widgets it places run dots along."""
    def walk(node):
        if isinstance(node, dict):
            cfg = node.get("config")
            if isinstance(cfg, dict) and ANIM_PLACEHOLDER in str(cfg.get("stylesheet", "")):
                cfg["stylesheet"] = cfg["stylesheet"].replace(ANIM_PLACEHOLDER,
                                                              anim_css(placed_text(m.json.dumps(node), data)))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(data)
    for uid, entry in data.items():  # the widgets' file comes first: the pages place its widgets
        if entry.get("value", {}).get("component") != "oh-layout-page":
            WIDGET_TEXT[uid] = m.json.dumps(entry["value"])
    return data


def main():
    results = {}
    files = ({"uicomponents_ui_widget.json": migrate_widgets, "uicomponents_ui_page.json": migrate_pages}
             if sys.argv[1].startswith("update") else FILES)
    for name, fn in files.items():
        data, enc = m.detect(m.DB + name)
        results[name] = m.encode(anim_css_in(fn(data)), *enc)
        print(f"{name}: encoder html={enc[0]} newline={enc[1]} ok")
    if sys.argv[1] not in ("apply", "update-apply"):
        return
    for name, text in results.items():
        with open(m.DB + name, "w", encoding="utf-8") as f:
            f.write(text)
    print("written")


main()
