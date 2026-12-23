"""German → English for the texts of the generated widgets and of the pages in the repository's screenshots (en.py).
Keys are the cores of texts: spaces and separators at their ends are kept around the English. Item labels come from
the English originals in labels_export.json where an item is older than the German labels (en.py); the items made
since are below."""

EN = {
    # cards, pages, sections
    "Übersicht": "Overview", "Steuerung": "Controls", "Energiefluss": "Energy Flow", "Haushaltsgeräte": "Appliances",
    "Schalter": "Switches", "Heizung & Warmwasser": "Heating & Hot Water", "Strompreis": "Electricity Price",
    "Wärmepumpe": "Heat Pump", "Energie pro Tag": "Energy per Day",
    "Ø Leistung pro Tag": "Ø Power per Day", "PV-Ertrag pro Tag": "PV Yield per Day",
    "PV-Ertrag": "PV yield", "Temperaturen": "Temperatures", "Temperaturen heute": "Temperatures today",
    "Verbrauch heute": "Consumption Today", "Widget-Galerie": "Widget Gallery", "Regelung": "Control",
    "Geräte": "Appliances", "Zählerstände": "Meter readings",
    "Wäsche & Geschirr": "Laundry & Dishes", "Terrasse & Fahrräder": "Terrace & Bicycles", "Terrasse": "Terrace",
    "Fahrräder": "Bicycles", "Medien": "Media", "Weitere Verbraucher": "Other consumers",
    "Büros": "Offices", "Kaffee": "Coffee", "Verbraucher": "Consumers", "Sollwerte": "Setpoints", "Modi": "Modes",
    "Verlauf": "History", "Vorhersage": "Forecast", "Warnungen": "Warnings", "Weitere Quellen": "More sources",
    # the device pages' headings and what their order added (2026-11-15)
    "Technik": "Technical", "Jetzt und heute": "Now and today", "Verlauf und Technik": "History and technical",
    "Heute und Technik": "Today and technical", "Heute und Verlauf": "Today and history",
    "Strom heute": "Electricity today", "Strom heute und pro Tag": "Electricity today and per day",
    "Laden zu Hause": "Charging at home", "Anteil am Hausverbrauch": "Share of the house's consumption",
    "Zähler": "Counters", "Gerät · Wetterstation": "Device · Weather station", "von": "of",
    "Gerät · Außenmodul": "Device · Outdoor module",
    # the weather page's day popup
    "Stunden": "Hours", "Verlauf in Viertelstunden": "Quarter hours",
    "Für diesen Tag liegen noch keine Stunden vor.": "No hours for this day yet.",
    "Viertelstunden von GeoSphere AROME Austria für etwa zweieinhalb Tage, danach aus dem Best Match von Open-Meteo, "
    "aus seinen Stunden gemittelt; die Regenwahrscheinlichkeit aus dem Best Match.":
        "Quarter hours from GeoSphere AROME Austria for about two and a half days, then from Open-Meteo's best match, "
        "interpolated from its hours; the probability of precipitation from the best match.",
    "Alle Details": "All details", "Öffnen": "Open",
    # energy flow
    "Eigenverbrauch": "Self-consumption", "Autarkie": "Self-sufficiency", "heute": "today", "kWh heute": "kWh today",
    "Bezug": "Import", "Einsp.": "Export", "Entl.": "Disch.", "Gel.": "Chg.", "Akku": "Battery", "ruht": "idle",
    "entlädt": "discharging", "Entladeleistung": "Discharging power", "Ruht": "Idle",
    "kWh nutzbar": "kWh usable", "kWh frei": "kWh free", "aus um": "off at", "Automatik ab": "automatic from",
    "Timer bis": "timer until", "vergangen": "elapsed", "übrig": "left", "fertig um": "done at",
    "Fertig um": "Done at", "Aus PV": "From PV",
    "Aus dem Netz": "From the grid", "aus PV": "from PV", "aus dem Netz": "from the grid", "Haus": "Home",
    "Herkunft": "Source",
    "Strompreis gesamt": "Electricity price", "Läuft": "Running", "nichts": "nothing", "lädt": "charging",
    "CO₂": "CO₂", "Luftfeuchtigkeit": "Humidity", "Stufe": "Level", "Timer": "Timer", "Geschirrspüler": "Dishwasher",
    # "Washer", not "Washing Machine": the bold name fits the appliances' small tiles (user, 2026-12-04)
    "Waschmaschine 1": "Washer 1", "Waschmaschine 2": "Washer 2",
    "Wäschetrockner": "Tumble Dryer", "Kühlschrank": "Refrigerator", "Kaffeemaschine": "Coffee Machine",
    "Netzwerk": "Network", "Büro 1": "Office 1", "Büro 2": "Office 2", "Wohnzimmer Medien": "Living Room Media",
    "Fahrradakkus": "Bicycle Batteries", "E-Bikes": "E-Bikes", "Terrassenlicht": "Terrace Light", "E-Auto": "E-Car",
    "Batteriespeicher": "Battery", "Stromzähler": "Power Meter", "Photovoltaik": "Photovoltaics", "Lüftung": "Ventilation",
    "Klimaanlage": "Air Conditioner", "Steckdose": "Plug", "Nous Steckdose": "Nous Plug",
    # heat pump
    "Außengerät": "Outdoor Unit", "Innengerät": "Indoor Unit", "3-Wege-Ventil": "3-Way Valve", "Ventil": "Valve",
    "Kältemittel": "Refrigerant", "Heizkreis": "Heating Circuit", "Warmwasserspeicher": "Hot Water Tank",
    "Obergeschoss": "Upper Floor", "Erdgeschoss": "Ground Floor", "Heizkörper": "Radiators", "Keller": "Basement",
    "Fußbodenheizung": "Floor Heating", "Elektrisch": "Electrical", "Wärme": "Heat", "Strom": "Electricity",
    "Strom heute": "Electricity today", "Wärme heute": "Heat today", "Heizung": "Heating", "Warmwasser": "Hot water",
    "Standby": "Standby", "Gesamt": "Total", "COP Heizung": "COP heating", "COP WW": "COP DHW",
    "COP Warmwasser": "COP hot water", "COP gesamt": "COP total", "COP pro Tag": "COP per day", "Tages-COP": "Daily COP",
    "Tages-COP Heizung": "Daily COP heating", "Tages-COP Warmwasser": "Daily COP hot water", "Abtauen": "Defrost",
    "Betrieb": "Operation", "Heizen": "Heating", "Laden": "Charging", "Zusatzheizung": "Booster heater",
    "Zusatzheizung Speicher": "Booster heater", "Heizstab": "Backup heater", "Heizstab Stufe 1": "Backup heater step 1",
    "Heizstab Stufe 2": "Backup heater step 2", "Warmwasserladung": "Hot water charge",
    "WW fertig um": "DHW done at", "seit": "since", "Läuft seit": "Running since", "noch": "left",
    "läuft seit": "on since",  # appliances' small tiles: "running since 19:56" overflows a 172-px tile
    "Heizen seit": "Heating since", "Laden seit": "Charging since", "Außen": "Outdoor", "Innen": "Indoor",
    "außen": "outdoor", "Außenluft": "Outdoor air", "Außentemperatur": "Outdoor temperature", "Raum": "Room",
    "Raumtemperatur": "Room temperature", "Raum Sollwert": "Room setpoint", "Vorlauf": "Flow", "Rücklauf": "Return",
    "Vorlauf-Soll": "Flow target", "VL-Soll": "Flow target", "Vorlauf Sollwert": "Flow setpoint", "Vorlauf Sollwert (Zusatz": "Flow setpoint (add",
    "Vorlauf nach Heizstab": "Flow after backup heater", "Vorlauf vor Heizstab": "Flow before backup heater",
    "Vorlauf-Offset": "Flow offset", "Soll": "Target", "Warmwasser Soll": "Hot water target",
    "Warmwasser Sollwert": "Hot water setpoint", "Warmwasser-Boost": "Hot water boost", "Durchfluss": "Flow rate",
    "Druck": "Pressure", "Wasserdruck": "Water pressure", "Kältemitteldruck": "Refrigerant pressure",
    "Kältemittel flüssig": "Refrigerant liquid", "Flüssig": "Liquid", "Flüssigkeit": "Liquid",
    "Flüssigkeitstemperatur": "Liquid temperature", "Heißgas": "Hot gas", "Heißgas Soll": "Hot gas target",
    "Soll-Heißgas": "Hot gas target", "Verdichter": "Compressor", "Verdichterfrequenz": "Compressor frequency",
    "Wärmetauscher": "Heat exchanger", "Wärmetauscher Mitte": "Heat exchanger middle", "Umwälzpumpe": "Circulation pump",
    "Umwälzpumpe Signal": "Circulation pump signal", "Elektrische Leistung": "Electrical power",
    "Heizleistung": "Heat output", "Heizleistung Heizung": "Heat output heating",
    "Heizleistung Warmwasser": "Heat output hot water", "Heizleistung nach Heizstab": "Heat output after backup heater",
    "Heizleistung vor Heizstab": "Heat output before backup heater", "Leistung": "Power", "Leistung heute": "Power today",
    "Leistung ohne Heizstab": "Power without backup heater", "Leistung aufgeteilt": "Power split",
    "Strom nach Zweck": "Electricity by use", "Wärme nach Zweck": "Heat by use", "Wärme Heizung": "Heat heating",
    "Wärme Warmwasser": "Heat hot water", "Elektrisch Heizung": "Electrical heating", "Strom Heizung": "Electricity heating", "Heizwärme": "Space heat",
    "Elektrisch Warmwasser": "Electrical hot water", "Elektrisch Standby": "Electrical standby",
    "Elektrisch heute": "Electrical today", "Elektrisch · Shelly EM": "Electrical · Shelly EM",
    "Elektrisch · Nous Steckdose": "Electrical · Nous Plug",
    "Heizbetrieb": "Space heating", "Heizbetrieb heute": "Space heating today", "Heizkreis heute": "Heating circuit today",
    "Außengerät heute": "Outdoor unit today", "Außengerät Betrieb": "Outdoor unit operation",
    "Innengerät heute": "Indoor unit today", "Innengerät Betrieb": "Indoor unit operation",
    "Kältemittel heute": "Refrigerant today", "3-Wege-Ventil heute": "3-way valve today",
    "Warmwasserspeicher heute": "Hot water tank today", "Betrieb heute": "Operation today", "Speicher": "Tank",
    "Speicher Eco-Modus": "Tank eco mode", "Speicher Komfortmodus": "Tank comfort mode", "Smart Grid": "Smart Grid",
    "Empfehlung": "Recommended", "Sperre": "Blocked", "Frei": "Free", "Zwang": "Forced", "Automatik": "Automatic",
    "Automatik aus": "Automatic off", "Automatik pausiert bis": "Automatic paused until",
    "Automatik regelt": "Automatic controls", "Automatik regelt die Stufe": "Automatic controls the level",
    "Heizung aus": "Heating off", "System aus": "System off", "Nachheizen": "Reheat", "Notbetrieb": "Emergency mode",
    "Frostschutz": "Frost protection", "Flüstermodus": "Whisper mode", "Geräuscharmer Betrieb": "Low-noise operation",
    "Druckausgleich": "Pressure equalisation", "Drucksensor Temperatur": "Pressure sensor temperature",
    "Ölrückführung": "Oil return", "Anlaufsteuerung": "Start-up control", "Anforderungssignal": "Demand signal",
    "Thermostatschalter": "Thermostat switch", "Thermoschutz Heizstab": "Backup heater thermal protection",
    "Thermoschutz Zusatzheizung": "Booster heater thermal protection", "Soll-Spreizung Heizen": "Target delta heating",
    "Fehlercode": "Error code", "Inverter Strom": "Inverter current", "Stellung": "Position", "Befehl": "Command",
    "Nicht gemessen": "Not measured", "Neustart-Standby": "Restart standby", "Fühler der Wärmepumpe": "Heat pump sensor",
    "volle Leistung": "full power", "schaltet um": "switching", "von 3": "of 3",
    "Solltemperatur": "Target temperature", "Temperatur": "Temperature", "Starten": "Start", "Stoppen": "Stop",
    "{s0|Außen} · {s1|Wärmetauscher}": "{s0|Outdoor} · {s1|Heat exchanger}",
    "{s0|Heißgas} · {s1|Soll gestrichelt}": "{s0|Hot gas} · {s1|Target dashed}",
    "{s0|Temperatur} · {s1|Soll gestrichelt}": "{s0|Temperature} · {s1|Target dashed}",
    "{s0|Vorlauf} · {s1|Rücklauf}": "{s0|Flow} · {s1|Return}",
    "Soll gestrichelt": "Target dashed",
    "{s0|Heizstab} · {s1|Zusatzheizung}": "{s0|Backup heater} · {s1|Booster heater}",
    "Ventil auf Warmwasser": "Valve on hot water", "Auf Warmwasser": "On hot water",
    "Space=Heizung,DHW=Warmwasser": "Space=Heating,DHW=Hot water",
    "Heating=Heizen,Heating + DHW=Heizen + Warmwasser,DHW=Warmwasser,Stop=Stopp":
        "Heating=Heating,Heating + DHW=Heating + Hot water,DHW=Hot water,Stop=Stop",
    "Heating=Heizen,Fan Only=Nur Lüfter,Cooling=Kühlen,Defrost=Abtauen,Stop=Stopp":
        "Heating=Heating,Fan Only=Fan only,Cooling=Cooling,Defrost=Defrost,Stop=Stop",
    "ON=An,OFF=Aus": "ON=On,OFF=Off", "an": "on", "aus": "off", "bis": "until", "jetzt": "now", "morgen": "tomorrow", "teuerste": "priciest",
    "Woher der Strom jetzt kommt": "Where the power comes from now",
    "Wohin der PV-Strom jetzt geht": "Where the PV power goes now",
    "0=Normal;1=Sperre;2=Empfehlung;3=Befehl": "0=Normal;1=Blocked;2=Recommended;3=Forced",
    "1=Niedrig;2=Mittel;3=Hoch": "1=Low;2=Medium;3=High",
    "A=Auto;H=Heizen;C=Kühlen;D=Entfeuchten;F=Lüften": "A=Auto;H=Heating;C=Cooling;D=Drying;F=Fan",
    "Q=Leise;A=Auto;1=1;2=2;3=3;4=4;5=5": "Q=Quiet;A=Auto;1=1;2=2;3=3;4=4;5=5",
    # air conditioner, ventilation, switches
    "An": "On", "Aus": "Off", "Modus": "Mode", "Lüfter": "Fan", "Lüfterdrehzahl": "Fan speed", "Luftstrom": "Airflow",
    "Leise": "Quiet", "Komfort": "Comfort", "Eco": "Eco", "Boost": "Boost", "Auto": "Auto",
    "Kühlen": "Cooling", "Entfeuchten": "Drying", "Lüften": "Fan", "Schwenken H": "Swing H", "Schwenken V": "Swing V",
    "Schwenken horizontal": "Swing horizontal", "Schwenken vertikal": "Swing vertical", "läuft bis": "running until",
    "läuft ohne Timer": "running without timer", "beim Einschalten 6 h": "6 h when switched on",
    "Faikout neu starten": "Restart Faikout", "Faikout Perfera neu starten?": "Restart Faikout Perfera?",
    "Neu starten": "Restart", "Neustart gesendet": "Restart sent", "Niedrig": "Low", "Mittel": "Medium", "Hoch": "High",
    "Popup": "Popup", "Status": "Status", "Geräteleistung": "Unit power",
    # appliances
    "läuft": "running", "fertig": "done", "Phase": "Phase", "Programm": "Program", "läuft · Speicher": "running · tank",
    "läuft · 45": "running · 45", "läuft · 70": "running · 70", "läuft, ohne Fortschritt": "running, no progress",
    # plugs
    "Energie": "Energy", "Energie heute": "Energy today", "Energie gesamt": "Energy total", "Spannung": "Voltage",
    "Scheinleistung": "Apparent power", "Blindleistung": "Reactive power", "Leistungsfaktor": "Power factor",
    # price
    "Günstigste": "Cheapest", "Günstigste Stunde": "Cheapest hour", "pro kWh gesamt": "per kWh all-in",
    "Gesamtpreis": "All-in price", "Gesamt netto": "Total net", "Markt brutto": "Market gross", "Markt netto": "Market net",
    # consumption, daily energy, calendar, temperatures
    "Ø pro Tag": "Ø per day", "Tag": "Day", "Jahr": "Year", "Monate": "Months", "Halbjahre": "Half-years",
    "Balken": "Bars", "Jetzt": "Now", "Heute": "Today",
    "Spitzen-Viertelstunde pro Tag": "Peak Quarter-Hour per Day", "Tagesspitze": "Daily peak",
    "Monatsspitze": "Monthly peak", "Ø Tagesspitze": "Ø daily peak", "Netz-Spitzenlast des Tages": "Grid Peak of the Day",
    "Jänner": "January", "Februar": "February", "März": "March", "April": "April", "Mai": "May", "Juni": "June",
    "Juli": "July", "August": "August", "September": "September", "Oktober": "October", "November": "November",
    "Dezember": "December", "Jän": "Jan", "Mär": "Mar", "Okt": "Oct", "Dez": "Dec",
    # weather
    "Niederschlag": "Precipitation", "Wind": "Wind", "Warnstufe": "Warning level",
    "Meteoblue · 5 Tage": "Meteoblue · 5 days", "Prognose für Wien bei wetter.orf.at": "Forecast for Vienna at wetter.orf.at",
    "Die Außentemperatur der Leiste misst der Sensor der Wärmepumpe. Vorhersage von Open-Meteo.com (CC BY 4.0), "
    "Modell GeoSphere AROME Austria, spätere Stunden und Tage sowie die Regenwahrscheinlichkeit aus dem Best Match; "
    "Warnungen von GeoSphere Austria (warnungen.zamg.at).":
        "The bar's outdoor temperature comes from the heat pump's sensor. Forecast by Open-Meteo.com (CC BY 4.0), model "
        "GeoSphere AROME Austria, later hours and days and the probability of rain from Best Match; warnings by "
        "GeoSphere Austria (warnungen.zamg.at).",
    # prop descriptions with German examples
    "Text beside the ring, e.g. Eigenverbrauch": "Text beside the ring, e.g. Self-consumption",
    "What the pill says while on, e.g. An · Lüften; usually an expression":
        "What the pill says while on, e.g. On · Fan; usually an expression",
    "value=label pairs separated by semicolons, e.g. 1=Niedrig;2=Mittel;3=Hoch":
        "value=label pairs separated by semicolons, e.g. 1=Low;2=Medium;3=High",
    # item labels of the items made after the German labels (older ones come from labels_export.json)
    "ESPAltherma Elektrische Leistung Heizstab": "ESPAltherma Electrical Power Backup Heater",
    "ESPAltherma Elektrische Leistung Zusatzheizung": "ESPAltherma Electrical Power Booster Heater",
    "Klimaanlage Geräteenergie heute": "Air Conditioning Unit Energy Today",
    "Klimaanlage Geräteenergie gesamt": "Air Conditioning Unit Energy Total",
    "Klimaanlage Timer eingestellt": "Air Conditioning Timer Set", "Lüftung Timer eingestellt": "Ventilation Timer Set",
    "Waschmaschine 2 läuft seit": "Washer 2 Running Since", "Wetter": "Weather",
    "Wetter Stundenprognose": "Weather Hourly Forecast", "Wetter Tag": "Weather Day",
    "Wetter Stunden der fünf Tage": "Weather Hours of the Five Days",
    "Wetter Viertelstunden der fünf Tage": "Weather Quarter Hours of the Five Days",
    "Wetter Tagesprognose": "Weather Daily Forecast", "Wetter aktuell": "Weather Current",
    "Wetter heute Max.": "Weather Today Max.", "Wetter heute Min.": "Weather Today Min.",
    "Wetter morgen Max.": "Weather Tomorrow Max.", "Wetter morgen Min.": "Weather Tomorrow Min.",
    "Wetter übermorgen Max.": "Weather Day After Tomorrow Max.", "Wetter übermorgen Min.": "Weather Day After Tomorrow Min.",
    "Wetterwarnung": "Weather Warning", "Wetterwarnung Stufe": "Weather Warning Level", "Wetterwarnungen": "Weather Warnings",
    "Wärmepumpe 3-Wege-Ventil als Zahl (1 = Warmwasser)": "Heatpump Three-Way Valve as Number (1 = DHW)",
    "Wärmepumpe Abtauen als Zahl (1 = Abtauen)": "Heatpump Defrost as Number (1 = Defrost)",
    "Wärmepumpe Heizung läuft seit": "Heatpump Heating Running Since",
    "Wärmepumpe Warmwasser fertig um": "Heatpump DHW Done At", "Wärmepumpe Warmwasser lädt seit": "Heatpump DHW Charging Since",
    # the consumers' ranking, the price card's sentences, the day against yesterday, the day on one axis (2026-12-22)
    "kWh heute, das Größte oben": "kWh today, largest first", "Nichts verbraucht": "Nothing used",
    "farbig der Unterschied zu gestern": "difference to yesterday in colour",
    "gerade teuer": "expensive now", "gerade mittel": "average now", "gerade günstig": "cheap now",
    "Noch keine Preise für die nächsten Stunden": "No prices for the next hours yet",
    "Günstiger wird es nicht, am besten bis": "It gets no cheaper, best until",
    "Von": "From", "Morgen von": "Tomorrow from", "kostet es rund": "it costs about", "ct weniger": "ct less",
    "Viel günstiger wird es in den nächsten Stunden nicht":
        "It gets hardly cheaper in the next hours",
    "Strompreis der nächsten 24 Stunden": "Electricity price over the next 24 hours",
    "EEG-Überschuss: in den nächsten Tagen keiner erwartet":
        "Community surplus: none expected in the next days",
    "Verbrauch heute und gestern": "Consumption Today and Yesterday", "Tagesverlauf": "Day Timeline",
    "bis jetzt": "so far", "so viel wie gestern um diese Zeit": "as much as yesterday at this time",
    "kWh mehr als gestern um diese Zeit": "kWh more than yesterday at this time",
    "kWh weniger als gestern um diese Zeit": "kWh less than yesterday at this time",
    "Vor allem": "Mainly", "und": "and", "nicht Gemessenes": "unmetered use",
    "Entladen": "Discharged", "Geladen": "Charged", "< 0,1": "< 0.1",
    "um": "at", "kWh pro Tag": "kWh per day", "PV-Prognose": "PV forecast", "Prognose gestrichelt": "Forecast dashed",
    "Wärmepumpe: Heizung": "Heat pump: heating",
}

    # the value tiles of the device pages, plug cards, overview cards and the heat pump card's popups (2026-10-06)
EN.update({"auffällig": "elevated", "außerhalb": "outside", "behaglich": "comfortable", "feucht": "humid",
           "gering": "low", "gestern": "yesterday", "Gestern": "Yesterday", "gut": "good", "mäßig": "moderate", "trocken": "dry",
           "unbedenklich": "harmless", "zu feucht": "too humid", "zu hoch": "too high", "zu niedrig": "too low",
           "zu trocken": "too dry", "unter Soll": "below target", "über Soll": "above target",
           "kein Soll": "no target", "keine Last": "no load", "noch kein Betrieb heute": "not running yet today",
           "seit Zählerbeginn": "since the meter started", "von 16 A": "of 16 A", "von 74 Hz": "of 74 Hz",
           "zu gestern": "vs. yesterday", "Pkt. zu gestern": "pts vs. yesterday", "Ø 7 Tage": "7-day avg.",
           "g/m³ · innen": "g/m³ · indoors", "Heißgas gegen Soll": "Hot gas vs. target",
           "Heute nach Zweck": "Today by purpose", "Jetzt nach Zweck": "Now by purpose",
           "Kachel-Verlauf": "Tile history", "Leistungsdreieck": "Power triangle", "Luft · Tauscher": "Air · exchanger",
           "Lüften befeuchtet": "Airing dampens", "Lüften neutral": "Airing neutral", "Lüften trocknet": "Airing dries",
           "Raumklima · Feuchte": "Room climate · humidity", "Reichweite der Ladung heute": "Range of today's charge",
           "Strom → Wärme heute": "Electricity → heat today", "Strom → Wärme jetzt": "Electricity → heat now",
           "Wärme jetzt": "Heat now", "Temperatur oben": "Temperature at the top", "Umwelt": "Ambient",
           "Vorlauf gegen Soll": "Flow vs. target", "Vorlauf → Rücklauf": "Flow → return",
           "absolut": "absolute", "innen": "indoor", "vor": "before", "nach": "after", "Ist": "Actual",
           "kein Fehler": "no error", "noch keine Wärme heute": "no heat yet today", "Raum und außen": "Room and outdoor",
           "Raum gegen Soll": "Room vs. target", "Warmwasser gegen Soll": "Hot water vs. target",
           "Außen · zwei Fühler": "Outdoor · two sensors", "Spreizung Soll · Ist": "Spread target · actual",
           "Vorlauf vor · nach Heizstab": "Flow before · after backup heater",
           "Heizleistung vor · nach Heizstab": "Heat before · after backup heater",
           "Strom nach Zweck jetzt": "Electricity by purpose now", "Wärme nach Zweck jetzt": "Heat by purpose now",
           "Wärme heute: wohin": "Heat today: where it went",
           "COP Heizung · Warmwasser": "COP heating · hot water", "Stromstärke": "Current",
           "kWh zu gestern": "kWh vs. yesterday", "l zu gestern": "l vs. yesterday", "der Spitze": "of the peak",
           "schwächer": "weaker", "Einspeisung": "Export", "Ertrag heute": "Yield today",
           "Ertrag heute: wohin": "Yield today: where it went", "Gerätestatus": "Device status",
           "Leistung je Phase": "Power per phase", "Leistung je String": "Power per string", "Netz heute": "Grid today",
           "Saldo": "Balance", "Spitze heute": "Peak today", "Strom je Phase": "Current per phase",
           "Wirkungsgrad": "Efficiency", "erhöht": "raised", "keine Leistung": "no power", "Spitze": "Peak",
           "Ertrag gesamt": "Yield total", "Ertrag pro Tag": "Yield per day", "Netz (AC": "Grid (AC",
           "Durchfluss heute": "Flow today", "Verbrauch": "Consumption", "Verbrauch pro Tag": "Consumption per day",
           "Zählerbild": "Meter picture", "Zählerstand": "Meter reading"})

    # the heating curve and the outdoor mean it works with (2026-10-09)
EN.update({"Kartendaten © OpenStreetMap": "Map data © OpenStreetMap", "Zwischenstopp": "Stop", "Batterie": "Battery", "Kilometerzähler": "Odometer", "Gesamtverbrauch": "Total consumption",
           "Ø Verbrauch": "Avg. consumption", "Entfernung": "Distance", "Fahrzeit": "Driving time",
           "Ø Geschwindigkeit": "Avg. speed", "Start": "Start", "Ende": "End",
           "Fahrten": "Trips", "unterwegs": "on the way", "Ladestopp": "charging stop", "Ladestopps": "charging stops", "Tagheizung": "Day heating", "Aus bis": "Off until", "Warmwasser-Automatik": "Hot water automation", "Taktschutz": "Cycle guard",
           "Taktschutz-Automatik": "Cycle guard automation", "Tagheizung-Automatik": "Day heating automation",
           "Tagheizung regelt": "Day heating controls", "Tagheizung-Offset": "Day heating offset",
           "Tagfenster": "Day window", "Nacht": "Night", "Entscheidung": "Decision",
           "Nachtabsenkung": "Night setback", "Normalbetrieb": "Normal operation", "Prognose": "Forecast",
           "gemessen": "measured", "Schwelle": "threshold", "nächste": "next",
           "Die 7 stärksten Tage, je mit ihrer stärksten Viertelstunde":
               "The 7 strongest days, each with its strongest quarter-hour", "PV deckte": "PV covered",
           "Fahrten mit weniger als 2 Stunden Abstand sind eine Sitzung, „~“: aus den Abfragen geschätzt":
           "Trips less than 2 hours apart are one session, „~“: estimated from the reads",
           "Parkposition": "Parking position", "Heizkurve": "Heating curve", "Heizkurve (fortgesetzt": "Heating curve (extrapolated",
           "Kurve": "Curve", "Gemessen": "Measured", "Heizstunden": "heating hours",
           "mittlere Abweichung": "mean deviation", "noch keine Heizperiode erfasst": "no heating season recorded yet",
           "°C außen": "°C outdoor", "°C außen</div>": "°C outdoor</div>", "Außen Ø 24 h": "Outdoor Ø 24 h",
           "ESPAltherma Außentemperatur gemittelt": "ESPAltherma External Ambient Temperature Average"})

    # the heating card's compressor run badges and the cycle guard's note (2026-10-11)
EN.update({"Taktschutz · Pause": "Cycle guard · pause",
           "Warmwasser lädt": "Hot water is charging", "Heizen pausiert": "Heating paused",
           "Zusatzheizung seit": "Booster heater since", "COP heute": "COP today",
           "Wärmepumpe Läufe Warmwasser heute": "Heatpump DHW Runs Today",
           "Wärmepumpe Läufe Heizung heute": "Heatpump Heating Runs Today",
           "Wärmepumpe Taktschutz Sperre": "Heatpump Cycle Guard Lock"})

    # the PV generation, the house's sources and the PV forecast (2026-10-19)
EN.update({"Aus dem Akku": "From Battery", "aus dem Akku": "from the battery", "Wechselrichter gesamt": "Inverter total",
           "Photovoltaik Erzeugung heute": "PV Generation Today", "Photovoltaik Spitze heute": "PV Peak Today",
           "Haus aus PV heute": "Home from PV Today", "Haus aus Akku heute": "Home from Battery Today",
           "Haus aus Netz heute": "Home from Grid Today", "Batteriespeicher Netzladung heute": "Battery Grid Charge Today",
           "Energie täglich PV-Erzeugung": "Energy Daily PV Generation",
           "Energie täglich Haus aus PV": "Energy Daily Home from PV",
           "Energie täglich Haus aus Akku": "Energy Daily Home from Battery",
           "Energie täglich Haus aus Netz": "Energy Daily Home from Grid",
           "Energie täglich Akku-Netzladung": "Energy Daily Battery Grid Charge",
           "Wärmepumpe Heizung Ø Stromleistung täglich": "Heat Pump Heating Mean Electrical Power Daily",
           "Wärmepumpe Heizung Ø Heizleistung täglich": "Heat Pump Heating Mean Heat Power Daily",
           "Wärmepumpe Warmwasser Ø Heizleistung täglich": "Heat Pump Hot Water Mean Heat Power Daily",
           "Wärmepumpe Warmwasser Ø Stromleistung täglich": "Heat Pump Hot Water Mean Electrical Power Daily",
           "Wärmepumpe Heizung Stunden täglich": "Heat Pump Heating Hours Daily",
           "Wärmepumpe Warmwasser Stunden täglich": "Heat Pump Hot Water Hours Daily",
           "Wärmepumpe Laufphasen heute und gestern": "Heat Pump Run Phases Today and Yesterday",
           # the heating card's mean powers (2026-11-28; as an area chart 2026-12-01) and their popup
           "Ø Strom Heizung": "Ø Electricity heating", "Ø Heizwärme": "Ø Space heat", "Ø Warmwasser": "Ø Hot water",
           "Ø Leistung je Laufphase · heute": "Ø power per run phase · today",
           "kräftig Strom, hell aus der Luft": "solid electricity, light from the air",
           "Strom Warmwasser": "Electricity hot water",
           "Ø Leistung": "Ø Power", "Heizwärme heute": "Space heat today", "Warmwasser heute": "Hot water today",
           "heute Heizung": "today heating", "Ladezeit": "Charging time", "Stunden pro Tag": "Hours per Day",
           "PV Prognose": "PV Forecast", "PV Prognose Tagesenergie": "PV Forecast Daily Energy",
           "PV Prognose Tagesenergie morgen": "PV Forecast Daily Energy Tomorrow"})

    # installation texts the screenshots show (Miele programs and phases), for ui_proxy.py
EN.update({"Pflegeleicht": "Easy care", "Baumwolle": "Cottons", "Waschen": "Washing", "Trocknen": "Drying",
           "Spülen": "Rinsing", "Schleudern": "Spinning", "Hauptwäsche": "Main wash", "Vorwäsche": "Pre-wash",
           "Abkühlen": "Cooling down", "Knitterschutz": "Anti-crease", "Feinwäsche": "Delicates", "Wolle": "Woollens",
           "Oberhemden": "Shirts", "Schnell": "Quick", "Kurz": "Short", "Programmende": "Finished", "Beendet": "Finished",
           "In Betrieb": "Running", "Bereit": "Ready", "Pause": "Pause", "Trocknen Plus": "Drying plus",
           "Hauptspülen": "Main rinse", "Klarspülen": "Final rinse", "Reinigen": "Cleaning", "Vorspülen": "Pre-rinse",
           "Orange": "Orange", "Gelb": "Yellow", "Rot": "Red", "Grün": "Green"})

# the energy community on the electricity price page (2026-10-16)
EN.update({"EEG Stufe": "Community level", "EEG Sicherheit": "Community certainty",
           "EEG Erzeugung": "Community production", "EEG Verbrauch": "Community consumption",
           "EEG Fenster Beginn": "Community window start", "EEG Fenster Ende": "Community window end",
           "EEG Fenster Energie": "Community window energy", "EEG Fenster Sicherheit": "Community window certainty"})
EN.update({"EEG": "Community", "EEG jetzt": "Community now", "EEG-Überschuss": "Community surplus", "EEG Bilanz":
           "Community balance", "Preise und EEG-Bilanz, 12 h zurück, 36 h voraus":
           "Prices and community balance, 12 h back, 36 h ahead", "Erzeugung": "Production",
           "kWh erwartet": "kWh expected", "keiner erwartet": "none expected", "in den nächsten Tagen":
           "in the next days", "keine aktuelle Prognose": "no current forecast",
           "Überschuss": "Surplus", "Ausgeglichen": "Balanced", "Defizit": "Deficit", "Unbekannt": "Unknown",
           "Sicher": "Certain", "Wahrscheinlich": "Likely", "Möglich": "Possible", "Keine": "None"})

# whole lists in expressions, translated as a whole: a letter may stand for two days
LISTS = {
    "['N', 'NNO', 'NO', 'ONO', 'O', 'OSO', 'SO', 'SSO', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']":
        "['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']",
    "['So', 'Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa']": "['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa']",
    "['Sonntag', 'Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag']":
        "['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']",
    "['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', "
    "'Dezember']": "['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', "
    "'October', 'November', 'December']",
    "['M', 'D', 'M', 'D', 'F', 'S', 'S']": "['M', 'T', 'W', 'T', 'F', 'S', 'S']",
    "['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']":
        "['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']",
}
# the weekday letters of the PV calendar, as seven separate texts in a row of a list, in this order
DAY_LETTERS = (["M", "D", "M", "D", "F", "S", "S"], ["M", "T", "W", "T", "F", "S", "S"])

# the Škoda Enyaq's own data from the MyŠkoda Public API (2026-10-25)
EN.update({"Škoda Enyaq Ladestand": "Škoda Enyaq State of Charge", "Škoda Enyaq Reichweite": "Škoda Enyaq Range",
           "Škoda Enyaq Ladestatus": "Škoda Enyaq Charging State", "Škoda Enyaq Ladeleistung": "Škoda Enyaq Charging Power",
           "Škoda Enyaq Ladegeschwindigkeit": "Škoda Enyaq Charging Rate",
           "Škoda Enyaq Ladeart": "Škoda Enyaq Charge Type", "Škoda Enyaq Ladeziel erreicht um": "Škoda Enyaq Charge Target Reached At",
           "Škoda Enyaq Ladeziel": "Škoda Enyaq Charge Target", "Škoda Enyaq Akkuschonung": "Škoda Enyaq Battery Care",
           "Škoda Enyaq Ladekabel": "Škoda Enyaq Charging Cable",
           "Škoda Enyaq Ladestecker verriegelt": "Škoda Enyaq Charging Plug Locked",
           "Škoda Enyaq Kilometerstand": "Škoda Enyaq Odometer", "Škoda Enyaq Verriegelt": "Škoda Enyaq Locked",
           "Škoda Enyaq Türen": "Škoda Enyaq Doors", "Škoda Enyaq Fenster": "Škoda Enyaq Windows",
           "Škoda Enyaq Kofferraum": "Škoda Enyaq Boot", "Škoda Enyaq Motorhaube": "Škoda Enyaq Bonnet",
           "Škoda Enyaq Licht": "Škoda Enyaq Lights", "Škoda Enyaq Parkstatus": "Škoda Enyaq Parking State",
           "Škoda Enyaq Parkposition": "Škoda Enyaq Parking Position",
           "Škoda Enyaq Parkadresse": "Škoda Enyaq Parking Address", "Škoda Enyaq Fahrten": "Škoda Enyaq Trips", "Škoda Enyaq Fahrterkennung": "Škoda Enyaq Trip Finding", "Škoda Enyaq zu Hause": "Škoda Enyaq at Home",
           "Škoda Enyaq Klimatisierung": "Škoda Enyaq Climatisation",
           "Škoda Enyaq Klimatisierung Zieltemperatur": "Škoda Enyaq Climatisation Target Temperature",
           "Škoda Enyaq zuletzt gemeldet": "Škoda Enyaq Last Reported", "Škoda Enyaq API-Status": "Škoda Enyaq API Status",
           "Škoda Enyaq API-Anfragen übrig": "Škoda Enyaq API Requests Left",
           "Škoda Enyaq API-Anfragen je Stunde": "Škoda Enyaq API Requests per Hour",
           "Škoda Enyaq API-Kontingent wieder voll um": "Škoda Enyaq API Quota Reset At",
           "Škoda Enyaq API-Schlüssel gültig bis": "Škoda Enyaq API Key Valid Until",
           "Škoda Enyaq Akkuschonung Zielwert": "Škoda Enyaq Battery Care Target", "Škoda Enyaq Laden": "Škoda Enyaq Charging",
           "Škoda Enyaq letzter Befehl": "Škoda Enyaq Last Command",
           "Škoda Enyaq Klimatisierung Ein/Aus": "Škoda Enyaq Climatisation On/Off"})
# the Apollo AIR-1's items, created with German labels (2026-11-10), where widgets take them as props
EN.update({"Apollo AIR-1 Luftfeuchtigkeit": "Apollo AIR-1 Humidity", "Apollo AIR-1 CO2": "Apollo AIR-1 CO2",
           "Apollo AIR-1 Temperatur": "Apollo AIR-1 Temperature"})
# the e-car page (e_car) as the repository's screenshots of the Škoda Enyaq show it (2026-11-16)
EN.update({"Ladestand": "Charge", "Ladeziel": "Charge target", "Akkuschonung": "Battery care", "Ziel": "Target",
           "km Reichweite": "km range", "Lädt": "Charging", "Klima": "Climate", "Klimatisierung": "Climatisation",
           "Zieltemperatur": "Target temperature", "gilt beim nächsten Start": "applies at the next start",
           "das Auto klimatisiert auf diesen Wert": "the car climatises to this value",
           "Zum Laden das Ladekabel einstecken": "Plug in the cable to charge", "Fahrzeugdaten": "Vehicle data",
           "abgefragt": "read", "nächster Abruf": "next read", "API-Kontingent": "API quota", "belegt": "used",
           "pro Stunde": "per hour", "Abfrage gesendet": "Request sent",
           "Jetzt aktualisieren": "Refresh now", "Stand": "As of", "hochgerechnet": "extrapolated",
           "Verriegelung": "Locks", "Verriegelt": "Locked", "Entriegelt": "Unlocked", "alles zu": "all closed",
           "offen": "open", "Tür": "door", "Fenster": "windows", "Kofferraum": "boot", "Motorhaube": "bonnet",
           "Licht an": "lights on", "Standort": "Location", "Standort und Fahrten": "Location and trips",
           "Zu Hause": "At home", "Unterwegs": "Away", "Fährt": "Driving", "Kilometerstand": "Odometer",
           "Letzte Fahrt": "Last trip", "30 Tage": "30 days", "Ladeleistung": "Charging power",
           "Eingesteckt": "Plugged in", "Ausgesteckt": "Unplugged", "Nicht eingesteckt": "Not plugged in",
           "Ladebereit": "Ready to charge", "Ladeerhaltung": "Maintaining charge", "Unterbrochen": "Interrupted",
           "Entlädt": "Discharging", "Geparkt": "Parked", "Kühlt": "Cooling", "Heizt": "Heating",
           "Heizt mit Zusatzheizung": "Heating with the auxiliary heater", "Lüftet": "Ventilating",
           "Nicht unterstützt": "Not supported", "Schlüssel abgelaufen": "Key expired",
           "Nicht berechtigt": "Not authorised", "Limit erreicht": "Limit reached",
           "Keine Zugangsdaten": "No credentials",
           "Diagnose": "Diagnostics", "Schlüssel gültig bis": "Key valid until",
           "ON=Verriegelt,OFF=Entriegelt": "ON=Locked,OFF=Unlocked", "ON=Zu Hause,OFF=Unterwegs": "ON=At home,OFF=Away",
           "OFF=Aus,COOLING=Kühlt,HEATING=Heizt,HEATING_AUXILIARY=Heizt mit Zusatzheizung,VENTILATION=Lüftet,"
           "COMPLETED=Fertig,UNKNOWN=Unbekannt,UNSUPPORTED=Nicht unterstützt":
               "OFF=Off,COOLING=Cooling,HEATING=Heating,HEATING_AUXILIARY=Heating with the auxiliary heater,"
               "VENTILATION=Ventilating,COMPLETED=Done,UNKNOWN=Unknown,UNSUPPORTED=Not supported",
           "OK=OK,KEY_EXPIRED=Schlüssel abgelaufen,NOT_AUTHORIZED=Nicht berechtigt,RATE_LIMITED=Limit erreicht,"
           "ERROR=Fehler,NO_CREDENTIALS=Keine Zugangsdaten":
               "OK=OK,KEY_EXPIRED=Key expired,NOT_AUTHORIZED=Not authorised,RATE_LIMITED=Limit reached,"
               "ERROR=Error,NO_CREDENTIALS=No credentials",
           "Berechnet aus der Messung der Klimaanlage (Shelly EM) abzüglich der Leistung laut Faikin und der "
           "Grundlast der Klimaanlage (Standby, Innengerät); unter 300 W lädt das Auto nicht. Der Schalter spiegelt "
           "nur das Relais des Shelly EM, das mit nichts verbunden ist.":
               "Calculated from the air conditioner's meter (Shelly EM) less the power Faikin reports and the air "
               "conditioner's base load (standby, indoor unit); below 300 W the car is not charging. The switch only "
               "mirrors the Shelly EM's relay, which is connected to nothing."})
# the e-car page's charging current, charging error and when the cabin reaches its target (2026-12-07)
EN.update({"Ladestrom": "Charging current", "Maximal": "Maximum", "Reduziert": "Reduced",
           "MAXIMUM=Maximal;REDUCED=Reduziert": "MAXIMUM=Maximum;REDUCED=Reduced",
           "Ladefehler": "Charging error", "warm um": "warm at", "kühl um": "cool at", "Ziel um": "target at",
           "Škoda Enyaq Ladestrom": "Škoda Enyaq Charging Current",
           "Škoda Enyaq Ladefehler": "Škoda Enyaq Charging Error",
           "Škoda Enyaq Zieltemperatur erreicht um": "Škoda Enyaq Target Temperature Reached At"})
LISTS.update({"(n === 1 ? ' Fahrt' : ' Fahrten')": "(n === 1 ? ' trip' : ' trips')", "'dd HH:mm'": "'ddd HH:mm'",
              "'DD.MM. HH:mm'": "'D MMM HH:mm'", "'dd DD.MM.'": "'ddd D MMM'"})
# a German word before a duration in parentheses, the English word after it: 'vor ' + (…) as (…) + ' ago' (en.py)
SUFFIXED = {"vor": "ago", "noch": "left"}
