"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  equipment: "M4 3h16v18H4zM4 15h16M8 11V8m4 3V6m4 5V9M8 18h2",
  wrench:
    "M14 4a6 6 0 0 0-3 7L3 19a2 2 0 0 0 3 3l8-8a6 6 0 0 0 7-8l-4 4-3-3 4-4a6 6 0 0 0-4 1",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2l-2 2v1m0 3h.1",
  lab: "M9 3h6M10 3v7L4 20q0 1 1 1h14q1 0 1-1l-6-10V3M8 14h8",
  swap: "M4 7h16l-4-4m4 14H4l4 4",

  code: "M7 7l-5 5 5 5m10-10 5 5-5 5M14 4l-4 16",
  full: "M3 9V3h6m6 0h6v6m0 6v6h-6M3 15v6h6",
  close: "M6 6l12 12M6 18 18 6",
  link: "M6 18 18 6M6 6h12v12",
  layers: "M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
  pulse: "M2 12h5l3-9 4 18 3-9h5",
  search: "M17 17l5 5M19 10.5a8.5 8.5 0 1 1-17 0 8.5 8.5 0 1 1 17 0",
  arrow: "M4 12h16m-7-7 7 7-7 7",
  ok: "M4 12l6 6L21 6",
};
const icon = (k) =>
  '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' +
  paths[k] +
  '"/></svg>';
document
  .querySelectorAll("[data-icon]")
  .forEach((e) => (e.innerHTML = icon(e.dataset.icon)));
const assets = {
  L01: [
    [238, 287],
    [555, 248],
    [423, 161],
  ],
  M01: [
    [257, 253],
    [459, 237],
  ],
  A03: [
    [528, 213],
    [252, 233],
  ],
  N01: [
    [499, 101],
    [502, 277],
  ],
};
const titles = {
  L01: "Cooling circuit",
  A03: "Engine condition",
  N01: "Circulation system",
  M01: "Spindle bearing",
};
const labels = {
  Watch: "Watch",
  Warning: "Warning",
  Healthy: "Healthy",
  Limit: "Stopped",
  Learning: "Verifying",
  Review: "Review",
  Service: "In service",
  Acknowledged: "Reviewed",
};
const priority = {
  Warning: 0,
  Review: 1,
  Watch: 2,
  Limit: 3,
  Service: 4,
  Learning: 5,
  Healthy: 6,
};
const isAlert = (u) => priority[u.status] <= 3;
const servicing = (u) => u.status === "Service" || u.status === "Learning";
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const fmt = (n) =>
  Number(n).toLocaleString("en-US", { maximumFractionDigits: 1 });
const val = (v) => (v == null ? "—" : v.toFixed(2));
const shown = (v) => (v === null ? "—" : fmt(v));
const tag = (status) =>
  '<span class="indicator ' + status + '">' + labels[status] + "</span>";
const colors = {
  Healthy: "#53e0ce",
  Warning: "#ffbd64",
  Review: "#ffbd64",
  Watch: "#ffbd64",
  Limit: "#ff8688",
  Learning: "#7daffb",
  Service: "#7daffb",
};
let data,
  filter = "all",
  selected = "priority",
  channel = 0,
  span = 72,
  graph = "sensor",
  scope = "unit",
  dialogMode = "",
  busy = false,
  version = 0,
  toastTimer,
  hover = null;
function set(el, html) {
  if (el.markup === html) return;
  const focus = el.contains(document.activeElement)
    ? document.activeElement.dataset
    : null;
  el.innerHTML = html;
  el.markup = html;
  if (focus)
    for (const key of ["unit", "channel", "open", "cmd"])
      if (focus[key])
        el.querySelector("[data-" + key + '="' + focus[key] + '"]')?.focus({
          preventScroll: true,
        });
}
function toast(msg) {
  $("notice").textContent = msg;
  $("notice").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("notice").hidden = true), 3400);
}
function activate(id, k, v) {
  $(id)
    .querySelectorAll("button")
    .forEach((b) => b.setAttribute("aria-pressed", b.dataset[k] === String(v)));
}
function renderList() {
  const category = $("category").value;
  const units = data.units.filter(u => !category || u.category === category);
  const alerts = units.filter(isAlert);
  const work = units.filter(servicing);
  const query = $("search").value.toLowerCase().trim();
  const rows = (filter === "alert" ? alerts : filter === "work" ? work : units)
    .filter((u) =>
      (u.id + " " + u.name + " " + u.category).toLowerCase().includes(query),
    )
    .sort(
      (a, b) =>
        priority[a.status] - priority[b.status] || a.id.localeCompare(b.id),
    );
  $("fleetCount").textContent = rows.length + " of " + data.units.length;
  $("alertTotal").textContent = alerts.length;
  $("workTotal").textContent = work.length;
  activate("filters", "filter", filter);
  set(
    $("list"),
    rows
      .map(
        (u) => `<button data-unit="${u.id}" class="unit" aria-pressed="${selected === u.id}">
          <span class="thumb"><span class="photo ${u.profile}"></span></span>
          <span class="idlabel"><b>${u.id}</b><small>${u.name}</small></span>
          ${tag(u.status)}
        </button>`,
      )
      .join(""),
  );
  $("noMatches").hidden = rows.length > 0;
  return rows;
}
function filterUnits() {
  if (!data) return;
  const rows = renderList();
  $("list").scrollTop = 0;
  if (rows.length && !rows.some(u => u.id === selected) && !$("unitsDialog").open && !busy) {
    selectUnit(rows[0].id);
  }
}
function spark(u, j) {
  const values = u.history.slice(-28).map((r) => r[2][j]);
  const valid = values.filter((v) => v != null);
  if (!valid.length) return "";
  const high = Math.max(...valid),
    low = Math.min(...valid);
  let d = "",
    pen = "M";
  values.forEach((v, i) => {
    if (v == null) {
      pen = "M";
      return;
    }
    d +=
      pen +
      ((i * 160) / Math.max(1, values.length - 1)).toFixed(2) +
      " " +
      (22 - ((v - low) * 19) / Math.max(0.02, high - low)).toFixed(2) +
      " ";
    pen = "L";
  });
  return (
    '<svg viewBox="0 0 160 25" preserveAspectRatio="none" aria-hidden="true"><path vector-effect="non-scaling-stroke" d="' +
    d +
    '"/></svg>'
  );
}
function sensorStatus(u, i) {
  if (servicing(u)) return u.status;
  return u.sensor === i ? u.status : "Healthy";
}
function machine(u) {
  $("liveFault").hidden = !data.canInject || channel > 1;
  set(
    $("machine"),
    '<span class="photo ' +
      u.profile +
      '" role="img" aria-label="' +
      u.name +
      '"></span>',
  );
  const stopped = u.status === "Limit";
  const label = stopped
    ? "Stopped at limit"
    : u.status === "Service"
      ? "Under maintenance"
      : u.stage === "startup"
        ? "Starting up"
        : u.load + " load";
  set($("operating"), icon("pulse") + label);
  const pins = assets[u.profile].map(([x, y], j) => {
    const color = colors[sensorStatus(u, j)],
      r = j === channel ? 15 : 11;
    return (
      '<g data-channel="' +
      j +
      '" class="locator" transform="translate(' +
      x +
      " " +
      y +
      ')" fill="' +
      color +
      '"><title>' +
      cap(u.signals[j].name) +
      "</title>" +
      '<circle class="halo" r="' +
      (r + 12) +
      '" opacity=".25"/><circle r="' +
      r +
      '" fill="#0d1a27" stroke="' +
      color +
      '" stroke-width="3"/><circle r="' +
      (r - 5) +
      '"/></g>'
    );
  });
  set($("pins"), '<svg viewBox="0 0 768 512">' + pins.join("") + "</svg>");
  set(
    $("channels"),
    u.signals
      .map((s, i) => {
        const status = sensorStatus(u, i);
        return `<button class="channel ${status}" data-channel="${i}" aria-pressed="${channel === i}">
          <span class="sensor-name">${cap(s.name)}${status !== "Healthy" ? tag(status) : ""}</span>
          <span class="number">${val(u.raw[i])} <small>${s.unit}</small></span>
          <span class="sensor-range">Normal ${s.low}–${s.high} ${s.unit}</span>
          ${spark(u, i)}
        </button>`;
      })
      .join(""),
  );
}
function trendText(u) {
  const i = u.sensor,
    s = u.signals[i],
    current = u.raw[i];
  if (current === null) return "";
  const first = u.history.find(
    (r) =>
      r[0] >= data.hour - 24 &&
      r[2][i] != null &&
      r[3] === "steady" &&
      r[0] > (u.repairedAt || 0),
  );
  if (first && first[0] < data.hour - 2) {
    return (
      cap(s.name) +
      " moved from " +
      val(first[2][i]) +
      " to " +
      val(current) +
      " " +
      s.unit +
      " over " +
      (data.hour - first[0]) +
      "\u00a0h."
    );
  }
  return cap(s.name) + " is at " + val(current) + " " + s.unit + ".";
}
function anomaly(u) {
  if (u.status === "Service") return "Paused";
  if (u.status === "Learning") return "Verifying";
  if (u.status === "Limit") return "Limit reached";
  if (u.status === "Healthy") return "Normal";
  if (u.status === "Review") return "Review";
  if (u.status === "Watch") return "Suspected";
  const ev = u.analysis.evidence;
  return ev?.consistent && ev.confirmedAt != null && ev.streak >= 3
    ? "Confirmed"
    : "Rechecking";
}
function clockValues(u) {
  const a = u.analysis,
    last = a.evidence?.hour,
    elapsed = last == null ? null : data.hour - last;
  const since =
    elapsed === null
      ? "Pending"
      : elapsed === 0
        ? "Just now"
        : fmt(elapsed) + " h ago";
  let next;
  if (a.state === "Paused") next = "After service";
  else if (a.samplesNeeded)
    next =
      a.samplesNeeded +
      (a.samplesNeeded === 1 ? " sample left" : " samples left");
  else
    next =
      a.nextEligibleIn > 1
        ? "In " + a.nextEligibleIn + " h or later"
        : "Next steady sample";
  return { since, next };
}
function monitoring(u) {
  const a = u.analysis;
  const { since, next } = clockValues(u);
  set(
    $("modelClock"),
    '<span class="modelLabel">' +
      icon("pulse") +
      '<span>AI monitoring<b class="state' +
      a.state +
      '">' +
      a.state +
      "</b></span></span>" +
      "<span>Last analysis<b>" +
      since +
      "</b></span><span>Next analysis<b>" +
      next +
      "</b></span>",
  );
  $("modelClock").title =
    "Startup samples are excluded. Each sample represents one simulated hour.";
  $("check").className = "indicator " + u.status;
  $("check").textContent = anomaly(u);
  const guidance = task(u);
  set(
    $("guidance"),
    '<div class="owner">' +
      guidance.owner +
      "</div><h3>" +
      guidance.title +
      "</h3><p>" +
      guidance.text +
      "</p>",
  );
}
function task(u) {
  const m = u.maintenance,
    ev = u.analysis.evidence;
  if (data.manual) return {
    owner: "PM Technician",
    title: data.manual + " · " + m.task,
    text: "Follow this assignment in the main application under My jobs → Live jobs.",
  };
  if (data.controlled && u.status === "Limit")
    return {owner: "PM Planner", title: m.inspection, text: "Controlled demo stopped at the limit. Approve service to resume."};
  if (u.status === "Service")
    return {
      owner: "PM Technician · Simulated",
      title: u.order.id + " · " + m.task,
      text: "The simulated crew performs the work. The model checks fresh readings after restart.",
    };
  if (u.status === "Learning")
    return {
      owner: "Automatic · Recovery check",
      title: "Verify the repair",
      text: "The model needs 72 steady readings after service. Startup readings do not count.",
    };
  if (u.status === "Healthy")
    return {
      owner: "Automatic · Monitoring",
      title: "No intervention needed",
      text: "Readings are checked continuously. The PM Planner reviews any new alert.",
    };
  if (u.status === "Limit")
    return {
      owner: "PM Planner",
      title: m.inspection,
      text:
        "The unit is stopped. Simulated service starts in " +
        m.autoServiceIn +
        " h if no one intervenes.",
    };
  if (u.ack)
    return {
      owner: "PM Planner · Acknowledged",
      title: "Decide on a work order",
      text:
        "After inspection, confirm whether the " +
        m.skill.toLowerCase() +
        " should carry out the proposed work.",
    };
  if (u.status === "Review" || u.status === "Watch")
    return {
      owner: "PM Planner · Review",
      title: m.inspection,
      text: "Check the sensor trend. The model has not confirmed a fault type.",
    };
  return {
    owner: "PM Planner · Review",
    title: m.inspection,
    text:
      ev?.mode && anomaly(u) === "Confirmed"
        ? "Check for " + ev.mode.toLowerCase() + " before assigning work."
        : "Check the latest readings before assigning work.",
  };
}
function roleGuide(u) {
  const roles = [
    [
      "Ingest service",
      "Supplies sensor and availability data automatically. This demo uses a local generator.",
    ],
    [
      "AI monitoring",
      "Checks each unit, detects abnormal patterns and estimates remaining useful life (RUL) when supported.",
    ],
    [
      "PM Planner",
      "Reviews and acknowledges alerts, approves actions, confirms the schedule and assigns a technician.",
    ],
    [
      "PM Technician",
      "Inspects the assigned equipment, starts the job, records the work and marks it complete.",
    ],
    [
      "Recovery check",
      "The simulator checks 72 fresh steady readings. The Planner reviews any unresolved finding.",
    ],
  ];
  const others = [
    [
      "PM Leader",
      "Views equipment, history and results across assigned groups.",
    ],
    [
      "PM Reviewer",
      "Examines evidence and previous predictions. Like the Leader, this role has read-only access.",
    ],
    [
      "Platform Admin",
      "Manages users, roles, configuration, equipment definitions and model activation.",
    ],
    ["Security Auditor", "Reads the audit trail."],
  ];
  const index =
    u.status === "Service"
      ? 3
      : u.status === "Learning"
        ? 4
        : isAlert(u)
          ? 2
          : 1;
  return (
    '<p class="contextNote">This simulator has no sign-in. You act as the Planner. A simulated crew handles the Technician step. The main app uses assigned permissions.</p>' +
    "<h3>" +
    u.id +
    ' · Current workflow</h3><ol class="roleSteps">' +
    roles
      .map(
        ([role, detail], i) =>
          "<li " +
          (i === index ? 'aria-current="step"' : "") +
          "><b>" +
          role +
          (i === index ? " · Now" : "") +
          "</b><p>" +
          detail +
          "</p></li>",
      )
      .join("") +
    "</ol>" +
    "<h3>Other roles in the main app</h3>" +
    others
      .map(([r, t]) => '<p class="roleNote"><b>' + r + "</b> " + t + "</p>")
      .join("") +
    '<p class="disclosure">For unattended demonstrations, the simulator handles a stopped unit after 45 simulated hours and performs routine service at 1,450 operating hours.</p>'
  );
}
function explanation(u) {
  const a = u.analysis,
    e = a.evidence,
    { since, next } = clockValues(u);
  let text = "";
  if (u.status === "Service")
    text =
      "Analysis is paused during the simulated repair. The previous forecast has been retired.";
  else if (u.status === "Limit")
    text =
      "A measured reading reached the operating limit. This stop comes from the sensor threshold. The previous forecast no longer applies.";
  else if (u.status === "Learning")
    text =
      "The model needs a new steady operating window after service. It cannot reuse pre-repair readings.";
  else if (u.status === "Healthy")
    text =
      "The last model check found no persistent fault pattern. Remaining life is estimated only after a supported fault is confirmed.";
  else if (u.status === "Review")
    text = e?.review
      ? "The model classification conflicts with the sensor direction. Review the readings before deciding on service."
      : "The detector found an unusual pattern without a confirmed fault type. Inspect the sensor history.";
  else if (u.status === "Watch")
    text = e?.streak
      ? "The model has " +
        e.streak +
        " of 3 matching checks. It needs three consecutive checks and a matching sensor direction."
      : "Repeated readings are outside the expected range for the current load. The classifier has not confirmed the pattern.";
  else if (anomaly(u) === "Confirmed")
    text =
      "Three or more consecutive checks identified the same drift, and the direction matched the sensor readings. " +
      (e.mode
        ? "The profile suggests " +
          e.mode.toLowerCase() +
          ". Inspection is needed to establish the cause."
        : "");
  else
    text =
      "A warning was confirmed earlier. The latest readings need another check before a new estimate can be issued.";
  let out =
    tag(u.status) +
    "<h3>" +
    u.id +
    " · " +
    anomaly(u) +
    "</h3><p>" +
    text +
    "</p>";
  if (e && a.state === "Running") {
    out +=
      '<h3>Readings at the last model check</h3><div class="observations"><span>Sensor</span><span>Reading</span><span>Typical range</span>';
    u.signals.forEach((s, i) => {
      out +=
        "<b>" +
        cap(s.name) +
        '</b><span class="' +
        (e.slot === i ? "focusSignal" : "") +
        '">' +
        val(e.readings[i]) +
        " " +
        s.unit +
        "</span><span>" +
        s.low +
        "–" +
        s.high +
        "</span>";
    });
    out += "</div>";
    if (e.slot !== null) {
      const signal = u.signals[e.slot],
        recent = e.recent[e.slot];
      out +=
        "<p>Across the last five steady samples, " +
        signal.name +
        " averaged " +
        val(recent.mean) +
        " " +
        signal.unit +
        ". " +
        recent.outside +
        " of 5 readings fell outside the range expected for their load.</p>";
    }
    out +=
      "<h3>Remaining useful life</h3>" +
      (u.life
        ? "<p>The model estimated " +
          fmt(u.life[1]) +
          " operating hours left at this check. Its calibrated range was " +
          fmt(u.life[0]) +
          "–" +
          fmt(u.life[2]) +
          " h. A Planner sets the service date separately.</p>" +
          forecastTrend(u)
        : "<p>" + u.reason + "</p>");
  }
  return (
    out +
    "<h3>Analysis schedule</h3>" +
    pair("Playback profile", u.profile + " · " + u.component) +
    pair("Steady readings", u.samples + " / 72") +
    pair("Last analysis", since) +
    pair("Next eligible check", next) +
    '<p class="disclosure">While running, the model checks the latest 72 steady readings at least ' +
    a.cadence +
    " operating hours apart. Startup can delay the next check.</p>"
  );
}

function condition(u) {
  let title,
    description,
    content = "",
    action = "View unit record",
    mode = "record",
    primary = false;
  const before = u.before,
    s = u.signals[u.sensor],
    order = u.order;
  if (data.manual) {
    title = "PM Technician · " + data.manual;
    description = "Complete this job from the Live jobs view in the main application.";
  } else if (u.status === "Service") {
    title = order.id + " · In service";
    description =
      "The unit has been isolated. Sensor readings resume after the simulated repair.";
    const left = order.due - data.hour;
    content =
      "<div><small>" +
      left +
      ' operating hours left</small><progress value="' +
      (data.hour - order.opened) +
      '" max="' +
      (order.due - order.opened) +
      '"></progress></div>';
    action = "View work order";
  } else if (u.status === "Learning") {
    const j = before.sensor;
    title = "Repair complete";
    description =
      cap(u.signals[j].name) +
      " changed from " +
      val(before.values[j]) +
      " to " +
      val(u.raw[j]) +
      " " +
      u.signals[j].unit +
      ".";
    content =
      "<div><small>Verifying recovery · " +
      u.samples +
      ' of 72 steady readings</small><progress max="72" value="' +
      u.samples +
      '"></progress></div>';
    action = "View work order";
  } else if (isAlert(u)) {
    mode = "alert";
    primary = true;
    action = u.ack ? "Create work order" : "Review alert";
    if (u.status === "Limit") {
      title = cap(s.name) + " limit reached";
      description =
        "The unit stopped at " +
        val(u.previous[u.sensor]) +
        " " +
        s.unit +
        ". Live readings are suspended.";
      content =
        data.controlled ? "<small>Waiting for service approval.</small>" : "<small>Automatic service follows if the alert is left open.</small>";
    } else {
      title =
        u.status === "Review"
          ? "Unexpected pattern"
          : u.status === "Watch"
            ? "Change detected"
            : cap(s.name) + (s.direction === "above" ? " rising" : " falling");
      description = trendText(u);
      if (u.life) {
        const [a, b, c] = u.life;
        content =
          '<div class="summary"><div><small>Remaining life (RUL)</small><div class="large">' +
          fmt(b) +
          ' <span>h</span></div></div><div><small>Forecast range</small><b class="result">' +
          fmt(a) +
          "–" +
          fmt(c) +
          " h</b></div></div>";
      } else content = "<small>" + u.reason + "</small>";
    }
  } else {
    title =
      order?.status === "Verified" ? "Recovery verified" : "Operating normally";
    description =
      order?.status === "Verified"
        ? "Fresh readings confirm normal operation after " + order.id + "."
        : "No persistent anomaly in the latest operating window.";
    content =
      '<div class="summary"><div><small>RUL estimate</small><b class="result">Not needed</b></div><div><small>Steady samples</small><b class="result">' +
      u.samples +
      " / 72</b></div></div>";
  }
  monitoring(u);
  $("assessment").className = u.status;
  set(
    $("assessment"),
    "<div><h3>" + title + "</h3><p>" + description + "</p></div>" + content,
  );
  set(
    $("controls"),
    '<button class="' +
      (primary ? "primary" : "") +
      '" data-open="' +
      mode +
      '">' +
      action +
      icon("arrow") +
      "</button>",
  );
}
function activity() {
  const rows = scope === "unit" ? data.selected.events : data.events;
  activate("logscope", "show", scope);
  set(
    $("events"),
    rows
      .map(
        (e) =>
          '<button class="event ' +
          e.kind +
          '" data-unit="' +
          e.id +
          '"><span class="dot"></span><span><b>' +
          e.id +
          "</b><small>" +
          e.message +
          "</small></span><time>" +
          (data.hour === e.hour ? "Now" : fmt(data.hour - e.hour) + " h ago") +
          "</time></button>",
      )
      .join("") || '<p class="empty">No events for this unit yet.</p>',
  );
}
function drawPredictions(u) {
  const el = $("chart"),
    w = el.clientWidth,
    h = el.clientHeight;
  if (w < 120 || h < 65) return;
  const entries = u.analysis.history.filter(([seq]) => seq >= data.hour - span);
  const groups = [],
    points = [];
  let run = null,
    cycle = null;
  for (const [hour, service, values] of entries) {
    if (!values) {
      run = null;
      continue;
    }
    if (!run || cycle !== service) {
      run = [];
      groups.push(run);
      cycle = service;
    }
    const point = {
      hour,
      early: values[0],
      estimate: values[1],
      late: values[2],
    };
    points.push(point);
    run.push(point);
  }
  $("chartTitle").textContent = "Remaining useful life";
  const last = points.at(-1);
  $("range").textContent = last
    ? points.length + " estimates · Last " + fmt(last.estimate) + " h"
    : "Operating hours";
  if (!last) {
    const reason =
      u.status === "Healthy"
        ? "No supported fault was confirmed."
        : servicing(u)
          ? "The model needs fresh data after service."
          : "No estimate was issued in this interval.";
    el.innerHTML =
      '<div class="noEstimates"><b>No RUL estimate in the last ' +
      span +
      " h</b><p>" +
      reason +
      " Missing predictions are left blank.</p></div>";
    return;
  }
  const limit = Math.max(
    10,
    Math.ceil(Math.max(...points.map((p) => p.late)) / 20) * 20,
  );
  const l = 37,
    r = w - 10,
    t = 10,
    b = h - 23;
  const x = (seq) => l + ((seq - data.hour + span) / span) * (r - l);
  const y = (v) => b - (v / limit) * (b - t);
  const label = (px, py, v, align = "end", color = "#485d73") =>
    '<text x="' +
    px +
    '" y="' +
    py +
    '" text-anchor="' +
    align +
    '" fill="' +
    color +
    '">' +
    v +
    "</text>";
  const line = (px, py, qx, qy, color) =>
    '<line x1="' +
    px +
    '" y1="' +
    py +
    '" x2="' +
    qx +
    '" y2="' +
    qy +
    '" stroke="' +
    color +
    '"/>';
  let svg =
    '<svg role="img" aria-label="Predicted remaining operating hours and estimated ranges over the last ' +
    span +
    ' hours" viewBox="0 0 ' +
    w +
    " " +
    h +
    '">';
  for (let i = 0; i <= 4; i++) {
    const ago = (span * (4 - i)) / 4,
      px = x(data.hour - ago),
      v = (limit * i) / 4;
    svg +=
      line(l, y(v), r, y(v), "#d6e0eb") +
      label(l - 7, y(v) + 4, fmt(v)) +
      label(
        px,
        h - 2,
        ago ? ago + "h" : "Now",
        i === 4 ? "end" : i === 0 ? "start" : "middle",
      );
  }
  const coords = (key) => (p) =>
    x(p.hour).toFixed(1) + "," + y(p[key]).toFixed(1);
  for (const samples of groups) {
    if (samples.length > 1) {
      const area = [
        ...samples.map(coords("late")),
        ...samples.slice().reverse().map(coords("early")),
      ].join(" ");
      svg +=
        '<polygon points="' +
        area +
        '" fill="#4ba9bb" opacity=".23"/><polyline points="' +
        samples.map(coords("estimate")).join(" ") +
        '" stroke="#006b78" stroke-width="2.3" fill="none"/>';
    } else {
      const p = samples[0];
      svg += line(x(p.hour), y(p.early), x(p.hour), y(p.late), "#285988");
    }
    for (const p of samples)
      svg +=
        '<circle cx="' +
        x(p.hour) +
        '" cy="' +
        y(p.estimate) +
        '" r="' +
        (p === last ? 4 : 2.1) +
        '" fill="#006b78"/>';
  }
  for (const e of u.events) {
    if (e.kind !== "Service" || e.hour < data.hour - span) continue;
    const px = x(e.hour);
    svg +=
      line(px, t, px, b, "#285988") +
      label(
        px + (px > w - 69 ? -4 : 4),
        t + 10,
        "Service",
        px > w - 69 ? "end" : "start",
        "#285988",
      );
  }
  if (hover !== null) {
    const p = points.reduce((a, b) =>
      Math.abs(x(a.hour) - hover) < Math.abs(x(b.hour) - hover) ? a : b,
    );
    const px = x(p.hour),
      bx = Math.min(w - 178, Math.max(0, px - 89));
    if (Math.abs(px - hover) < Math.max(15, ((r - l) * 2) / span)) {
      svg +=
        line(px, t, px, b, "#96b0ce") +
        '<rect x="' +
        bx +
        '" width="178" height="44" rx="5" fill="#2c435d"/>' +
        label(
          bx + 89,
          16,
          data.hour - p.hour + " h ago · " + fmt(p.estimate) + " h left",
          "middle",
          "#fff",
        ) +
        label(
          bx + 89,
          34,
          "Range " + fmt(p.early) + "–" + fmt(p.late) + " h",
          "middle",
          "#d0e0f7",
        );
    }
  }
  el.innerHTML = svg + "</svg>";
}
function drawChart() {
  if (!data || screen !== "monitoring") return;
  const u = data.selected,
    j = channel,
    s = u.signals[j];
  activate("graphs", "graph", graph);
  activate("windows", "window", span);
  $("measuredKey").hidden = graph !== "sensor";
  $("forecastKey").hidden = graph !== "life";
  if (graph === "life") return drawPredictions(u);
  const el = $("chart"),
    w = el.clientWidth,
    h = el.clientHeight;
  if (w < 120 || h < 70) return;
  $("chartTitle").textContent = cap(s.name) + " · " + s.unit;
  $("range").textContent =
    "Normal " +
    s.low +
    "–" +
    s.high +
    "  ·  Limit " +
    s.threshold +
    " " +
    s.unit;
  activate("windows", "window", span);
  const rows = u.history.slice(-(span + 1)),
    end = data.hour;
  const floor = Math.min(s.low, s.threshold),
    ceil = Math.max(s.high, s.threshold),
    pad = 0.1 * (ceil - floor);
  const l = 36,
    r = w - 11,
    t = 5,
    b = h - 21;
  const x = (seq) => l + ((seq - end + span) / span) * (r - l);
  const y = (v) => b - ((v - floor + pad) * (b - t)) / (ceil - floor + 2 * pad);
  const txt = (x, y, v, anchor = "end", color = "#485d73") =>
    '<text x="' +
    x +
    '" y="' +
    y +
    '" fill="' +
    color +
    '" text-anchor="' +
    anchor +
    '">' +
    v +
    "</text>";
  const line = (x1, y1, x2, y2, color, attr = "") =>
    '<line x1="' +
    x1 +
    '" y1="' +
    y1 +
    '" x2="' +
    x2 +
    '" y2="' +
    y2 +
    '" stroke="' +
    color +
    '" ' +
    attr +
    "/>";
  let body =
    '<svg role="img" aria-label="' +
    s.name +
    " over the last " +
    span +
    ' hours" viewBox="0 0 ' +
    w +
    " " +
    h +
    '">';
  const marks = [
    s.low,
    s.high,
    s.threshold,
    (s.threshold + (s.direction === "above" ? s.high : s.low)) / 2,
  ];
  for (const v of marks) {
    const limit = s.threshold === v;
    body +=
      line(
        l,
        y(v),
        r,
        y(v),
        limit ? "#bd4053" : "#d6e0eb",
        limit ? 'stroke-dasharray="5 6"' : "",
      ) + txt(l - 8, y(v) + 4, fmt(v), "end", limit ? "#a6233e" : "#485d73");
  }
  body +=
    '<rect x="' +
    l +
    '" y="' +
    y(s.high) +
    '" width="' +
    (r - l) +
    '" height="' +
    (y(s.low) - y(s.high)) +
    '" fill="#dbf1e8" opacity=".8"/>';
  for (let i = 0; i <= 4; i++) {
    const ago = (span * (4 - i)) / 4,
      px = x(end - ago);
    body += txt(
      px,
      h - 1,
      ago ? ago + "h" : "Now",
      i === 4 ? "end" : i === 0 ? "start" : "middle",
    );
  }
  let path = "",
    pen = "M";
  for (const [seq, , raw] of rows) {
    if (raw[j] === null) {
      pen = "M";
      continue;
    }
    path += pen + x(seq).toFixed(1) + " " + y(raw[j]).toFixed(1) + " ";
    pen = "L";
  }
  for (const event of u.events) {
    if (event.hour < end - span || !["Warning", "Service"].includes(event.kind))
      continue;
    const px = x(event.hour),
      tone = event.kind === "Service" ? "#285988" : "#945510";
    body +=
      line(px, t, px, b, tone, 'stroke-dasharray="2 4"') +
      txt(
        px > w - 80 ? px - 5 : px + 5,
        t + 9,
        event.kind,
        px > w - 80 ? "end" : "start",
        tone,
      );
  }
  if (path)
    body +=
      '<path d="' +
      path +
      '" stroke="#006b78" fill="none" stroke-width="2.25"/>';
  if (u.raw[j] !== null)
    body +=
      '<circle cx="' +
      r +
      '" cy="' +
      y(u.raw[j]) +
      '" r="4" fill="#006b78" stroke="#ffffff"/>';
  if (hover !== null) {
    const idx = Math.max(
      0,
      Math.min(rows.length - 1, Math.round(((hover - l) / (r - l)) * span)),
    );
    const [seq, , values, state] = rows[idx],
      px = x(seq),
      bx = Math.min(w - 175, Math.max(0, px - 82));
    body +=
      line(px, t, px, b, "#8198ad") +
      '<rect x="' +
      bx +
      '" y="0" width="172" height="25" fill="#324863" rx="4"/>' +
      txt(
        bx + 86,
        17,
        end -
          seq +
          " h ago · " +
          (values[j] == null ? cap(state) : val(values[j]) + " " + s.unit),
        "middle",
        "#fff",
      );
  }
  el.innerHTML = body + "</svg>";
}

const pair = (key, value) =>
  '<div class="pair"><span>' + key + "</span><b>" + value + "</b></div>";
function forecastTrend(u) {
  const points = u.forecasts
    .filter((p) => p[0] > (u.repairedAt || 0))
    .slice(-14);
  if (points.length < 2 || !u.life) return "";
  const values = points.map((p) => p[2]);
  const min = Math.min(...values),
    max = Math.max(...values);
  const elapsed = points.at(-1)[0] - points[0][0];
  const trace = points
    .map(
      ([t, , value]) =>
        (((t - points[0][0]) * 110) / elapsed + 2).toFixed(1) +
        "," +
        (30 - (26 * (value - min)) / Math.max(1, max - min)).toFixed(1),
    )
    .join(" ");
  return (
    '<div class="readback"><small>Life estimates over ' +
    elapsed +
    " h<br>" +
    fmt(values[0]) +
    " h → " +
    fmt(values.at(-1)) +
    ' h</small><svg viewBox="0 0 115 34" aria-hidden="true"><polyline points="' +
    trace +
    '"/></svg></div>'
  );
}
function showDetails() {
  if (!dialogMode || !data) return;
  const u = data.selected,
    s = u.signals[u.sensor],
    live = isAlert(u);
  const packet = u.packet;
  let title,
    body,
    cmd = "",
    label = "";
  if (dialogMode === "roles") {
    title = "Who does what?";
    body = roleGuide(u);
  } else if (dialogMode === "inject") {
    title = "Simulate a fault on " + u.id;
    if (data.canInject && channel < 2) {
      cmd = channel === 0 ? "primary" : "alternate";
      label = "Start " + u.signals[channel].name + " drift";
      body = "<p>The selected reading will drift toward its limit. Watch the same unit in Live monitoring in the main app. Detection and remaining life are calculated independently.</p>";
    } else body = "<p>This unit already has a scenario in progress.</p>";
  } else if (dialogMode === "why") {
    title = "AI monitoring";
    body = explanation(u);
  } else if (dialogMode === "api") {
    title = "Incoming telemetry";
    body =
      "<p>Local equipment feed · 40 simulated devices. Each sample represents one operating hour.</p><pre>" +
      JSON.stringify(
        { receivedAt: data.stamp, sequence: data.hour, ...packet },
        null,
        2,
      ) +
      '</pre><a href="/api/telemetry" target="_blank" rel="noopener">Open full JSON feed ' +
      icon("link") +
      "</a>";
  } else {
    const current = u.raw[u.sensor] ?? u.previous[u.sensor];
    title = u.id + " · " + u.name;
    body =
      tag(u.status) +
      pair("Operating time", fmt(u.usage) + " h") +
      pair("Playback profile", u.profile + " · " + u.component);
    if (dialogMode === "alert" && live) {
      body +=
        pair("Recommended inspection", u.maintenance.inspection) +
        pair("Decision owner", "PM Planner");
      body +=
        "<h3>" +
        u.message +
        "</h3>" +
        pair("Last " + s.name, val(current) + " " + s.unit) +
        pair("Normal range", s.low + "–" + s.high + " " + s.unit) +
        pair("Operating limit", s.threshold + " " + s.unit);
      if (u.life)
        body +=
          pair("Predicted life", fmt(u.life[1]) + " h") +
          pair(
            "Estimated range",
            fmt(u.life[0]) + "–" + fmt(u.life[2]) + " h",
          ) +
          forecastTrend(u);
      else if (u.status !== "Limit") body += "<p>" + u.reason + "</p>";
      if (!u.ack) {
        body +=
          "<h3>Review the alert</h3><p>Acknowledging records your review. Monitoring continues while the unit is running.</p>";
        cmd = "ack";
        label = "Acknowledge alert";
      } else {
        body +=
          "<h3>Confirm corrective service</h3>" +
          pair("Proposed task", u.maintenance.task) +
          pair(
            "Assigned to",
            "Simulated " + u.maintenance.skill.toLowerCase(),
          ) +
          "<p>As Planner, confirm this work after reviewing the inspection. The simulator handles the Technician step and restarts the unit after six operating hours. Verification requires 72 fresh steady readings.</p>";
        cmd = "repair";
        label = "Create work order & start service";
      }
    } else {
      body += "<h3>Latest readings</h3>";
      for (const [j, signal] of u.signals.entries())
        body += pair(cap(signal.name), val(u.raw[j]) + " " + signal.unit);
      if (u.order) {
        const order = u.order,
          idx = u.before.sensor;
        body +=
          "<h3>" +
          order.id +
          "</h3>" +
          pair("Status", order.status) +
          pair("Assigned work", u.maintenance.task) +
          pair("Technician", order.due === null ? "PM Technician" : "Simulated " + u.maintenance.skill.toLowerCase()) +
          pair(
            "Created by",
            order.automatic ? "Simulated crew" : "PM Planner (demo)",
          ) +
          pair(
            "Before service",
            val(u.before.values[idx]) + " " + u.signals[idx].unit,
          );
        if (order.completed)
          body += pair(
            "Current " + u.signals[idx].name,
            val(u.raw[idx]) + " " + u.signals[idx].unit,
          );
      }
      body += "<h3>Model assessment</h3><p>" + u.message + "</p>";
    }
    body +=
      '<p class="disclosure">Simulated equipment · Playback estimates for demonstration only.</p>';
  }
  $("detailTitle").textContent = title;
  set($("detailBody"), body);
  set(
    $("detailAction"),
    cmd
      ? '<button class="primary" data-cmd="' +
          cmd +
          '" data-incident="' +
          u.incident +
          '">' +
          label +
          icon("arrow") +
          "</button>"
      : "<button data-close>Close</button>",
  );
  if (!$("detail").open) $("detail").showModal();
}
const pages = {
  equipment: [
    "Equipment simulator",
    "Inspect sensor readings from the fleet as they arrive.",
  ],
  monitoring: [
    "AI monitoring",
    "See how the model detected a change and how much operating life may remain.",
  ],
  maintenance: [
    "Maintenance",
    "Review recommendations, confirm work and track recovery after repair.",
  ],
};
let screen = "equipment";
function openUnits() {
  $("dialogList").append($("unitPanel"));
  $("unitsDialog").showModal();
  $("search").focus();
}
$("unitsDialog").addEventListener("close", () =>
  $("equipmentList").append($("unitPanel")),
);
function pathFor(route, key = selected) {
  return "#" + route + (key === "priority" ? "" : "/" + key);
}
function linkUnits() {
  for (const link of document.querySelectorAll("[data-route]")) {
    link.href = pathFor(link.dataset.route);
  }
}
function showPage() {
  const [route, key] = location.hash.slice(1).split("/");
  screen = Object.hasOwn(pages, route) ? route : "equipment";
  const validKey = /^(AIR|LND|CNC|SEA)-(0[1-9]|10)$/.test(key);
  const change = validKey && selected !== key;
  if (change) {
    selected = key;
    const target = data?.units.find(u => u.id === key);
    if (target && $("category").value !== target.category) $("category").value = "";
  }
  if ($("unitsDialog").open) $("unitsDialog").close();
  if ($("detail").open) $("detail").close();
  dialogMode = "";
  const [title, intro] = pages[screen];
  document.title = title + " · Predictive Maintenance";
  $("pageTitle").textContent = title;
  $("intro").textContent = intro;
  for (const id of Object.keys(pages)) $(id).hidden = id !== screen;
  $("selectedRow").hidden = screen === "equipment";
  $("modelClock").hidden = screen !== "monitoring";
  $("workContext").hidden = screen !== "maintenance";
  for (const link of document.querySelectorAll(".sim-flow [data-route]")) {
    const active = link.dataset.route === screen;
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (screen === "monitoring") graph = "sensor";
  hover = null;
  linkUnits();
  window.scrollTo(0, 0);
  if (change && data) read();
  else if (data) render();
}
function formatRow(u) {
  return (
    '<span class="thumb"><span class="photo ' +
    u.profile +
    '"></span></span><span class="idlabel"><strong>' +
    u.id +
    " · " +
    u.name +
    "</strong><small>" +
    u.category +
    " · " +
    fmt(u.usage) +
    " h since service</small></span>"
  );
}
function recentReadings(u) {
  const rows = u.history.slice(-5).reverse();
  const s = u.signals[channel];
  $("recentNote").textContent =
    cap(s.name) + " selected";
  const labels = u.signals
    .map(
      (signal, i) =>
        '<th scope="col" class="signal ' +
        (channel === i ? "picked" : "") +
        '">' +
        cap(signal.name) +
        " <small>" +
        signal.unit +
        "</small></th>",
    )
    .join("");
  const body = rows
    .map(([seq, , raw, state]) => {
      const fields = raw
        .map(
          (v, i) =>
            '<td class="signal ' +
            (i === channel ? "picked" : "") +
            '">' +
            val(v) +
            "</td>",
        )
        .join("");
      const when = data.hour - seq;
      return (
        '<tr><th scope="row">' +
        (when ? when + " h ago" : "Now") +
        "</th>" +
        fields +
        "<td>" +
        cap(state) +
        "</td></tr>"
      );
    })
    .join("");
  set(
    $("recentTable"),
    '<table aria-label="Recent sensor readings, in simulation hours"><thead><tr><th scope="col">Time</th>' +
      labels +
      '<th scope="col">State</th></tr></thead><tbody>' +
      body +
      "</tbody></table>",
  );
}
function aiSummary(u) {
  const a = u.analysis,
    e = a.evidence;
  const s = u.signals[u.sensor];
  $("profileName").textContent = "Playback " + u.profile + " · " + u.component;
  let text;
  if (u.status === "Service")
    text =
      "The unit is isolated. The last estimate is retired. Sensor analysis will resume after service.";
  else if (u.status === "Learning")
    text =
      "The model is collecting a new baseline. It has " +
      u.samples +
      " of 72 steady readings since the repair. Startup readings are excluded.";
  else if (u.status === "Limit")
    text =
      cap(s.name) +
      " reached the " +
      s.threshold +
      " " +
      s.unit +
      " limit. The equipment stopped, so there is no current remaining-life estimate.";
  else if (u.status === "Healthy")
    text =
      "The latest 72 steady readings show no persistent fault. The model continues to check this unit. It only estimates remaining life when it has enough evidence of degradation.";
  else if (anomaly(u) === "Confirmed" && e?.slot != null) {
    const recent = e.recent[e.slot];
    text =
      cap(s.name) +
      " averaged " +
      val(recent.mean) +
      " " +
      s.unit +
      " across five steady readings. " +
      recent.outside +
      " of those readings were outside the range for their load. At least three successive model checks confirmed the same trend.";
  } else if (u.status === "Watch")
    text =
      "A change in the readings needs more evidence. The model waits for three matching checks and a consistent sensor trend before confirming a known pattern.";
  else text = u.reason;
  $("reasonText").textContent = text;
  set(
    $("plotSensors"),
    u.signals
      .map(
        (signal, i) =>
          '<button data-channel="' +
          i +
          '" aria-pressed="' +
          (graph === "sensor" && i === channel) +
          '"><span>' +
          cap(signal.name) +
          "</span><b>" +
          val(u.raw[i]) +
          " <small>" +
          signal.unit +
          "</small></b></button>",
      )
      .join(""),
  );
}
function progressSteps(u) {
  const job = u.order,
    active = isAlert(u),
    service = u.status === "Service",
    verify = u.status === "Learning";
  const complete = !active && job?.status === "Verified";
  const started = service || verify || complete;
  const steps = [
    [
      "PM Planner",
      active
        ? u.ack
          ? "Alert acknowledged. Decide whether to start work."
          : "Review the alert and decide whether to approve service."
        : started
          ? job.automatic
            ? "The simulator scheduled automatic service."
            : "Work approved and assigned."
          : "No open alert.",
      active ? "current" : started ? "done" : "",
    ],
    [
      data.manual ? "PM Technician" : "PM Technician · Simulated",
      data.manual ? data.manual + " · Main application" : service
        ? job.id +
          " in progress · " +
          Math.max(0, job.due - data.hour) +
          " h remaining"
        : verify || complete
          ? job.id + " completed. Unit restarted."
          : "Carries out the work once approved.",
      service ? "current" : verify || complete ? "done" : "",
    ],
    [
      "AI verification",
      verify
        ? u.samples + " of 72 steady readings received."
        : complete
          ? "Recovery verified using fresh readings."
          : "Checks fresh readings after the repair.",
      verify ? "current" : complete ? "done" : "",
    ],
  ];
  set(
    $("handoff"),
    steps
      .map(
        ([title, desc, state], i) =>
          '<div class="phase ' +
          state +
          '"><span>' +
          (state === "done" ? icon("ok") : i + 1) +
          "</span><div><b>" +
          title +
          "</b><p>" +
          desc +
          "</p>" +
          (i === 2 && verify
            ? '<progress max="72" value="' + u.samples + '"></progress>'
            : "") +
          "</div></div>",
      )
      .join(""),
  );
  if (verify || complete) {
    const j = u.before.sensor;
    $("guidance").insertAdjacentHTML(
      "beforeend",
      '<div class="comparison">' +
        cap(u.signals[j].name) +
        " <b>" +
        val(u.before.values[j]) +
        " → " +
        val(u.raw[j]) +
        " " +
        u.signals[j].unit +
        "</b></div>",
    );
    $("guidance").markup = null;
  }
}
function render() {
  const u = data.selected;
  const operating = data.units.filter((unit) => !["Service", "Limit"].includes(unit.status)).length;
  const alerts = data.units.filter(isAlert).length;
  $("simTime").textContent = "Hour " + fmt(data.hour);
  $("simSpeed").textContent = data.speed + (data.speed === 1 ? " operating hour" : " operating hours") + " / second";
  $("fleetOperating").textContent = operating + " / " + data.units.length;
  $("fleetAttention").textContent = alerts + (alerts === 1 ? " unit with an alert" : " units with alerts");
  const route = pathFor(screen);
  if (location.hash !== route) history.replaceState(null, "", route);
  linkUnits();
  $("name").textContent = u.id + " · " + u.name;
  $("meta").textContent =
    u.category +
    " · " +
    titles[u.profile] +
    " · " +
    fmt(u.usage) +
    " h since service" + (data.controlled ? " · Controlled fault" : "");
  $("badge").innerHTML = tag(u.status);
  set($("selectedMeta"), formatRow(u) + tag(u.status));
  renderList();
  if (screen === "equipment") {
    machine(u);
    recentReadings(u);
  } else if (screen === "monitoring") {
    condition(u);
    aiSummary(u);
    drawChart();
  } else {
    condition(u);
    progressSteps(u);
    activity();
    const note =
      u.status === "Service" || u.status === "Learning"
        ? u.order.id + " · " + u.order.status
        : isAlert(u)
          ? u.life
            ? "Estimated life left · " + fmt(u.life[1]) + " h"
            : anomaly(u)
          : u.order?.status === "Verified"
            ? "Repair verified"
            : "No active warning";
    set(
      $("workContext"),
      "<span>" +
        note +
        '</span><a href="' +
        pathFor("monitoring") +
        '">View AI evidence</a>',
    );
  }
  showDetails();
}
function connection(message = "") {
  $("banner").hidden = !message;
  $("banner").textContent = message;
  $("connected").textContent = message ? "Feed unavailable" : "Feed online";
  $("api").classList.toggle("offline", !!message);
  $("controls").inert = !!message;
  if (message) {
    $("modelClock").textContent = "AI monitoring · Disconnected";
    $("modelClock").markup = null;
  }
  $("detailAction").inert = !!message;
}
async function read(command, incident) {
  if (busy) return;
  const n = ++version;
  const key = selected;
  if (command) busy = true;
  try {
    const response = await fetch(
      command ? "/api/control" : "/api/monitor/" + key,
      command
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Run": data.run },
            body: JSON.stringify({ id: key, command, incident, session: data.session,
              cycle:data.selected.services, snapshot:true }),
            signal: AbortSignal.timeout(5000),
          }
        : { signal: AbortSignal.timeout(5000) },
    );
    if (n !== version) return;
    if (!response.ok && command) {
      toast("The alert changed. Check the latest unit status.");
      $("detail").close();
      return;
    }
    const d = await response.json();
    if (n !== version) return;
    if (d.error || !response.ok) throw Error(d.error || "Feed unavailable");
    const reconnecting = !$("banner").hidden;
    connection();
    if (
      !command &&
      !reconnecting &&
      data?.selected.id === key &&
      d.run === data.run &&
      d.revision === data.revision
    )
      return;
    selected = d.selected.id;
    if (
      data?.selected.id !== key ||
      data?.selected.incident !== d.selected.incident ||
      data?.selected.sensor !== d.selected.sensor
    )
      channel = d.selected.sensor;
    data = d;
    if (command) {
      $("detail").close();
      dialogMode = "";
      toast(
        command === "ack"
          ? "Alert acknowledged for " + key
          : command === "repair" ? d.selected.order.id + " created for " + key : "Controlled drift started for " + key,
      );
    }
    render();
  } catch (err) {
    if (n === version)
      connection(
        "Equipment feed unavailable. Displaying the last received readings.",
      );
    console.error(err);
  } finally {
    if (command) busy = false;
  }
}
function selectUnit(key) {
  if ($("unitsDialog").open) $("unitsDialog").close();
  selected = key;
  if (innerWidth < 760) window.scrollTo(0, 0);
  read();
}
let timer;
function poll() {
  clearTimeout(timer);
  if (!document.hidden && !busy) read();
  timer = setTimeout(poll, 850);
}
document.addEventListener("click", (ev) => {
  const button = ev.target.closest("[data-channel],button");
  if (!button) return;
  const d = button.dataset;
  if (d.close !== undefined) {
    $("detail").close();
    return;
  }
  if (button.id === "expand") {
    if (document.fullscreenElement) document.exitFullscreen();
    else
      document.documentElement
        .requestFullscreen()
        .catch(() => toast("Fullscreen is unavailable here."));
    return;
  }
  if (button.id === "closeUnits") {
    $("unitsDialog").close();
    return;
  }
  if (!data || busy || data.selected.id !== selected) return;
  if (d.switch !== undefined) {
    openUnits();
    return;
  }
  if (d.unit) {
    graph = "sensor";
    hover = null;
    if (button.closest("#events")) {
      filter = "all";
      $("category").value = "";
      $("search").value = "";
    }
    selectUnit(d.unit);
  } else if (button.id === "clearFilters") {
    filter = "all";
    $("category").value = "";
    $("search").value = "";
    filterUnits();
  } else if (d.filter) {
    filter = d.filter;
    filterUnits();
  } else if (d.show) {
    scope = d.show;
    activity();
  } else if (d.graph) {
    graph = d.graph;
    hover = null;
    aiSummary(data.selected);
    drawChart();
  } else if (d.channel !== undefined) {
    graph = "sensor";
    hover = null;
    channel = Number(d.channel);
    if (screen === "equipment") {
      machine(data.selected);
      recentReadings(data.selected);
    } else {
      aiSummary(data.selected);
      drawChart();
    }
  } else if (d.window) {
    span = Number(d.window);
    drawChart();
  } else if (d.open || button.id === "api") {
    dialogMode = d.open || "api";
    showDetails();
  } else if (d.cmd) {
    read(d.cmd, Number(d.incident));
  }
});
$("detail").addEventListener("close", () => {
  dialogMode = "";
});
$("category").addEventListener("change", filterUnits);
$("search").addEventListener("input", filterUnits);
$("chart").addEventListener("pointermove", (e) => {
  hover = e.clientX - $("chart").getBoundingClientRect().left;
  drawChart();
});
$("chart").addEventListener("pointerleave", () => {
  hover = null;
  drawChart();
});
window.addEventListener("hashchange", showPage);
showPage();
new ResizeObserver(drawChart).observe($("chart"));
document.addEventListener("visibilitychange", poll);
poll();
