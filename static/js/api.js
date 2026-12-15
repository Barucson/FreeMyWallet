// Thin wrapper over the local HTTP API. Errors carry the server's message.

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
    // A detail with a "code" is a known problem the UI can explain in its own
    // language; a plain string is shown as it comes.
    const detail = data?.detail;
    const message = detail?.code
      ? I18n.t(`errors.${detail.code}`, detail)
      : typeof detail === "string" ? detail : I18n.t("errors.generic");
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return data;
}

export const api = {
  health: () => request("GET", "/api/health"),
  plan: () => request("GET", "/api/plan"),
  analysis: () => request("GET", "/api/analysis"),
  preview: (plan) => request("POST", "/api/plans/preview", plan),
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
