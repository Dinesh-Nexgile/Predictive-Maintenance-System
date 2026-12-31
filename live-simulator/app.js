"use strict";
const $ = (id) => document.getElementById(id);
const icons = {
  pulse: "M2 12h5l3-9 4 18 3-9h5",
  search: "M17 17l5 5M19 10.5a8.5 8.5 0 1 1-17 0 8.5 8.5 0 1 1 17 0",
  skip: "M3 5l9 7-9 7zM13 5l9 7-9 7z",
  reset: "M3 10a9 9 0 1 1 2 8M3 4v6h6",
  pause: "M8 5v14m8-14v14",
  play: "M6 4l13 8-13 8z",
  tool: "M14 4a6 6 0 0 0-3 7L3 19a2 2 0 0 0 3 3l8-8a6 6 0 0 0 7-8l-4 4-3-3 4-4a6 6 0 0 0-4 1",
  all: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  Healthy: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12l4 4 6-7",
  Warning: "M12 3L1 21h22zM12 10v4m0 3v.2",
  Learning: "M12 3a9 9 0 1 0 9 9M12 7v5l3 2m0-10h.1m3 2h.1m2 3h.1",
  Aircraft:
    "M22 3q-1-2-4 0l-5 5-9-2-2 2 8 4-4 5-3-1-1 1 5 5 1-1-1-3 5-4 4 8 2-2-2-9 5-5z",
  Marine:
    "M4 17L2 11l10-3 10 3-2 6M6 9V5h12v4M12 5V2M12 8v7M2 20q2 2 5 0t5 0 5 0 5 0",
  "Land vehicles":
    "M2 17V5h13v12M15 9h4l3 4v4M8 17h8M3 18a2.4 2.4 0 1 0 4.8 0 2.4 2.4 0 1 0-4.8 0M16 18a2.4 2.4 0 1 0 4.8 0 2.4 2.4 0 1 0-4.8 0",
  Factory: "M2 21V3h4l1 9 7-5v5l8-5v14zM6 17h1m4 0h1m4 0h1",
};
const icon = (name) =>
  '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' +
  icons[name] +
  '"/></svg>';
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
const pill = (status) =>
  '<span class="pill ' + status + '">' + status + "</span>";
const number = (n) =>
  Number(n).toLocaleString("en-US", { maximumFractionDigits: 1 });
const cap = (text) => text[0].toUpperCase() + text.slice(1);
const groups = [
  ["all", "All units", () => true],
  ["Healthy", "Healthy", (u) => u.status === "Healthy"],
  [
    "Warning",
    "Needs attention",
    (u) => ["Limit", "Review", "Warning", "Watch"].includes(u.status),
  ],
  [
    "Learning",
    "Awaiting data",
    (u) => ["Learning", "Offline"].includes(u.status),
  ],
];
let data = null,
  selected = "AIR-01",
  channel = 0,
  filter = "all",
  mine = false,
  busy = false,
  serial = 0;
const sortOrder = [
  "Limit",
  "Warning",
  "Review",
  "Watch",
  "Offline",
  "Learning",
  "Healthy",
];
function setContent(el, content) {
  if (el.lastMarkup !== content) {
    const focus =
      el.contains(document.activeElement) && document.activeElement.dataset;
    el.innerHTML = content;
    el.lastMarkup = content;
    if (focus) {
      for (const k of ["unit", "group", "channel", "cmd"])
        if (focus[k])
          el.querySelector("[data-" + k + '="' + focus[k] + '"]')?.focus({
            preventScroll: true,
          });
    }
  }
}
function filtered() {
  const category = $("category").value;
  const search = $("search").value.toLowerCase().trim();
  return data.units
    .filter(groups.find((g) => g[0] === filter)[2])
    .filter(
      (u) =>
        (!category || category === u.category) &&
        (u.id + " " + u.name + " " + u.category).toLowerCase().includes(search),
    )
    .sort((a, b) => sortOrder.indexOf(a.status) - sortOrder.indexOf(b.status));
}
function fleet() {
  setContent(
    $("metrics"),
    groups
      .map(
        ([id, label, test]) =>
          '<button class="metric ' +
          id +
          '" data-group="' +
          id +
          '" aria-pressed="' +
          (filter === id) +
          '"><i>' +
          icon(id) +
          "</i><span><small>" +
          label +
          "</small><b>" +
          data.units.filter(test).length +
          "</b></span></button>",
      )
      .join(""),
  );
  const items = filtered();
  $("count").textContent = items.length + " of " + data.units.length;
  setContent(
    $("units"),
    items
      .map(
        (u) =>
          '<button class="unit" data-unit="' +
          u.id +
          '" aria-pressed="' +
          (u.id === selected) +
          '"><i>' +
          icon(u.category) +
          "</i><span><b>" +
          u.id +
          "</b><small>" +
          u.name +
          "</small></span>" +
          pill(u.status) +
          "</button>",
      )
      .join("") ||
      '<p class="empty">No matching units. Try another filter.</p>',
  );
}
function events() {
  $("mine").setAttribute("aria-pressed", mine);
  $("allEvents").setAttribute("aria-pressed", !mine);
  const list = mine ? data.selected.events : data.events;
  setContent(
    $("events"),
    list
      .map(
        (e) =>
          '<div class="event"><time>H ' +
          number(e.hour) +
          '</time><button data-unit="' +
          e.id +
          '">' +
          e.id +
          "</button>" +
          pill(e.kind) +
          "<span>" +
          e.message +
          "</span></div>",
      )
      .join("") || '<p class="empty">No activity recorded for this unit.</p>',
  );
}
function life(u) {
  if (u.life) {
    const [early, point, late] = u.life;
    const x = 5 + (90 * (point - early)) / Math.max(0.01, late - early);
    $("life").innerHTML =
      '<div class="big">' +
      number(point) +
      " <span>hours</span></div><p>Expected operating life left</p>" +
      '<svg class="range" aria-hidden="true"><path/><line x1="5%" y1="15" x2="95%" y2="15" stroke="#c7dfdf" stroke-width="5"/>' +
      [5, 95]
        .map(
          (at) =>
            '<circle cx="' +
            at +
            '%" cy="15" r="4" fill="#91bcbc" stroke="none"/>',
        )
        .join("") +
      '<circle cx="' +
      x +
      '%" cy="15" r="7" fill="#007880" stroke="white" stroke-width="2"/></svg>' +
      '<div class="bounds"><div>Earliest<b>' +
      number(early) +
      " h</b></div><div>Latest<b>" +
      number(late) +
      " h</b></div></div>";
  } else {
    $("life").innerHTML = '<div class="big">—</div><p>' + u.reason + "</p>";
  }
  const advice = {
    Limit: "Service the simulated unit to resume operation.",
    Healthy: "Continue monitoring.",
    Watch: "Watch the next model checks for a consistent pattern.",
    Review: "Check the sensor history before making a maintenance decision.",
    Warning: "Review this unit for inspection.",
    Offline: "Restore the feed to collect a new baseline.",
    Learning: "New readings are kept separate from earlier history.",
  };
  $("diagnosis").innerHTML =
    "<b>" + u.message + "</b><p>" + advice[u.status] + "</p>";
  $("scoreTime").textContent =
    u.scoreAt === null
      ? "Model check pending"
      : "Playback model · Checked at H " + number(u.scoreAt);
}
function readings(u) {
  const last = u.history.at(-1);
  $("context").textContent =
    u.status === "Limit"
      ? "Stopped at H " + number(u.clock)
      : u.raw[0] === null
        ? "No current sample"
        : (last[3] === "startup" ? "Startup · " : "") +
          u.load +
          " load · " +
          u.ambient +
          " °C";
  setContent(
    $("sensors"),
    u.signals
      .map(
        (s, j) =>
          '<button class="sensor" data-channel="' +
          j +
          '" aria-pressed="' +
          (j === channel) +
          '"><small>' +
          s.name +
          "</small><b>" +
          (u.raw[j] === null ? "—" : u.raw[j].toFixed(2)) +
          "</b> <span>" +
          s.unit +
          "</span></button>",
      )
      .join(""),
  );
  chart();
}
function chart() {
  if (!data) return;
  const u = data.selected,
    s = u.signals[channel],
    rows = u.history.slice(-96);
  const w = $("chart").clientWidth,
    h = 182,
    l = 38,
    r = w - 14,
    t = 15,
    b = h - 25;
  const values = rows.map((row) => row[2][channel]).filter((v) => v !== null);
  const min = Math.min(s.low, s.threshold, ...values),
    max = Math.max(s.high, s.threshold, ...values);
  const gap = (max - min) * 0.08,
    bottom = Math.max(0, min - gap),
    top = max + gap;
  const X = (i) => l + ((r - l) * i) / (rows.length - 1);
  const Y = (v) => b - ((v - bottom) * (b - t)) / (top - bottom);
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
  const label = (x, y, text, pos = "end", color = "#587186") =>
    '<text x="' +
    x +
    '" y="' +
    y +
    '" text-anchor="' +
    pos +
    '" fill="' +
    color +
    '">' +
    text +
    "</text>";
  let svg =
    '<svg role="img" aria-label="' +
    s.name +
    " readings, normal range " +
    s.low +
    " to " +
    s.high +
    ", limit " +
    s.threshold +
    " " +
    s.unit +
    '" viewBox="0 0 ' +
    w +
    " " +
    h +
    '">';
  const ticks = [
    s.low,
    s.high,
    s.threshold,
    (s.threshold + (s.direction === "above" ? s.high : s.low)) / 2,
  ].sort((a, b) => a - b);
  for (const v of ticks) {
    if (v === s.threshold) continue;
    svg +=
      line(l, Y(v), r, Y(v), "#e4ecf1") + label(l - 8, Y(v) + 4, number(v));
  }
  const count = w > 380 ? 5 : 3;
  for (let j = 0; j < count; j++) {
    const i = Math.round(((rows.length - 1) * j) / (count - 1));
    svg += label(
      X(i),
      h - 6,
      number(rows[i][0]),
      j === 0 ? "start" : j === count - 1 ? "end" : "middle",
    );
  }
  svg +=
    '<rect x="' +
    l +
    '" y="' +
    Y(s.high) +
    '" width="' +
    (r - l) +
    '" height="' +
    (Y(s.low) - Y(s.high)) +
    '" fill="#dff4ef"/>';
  svg +=
    line(
      l,
      Y(s.threshold),
      r,
      Y(s.threshold),
      "#d76255",
      'stroke-dasharray="5 5" stroke-width="1.5"',
    ) + label(l - 8, Y(s.threshold) + 4, number(s.threshold), "end", "#b3463d");
  let path = "",
    pen = "M";
  rows.forEach((row, i) => {
    const v = row[2][channel];
    if (v === null) {
      pen = "M";
      if (row[3] === "service")
        svg +=
          line(X(i), t, X(i), b, "#6b88a4", 'stroke-dasharray="3 3"') +
          label(X(i) - 3, b - 4, "Service");
      return;
    }
    path += pen + X(i).toFixed(2) + " " + Y(v).toFixed(2) + " ";
    pen = "L";
  });
  if (path)
    svg +=
      '<path d="' +
      path +
      '" fill="none" stroke="#058790" stroke-width="2.3"/>';
  const latest = u.raw[channel];
  if (latest !== null)
    svg +=
      '<circle cx="' +
      r +
      '" cy="' +
      Y(latest) +
      '" r="4.5" fill="#00757d" stroke="white" stroke-width="2"/>';
  if (!values.length)
    svg += label((l + r) / 2, 90, "No readings in this window", "middle");
  $("chart").innerHTML = svg + '<g id="hover"></g></svg>';
  $("chart").onpointermove = (e) => {
    const offset = e.clientX - $("chart").getBoundingClientRect().left;
    const i = Math.max(
      0,
      Math.min(
        rows.length - 1,
        Math.round(((offset - l) / (r - l)) * (rows.length - 1)),
      ),
    );
    const row = rows[i],
      v = row[2][channel],
      x = X(i),
      bx = Math.min(w - 175, Math.max(0, x - 80));
    const text =
      "H " +
      row[0] +
      " · " +
      (v === null ? cap(row[3]) : v.toFixed(2) + " " + s.unit);
    $("hover").innerHTML =
      line(x, t, x, b, "#5295a1") +
      (v === null
        ? ""
        : '<circle cx="' + x + '" cy="' + Y(v) + '" r="4" fill="#00757d"/>') +
      '<rect x="' +
      bx +
      '" y="0" width="174" height="25" rx="5" fill="#12364d"/>' +
      label(bx + 87, 17, text, "middle", "white");
  };
  $("chart").onpointerleave = () => {
    $("hover").innerHTML = "";
  };
}
function scenarios(u) {
  const stopped = u.status === "Limit",
    active = u.fault !== null;
  const name = (s) =>
    cap(s.name) + (s.direction === "above" ? " rise" : " drop");
  $("scenarioNote").textContent = stopped
    ? "Stopped at limit"
    : u.offline
      ? "Sensor feed disconnected"
      : active
        ? name(u.signals[u.fault]) + " in progress"
        : "Applies only to " + u.id;
  const control = (cmd, label, disabled) =>
    '<button data-cmd="' +
    cmd +
    '" ' +
    (disabled ? "disabled" : "") +
    ">" +
    label +
    "</button>";
  setContent(
    $("scenarios"),
    control("primary", name(u.signals[0]), active || u.offline || stopped) +
      control("alternate", name(u.signals[1]), active || u.offline || stopped) +
      control(
        u.offline ? "restore" : "disconnect",
        u.offline ? "Restore feed" : "Sensor outage",
        stopped,
      ),
  );
}
function render() {
  const u = data.selected;
  $("loading").hidden = true;
  $("dashboard").hidden = false;
  $("notice").hidden = true;
  $("connection").textContent = data.paused ? "Paused" : "Running";
  $("connection").className = "connection" + (data.paused ? "" : " live");
  $("clock").innerHTML =
    "<strong>Simulation hour " +
    number(data.hour) +
    "</strong> · " +
    (data.paused ? "Clock paused" : "Updates every " + data.interval + " s");
  $("speed").value = data.interval;
  setContent(
    $("pause"),
    data.paused ? icon("play") + "Resume" : icon("pause") + "Pause",
  );
  $("pause").dataset.cmd = data.paused ? "play" : "pause";
  $("release").textContent = data.bundle.slice(0, 10);
  $("identity").textContent = u.id + " · " + u.name;
  $("status").innerHTML = pill(u.status);
  $("profile").textContent =
    u.category +
    " · Playback " +
    u.profile +
    " · " +
    u.component +
    " · " +
    number(u.usage) +
    " h since service";
  fleet();
  readings(u);
  life(u);
  scenarios(u);
  events();
}
function alertUser(message) {
  $("notice").textContent = message;
  $("notice").hidden = false;
  $("connection").textContent = "Check connection";
  $("connection").className = "connection";
}
async function sync(cmd) {
  if (busy && !cmd) return;
  const request = ++serial;
  const key = selected;
  const same = data?.selected.id === key;
  const headers = data ? { "X-Run": data.run } : {};
  if (cmd) {
    busy = true;
    headers["Content-Type"] = "application/json";
  } else if (same && $("notice").hidden)
    headers["X-Version"] = String(data.version);
  try {
    const res = await fetch(cmd ? "/api/control" : "/api/units/" + key, {
      headers,
      method: cmd ? "POST" : "GET",
      body: cmd ? JSON.stringify({ id: key, command: cmd }) : undefined,
      signal: AbortSignal.timeout(12000),
    });
    if (res.status === 204) return;
    const result = await res.json();
    if (request !== serial) return;
    if (!res.ok || result.error)
      throw Error(result.error || "Unable to read the simulation.");
    if (!same || cmd === "reset") {
      const index = result.selected.fault;
      channel = index === null ? 0 : index;
    }
    data = result;
    render();
  } catch (err) {
    if (request === serial)
      alertUser(
        err.message === "Failed to fetch"
          ? "Simulator disconnected. Showing the last received data."
          : err.message,
      );
  } finally {
    if (cmd) busy = false;
  }
}
function choose(key) {
  if (busy) return;
  selected = key;
  sync();
}
function applyFilter() {
  if (!data) return;
  fleet();
  $("units").scrollTop = 0;
  const list = filtered();
  if (list.length && !list.some((u) => u.id === selected)) choose(list[0].id);
}
function clearFilters() {
  filter = "all";
  $("category").value = "";
  $("search").value = "";
}
async function command(cmd) {
  if (!data || busy || data.selected.id !== selected) return;
  if (["reset", "service"].includes(cmd)) {
    const reset = cmd === "reset";
    $("question").textContent = reset
      ? "Reset this simulation?"
      : "Service " + selected + "?";
    $("consequence").textContent = reset
      ? "All 40 simulated units and their histories will return to the starting scenario."
      : "This clears the simulated fault and starts a fresh 72-sample window. Other units continue independently.";
    $("approve").textContent = reset ? "Reset simulation" : "Service unit";
    const dialog = $("confirm");
    dialog.returnValue = "";
    dialog.showModal();
    await new Promise((resolve) =>
      dialog.addEventListener("close", resolve, { once: true }),
    );
    if (dialog.returnValue !== "yes") return;
    if (reset) {
      clearFilters();
      selected = "AIR-01";
      channel = 0;
    }
  }
  if (cmd === "primary" || cmd === "alternate")
    channel = Number(cmd === "alternate");
  await sync(cmd);
}
document.addEventListener("click", (e) => {
  const button = e.target.closest("button");
  if (!button || !data || busy) return;
  const d = button.dataset;
  if (d.group) {
    filter = filter === d.group ? "all" : d.group;
    if (d.group === "all") clearFilters();
    applyFilter();
  } else if (d.unit) {
    if (button.closest("#events")) clearFilters();
    choose(d.unit);
  } else if (d.channel !== undefined) {
    channel = Number(d.channel);
    readings(data.selected);
  } else if (d.cmd) {
    command(d.cmd);
  } else if (["mine", "allEvents"].includes(button.id)) {
    mine = button.id === "mine";
    events();
  }
});
$("search").addEventListener("input", applyFilter);
$("category").addEventListener("change", applyFilter);
$("speed").addEventListener("change", () =>
  command("speed" + $("speed").value),
);
new ResizeObserver(chart).observe($("chart"));
sync();
setInterval(() => {
  if (!document.hidden && !busy) sync();
}, 1000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) sync();
});
