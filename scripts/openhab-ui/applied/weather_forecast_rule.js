// The weather for the overview's weather bar and its forecast popup, from Open-Meteo (free, no key; CC BY 4.0) for
// Vienna at city level, as the sitemap's Meteoblue widget: the present weather as a symbol with day or night, today's
// and the next two days' minimum and maximum, and as JSON the next 61 hours from the running one and the five days
// from today. The model is GeoSphere's AROME Austria (2.5 km); it reaches about two and a half days ahead, so an hour
// or a day it does not cover comes from Open-Meteo's best match, a second request, which also gives the probability of
// precipitation that AROME lacks. The bar takes the present temperature from the heat pump's own sensor.
//
// Open-Meteo is overloaded for a few seconds at every full and half hour and then answers 503 with {error: true}, so
// the rule runs at :07 and :37, checks every answer and asks again up to twice. Hours and days are merged with the last
// run's by their time: what this run brings replaces the old, and an hour or a day it lacks keeps the last run's
// value, so a failed request never shortens the forecast; days before today are dropped.
//
// The weather is drawn as a symbol the rule works out itself, as Open-Meteo's WMO codes know four skies only, count
// thin high clouds (cirrus) as overcast though the sun shines through them, and give a day the worst of its hours, the
// night's included. The sky has five levels: clear, fair, partly, mostly (cloudy), overcast. A day's follows the share
// of its daylight the sun shines (from 85, 65, 40, 15 %), the present's and each hour's the cloud cover, the high
// clouds counted half (below 15, 40, 65, 90 %); an hour with thin high clouds alone is veil, and so is a day from
// 65 % of sunshine when at least half of its daylight hours are veil. Fog, rain (drizzle and
// showers too), snow and thunder come from the WMO code, only where they mark the weather: a day's fog below 30 % of
// sunshine, its precipitation and thunder from 1 mm, a precipitation day, an hour's while some falls. With the sun out
// as well (a day from 30 % of sunshine, an hour up to partly cloudy) they are showers: rain_sun, snow_sun, thunder_sun.
// Without sunshine or cloud layers the symbol follows the code alone.
//
// weather_hourly: [[epoch seconds, temperature °C, precipitation of the hour before in mm, wind km/h,
//                   wind direction ° (where it comes from, 0 north, 90 east), symbol, 1 by day or 0 by night], ...]
// weather_daily: [{t: epoch seconds of the day's midnight, sym: symbol, lo, hi: °C, p: precipitation mm,
//                  pp: probability of precipitation % (best match) or null, w: maximum wind km/h,
//                  wd: the day's dominant wind direction °, s: sunshine h,
//                  sp: sunshine in % of the daylight, the most the sun could shine}, ...]
// For the weather page's day popups, every hour and every quarter of an hour of the five days from today's midnight:
// weather_hourly_days: [[the seven fields of weather_hourly, probability of precipitation % (best match) or null,
//                        minutes of sunshine in the hour], ...]
// weather_quarter_hours: [[epoch seconds, temperature °C, precipitation of the quarter before in mm, wind km/h,
//                          wind direction °], ...]; AROME has its own quarter hours for about two and a half days,
//                          the best match's later ones are interpolated from its hours by Open-Meteo
// weather_snow_depth: the snow lying on the ground now by the best match in cm (AROME has none), for the rule
// huawei_optimizers, which reports a module that gives no voltage while snow lies as probably under snow
// the house's location from openHAB's own settings (Settings, Regional Settings), rounded to 2 decimals, about 1 km
// and finer than the weather models' grid, so that no coordinates stand in the script
const HERE = (() => {
  const point = osgi.getService('org.openhab.core.i18n.LocationProvider').getLocation();
  if (point === null) {
    throw new Error('no location set in openHAB (Settings, Regional Settings)');
  }
  return { lat: point.getLatitude().doubleValue().toFixed(2), lon: point.getLongitude().doubleValue().toFixed(2) };
})();
const BASE = `https://api.open-meteo.com/v1/forecast?latitude=${HERE.lat}&longitude=${HERE.lon}&timezone=Europe%2FVienna`
  + '&forecast_days=5&timeformat=unixtime'
  + '&current=weather_code,is_day,precipitation,cloud_cover_low,cloud_cover_mid,cloud_cover_high,snow_depth'
  + '&hourly=temperature_2m,precipitation,wind_speed_10m,wind_direction_10m,weather_code,is_day'
  + ',cloud_cover_low,cloud_cover_mid,cloud_cover_high,precipitation_probability,sunshine_duration'
  + '&minutely_15=temperature_2m,precipitation,wind_speed_10m,wind_direction_10m';
const DAILY = '&daily=weather_code,temperature_2m_min,temperature_2m_max,precipitation_sum,wind_speed_10m_max'
  + ',wind_direction_10m_dominant,sunshine_duration,daylight_duration';
const HOURS = 61;
const DAYS = 5;
const TRIES = 3;
const Thread = Java.type('java.lang.Thread');
const ZONE = Java.type('java.time.ZoneId').of('Europe/Vienna');
const Instant = Java.type('java.time.Instant');

// a day's true local midnight in epoch seconds, from Open-Meteo's stamp t of the day: Open-Meteo stamps every day
// with its local midnight at the one UTC offset of the moment asked, so across a switch of the clocks a day comes an
// hour off (asked on 24 October 2026 in summer time, 26 October came as 25 October 23:00 and was shown as a second
// Heute); 12 hours on, t lies in its day for certain. The stamp stays Open-Meteo's for looking values up
const midnight = (t) => Number(Instant.ofEpochSecond(t + 43200).atZone(ZONE).toLocalDate().atStartOfDay(ZONE)
  .toEpochSecond());

// an answer of Open-Meteo, or null: an error answer ({error: true, reason}) or one without its data is asked again,
// after 5 and 10 seconds
function get(name, query) {
  let reason = 'no answer';
  for (let n = 0; n < TRIES; n++) {
    if (n > 0) {
      Thread.sleep(5000 * n);
    }
    let answer = null;
    try {
      answer = JSON.parse(actions.HTTP.sendHttpGetRequest(BASE + query, 20000));
    } catch (e) {
      answer = null;
    }
    if (answer && !answer.error && answer.daily && answer.hourly) {
      return answer;
    }
    reason = (answer && answer.reason) || 'no answer';
  }
  console.warn('weather_forecast: ' + name + ' failed ' + TRIES + ' times: ' + reason);
  return null;
}

const round = (v, digits) => (v == null ? null : Math.round(v * 10 ** digits) / 10 ** digits);

// a field's value at time t, from the first model that has it
function value(models, part, field, t) {
  for (const model of models) {
    const block = model && model[part];
    const i = block && block.time ? block.time.indexOf(t) : -1;
    if (i >= 0 && block[field] && block[field][i] != null) {
      return block[field][i];
    }
  }
  return null;
}

const SKIES = ['clear', 'fair', 'partly', 'mostly', 'overcast'];
// a day's sky by the share of its daylight the sun shines, an hour's by its cloud cover in %
const skyBySun = (share) => SKIES[share >= 0.85 ? 0 : share >= 0.65 ? 1 : share >= 0.4 ? 2 : share >= 0.15 ? 3 : 4];
const skyByCover = (cover) => SKIES[cover < 15 ? 0 : cover < 40 ? 1 : cover < 65 ? 2 : cover < 90 ? 3 : 4];
// the sky of a WMO code alone, for want of sunshine or cloud layers
const skyByCode = (code) => ({0: 'clear', 1: 'fair', 2: 'partly'})[code] || 'overcast';
const isFog = (code) => code === 45 || code === 48;
// what falls by a WMO code: rain (drizzle and showers too), snow, thunder, or nothing
const fall = (code) => (code >= 95 ? 'thunder' : (code >= 71 && code <= 77) || code === 85 || code === 86 ? 'snow'
  : code >= 51 ? 'rain' : null);

// the present's or an hour's symbol: the sky from the cloud layers, the high ones counted half, veil for thin high
// clouds alone; fog as it comes; precipitation and thunder while some falls (wet), or as they come while that is
// unknown (null), as showers up to a partly cloudy sky
function hourSymbol(code, wet, low, mid, high) {
  if (code == null) {
    return null;
  }
  const layered = low != null && mid != null && high != null;
  const sky = layered ? skyByCover(Math.max(low, mid, high / 2)) : skyByCode(code);
  if (isFog(code)) {
    return 'fog';
  }
  const kind = fall(code);
  if (kind && wet !== false) {
    return layered && ['clear', 'fair', 'partly'].includes(sky) ? kind + '_sun' : kind;
  }
  return layered && Math.max(low, mid) < 15 && high >= 40 ? 'veil' : sky;
}

// a day's symbol: the sky from its sunshine, fog only below 30 % of it, precipitation and thunder from 1 mm, as
// showers from 30 % of sunshine, veil from 65 % of sunshine when at least half of its daylight hours are veil (veil,
// that share, or null while unknown); the code alone while the sunshine is unknown
function daySymbol(code, precipitation, sunshine, daylight, veil) {
  if (code == null || sunshine == null || !daylight) {
    return hourSymbol(code, null, null, null, null);
  }
  const share = sunshine / daylight;
  if (isFog(code) && share < 0.3) {
    return 'fog';
  }
  const kind = fall(code);
  if (kind && (precipitation == null || precipitation >= 1)) {
    return share >= 0.3 ? kind + '_sun' : kind;
  }
  if (share >= 0.65 && veil != null && veil >= 0.5) {
    return 'veil';
  }
  return skyBySun(share);
}

// the share of a day's daylight hours that are veil, from the model the day is taken from, or null without hours
function veilShare(model, t) {
  const h = model && model.hourly;
  if (!h || !h.time) {
    return null;
  }
  let light = 0;
  let veil = 0;
  h.time.forEach((ht, i) => {
    if (ht < t || ht >= t + 86400 || h.is_day[i] !== 1) {
      return;
    }
    light++;
    const p = h.precipitation[i];
    if (hourSymbol(h.weather_code[i], p == null ? null : round(p, 1) > 0, h.cloud_cover_low[i], h.cloud_cover_mid[i],
                   h.cloud_cover_high[i]) === 'veil') {
      veil++;
    }
  });
  return light ? veil / light : null;
}

// an hour's symbol and whether it is day, both from the first model with a code for it, the layers from that model
function hourSky(models, t) {
  for (const model of models) {
    const code = value([model], 'hourly', 'weather_code', t);
    if (code != null) {
      const v = (field) => value([model], 'hourly', field, t);
      const precipitation = v('precipitation');
      return [hourSymbol(code, precipitation == null ? null : round(precipitation, 1) > 0, v('cloud_cover_low'),
                         v('cloud_cover_mid'), v('cloud_cover_high')), v('is_day')];
    }
  }
  return [null, null];
}

// a whole day from one model: AROME while it covers the day's minimum and maximum, else the best match
function day(arome, best, t) {
  const complete = (model) => model && model.daily && model.daily.time
    && value([model], 'daily', 'temperature_2m_min', t) != null && value([model], 'daily', 'temperature_2m_max', t) != null;
  const model = complete(arome) ? arome : complete(best) ? best : null;
  if (!model) {
    return null;
  }
  const v = (field) => value([model], 'daily', field, t);
  const sunshine = v('sunshine_duration');
  const daylight = v('daylight_duration');
  return {t: midnight(t), sym: daySymbol(v('weather_code'), v('precipitation_sum'), sunshine, daylight, veilShare(model, t)),
          lo: round(v('temperature_2m_min'), 1), hi: round(v('temperature_2m_max'), 1),
          p: round(v('precipitation_sum'), 1), pp: value([best], 'daily', 'precipitation_probability_max', t),
          w: round(v('wind_speed_10m_max'), 0),
          wd: round(value([model, best], 'daily', 'wind_direction_10m_dominant', t), 0),
          s: sunshine == null ? null : round(sunshine / 3600, 1),
          sp: sunshine == null || !daylight ? null : Math.round(sunshine / daylight * 100)};
}

// the last run's list of an item, or none
function last(item) {
  try {
    const state = String(items.getItem(item).state);
    return state.startsWith('[') ? JSON.parse(state) : [];
  } catch (e) {
    return [];
  }
}

// this run's entries over the last run's, by their time, from `from` on, sorted, at most `count`
function merged(fresh, old, time, from, count) {
  const byTime = new Map();
  old.forEach((e) => byTime.set(time(e), e));
  fresh.forEach((e) => byTime.set(time(e), e));
  return [...byTime.values()].filter((e) => time(e) >= from).sort((a, b) => time(a) - time(b)).slice(0, count);
}

const arome = get('AROME', '&models=geosphere_arome_austria' + DAILY);
const best = get('best match', DAILY + ',precipitation_probability_max');
const models = [arome, best];

const current = models.map((m) => m && m.current).find((c) => c && c.weather_code != null);
if (current) {
  items.weather_symbol.postUpdate(hourSymbol(current.weather_code, current.precipitation == null ? null
    : current.precipitation > 0, current.cloud_cover_low, current.cloud_cover_mid, current.cloud_cover_high));
  items.weather_is_day.postUpdate(current.is_day ? 'ON' : 'OFF');
}
// in m, from the first model that has it; kept as it was when none has
const snow = models.map((m) => m && m.current && m.current.snow_depth).find((v) => v != null);
if (snow != null) {
  items.weather_snow_depth.postUpdate(Math.round(snow * 100) + ' cm');
}

// the times of a part (hourly, minutely_15) that either model gives, sorted
function timesOf(part) {
  const all = new Set();
  models.forEach((model) => ((model && model[part] && model[part].time) || []).forEach((t) => all.add(t)));
  return [...all].sort((a, b) => a - b);
}

// an hour's row: the seven fields of weather_hourly, then the probability of precipitation and the minutes of sunshine;
// null without a temperature
function hourRow(t) {
  const temp = value(models, 'hourly', 'temperature_2m', t);
  if (temp == null) {
    return null;
  }
  const [symbol, isDay] = hourSky(models, t);
  const sunshine = value(models, 'hourly', 'sunshine_duration', t);
  return [t, round(temp, 1), round(value(models, 'hourly', 'precipitation', t), 1),
          round(value(models, 'hourly', 'wind_speed_10m', t), 0),
          round(value(models, 'hourly', 'wind_direction_10m', t), 0), symbol, isDay,
          value([best], 'hourly', 'precipitation_probability', t), sunshine == null ? null : Math.round(sunshine / 60)];
}

// a quarter hour's row, null without a temperature
function quarterRow(t) {
  const temp = value(models, 'minutely_15', 'temperature_2m', t);
  return temp == null ? null : [t, round(temp, 1), round(value(models, 'minutely_15', 'precipitation', t), 2),
                                round(value(models, 'minutely_15', 'wind_speed_10m', t), 0),
                                round(value(models, 'minutely_15', 'wind_direction_10m', t), 0)];
}

if (arome || best) {
  // the days from today's midnight, as the answer gives it
  const times = ((best && best.daily) || arome.daily).time.slice(0, DAYS);
  const today = midnight(times[0]);

  const hour = Math.floor(Date.now() / 3600000) * 3600;
  const fresh = [];
  for (let k = 0; k < HOURS; k++) {
    const row = hourRow(hour + k * 3600);
    if (row) {
      fresh.push(row.slice(0, 7));
    }
  }
  const hourly = merged(fresh, last('weather_hourly'), (h) => h[0], hour, HOURS);
  if (hourly.length) {
    items.weather_hourly.postUpdate(JSON.stringify(hourly));
  }

  // every hour and quarter hour of the five days; a day of 25 hours when the clocks go back
  const days = merged(timesOf('hourly').filter((t) => t >= today).map(hourRow).filter((r) => r),
                      last('weather_hourly_days'), (h) => h[0], today, DAYS * 25);
  if (days.length) {
    items.weather_hourly_days.postUpdate(JSON.stringify(days));
  }
  const quarters = merged(timesOf('minutely_15').filter((t) => t >= today).map(quarterRow).filter((r) => r),
                          last('weather_quarter_hours'), (q) => q[0], today, DAYS * 100);
  if (quarters.length) {
    items.weather_quarter_hours.postUpdate(JSON.stringify(quarters));
  }

  // the days kept from before by their true midnight too, so a day stamped an hour off before is replaced
  const daily = merged(times.map((t) => day(arome, best, t)).filter((d) => d),
                       last('weather_daily').map((d) => ({...d, t: midnight(d.t)})), (d) => d.t, today, DAYS);
  if (daily.length) {
    items.weather_daily.postUpdate(JSON.stringify(daily));
  }
  // the bar's three days by their date: today, tomorrow and the day after
  for (let i = 0; i < 3; i++) {
    const d = daily.find((x) => x.t === midnight(times[i]));
    if (d && d.lo != null && d.hi != null) {
      items['weather_day' + i + '_min'].postUpdate(d.lo + ' °C');
      items['weather_day' + i + '_max'].postUpdate(d.hi + ' °C');
    }
  }
} else {
  console.warn('weather_forecast: no forecast from Open-Meteo, the last one stays');
}
