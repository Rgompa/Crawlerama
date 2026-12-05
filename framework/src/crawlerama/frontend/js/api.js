// Thin client for the Crawlerama HTTP API.

async function request(method, path, body) {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return null;
  const isJson = (response.headers.get("content-type") || "").includes("application/json");
  const payload = isJson ? await response.json() : await response.text();
  if (!response.ok) throw new Error(describeError(payload, response.status));
  return payload;
}

function describeError(payload, status) {
  const detail = payload && payload.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: keep only the human-readable part.
    return detail.map((item) => String(item.msg || "").replace(/^Value error, /, "")).join(" ");
  }
  return `Request failed (${status}).`;
}

export const api = {
  config: () => request("GET", "/config"),
  listRuns: () => request("GET", "/runs"),
  createRun: (body) => request("POST", "/runs", body),
  getRun: (id) => request("GET", `/runs/${id}`),
  deleteRun: (id) => request("DELETE", `/runs/${id}`),
  updateScenario: (id, scenarioId, changes) =>
    request("PATCH", `/runs/${id}/scenarios/${scenarioId}`, changes),
  decidePending: (id, status) =>
    request("POST", `/runs/${id}/scenarios/decide-pending`, { status }),
  generate: (id) => request("POST", `/runs/${id}/generate`),
  execute: (id, body) => request("POST", `/runs/${id}/execute`, body),
  readFile: (id, path) => request("GET", `/runs/${id}/files/${path}`),
  reportUrl: (id) => `/api/runs/${id}/report`,
};
