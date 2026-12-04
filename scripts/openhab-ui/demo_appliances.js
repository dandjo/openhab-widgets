(async () => {
  // demo values for the appliances card and the tiles of its popup, in this browser only: washing machine 1 at 42 %
  // and the dishwasher at 78 % running, washing machine 2 done (its plug alone tells), the dryer off; the state
  // tracking stops, so no update from openHAB overwrites them; nothing is sent to openHAB. Times count from the
  // browser's clock, which ui_proxy.py sets back to the demo moment. The house draws what the machines and a base
  // load of about 700 W make (at the demo moment it drew 936 W), so the small tiles' share pills add up (2026-12-04)
  const st = document.querySelector("#app").__vue_app__.config.globalProperties.$pinia._s.get("states");
  st.stopTrackingStates();
  const q = (v, unit, digits) => ({ state: `${v} ${unit}`, numericState: v, unit, type: "Quantity",
    displayState: `${v.toFixed(digits)} ${unit}` });  // English, as the repository's screenshots
  const text = (v) => ({ state: v, displayState: v, type: "String" });
  const at = (minutes) => ({ state: new Date(Date.now() + minutes * 60000).toISOString(), type: "DateTime" });
  const undef = { state: "UNDEF", type: "UnDef" };
  const wm1 = "miele_washing_machine_wwg360_", dryer = "miele_tumble_dryer_twc560wp_", dish = "miele_dishwasher_g7465_";
  const demo = {
    [wm1 + "operation_state"]: text("Running"), [wm1 + "program_progress"]: q(42, "%", 0),
    [wm1 + "active_program"]: text("Cottons"), [wm1 + "program_phase"]: text("Main wash"),
    [wm1 + "program_finished_time"]: at(65),
    [wm1 + "program_remaining_time"]: { state: "3900", numericState: 3900, displayState: "3900", type: "Decimal" },
    washing_machine_1_power: q(2148, "W", 0),
    washing_machine_2_power: q(0.6, "W", 1), washing_machine_2_since: undef,
    washing_machine_2_finished: { state: "ON", type: "OnOff" },
    [dryer + "operation_state"]: text("Off"), [dryer + "program_progress"]: undef,
    [dryer + "active_program"]: undef, [dryer + "program_phase"]: undef,
    [dryer + "program_finished_time"]: undef, [dryer + "program_remaining_time"]: undef,
    tumble_dryer_power: q(0.4, "W", 1),
    [dish + "operation_state"]: text("Running"), [dish + "program_progress"]: q(78, "%", 0),
    [dish + "active_program"]: text("ECO"), [dish + "program_phase"]: text("Drying"),
    [dish + "program_finished_time"]: at(25),
    [dish + "program_remaining_time"]: { state: "1500", numericState: 1500, displayState: "1500", type: "Decimal" },
    dishwasher_power: q(12.4, "W", 1),
    home_active_power: q(2860, "W", 0),
  };
  await new Promise(r => setTimeout(r, 500));
  for (const [name, state] of Object.entries(demo)) st.setItemState(name, state);
  await new Promise(r => setTimeout(r, 1500));
  return Object.keys(demo).length;
})()
