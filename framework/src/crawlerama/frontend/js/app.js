import { api } from "./api.js";

// Everything shown on screen comes from crawled sites or model output, so the UI is built
// with DOM nodes and textContent only. Nothing is ever inserted as HTML.

const BUSY = new Set(["crawling", "generating_scenarios", "generating_scripts", "executing"]);
const STATUS_LABEL = {
  crawling: "Exploring",
  generating_scenarios: "Writing scenarios",
  awaiting_review: "Awaiting review",
  generating_scripts: "Generating scripts",
  scripts_ready: "Scripts ready",
  executing: "Running tests",
  executed: "Tests finished",
  failed: "Failed",
};
const STEPS = [
  { label: "Explore", active: ["crawling", "generating_scenarios"] },
  { label: "Review scenarios", active: ["awaiting_review"] },
  { label: "Generate scripts", active: ["generating_scripts"] },
  { label: "Run tests", active: ["scripts_ready", "executing", "executed"] },
];
const POLL_MS = 1500;
// States in which an assistant-driven run is waiting for the chat assistant to do the work.
const ASSISTANT_STAGE = {
  crawling: "explore the application",
  generating_scenarios: "write the test scenarios",
  generating_scripts: "write the automation scripts",
};

const state = {
  config: { default_max_pages: 10, max_pages_limit: 50, model: "", driver: "assistant" },
  runs: [],
  run: null,
  filter: "all",
  editing: null,
  file: { path: null, content: "" },
  pollTimer: null,
};

const main = document.getElementById("main");

// ------------------------------------------------------------------ helpers

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function toast(message) {
  const element = document.getElementById("toast");
  element.textContent = message;
  element.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (element.hidden = true), 6000);
}

// Runs an API call that returns the updated run, then redraws. Errors become a toast.
async function act(call) {
  try {
    const run = await call();
    if (run) setRun(run);
  } catch (error) {
    toast(error.message);
  }
}

const formatTime = (iso) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const formatDate = (iso) =>
  new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const hostOf = (url) => {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
};
const lines = (text) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
const pill = (text, tone) => h("span", { class: `pill ${tone || ""}` }, text);

// ---------------------------------------------------------------- data flow

async function refreshRuns() {
  state.runs = await api.listRuns();
  renderSidebar();
}

function setRun(run) {
  const changed = !state.run || state.run.id !== run.id;
  if (changed) {
    state.filter = "all";
    state.editing = null;
  }
  // A new stage may have rewritten the generated files, so reload the one on display.
  if (changed || state.run.status !== run.status) state.file = { path: null, content: "" };
  state.run = run;
  const summary = state.runs.find((item) => item.id === run.id);
  if (summary) summary.status = run.status;
  render();
  schedulePoll();
}

function schedulePoll() {
  clearTimeout(state.pollTimer);
  if (!state.run || !BUSY.has(state.run.status)) return;
  const id = state.run.id;
  state.pollTimer = setTimeout(async () => {
    try {
      const run = await api.getRun(id);
      if (!state.run || state.run.id !== id) return;
      if (run.updated_at !== state.run.updated_at) setRun(run);
      else schedulePoll();
    } catch {
      schedulePoll(); // the server may be restarting; keep trying quietly
    }
  }, POLL_MS);
}

async function openRun(id) {
  try {
    setRun(await api.getRun(id));
    history.replaceState(null, "", `#${id}`);
  } catch (error) {
    toast(error.message);
    showNewRun();
  }
}

function showNewRun() {
  clearTimeout(state.pollTimer);
  state.run = null;
  history.replaceState(null, "", "#");
  render();
}

function render() {
  renderSidebar();
  main.replaceChildren(state.run ? runView(state.run) : newRunView());
}

// ------------------------------------------------------------------ sidebar

function renderSidebar() {
  const list = document.getElementById("run-list");
  const items = state.runs.map((run) =>
    h(
      "button",
      {
        type: "button",
        class: `run-item ${state.run && state.run.id === run.id ? "selected" : ""}`,
        onclick: () => openRun(run.id),
      },
      h("span", { class: `dot ${run.status}` }),
      h(
        "span",
        { class: "run-item-text" },
        h("span", { class: "run-item-host" }, hostOf(run.url)),
        h("span", { class: "run-item-meta" }, `${STATUS_LABEL[run.status]} · ${formatDate(run.created_at)}`),
      ),
    ),
  );
  list.replaceChildren(...(items.length ? items : [h("p", { class: "muted small" }, "No runs yet.")]));
}

// ----------------------------------------------------------------- new run

function newRunView() {
  const error = h("p", { class: "form-error", role: "alert" });
  const submit = h("button", { class: "button primary", type: "submit" }, "Start exploration");

  const form = h(
    "form",
    {
      class: "card form",
      onsubmit: async (event) => {
        event.preventDefault();
        const data = new FormData(form);
        error.textContent = "";
        submit.disabled = true;
        try {
          const run = await api.createRun({
            url: data.get("url"),
            project: data.get("project"),
            username: data.get("username"),
            password: data.get("password"),
            max_pages: Number(data.get("max_pages")),
            show_browser: data.get("show_browser") === "on",
            authorized: data.get("authorized") === "on",
          });
          await refreshRuns();
          history.replaceState(null, "", `#${run.id}`);
          setRun(run);
        } catch (failure) {
          error.textContent = failure.message;
          submit.disabled = false;
        }
      },
    },
    field("Application URL", {
      name: "url",
      type: "url",
      required: true,
      placeholder: "https://app.example.com",
      autofocus: true,
    }),
    field(
      "Project name (optional)",
      {
        name: "project",
        pattern: "[a-z][a-z0-9_]{0,39}",
        placeholder: "taken from the URL, e.g. saucedemo",
        autocomplete: "off",
      },
      "Names this application's sub-folders in the automation suite: lower-case letters, digits and underscores.",
    ),
    h(
      "div",
      { class: "field-row" },
      field("Username", { name: "username", autocomplete: "off" }, "Leave both blank if no sign-in is needed."),
      field("Password", { name: "password", type: "password", autocomplete: "off" }),
    ),
    field(
      "Pages to explore",
      {
        name: "max_pages",
        type: "number",
        min: 1,
        max: state.config.max_pages_limit,
        value: state.config.default_max_pages,
        required: true,
        class: "narrow",
      },
      "The explorer documents up to this many distinct pages or views.",
    ),
    checkbox("show_browser", "Show the browser window while exploring"),
    checkbox("authorized", "I own this application or am authorized to test it", true),
    error,
    h("div", { class: "actions" }, submit),
  );

  return h(
    "div",
    { class: "page narrow-page" },
    h("h1", {}, "Explore an application"),
    h(
      "p",
      { class: "lead" },
      state.config.driver === "assistant"
        ? "Crawlerama opens the site in a browser and signs in with the credentials you provide. " +
            "Your chat assistant (Claude Code or Copilot Chat) then explores it and proposes test " +
            "scenarios. You review them here, and the approved ones become a pytest + Playwright " +
            "suite you can run here or on its own."
        : "Crawlerama opens the site in a browser, signs in if you provide credentials, and lets " +
            "Claude explore it. You then review the proposed test scenarios, and the approved ones " +
            "become a pytest + Playwright suite you can run here or on its own.",
    ),
    form,
    h(
      "p",
      { class: "muted small" },
      "Credentials stay on this machine. They are typed into the browser locally, are never " +
        "sent to the model, and are not written to disk.",
    ),
  );
}

function field(label, inputProps, hint) {
  return h(
    "label",
    { class: "field" },
    h("span", { class: "field-label" }, label),
    h("input", inputProps),
    hint && h("span", { class: "field-hint" }, hint),
  );
}

function checkbox(name, label, required = false) {
  return h("label", { class: "check" }, h("input", { type: "checkbox", name, required }), label);
}

// ---------------------------------------------------------------- run view

function runView(run) {
  const busy = BUSY.has(run.status);
  return h(
    "div",
    { class: "page" },
    h(
      "header",
      { class: "run-header" },
      h(
        "div",
        {},
        h("h1", {}, hostOf(run.url)),
        h(
          "p",
          { class: "muted" },
          h("a", { href: run.url, target: "_blank", rel: "noreferrer" }, run.url),
          ` · project ${run.project}`,
          ` · started ${formatDate(run.created_at)}`,
          run.uses_login && ` · signed in as ${run.username}`,
        ),
      ),
      h(
        "div",
        { class: "run-header-side" },
        pill(STATUS_LABEL[run.status], `status ${run.status}`),
        h(
          "button",
          {
            class: "button ghost danger",
            type: "button",
            onclick: async () => {
              if (!confirm("Delete this run, its scenarios and its generated scripts?")) return;
              try {
                await api.deleteRun(run.id);
                await refreshRuns();
                showNewRun();
              } catch (error) {
                toast(error.message);
              }
            },
          },
          "Delete",
        ),
      ),
    ),
    stepper(run),
    run.error && h("div", { class: "banner error", role: "alert" }, run.error),
    assistantBanner(run),
    activitySection(run, busy),
    run.crawl && mapSection(run.crawl),
    // While an assistant-driven run only waits for scripts, decisions can still be changed.
    run.scenarios.length > 0 &&
      scenarioSection(run, busy && !(run.driver === "assistant" && run.status === "generating_scripts")),
    run.generated_files.length > 0 && suiteSection(run, busy),
    run.execution && resultsSection(run),
  );
}

function assistantBanner(run) {
  const task = run.driver === "assistant" && ASSISTANT_STAGE[run.status];
  if (!task) return null;
  const prompt = `Continue Crawlerama run ${run.id}`;
  return h(
    "div",
    { class: "banner assistant" },
    h("strong", {}, `Waiting for your chat assistant to ${task}.`),
    h("span", {}, " In Claude Code or Copilot Chat (agent mode), say: "),
    h("code", {}, prompt),
    h(
      "button",
      {
        type: "button",
        class: "button small",
        onclick: () => navigator.clipboard.writeText(prompt).then(() => toast("Copied.")),
      },
      "Copy",
    ),
  );
}

function stepper(run) {
  const failed = run.status === "failed";
  const current = failed ? 0 : STEPS.findIndex((step) => step.active.includes(run.status));
  return h(
    "ol",
    { class: "stepper" },
    STEPS.map((step, index) => {
      const done = index < current || (run.status === "executed" && index === current);
      const tone = done ? "done" : index === current ? (failed ? "failed" : "current") : "";
      return h("li", { class: `step ${tone}` }, h("span", { class: "step-index" }, done ? "✓" : index + 1), step.label);
    }),
  );
}

function section(title, aside, ...body) {
  return h(
    "section",
    { class: "card section" },
    h("div", { class: "section-head" }, h("h2", {}, title), aside),
    ...body,
  );
}

function activitySection(run, busy) {
  const log = h(
    "ol",
    { class: "log" },
    run.events.map((event) =>
      h("li", { class: event.level }, h("time", {}, formatTime(event.at)), h("span", {}, event.message)),
    ),
  );
  // Keep the newest entry in view while work is in progress.
  requestAnimationFrame(() => (log.scrollTop = log.scrollHeight));
  return h(
    "details",
    { class: "card section", open: busy || run.status === "failed" },
    h(
      "summary",
      { class: "section-head" },
      h("h2", {}, "Activity"),
      busy ? h("span", { class: "working" }, h("span", { class: "spinner" }), STATUS_LABEL[run.status], "…") : null,
    ),
    log,
  );
}

function mapSection(crawl) {
  return section(
    "Application map",
    h("span", { class: "muted" }, `${crawl.pages.length} page(s) documented`),
    h("p", { class: "summary" }, crawl.app_summary),
    h(
      "div",
      { class: "page-grid" },
      crawl.pages.map((page) =>
        h(
          "article",
          { class: "page-card" },
          h("div", { class: "page-card-head" }, h("span", { class: "tag" }, page.id), h("h3", {}, page.name)),
          h("p", { class: "muted small url" }, page.url),
          h("p", {}, page.purpose),
          h("ul", { class: "compact" }, page.features.map((feature) => h("li", {}, feature))),
        ),
      ),
    ),
  );
}

// --------------------------------------------------------------- scenarios

function scenarioSection(run, busy) {
  const count = (status) => run.scenarios.filter((s) => s.status === status).length;
  const pending = count("pending");
  const approved = count("approved");
  const canGenerate = !busy && pending === 0 && approved > 0;
  const hasSuite = run.generated_files.length > 0;
  const visible = run.scenarios.filter((s) => state.filter === "all" || s.status === state.filter);

  const filters = ["all", "pending", "approved", "rejected"].map((name) =>
    h(
      "button",
      {
        type: "button",
        class: `chip ${state.filter === name ? "selected" : ""}`,
        onclick: () => {
          state.filter = name;
          render();
        },
      },
      `${name[0].toUpperCase()}${name.slice(1)} ${name === "all" ? run.scenarios.length : count(name)}`,
    ),
  );

  const hint =
    pending > 0
      ? `${pending} scenario(s) still need a decision.`
      : approved === 0
        ? "Approve at least one scenario."
        : `${approved} approved scenario(s) will be automated.`;

  return section(
    "Test scenarios",
    h("span", { class: "muted" }, "Approve or reject each one"),
    h(
      "div",
      { class: "toolbar" },
      h("div", { class: "chips" }, filters),
      h(
        "button",
        {
          type: "button",
          class: "button",
          disabled: busy || pending === 0,
          onclick: () => act(() => api.decidePending(run.id, "approved")),
        },
        "Approve all pending",
      ),
    ),
    h(
      "div",
      { class: "scenario-list" },
      visible.length
        ? visible.map((scenario) =>
            state.editing === scenario.id ? scenarioEditor(run, scenario) : scenarioCard(run, scenario, busy),
          )
        : h("p", { class: "muted" }, "No scenarios in this view."),
    ),
    h(
      "div",
      { class: "footer-bar" },
      h("span", { class: "muted" }, hint),
      h(
        "button",
        {
          type: "button",
          class: "button primary",
          disabled: !canGenerate,
          onclick: () => act(() => api.generate(run.id)),
        },
        hasSuite ? "Regenerate automation scripts" : "Generate automation scripts",
      ),
    ),
  );
}

function scenarioCard(run, scenario, busy) {
  const decide = (status) => act(() => api.updateScenario(run.id, scenario.id, { status }));
  return h(
    "article",
    { class: `scenario ${scenario.status}` },
    h(
      "div",
      { class: "scenario-head" },
      h("span", { class: "tag" }, scenario.id),
      h("h3", {}, scenario.title),
      pill(scenario.status, `decision ${scenario.status}`),
    ),
    h(
      "div",
      { class: "badges" },
      pill(scenario.feature),
      pill(`${scenario.priority} priority`, `priority-${scenario.priority}`),
      pill(scenario.type),
      scenario.pages.map((page) => pill(page, "outline")),
    ),
    scenario.preconditions.length > 0 &&
      h("div", {}, h("h4", {}, "Preconditions"), h("ul", { class: "compact" }, scenario.preconditions.map((item) => h("li", {}, item)))),
    h("div", {}, h("h4", {}, "Steps"), h("ol", { class: "compact" }, scenario.steps.map((step) => h("li", {}, step)))),
    h("div", {}, h("h4", {}, "Expected result"), h("p", {}, scenario.expected_result)),
    h(
      "div",
      { class: "actions" },
      h("button", { type: "button", class: "button approve", disabled: busy || scenario.status === "approved", onclick: () => decide("approved") }, "Approve"),
      h("button", { type: "button", class: "button reject", disabled: busy || scenario.status === "rejected", onclick: () => decide("rejected") }, "Reject"),
      h(
        "button",
        {
          type: "button",
          class: "button ghost",
          disabled: busy,
          onclick: () => {
            state.editing = scenario.id;
            render();
          },
        },
        "Edit",
      ),
    ),
  );
}

function scenarioEditor(run, scenario) {
  const select = (name, options, value) =>
    h("select", { name }, options.map((option) => h("option", { value: option, selected: option === value }, option)));
  const form = h(
    "form",
    {
      class: "scenario editing",
      onsubmit: (event) => {
        event.preventDefault();
        const data = new FormData(form);
        state.editing = null;
        act(() =>
          api.updateScenario(run.id, scenario.id, {
            title: data.get("title").trim(),
            feature: data.get("feature").trim(),
            priority: data.get("priority"),
            type: data.get("type"),
            preconditions: lines(data.get("preconditions")),
            steps: lines(data.get("steps")),
            expected_result: data.get("expected_result").trim(),
          }),
        );
      },
    },
    h("div", { class: "scenario-head" }, h("span", { class: "tag" }, scenario.id), h("h3", {}, "Edit scenario")),
    field("Title", { name: "title", value: scenario.title, required: true }),
    h(
      "div",
      { class: "field-row three" },
      field("Feature", { name: "feature", value: scenario.feature }),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Priority"), select("priority", ["high", "medium", "low"], scenario.priority)),
      h("label", { class: "field" }, h("span", { class: "field-label" }, "Type"), select("type", ["positive", "negative", "edge"], scenario.type)),
    ),
    textArea("Preconditions (one per line)", "preconditions", scenario.preconditions.join("\n"), 2),
    textArea("Steps (one per line)", "steps", scenario.steps.join("\n"), 6),
    textArea("Expected result", "expected_result", scenario.expected_result, 2),
    h(
      "div",
      { class: "actions" },
      h("button", { type: "submit", class: "button primary" }, "Save"),
      h(
        "button",
        {
          type: "button",
          class: "button ghost",
          onclick: () => {
            state.editing = null;
            render();
          },
        },
        "Cancel",
      ),
    ),
  );
  return form;
}

function textArea(label, name, value, rows) {
  return h("label", { class: "field" }, h("span", { class: "field-label" }, label), h("textarea", { name, rows, value }));
}

// ------------------------------------------------------------ suite + runs

function suiteSection(run, busy) {
  const generated = (path) =>
    /^(pages\/[^/]+\/(?!__init__).+\.py|tests\/[^/]+\/[^/]+\/test_.+\.py|data\/[^/]+\/.+\.json)$/.test(path);
  if (!state.file.path || !run.generated_files.includes(state.file.path)) {
    const first = run.generated_files.find((path) => /^tests\/[^/]+\/[^/]+\/test_/.test(path)) || run.generated_files[0];
    selectFile(run.id, first);
  }

  const headed = h("input", { type: "checkbox" });
  const username = h("input", { placeholder: "Username", value: run.username, autocomplete: "off" });
  const password = h("input", { type: "password", placeholder: "Password", autocomplete: "off" });

  return section(
    "Automation suite",
    h("span", { class: "muted" }, "pytest + Playwright"),
    run.generation_notes && h("p", { class: "banner note" }, run.generation_notes),
    h(
      "div",
      { class: "suite" },
      h(
        "ul",
        { class: "file-list" },
        run.generated_files.map((path) =>
          h(
            "li",
            {},
            h(
              "button",
              {
                type: "button",
                class: `file ${state.file.path === path ? "selected" : ""} ${generated(path) ? "generated" : ""}`,
                onclick: () => selectFile(run.id, path),
              },
              path,
            ),
          ),
        ),
      ),
      h("pre", { class: "code", tabIndex: 0 }, h("code", {}, state.file.content)),
    ),
    h(
      "div",
      { class: "footer-bar" },
      h(
        "div",
        { class: "run-options" },
        h("label", { class: "check" }, headed, "Show the browser"),
        run.needs_credentials && h("span", { class: "inline-fields" }, username, password),
      ),
      h(
        "button",
        {
          type: "button",
          class: "button primary",
          disabled: busy,
          onclick: () =>
            act(() =>
              api.execute(run.id, {
                headed: headed.checked,
                username: run.needs_credentials ? username.value : "",
                password: run.needs_credentials ? password.value : "",
              }),
            ),
        },
        run.execution ? "Run tests again" : "Run tests",
      ),
    ),
    run.needs_credentials &&
      h("p", { class: "muted small" }, "Passwords are not stored, so enter the credentials again to run after a restart."),
  );
}

async function selectFile(runId, path) {
  state.file = { path, content: "Loading…" };
  try {
    const content = await api.readFile(runId, path);
    if (state.file.path !== path) return;
    state.file.content = content || "(empty file)";
  } catch (error) {
    state.file.content = error.message;
  }
  if (state.run && state.run.id === runId) render();
}

function resultsSection(run) {
  const summary = run.execution;
  const titles = Object.fromEntries(run.scenarios.map((scenario) => [scenario.id, scenario.title]));
  const tile = (label, value, tone) =>
    h("div", { class: `tile ${tone || ""}` }, h("span", { class: "tile-value" }, value), h("span", { class: "tile-label" }, label));

  return section(
    "Test results",
    summary.report_available
      ? h("a", { class: "button", href: api.reportUrl(run.id), target: "_blank", rel: "noreferrer" }, "Open HTML report")
      : null,
    h(
      "div",
      { class: "tiles" },
      tile("Total", summary.total),
      tile("Passed", summary.passed, "good"),
      tile("Failed", summary.failed + summary.errors, summary.failed + summary.errors ? "bad" : ""),
      tile("Skipped", summary.skipped),
    ),
    summary.total === 0 &&
      h("div", { class: "banner error" }, "No test reported a result. The log below shows why pytest could not run them."),
    summary.total > 0 &&
      h(
        "table",
        { class: "results" },
        h("thead", {}, h("tr", {}, ["Scenario", "Test", "Outcome", "Time"].map((name) => h("th", {}, name)))),
        h(
          "tbody",
          {},
          summary.results.map((result) => [
            h(
              "tr",
              {},
              h("td", {}, h("span", { class: "tag" }, result.scenario_id || "–"), " ", titles[result.scenario_id] || ""),
              h("td", { class: "mono" }, result.name),
              h("td", {}, pill(result.outcome, `outcome ${result.outcome}`)),
              h("td", { class: "num" }, `${result.duration.toFixed(1)}s`),
            ),
            result.message && h("tr", { class: "message-row" }, h("td", { colSpan: 4 }, h("pre", {}, result.message))),
          ]),
        ),
      ),
    h("details", { open: summary.total === 0 }, h("summary", {}, "pytest output"), h("pre", { class: "code log-output" }, summary.log_tail)),
  );
}

// -------------------------------------------------------------------- boot

document.getElementById("new-run").addEventListener("click", showNewRun);

(async function start() {
  try {
    state.config = await api.config();
    document.getElementById("model-name").textContent =
      state.config.driver === "assistant" ? "Driven by your chat assistant" : `Model: ${state.config.model}`;
    await refreshRuns();
  } catch (error) {
    toast(error.message);
  }
  const requested = location.hash.slice(1);
  if (requested && state.runs.some((run) => run.id === requested)) openRun(requested);
  else render();
})();
