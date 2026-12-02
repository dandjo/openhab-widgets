#!/bin/bash
# every screenshot of the widget repository, into shots/v4/repo under the repository's names, in English as the
# repository publishes the widgets: through ui_proxy.py on 18081 (in front of the SSH tunnel on 18080), which hands the
# browser the English widgets and pages (given demo_day.py's output, at the end of a past day, as right after midnight
# every today reads close to nothing); needs the page widget_gallery (widget_gallery.py writes it, to be POSTed to
# ui:page). The energy flow, the
# heat pump card, the heating card and the weather page's warnings are shot with demo values (demo_flow.js: powers and
# states only, demo_heatpump.js, demo_weather.js, demo_appliances.js), set in the browser only
set -u
B=${BASE:-http://127.0.0.1:18081}/page
O=shots/v4; R=$O/repo; mkdir -p $O $R
step() { echo "$(date +%T) $*"; }
shot() { ls $O/$1-*-$2.png | head -1; }  # a card's screenshot by its title, whatever its place on the page
# the overview in its whole length, nothing cut off at the bottom (user, 2026-10-04)
# 1600 px wide, where Consumption Today lists its consumers in two columns (user, 2026-10-04)
step overview; python3 cdp_shot.py $B/overview $R/overview-light.png 16 1600 full >/dev/null
python3 cdp_shot.py $B/overview $R/overview-dark.png 16 1600 full dark >/dev/null
python3 cdp_shot.py $B/overview $R/overview-phone.png 16 390 full >/dev/null
step cards; python3 cdp_cards.py $B/overview $O/ov 1400 >/dev/null
python3 cdp_cards.py $B/overview $O/ovd 1400 dark >/dev/null
cp $(shot ov electricity-price) $R/electricity-price-card.png
cp $(shot ov switches) $R/switches-card.png
cp $(shot ov consumption-today*) $R/consumption-card.png; cp $(shot ov energy-per-day) $R/energy-days-card.png
cp $(shot ov pv-yield*) $R/pv-days-card.png; cp $(shot ov temperatures) $R/temperatures-card.png
cp $(shot ov peak-quarter-hour*) $R/peak-days-card.png
cp $O/ov-0-card.png $R/weather-card.png; cp $O/ovd-0-card.png $R/weather-card-dark.png
# 1600 px, where the consumers list shows each consumer's share beside its energy
python3 cdp_cards.py $B/overview $O/ovcons 1600 >/dev/null
cp $(shot ovcons consumption-today*) $R/consumption-card.png
# every animated GIF also in dark mode, animated as well (user, 2026-10-04)
step flow; PRE_JS=demo_flow.js FPS=20 python3 cdp_gif.py $B/overview 1 1400 $R/energy-flow-card.gif 6 light 1.5
PRE_JS=demo_flow.js FPS=20 python3 cdp_gif.py $B/overview 1 1400 $R/energy-flow-card-dark.gif 6 dark 1.5
# the heat pump is the overview's card 4 (weather, flow, switches, appliances before it; 5 until 2026-12-02)
step heatpump; PRE_JS=demo_heatpump.js FPS=20 python3 cdp_gif.py $B/overview 4 1400 $R/heatpump-card.gif 4 light 1
PRE_JS=demo_heatpump.js FPS=20 python3 cdp_gif.py $B/overview 4 1400 $R/heatpump-card-dark.gif 4 dark 1
# the heating card on the heat pump card's demo values: a space heating run, the tank not charging; at 1600 px, where
# its two tiles have room for the English pills (vs. yesterday is longer than zu gestern)
python3 cdp_cards_js.py $B/overview $O/ovhp-dark 1600 dark "$(cat demo_heatpump.js)" >/dev/null
python3 cdp_cards_js.py $B/overview $O/ovhp 1600 light "$(cat demo_heatpump.js)" >/dev/null
cp $(shot ovhp heating-hot-water) $R/heating-card.png; cp $(shot ovhp-dark heating-hot-water) $R/heating-card-dark.png
# the heating card stretches beside the taller column of Consumption Today and Energy per Day: cut the empty band below
# its content down to the 66 px the other cards keep there (2026-12-02)
python3 -c "
from PIL import Image
for f in ('$R/heating-card.png', '$R/heating-card-dark.png'):
    s = Image.open(f).convert('RGB'); w, h = s.size
    bg, page = s.getpixel((w // 2, h - 40)), s.getpixel((w // 2, h - 1))
    border = next(y for y in range(h - 1, 0, -1) if s.getpixel((w // 2, y)) != page)
    last = next(y for y in range(border - 3, 0, -1) if any(s.getpixel((x, y)) != bg for x in range(60, w - 60, 2)))
    cut = border - last - 66
    if cut > 0:
        t = Image.new('RGB', (w, h - cut)); t.paste(s.crop((0, 0, w, last + 30)), (0, 0))
        t.paste(s.crop((0, last + 30 + cut, w, h)), (0, last + 30)); t.save(f)"
# the appliances card's small tiles and the large ones of its popup (page flow_appliances, the README's appliance
# tile) on demo values (demo_appliances.js): two machines running, one done, one off
step appliances; python3 cdp_cards_js.py $B/overview $O/ovap 1400 light "$(cat demo_appliances.js)" >/dev/null
cp $(shot ovap appliances) $R/appliances-card.png
python3 cdp_cards_js.py $B/flow_appliances $O/fa 1400 light "$(cat demo_appliances.js)" >/dev/null
cp $(shot fa appliances) $R/appliance-tile.png
# the quick popups as the heat pump card's tiles and figures open them, each as tall as its content
step popups
for spec in "Heat Pump|Control|heatpump-control-quick" "Heat Pump|Indoor Unit|heatpump-indoor-quick" \
            "Heat Pump|Outdoor Unit|heatpump-outdoor-quick" "Heat Pump|Refrigerant|heatpump-refrigerant-quick" \
            "Heat Pump|Heating Circuit|heatpump-circuit-quick" "Heat Pump|Hot Water Tank|heatpump-tank-quick" \
            "Heat Pump|3-Way Valve|heatpump-valve-quick" "Heat Pump|Upper Floor|upper-floor-quick" \
            "Heat Pump|Ground Floor|ground-floor-quick" "Heat Pump|Electrical|heatpump-electric-quick" \
            "Heat Pump|Heat|heatpump-heat-quick" "Heat Pump|COP|heatpump-cop-quick"; do
  IFS='|' read -r card title name <<< "$spec"
  python3 cdp_elems.py $B/overview 1400 $O/quick "$(cat screenshot-js/quick_rect.js)('$name')" \
    "$(cat screenshot-js/quick.js)('$card', '$title', false)" >/dev/null
  cp $O/quick/$name.png $R/
done
step crops; python3 cdp_elems.py $B/heatpump 1400 $O/crops "$(cat screenshot-js/crops_hp.js)" >/dev/null
python3 cdp_elems.py $B/air_conditioning 1400 $O/crops "$(cat screenshot-js/crops_ac.js)" >/dev/null
python3 cdp_elems.py $B/heatpump 1400 $O/crops "$(cat screenshot-js/sliders.js)" >/dev/null
# the plug cards on the network's page: it draws ~100 W all day, so the power triangle shows at any moment
python3 cdp_elems.py $B/network 1400 $O/crops "$(cat screenshot-js/plugcards.js)" >/dev/null
for c in pill-switches power-pill switch-rows plug-cards; do cp $O/crops/$c.png $R/; done
# the switch rows' crop ends above the restart button below them
python3 -c "from PIL import Image; s = Image.open('$R/switch-rows.png'); s.crop((0, 0, s.size[0], s.size[1] - 10)).save('$R/switch-rows.png')"
python3 -c "
from PIL import Image
for parts, out in ((('boost-dhw', 'boost-ac'), 'boost-pills'), (('slider-dhw', 'slider-offset'), 'pill-sliders')):
    a, b = (Image.open('$O/crops/' + p + '.png') for p in parts)
    s = Image.new('RGB', (max(a.size[0], b.size[0]), a.size[1] + b.size[1]), 'white'); s.paste(a, (0, 0)); s.paste(b, (0, a.size[1]))
    s.save('$R/' + out + '.png')"
step popup; python3 cdp_tap.py $B/coffee_machine $R/item-popup.png "Energy today"
# the weather page's warnings and forecast at phone width, one card under the other, the warnings on demo values
step weather; python3 cdp_elems.py $B/weather 390 $O/weather "$(cat screenshot-js/forecast.js)" "$(cat demo_weather.js)" >/dev/null
python3 cdp_elems.py $B/weather 390 $O/weather-dark "$(cat screenshot-js/forecast.js)" "$(cat demo_weather.js)" dark >/dev/null
cp $O/weather/weather-forecast.png $R/; cp $O/weather-dark/weather-forecast.png $R/weather-forecast-dark.png
# a day of the forecast hour by hour, the popup tomorrow's row opens, as wide as on a wider screen
python3 cdp_elems.py $B/weather 1400 $O/wxday "$(cat screenshot-js/quick_rect.js)('weather-day')" \
  "$(cat screenshot-js/day_popup.js)(1)" >/dev/null
python3 cdp_elems.py $B/weather 1400 $O/wxday-dark "$(cat screenshot-js/quick_rect.js)('weather-day')" \
  "$(cat screenshot-js/day_popup.js)(1)" dark >/dev/null
cp $O/wxday/weather-day.png $R/; cp $O/wxday-dark/weather-day.png $R/weather-day-dark.png
# the e-car page's Škoda Enyaq card with its controls, charging and with the cable out, on demo values (demo_ecar.js,
# made-up trips; user, 2026-11-16), with the car's pictures where the installation has them (not in the repository)
step e-car
for scene in charging unplugged; do
  out=$([ $scene = unplugged ] && echo true || echo false)
  python3 cdp_elems.py $B/e_car 1400 $O/ecar-$scene "$(cat screenshot-js/ecar_cards.js)" "$(cat demo_ecar.js)($out)" \
    >/dev/null
  python3 cdp_elems.py $B/e_car 1400 $O/ecar-$scene-dark "$(cat screenshot-js/ecar_cards.js)" \
    "$(cat demo_ecar.js)($out)" dark >/dev/null
  python3 cdp_elems.py $B/e_car 390 $O/ecar-$scene-phone "$(cat screenshot-js/ecar_cards.js)" \
    "$(cat demo_ecar.js)($out)" >/dev/null
  for v in "" -dark -phone; do cp $O/ecar-$scene$v/e-car.png $R/e-car-$scene$v.png; done
done
if [ "${GALLERY:-1}" = 1 ]; then  # GALLERY=0 leaves the gallery's shots as they are
step gallery; python3 cdp_cards.py $B/widget_gallery $O/g900 900 >/dev/null
cp $O/g900-3-state-bar.png $R/state-bars.png; cp $O/g900-5-switch-tile.png $R/switch-tiles.png
cp $O/g900-6-value-tile.png $R/value-tiles.png
FPS=20 python3 cdp_gif.py $B/widget_gallery 0 900 $R/flow-node.gif 6 light 1.5
FPS=20 python3 cdp_gif.py $B/widget_gallery 1 900 $R/flow-link.gif 6 light 1.5
FPS=20 python3 cdp_gif.py $B/widget_gallery 2 900 $R/appliance-icon.gif 4 light 1.5
FPS=20 python3 cdp_gif.py $B/widget_gallery 0 900 $R/flow-node-dark.gif 6 dark 1.5
FPS=20 python3 cdp_gif.py $B/widget_gallery 1 900 $R/flow-link-dark.gif 6 dark 1.5
FPS=20 python3 cdp_gif.py $B/widget_gallery 2 900 $R/appliance-icon-dark.gif 4 dark 1.5
fi
step done; ls $R | wc -l
