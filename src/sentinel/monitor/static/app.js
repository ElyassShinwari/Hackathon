// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
// Every value from the server is untrusted: it is inserted with textContent only, and CSS
// classes come from the fixed maps below (03 section 12; 04 section 8; T-03).
"use strict";

const ULID = /^[0-7][0-9A-HJKMNP-TV-Z]{25}$/;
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
const TOOL_TYPES = new Set(["tool.requested", "tool.finished", "tool.failed"]);

let source = null;
let totals = null;

function text(value) {
  if (typeof value === "string") return value;
  if (value === null || value === undefined) return "";
  return String(value);
}

function cell(row, value, cls) {
  const td = document.createElement("td");
  if (cls) td.className = cls;
  td.textContent = text(value);
  row.appendChild(td);
}

function setConn(label) {
  document.getElementById("conn").textContent = label;
}

function renderTotals() {
  document.getElementById("s-state").textContent = totals.state;
  document.getElementById("s-cost").textContent = totals.cost;
  document.getElementById("s-tools").textContent = String(totals.tools);
  document.getElementById("s-decisions").textContent =
    totals.decisions + " (" + totals.blocked + " blocked)";
}

function resetTotals() {
  totals = { state: "-", cost: "-", tools: 0, decisions: 0, blocked: 0 };
  document.getElementById("events").replaceChildren();
  renderTotals();
}

function decisionOf(event) {
  const data = event.data;
  if (data && typeof data === "object" && typeof data.decision === "string") return data.decision;
  return "";
}

function summarise(event) {
  const data = event.data && typeof event.data === "object" ? event.data : {};
  if (event.type === "state.transition") {
    totals.state = text(data.to_state);
  } else if (TOOL_TYPES.has(event.type)) {
    totals.tools += 1;
  } else if (event.type === "policy.decision") {
    totals.decisions += 1;
    if (decisionOf(event) !== "ALLOW") totals.blocked += 1;
  } else if (event.type === "budget.update") {
    totals.cost = "$" + text(data.run_settled_usd);
  }
}

function addEvent(event) {
  summarise(event);
  const row = document.createElement("tr");
  row.className = TYPE_CLASS[event.type] || "t-other";
  const decision = event.type === "policy.decision" ? decisionOf(event) : "";
  if (decision) {
    row.classList.add(DECISION_CLASS[decision] || "d-other");
  }
  cell(row, event.seq);
  cell(row, event.ts);
  cell(row, event.type, "type");
  cell(row, event.state);
  cell(row, event.actor);
  let line = text(event.summary);
  if (decision) {
    const rules = event.data && Array.isArray(event.data.rules) ? event.data.rules : [];
    const ids = rules
      .filter((r) => r && r.outcome === decision)
      .map((r) => text(r.rule_id))
      .join(", ");
    line = decision + (ids ? " [" + ids + "] " : " ") + line;
  }
  cell(row, line, "summary");
  document.getElementById("events").appendChild(row);
  renderTotals();
}

function watch(runId, button) {
  if (!ULID.test(runId)) return;
  if (source) source.close();
  for (const b of document.querySelectorAll("#runs button")) b.classList.remove("sel");
  button.classList.add("sel");
  resetTotals();
  source = new EventSource("/api/runs/" + encodeURIComponent(runId) + "/events");
  source.onopen = () => setConn("live");
  source.onerror = () => setConn("reconnecting");
  source.onmessage = (message) => {
    let event;
    try {
      event = JSON.parse(message.data);
    } catch (err) {
      return;
    }
    if (event && typeof event === "object") addEvent(event);
  };
  source.addEventListener("end", () => {
    source.close();
    setConn("run closed");
  });
}

async function loadRuns() {
  const list = document.getElementById("runs");
  let runs = [];
  try {
    const response = await fetch("/api/runs", { credentials: "same-origin" });
    if (!response.ok) {
      setConn("login required");
      return;
    }
    runs = await response.json();
  } catch (err) {
    setConn("offline");
    return;
  }
  setConn("ready");
  list.replaceChildren();
  for (const run of runs) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent =
      text(run.id) + "  " + text(run.state) + (run.outcome ? " / " + text(run.outcome) : "") +
      (run.scripted === true ? "  SCRIPTED" : "");
    button.addEventListener("click", () => {
      document.getElementById("scripted").hidden = run.scripted !== true;
      watch(text(run.id), button);
    });
    item.appendChild(button);
    list.appendChild(item);
  }
}

loadRuns();
