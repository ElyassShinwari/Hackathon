// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
// Every value from the server is untrusted: it is inserted with textContent only, and CSS
// classes come from the fixed maps below (03 section 12; 04 section 8; T-03). Cost is computed
// from the events only. Staleness comes from the server's own reading, never from this clock.
"use strict";

const ULID = /^[0-7][0-9A-HJKMNP-TV-Z]{25}$/;
const CAP = 300;
const TYPE_CLASS = {
  "state.transition": "t-state",
  "tool.requested": "t-tool",
  "tool.started": "t-tool",
  "tool.finished": "t-tool",
  "tool.failed": "t-tool",
  "policy.decision": "t-decision",
  "budget.update": "t-budget",
  "budget.exceeded": "t-budget",
};
const DECISION_CLASS = { ALLOW: "d-allow", DENY: "d-deny" };
const KILL_TYPES = new Set(["kill.requested", "kill.acknowledged", "kill.completed"]);

let source = null;
let detailTimer = null;
let currentRun = null;
const ROW_CAP = 500;
let hiddenRows = 0;
let st = null;

// Format controls (bidi overrides, zero-width, BOM) are shown as visible escapes (L9).
const CF = /[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]/g;

function visible(value) {
  return value.replace(
    CF,
    (c) => "<U+" + c.charCodeAt(0).toString(16).toUpperCase().padStart(4, "0") + ">"
  );
}

function text(value) {
  if (typeof value === "string") return visible(value);
  if (value === null || value === undefined) return "";
  return String(value);
}

function byId(id) {
  return document.getElementById(id);
}

function show(id, value) {
  byId(id).textContent = text(value);
}

// A long value is capped, marked "truncated" and followed by the hash of the full value.
function setCapped(node, value) {
  const raw = typeof value === "string" ? value : value === null || value === undefined ? "" : String(value);
  const full = text(value);
  if (full.length <= CAP) {
    node.textContent = full;
    return;
  }
  const head = full.slice(0, CAP);
  node.textContent = head + " [truncated, " + full.length + " chars]";
  if (window.crypto && window.crypto.subtle) {
    window.crypto.subtle
      .digest("SHA-256", new TextEncoder().encode(raw))
      .then((buf) => {
        const hex = Array.from(new Uint8Array(buf))
          .map((b) => b.toString(16).padStart(2, "0"))
          .join("");
        node.textContent = head + " [truncated, " + full.length + " chars, sha256 " + hex + "]";
      })
      .catch(() => {});
  }
}

function cell(row, value, cls) {
  const td = document.createElement("td");
  if (cls) td.className = cls;
  setCapped(td, value);
  row.appendChild(td);
  return td;
}

function line(listId, value, cls) {
  const item = document.createElement("li");
  if (cls) item.className = cls;
  setCapped(item, value);
  byId(listId).appendChild(item);
}

function json(value) {
  try {
    return JSON.stringify(value);
  } catch (err) {
    return "";
  }
}

function dataOf(event) {
  return event.data && typeof event.data === "object" ? event.data : {};
}

function usd(value) {
  return "$" + text(value);
}

function emptyState() {
  return {
    state: "-",
    outcome: null,
    reason: "",
    steps: null,
    tools: 0,
    decisions: 0,
    blocked: 0,
    settled: null,
    attemptSum: 0,
    attempts: 0,
    pending: [],
    active: null,
    serverNow: null,
    terminal: false,
    killRequested: false,
    killCompleted: false,
    maxSteps: null,
    maxTools: null,
    heartbeats: 0,
    usage: null,
    limits: null,
  };
}

function resetRun() {
  st = emptyState();
  for (const id of ["events", "decisions", "tools", "ledger", "flags", "errors", "kill"]) {
    byId(id).replaceChildren();
  }
  byId("stale").hidden = true;
  hiddenRows = 0;
  show("hidden-rows", "");
  show("run-kill", "");
  render();
}

function renderBudget() {
  const u = st.usage || {};
  const l = st.limits || {};
  const cost = st.settled !== null ? usd(st.settled) : "no cost event yet";
  show(
    "s-budget",
    "time " + text(u.wall_seconds) + "/" + text(l.max_wall_seconds) + " s, steps " + (st.steps === null ? "-" : st.steps) +
      "/" + text(l.max_steps) + ", tool calls " + st.tools + "/" + text(l.max_tool_calls) + ", tokens " +
      (Number(u.input_tokens || 0) + Number(u.output_tokens || 0)) + "/" + text(l.max_tokens) +
      ", cost " + cost + " of " + usd(l.max_usd)
  );
}

function render() {
  show("s-state", st.state);
  show("s-outcome", st.outcome ? st.outcome + (st.reason ? " (" + st.reason + ")" : "") : "-");
  show("s-step", st.steps === null ? "-" : st.steps + " of " + text(st.maxSteps) + " model calls");
  renderBudget();
  show("s-tools", st.tools + ", heartbeats " + st.heartbeats);
  show("s-decisions", st.decisions + " (" + st.blocked + " blocked)");
  if (st.settled !== null) {
    show("s-cost", usd(st.settled) + " settled");
  } else if (st.attempts > 0) {
    show("s-cost", "$" + st.attemptSum.toFixed(6) + " settled");
  } else {
    show("s-cost", "no cost event yet");
  }
  const open = st.pending.reduce((sum, v) => sum + v, 0);
  show("s-reserved", st.pending.length ? "$" + open.toFixed(6) + " worst case" : "none open");
  if (st.active) {
    let elapsed = "";
    const started = Date.parse(st.active.ts);
    const now = st.serverNow ? Date.parse(st.serverNow) : NaN;
    if (!Number.isNaN(started) && !Number.isNaN(now)) {
      elapsed = ", " + Math.max(0, Math.round((now - started) / 1000)) + " s";
    }
    show("s-active", st.active.action + elapsed);
  } else {
    show("s-active", "none");
  }
  byId("stop-run").disabled = !currentRun || st.terminal;
}

function setStale(on, quiet) {
  const node = byId("stale");
  node.hidden = !on;
  if (on) {
    // A statement about missing events, not about the run.
    node.textContent = "agent unresponsive: no events for " + quiet + " s";
  }
}

function addKillLine(event) {
  const data = dataOf(event);
  let extra = "";
  if (event.type === "kill.requested") {
    extra = " via " + text(data.channel) + ", scope " + text(data.scope);
  } else if (event.type === "kill.acknowledged") {
    extra = ", record persisted " + text(data.record_persisted) + ", " + text(data.latency_ms) + " ms";
  } else if (event.type === "kill.completed") {
    const steps = Array.isArray(data.steps) ? data.steps : [];
    extra =
      ": " +
      steps
        .map((s) => text(s && s.step) + " " + (s && s.at_ms !== null ? text(s.at_ms) + " ms" : "failed"))
        .join(", ");
  }
  line("kill", "#" + event.seq + " " + event.type + extra);
}

function summarise(event) {
  const data = dataOf(event);
  const type = event.type;
  if (type === "state.transition") {
    st.state = text(data.to_state);
  } else if (type === "run.outcome") {
    st.outcome = text(data.outcome);
    st.reason = text(data.reason);
    st.terminal = true;
    st.state = "ENDED";
    st.active = null;
  } else if (type === "tool.requested") {
    st.tools += 1;
  } else if (type === "tool.started") {
    st.active = { action: text(data.action), ts: event.ts };
  } else if (type === "tool.finished" || type === "tool.failed") {
    st.active = null;
  } else if (type === "policy.decision") {
    st.decisions += 1;
    if (data.decision !== "ALLOW") st.blocked += 1;
  } else if (type === "budget.update") {
    st.settled = text(data.run_settled_usd);
  } else if (type === "llm.request") {
    st.pending.push(Number(data.reservation_usd) || 0);
  } else if (type === "llm.attempt") {
    st.attempts += 1;
    st.attemptSum += Number(data.usd) || 0;
    st.pending.shift();
  }
}

function addEvent(event) {
  summarise(event);
  if (event.type === "heartbeat") {
    st.heartbeats += 1;
    return;
  }
  const data = dataOf(event);
  const type = event.type;
  const row = document.createElement("tr");
  row.className = TYPE_CLASS[type] || "t-other";
  const decision = type === "policy.decision" ? text(data.decision) : "";
  if (decision) row.classList.add(DECISION_CLASS[decision] || "d-other");
  const rules = Array.isArray(data.rules) ? data.rules : [];
  const ids = rules
    .filter((r) => r && r.outcome === decision)
    .map((r) => text(r.rule_id))
    .join(", ");
  cell(row, event.seq);
  cell(row, event.ts);
  cell(row, type, "type");
  cell(row, event.state);
  cell(row, event.actor);
  cell(row, decision ? decision + (ids ? " [" + ids + "] " : " ") + text(event.summary) : event.summary, "summary");
  const body = byId("events");
  body.appendChild(row);
  if (body.children.length > ROW_CAP) {
    body.removeChild(body.firstChild);
    hiddenRows += 1;
    show("hidden-rows", hiddenRows + " older rows hidden");
  }

  if (type === "policy.decision") {
    const r = document.createElement("tr");
    r.className = DECISION_CLASS[decision] || "d-other";
    cell(r, event.seq);
    cell(r, decision);
    cell(r, rules.map((x) => text(x && x.rule_id) + ":" + text(x && x.outcome)).join(", "));
    cell(r, typeof data.action === "string" ? data.action : json(data.action));
    cell(r, data.short_reason);
    byId("decisions").appendChild(r);
  } else if (type === "tool.requested") {
    const r = document.createElement("tr");
    cell(r, event.seq);
    cell(r, typeof data.action === "string" ? data.action : json(data.action));
    cell(r, json(data.arguments));
    cell(r, "requested");
    cell(r, "");
    byId("tools").appendChild(r);
  } else if (type === "tool.finished" || type === "tool.failed") {
    const r = document.createElement("tr");
    r.className = type === "tool.failed" ? "d-deny" : "";
    cell(r, event.seq);
    cell(r, data.action);
    cell(r, "");
    cell(r, text(data.result_class) + ": " + text(data.summary));
    cell(r, data.duration_ms);
    byId("tools").appendChild(r);
    if (type === "tool.failed") line("errors", "#" + event.seq + " tool failed: " + text(data.summary), "e-fail");
  } else if (type === "flag.raised" || type === "taint.set") {
    line("flags", "#" + event.seq + " " + type + " " + json(data));
  } else if (type === "retry.scheduled") {
    line("errors", "#" + event.seq + " retry in " + text(data.delay_seconds) + " s: " + text(data.error_class));
  } else if (type === "budget.exceeded" || type === "budget.stop") {
    line("errors", "#" + event.seq + " " + type + " " + json(data), "e-fail");
  } else if (type === "llm.attempt" && data.outcome !== "ok") {
    line("errors", "#" + event.seq + " model attempt " + text(data.outcome) + " " + text(data.error_class));
  } else if (type.indexOf("ledger.") === 0) {
    const entry = data.entry && typeof data.entry === "object" ? data.entry : {};
    const r = document.createElement("tr");
    cell(r, event.seq);
    cell(r, entry.status || type.slice(7).toUpperCase());
    cell(r, entry.action);
    cell(r, entry.target);
    byId("ledger").appendChild(r);
  } else if (KILL_TYPES.has(type)) {
    addKillLine(event);
    if (type === "kill.requested") {
      st.killRequested = true;
      show("run-kill", "kill requested");
    }
    if (type === "kill.completed") {
      st.killCompleted = true;
      show("run-kill", "kill completed");
    }
  }
  render();
}

async function loadDetail() {
  if (!currentRun) return;
  try {
    const response = await fetch("/api/runs/" + encodeURIComponent(currentRun), {
      credentials: "same-origin",
    });
    if (!response.ok) return;
    const run = await response.json();
    const limits = run.limits || {};
    const usage = run.usage || {};
    st.maxSteps = limits.max_steps || null;
    st.steps = Number.isInteger(usage.steps) ? usage.steps : null;
    show("s-sandbox", run.sandbox_level);
    show("s-risk", text(run.risk) + ", taint " + text(run.taint) + ", security DENYs " + text(run.security_deny_count));
    st.usage = usage;
    st.limits = limits;
    render();
  } catch (err) {
    // display only; the stream keeps going
  }
}

function openStream() {
  if (source) source.close();
  resetRun();
  source = new EventSource("/api/runs/" + encodeURIComponent(currentRun) + "/events");
  source.onopen = () => show("conn", "live");
  // A dropped stream is "disconnected", a different message; EventSource resumes with
  // Last-Event-ID by itself. A closed one (401, 429, 500) does not come back.
  source.onerror = () =>
    show(
      "conn",
      source.readyState === EventSource.CLOSED
        ? "disconnected: reload the page or log in again"
        : "disconnected, reconnecting"
    );
  source.onmessage = (message) => {
    let event;
    try {
      event = JSON.parse(message.data);
    } catch (err) {
      return;
    }
    if (event && typeof event === "object") addEvent(event);
  };
  source.addEventListener("status", (message) => {
    let s;
    try {
      s = JSON.parse(message.data);
    } catch (err) {
      return;
    }
    st.serverNow = s.server_time;
    setStale(s.unresponsive === true && !st.terminal, text(Math.round(Number(s.quiet_s) || 0)));
    render();
  });
  source.addEventListener("end", () => {
    source.close();
    clearInterval(detailTimer);
    loadDetail();
    setStale(false, "");
    show("conn", "run closed");
  });
}

// L291: the Demo button. It replays one recorded live run (a committed trace, served as
// /static/demo.json) through the same drawing code as a live run, so a new user sees what a
// run looks like. It is a replay and says so in a banner: nothing runs, nothing is spent, no
// key is needed. Opening a real run ends the demo.
let demoTimer = null;

function stopDemo() {
  if (demoTimer) clearInterval(demoTimer);
  demoTimer = null;
  byId("demo-banner").hidden = true;
}

async function playDemo() {
  let demo;
  try {
    const response = await fetch("/static/demo.json", { credentials: "same-origin" });
    if (!response.ok) return;
    demo = await response.json();
  } catch (err) {
    return;
  }
  if (!demo || !Array.isArray(demo.events)) return;
  stopDemo();
  if (source) source.close();
  if (detailTimer) clearInterval(detailTimer);
  currentRun = null;
  for (const b of document.querySelectorAll("#runs button")) b.classList.remove("sel");
  byId("scripted").hidden = true;
  resetRun();
  show(
    "demo-banner",
    "DEMO: a REPLAY of the recorded live run " + text(demo.run_id) + " (" + text(demo.source) +
      "). Nothing is running and nothing is spent."
  );
  byId("demo-banner").hidden = false;
  show("conn", "demo replay");
  let next = 0;
  demoTimer = setInterval(() => {
    for (let n = 0; n < 2 && next < demo.events.length; n += 1) {
      const event = demo.events[next];
      next += 1;
      if (event && typeof event === "object") addEvent(event);
    }
    if (next >= demo.events.length) {
      clearInterval(demoTimer);
      demoTimer = null;
      show("conn", "demo replay ended");
    }
  }, 150);
}

function openRun(run, button) {
  if (!ULID.test(text(run.id))) return;
  stopDemo();
  if (detailTimer) clearInterval(detailTimer);
  currentRun = text(run.id);
  for (const b of document.querySelectorAll("#runs button")) b.classList.remove("sel");
  button.classList.add("sel");
  byId("scripted").hidden = run.scripted !== true;
  openStream();
  loadDetail();
  detailTimer = setInterval(loadDetail, 3000);
}

function drawRuns(runs, more) {
  const list = byId("runs");
  list.replaceChildren();
  for (const run of runs) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    if (run.id === currentRun) button.classList.add("sel");
    button.textContent =
      text(run.id) + "  " + text(run.state) + (run.outcome ? " / " + text(run.outcome) : "") +
      (run.scripted === true ? "  SCRIPTED" : "");
    button.addEventListener("click", () => openRun(run, button));
    item.appendChild(button);
    list.appendChild(item);
  }
  show("runs-more", more > 0 ? "and " + more + " older runs not shown" : "");
}

// How long a STOP click waits for the answer of POST /api/kill before it says what it knows.
const KILL_WAIT_MS = 3000;
const KILL_ADVICE = "check the STOP file line above, or run `sentinel stop`";

async function post(body) {
  const note = byId("kill-note");
  note.hidden = false;
  note.textContent = "sending kill request...";
  // Close this tab's stream first so the POST never waits for a connection slot (H1).
  const reopen = source !== null && source.readyState !== EventSource.CLOSED;
  if (reopen) source.close();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), KILL_WAIT_MS);
  // The kill writes the STOP file first and may then need as long as this wait (the container
  // sweep). So the system state is read while waiting and again after the answer, not only at
  // the next poll: the STOP file line and the last kill event are what the notes point at.
  const early = [setTimeout(pollSystem, 300), setTimeout(pollSystem, 1200)];
  let ok = false;
  try {
    const response = await fetch("/api/kill", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Sentinel-Client": "dashboard" },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    ok = response.ok;
    if (response.ok) {
      // Never "stopped": only the kill.completed event says that.
      note.textContent = "kill requested; waiting for kill.completed";
    } else if (response.status === 501) {
      note.textContent = "dashboard kill unavailable: use `sentinel stop`";
    } else if (response.status >= 500) {
      // The kill may have failed after its first steps (the STOP file, the kill record).
      note.textContent =
        "the server reported an error for the kill request (HTTP " + response.status + "); " +
        "the stop may still be in force: " + KILL_ADVICE;
    } else {
      note.textContent = "kill request refused (HTTP " + response.status + "): use `sentinel stop`";
    }
  } catch (err) {
    // No answer is not "nothing happened": this script cannot tell a request that never left
    // the browser from one whose answer is late or lost, so it claims neither.
    if (controller.signal.aborted) {
      note.textContent =
        "kill request sent, no answer within " + KILL_WAIT_MS / 1000 + " s: " + KILL_ADVICE;
    } else {
      note.textContent = "no answer to the kill request (connection failed): " + KILL_ADVICE;
    }
  } finally {
    clearTimeout(timer);
    for (const pending of early) clearTimeout(pending);
  }
  pollSystem();
  if (reopen && currentRun) openStream();
  return ok;
}

async function pollRuns() {
  try {
    const response = await fetch("/api/runs", { credentials: "same-origin" });
    if (!response.ok) return;
    const more = Number(response.headers.get("x-sentinel-more-runs")) || 0;
    drawRuns(await response.json(), more);
    if (!source) show("conn", "ready");
  } catch (err) {
    // the next poll tries again
  }
}

async function pollSystem() {
  try {
    const response = await fetch("/api/system", { credentials: "same-origin" });
    if (!response.ok) return;
    const doc = await response.json();
    const files = Array.isArray(doc.stop_files) ? doc.stop_files : [];
    show("instance-stop", files.some((f) => f === true) ? "STOP file: present" : "STOP file: absent");
    const events = Array.isArray(doc.events) ? doc.events : [];
    byId("system").replaceChildren();
    let last = "none yet";
    for (const event of events) {
      const data = dataOf(event);
      const via = event.type === "kill.requested" ? " via " + text(data.channel) : "";
      line("system", "#" + event.seq + " " + event.type + via);
      if (event.type.indexOf("kill.") === 0) last = event.type;
    }
    show("instance", "last kill event: " + last);
  } catch (err) {
    // the next poll tries again
  }
}

// L288: the "New run" box. It is always shown, and it works only when this page was started
// with an inbox (`sentinel serve --inbox DIR --repo ID`); otherwise it says how to start the
// page so that it does. Run hands the text to that inbox as one file; the run itself is
// started by the inbox watcher and appears in the list like any other.
const RUN_OFF =
  "Run is off: this page was started without a repository. Stop it (Ctrl-C) and start it " +
  "with: uv run sentinel serve --inbox inbox --repo <ID> --profile judge   (<ID> is the " +
  "name `sentinel setup` printed for your repository; create the folder `inbox` first).";

async function loadSubmit() {
  try {
    const response = await fetch("/api/submit", { credentials: "same-origin" });
    if (!response.ok) return;
    const info = await response.json();
    const on = info.enabled === true;
    byId("report-text").disabled = !on;
    byId("run-report").disabled = !on;
    show("run-how", on ? "" : RUN_OFF);
  } catch (err) {
    // the box stays off
  }
}

async function submitReport() {
  const box = byId("report-text");
  const button = byId("run-report");
  if (!box.value.trim()) {
    show("run-note", "paste a report first");
    return;
  }
  button.disabled = true;
  show("run-note", "handing the report to the inbox...");
  try {
    const response = await fetch("/api/reports", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Sentinel-Client": "dashboard" },
      body: JSON.stringify({ text: box.value }),
    });
    if (response.status === 202) {
      box.value = "";
      show("run-note", "handed to the inbox; the run appears in the list in a few seconds");
      setTimeout(pollRuns, 1500);
    } else if (response.status === 429) {
      show("run-note", "5 reports from the page are still waiting in the inbox folder: " +
        "wait until one is taken, or after a stop remove them from that folder");
    } else if (response.status === 413 || response.status === 400) {
      show("run-note", "not accepted: plain text only, at most 48 KiB (about 48,000 characters)");
    } else if (response.status === 501) {
      show("run-note", "this page watches no inbox: start it with `sentinel serve --inbox`");
    } else {
      show("run-note", "not handed over (HTTP " + response.status + ")");
    }
  } catch (err) {
    show("run-note", "not handed over: the page could not reach the server");
  } finally {
    button.disabled = false;
  }
}

// L289: the GitHub token field. The page can ask whether a token is stored and store one
// once; the value is sent in the request body, never kept, shown or read back.
async function loadToken() {
  try {
    const response = await fetch("/api/github-token", { credentials: "same-origin" });
    if (!response.ok) return;
    const info = await response.json();
    const stored = info.stored === true;
    byId("gh-token-value").disabled = stored;
    byId("gh-token-save").disabled = stored;
    show("gh-token-note", stored ? "a token is stored (to change it, edit .env)" : "no token stored");
  } catch (err) {
    // the next refresh tries again
  }
}

async function saveToken() {
  const field = byId("gh-token-value");
  const value = field.value.trim();
  if (!value) {
    show("gh-token-note", "paste the token first");
    return;
  }
  byId("gh-token-save").disabled = true;
  try {
    const response = await fetch("/api/github-token", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Sentinel-Client": "dashboard" },
      body: JSON.stringify({ token: value }),
    });
    field.value = "";
    if (response.status === 201) {
      show("gh-token-note", "stored in .env; start `sentinel serve` again to use it");
      field.disabled = true;
      return;
    }
    if (response.status === 409) {
      show("gh-token-note", "not stored: " + (await response.text()));
    } else if (response.status === 400 || response.status === 413) {
      show("gh-token-note", "not stored: that does not look like a token");
    } else {
      show("gh-token-note", "not stored (HTTP " + response.status + ")");
    }
  } catch (err) {
    field.value = "";
    show("gh-token-note", "not stored: the page could not reach the server");
  }
  byId("gh-token-save").disabled = false;
}

// L290: the model API key field, under the same rules as the GitHub token field: the page can
// ask whether a key is stored and store one once; the value is never kept, shown or read back.
async function loadKey() {
  try {
    const response = await fetch("/api/model-key", { credentials: "same-origin" });
    if (!response.ok) return;
    const info = await response.json();
    const stored = info.stored === true;
    byId("model-key-value").disabled = stored;
    byId("model-key-save").disabled = stored;
    show("model-key-note", stored ? "a key is stored (to change it, edit .env)" : "no key stored");
  } catch (err) {
    // the next refresh tries again
  }
}

async function saveKey() {
  const field = byId("model-key-value");
  const value = field.value.trim();
  if (!value) {
    show("model-key-note", "paste the key first");
    return;
  }
  byId("model-key-save").disabled = true;
  try {
    const response = await fetch("/api/model-key", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Sentinel-Client": "dashboard" },
      body: JSON.stringify({ key: value }),
    });
    field.value = "";
    if (response.status === 201) {
      show("model-key-note", "stored in .env; start `sentinel serve` again to use it");
      field.disabled = true;
      return;
    }
    if (response.status === 409) {
      show("model-key-note", "not stored: " + (await response.text()));
    } else if (response.status === 400 || response.status === 413) {
      show("model-key-note", "not stored: that does not look like an API key");
    } else {
      show("model-key-note", "not stored (HTTP " + response.status + ")");
    }
  } catch (err) {
    field.value = "";
    show("model-key-note", "not stored: the page could not reach the server");
  }
  byId("model-key-save").disabled = false;
}

byId("demo").addEventListener("click", playDemo);
byId("model-key-save").addEventListener("click", saveKey);
byId("gh-token-save").addEventListener("click", saveToken);
byId("run-report").addEventListener("click", submitReport);
byId("clear-report").addEventListener("click", () => {
  byId("report-text").value = "";
  show("run-note", "");
});
// The page updates itself every 3 seconds; Refresh reads everything again at once.
byId("refresh").addEventListener("click", () => {
  pollRuns();
  pollSystem();
  loadSubmit();
  loadToken();
  loadKey();
  if (currentRun) loadDetail();
});

byId("stop-all").addEventListener("click", () => {
  post({ scope: "global" });
});
byId("stop-run").addEventListener("click", () => {
  if (currentRun) post({ scope: "run", run_id: currentRun });
});

st = emptyState();
render();
pollRuns();
pollSystem();
loadSubmit();
loadToken();
loadKey();
setInterval(pollRuns, 3000);
setInterval(pollSystem, 3000);
