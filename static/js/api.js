// Thin wrapper over the local HTTP API. Errors carry a translated message.

async function request(method, url, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(describe(data?.detail));
    error.status = response.status;
    throw error;
  }
  return data;
}

// Server errors come with codes, never with text to show: the UI writes the
// sentence in its own language. Shapes (see freemywallet/engine/errors.py):
//   {code: "invalid", errors: [{code, field?, where?, ...params}], message}
//   {code: "debt_in_use", name}           (one known problem)
//   "some text"                           (unexpected; shown as it comes)
function describe(detail) {
  if (Array.isArray(detail?.errors) && detail.errors.length) {
    return detail.errors.map(describeIssue).join(" ");
  }
  if (detail?.code) return translated(`errors.${detail.code}`, detail);
  return typeof detail === "string" ? detail : I18n.t("errors.generic");
}

function describeIssue(issue) {
  const params = { ...issue };
  if (issue.field) params.field = fieldLabel(issue.field);
  if (issue.type) params.type = translated(`add.types.${issue.type}`, {}, issue.type);
  const text = translated(`errors.v.${issue.code}`, params);
  return issue.where ? `${fieldLabel(issue.where)}: ${text}` : text;
}

// I18n.t returns the key itself when there is no text for it.
function translated(key, params, fallback = I18n.t("errors.generic")) {
  const text = I18n.t(key, params);
  return text === key ? fallback : text;
}

// "debts[1].installments[2030-05]" -> "Dívida 2 › Parcelas 2030-05".
// Unknown names stay as they are; list positions count from 1.
export function fieldLabel(path) {
  const parts = [];
  for (const [, name, index] of String(path).matchAll(/([^.[\]]+)|\[([^\]]*)\]/g)) {
    if (name !== undefined) {
      parts.push(translated(`fields.${name}`, {}, name));
    } else {
      const position = /^\d+$/.test(index) ? String(Number(index) + 1) : index;
      if (parts.length) parts[parts.length - 1] += ` ${position}`;
      else parts.push(position);
    }
  }
  return parts.join(" › ");
}

export const api = {
  health: () => request("GET", "/api/health"),
  plan: () => request("GET", "/api/plan"),
  analysis: () => request("GET", "/api/analysis"),
  preview: (plan) => request("POST", "/api/plans/preview", plan),
  importPrompt: (language) => request("GET", `/api/plans/import/prompt?language=${encodeURIComponent(language)}`),
  readPlanImport: (response, language) => request("POST", "/api/plans/import/read", { response, language }),
  createPlan: (plan, openingBalance) =>
    request("POST", "/api/plans", { plan, opening_balance: openingBalance || 0 }),
  simulatePlan: (body) => request("POST", "/api/plan/simulate", body),
  updatePlan: (body) => request("PUT", "/api/plan", body),
  versions: () => request("GET", "/api/plan/versions"),
  revertVersion: (id) => request("POST", `/api/plan/versions/${id}/revert`),
  plans: () => request("GET", "/api/plans"),
  activatePlan: (id) => request("POST", `/api/plans/${id}/activate`),
  deletePlan: (id) => request("DELETE", `/api/plans/${id}`),
  timeline: () => request("GET", "/api/timeline"),
  createReport: (language) => request("POST", "/api/checkins/report", { language }),
  checkins: () => request("GET", "/api/checkins"),
  checkin: (id) => request("GET", `/api/checkins/${id}`),
  importResponse: (response) => request("POST", "/api/checkins/import", { response }),
  previewCheckin: (id, keys) => request("POST", `/api/checkins/${id}/preview`, { keys }),
  applyCheckin: (id, keys) => request("POST", `/api/checkins/${id}/apply`, { keys }),
  rejectCheckin: (id) => request("POST", `/api/checkins/${id}/reject`),
  loadDemo: (language) => request("POST", "/api/demo", { language }),
  deleteDemo: () => request("DELETE", "/api/demo"),
  transactions: (limit) => request("GET", `/api/transactions${limit ? `?limit=${limit}` : ""}`),
  addTransaction: (tx) => request("POST", "/api/transactions", tx),
  simulateTransaction: (tx, replaceId) =>
    request("POST", `/api/transactions/simulate${replaceId ? `?replace_id=${replaceId}` : ""}`, tx),
  saveSettings: (body) => request("PUT", "/api/settings", body),
  importBackup: (data) => request("POST", "/api/backup", data),
  updateTransaction: (id, tx) => request("PUT", `/api/transactions/${id}`, tx),
  deleteTransaction: (id) => request("DELETE", `/api/transactions/${id}`),
};
