"use strict";

const byId = id => document.getElementById(id);
const select = byId("example");
const run = byId("run");
const runLabel = run.querySelector("span");
const reset = byId("reset");
const defaultExample = "mortgage_01";
const readyHint = byId("hint").textContent;
let examples = [];
let active;
let coolingDown = false;

byId("theme").onclick = event => {
  const dark = document.documentElement.classList.toggle("dark");
  event.currentTarget.setAttribute("aria-pressed", String(dark));
};

function showMessage(title, hint) {
  byId("result").hidden = true;
  byId("empty").hidden = false;
  byId("empty-title").textContent = title;
  byId("hint").textContent = hint;
  byId("announcement").textContent = title + ". " + hint;
}

function changeExample() {
  active?.abort();
  active = null;
  byId("text").textContent = examples[select.selectedIndex].text;
  if (coolingDown) return;
  run.disabled = false;
  runLabel.textContent = "Run prediction";
  showMessage("Ready to predict", readyHint);
}

select.onchange = changeExample;
reset.onclick = () => {
  select.value = defaultExample;
  changeExample();
  select.focus();
};

// Never let a rounded near-miss look like a passing equality.
function displayScore(value, minimum) {
  if (value === null) return "Unavailable";
  for (let digits = 4; digits <= 15; digits++) {
    const shown = value.toFixed(digits);
    if (value === minimum || Number(shown) !== minimum) return shown;
  }
  return String(value);
}

function check(id, value, minimum, passed) {
  const badge = document.createElement("span");
  badge.className = passed ? "check" : "check fail";
  badge.textContent = passed ? "✓ Pass" : "× Fail";
  byId(id).replaceChildren(displayScore(value, minimum) + " (min " + minimum + ")", badge);
}

function explain(r) {
  if (r.routing_decision === "auto_route") {
    return "Both checks passed. The top score and its lead over the next category meet the minimums for automatic routing.";
  }
  if (r.review_reason === "tied_top_scores") return "Two or more categories tied for the highest score. A person should review this example.";
  if (r.top_score === null) return "The model could not provide usable scores. A person should review this example.";
  if (!r.top_passed && !r.margin_passed) return "Both the top score and the gap between the two leading categories fell below their minimums.";
  if (!r.margin_passed) return "The top score passed, but the two leading categories scored too closely to recommend automatic routing.";
  if (!r.top_passed) return "The gap was large enough, but the top score fell below its minimum.";
  return "This example needs a person to review it.";
}

function showResult(r) {
  const review = r.routing_decision === "human_review";
  const autoLabel = window.matchMedia("(max-width: 370px)").matches
    ? "Auto-route recommended" : "Automatic routing recommended";
  const status = review ? "Human review recommended" : autoLabel;
  byId("decision").classList.toggle("review", review);
  byId("decision").textContent = status;
  byId("category").textContent = r.predicted_category ?? "No suggestion";
  check("top", r.top_score, r.min_top_score, r.top_passed);
  check("margin", r.score_margin, r.min_score_margin, r.margin_passed);
  byId("reason").textContent = explain(r);
  byId("semantics").textContent = r.score_interpretation;
  byId("empty").hidden = true;
  byId("result").hidden = false;
  byId("announcement").textContent = [status, byId("category").textContent, explain(r)].join(". ");
  const result = byId("result");
  if (window.matchMedia("(max-width: 850px)").matches
      && result.getBoundingClientRect().bottom > window.innerHeight) {
    // Keep keyboard focus on Run. Instant positioning also respects reduced motion.
    result.scrollIntoView({ block: "nearest", behavior: "instant" });
  }
}

function allowRetry(hadFocus) {
  run.disabled = false;
  runLabel.textContent = examples.length ? "Run prediction" : "Retry loading";
  if (hadFocus && document.activeElement === document.body) run.focus({ preventScroll: true });
}

function rateLimited(response, hadFocus) {
  const seconds = Math.max(1, Math.ceil(Number(response.headers.get("Retry-After")) || 60));
  coolingDown = true;
  runLabel.textContent = "Please wait";
  showMessage("The demo is busy", `Please try again in ${seconds} ${seconds === 1 ? "second" : "seconds"}.`);
  setTimeout(() => {
    coolingDown = false;
    allowRetry(hadFocus);
    showMessage("Ready to retry", "You can try again now.");
  }, seconds * 1000);
}

async function request(path, options, onSuccess) {
  if (active || coolingDown) return;
  const controller = new AbortController();
  active = controller;
  const hadFocus = document.activeElement === run;
  run.disabled = true;
  runLabel.textContent = examples.length ? "Running…" : "Loading…";
  const slow = setTimeout(() => {
    if (active === controller) showMessage("Still working…", "The first request can take a little longer.");
  }, 4000);
  const timer = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await fetch(path, { ...options, signal: controller.signal });
    if (active !== controller) return;
    if (response.status === 429) return rateLimited(response, hadFocus);
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (active === controller) onSuccess(data);
  } catch {
    if (active !== controller) return;
    if (!examples.length) {
      select.replaceChildren(new Option("Examples unavailable"));
    }
    showMessage("Service unavailable", "Please try again in a moment.");
  } finally {
    clearTimeout(slow);
    clearTimeout(timer);
    if (active === controller) {
      active = null;
      if (!coolingDown) allowRetry(hadFocus);
    }
  }
}

async function loadExamples() {
  showMessage("Loading examples…", "The demo may take a moment to start.");
  await request("v1/examples", {}, data => {
    if (!data.some(item => item.example_id === defaultExample)) throw new Error();
    select.replaceChildren(...data.map(item => new Option(item.title, item.example_id)));
    examples = data;
    select.value = defaultExample;
    select.disabled = reset.disabled = false;
    byId("text").textContent = examples[select.selectedIndex].text;
    showMessage("Ready to predict", readyHint);
  });
}

function predict() {
  if (active || coolingDown) return;
  showMessage("Running prediction…", "Checking the selected example against all eight categories.");
  return request("v1/route", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ example_id: select.value }),
  }, showResult);
}

run.onclick = () => examples.length ? predict() : loadExamples();
loadExamples();
