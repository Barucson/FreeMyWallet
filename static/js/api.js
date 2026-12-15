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
    const detail = data && typeof data.detail === "string" ? data.detail : I18n.t("errors.generic");
    const error = new Error(detail);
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
  loadDemo: (language) => request("POST", "/api/demo", { language }),
  deleteDemo: () => request("DELETE", "/api/demo"),
  transactions: (limit) => request("GET", `/api/transactions${limit ? `?limit=${limit}` : ""}`),
  addTransaction: (tx) => request("POST", "/api/transactions", tx),
  updateTransaction: (id, tx) => request("PUT", `/api/transactions/${id}`, tx),
  deleteTransaction: (id) => request("DELETE", `/api/transactions/${id}`),
};
