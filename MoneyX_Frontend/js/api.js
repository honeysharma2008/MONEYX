
(() => {
  const cfg = window.MONEYX_CONFIG;
  let csrfToken = null;

  function getCookie(name) {
    const part = document.cookie.split("; ").find(row => row.startsWith(name + "="));
    return part ? decodeURIComponent(part.split("=").slice(1).join("=")) : null;
  }
  function setCsrf(token) {
    csrfToken = token || getCookie("moneyx_csrf") || getCookie("csrf_token") || getCookie("csrf");
  }

  async function request(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = { "Accept": "application/json", ...(options.headers || {}) };
    let body = options.body;
    if (body && !(body instanceof FormData) && typeof body !== "string") {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      const token = csrfToken || getCookie("csrf_token") || getCookie("csrf");
      if (token) headers["X-CSRF-Token"] = token;
    }
    let response;
    try {
      response = await fetch(cfg.API_BASE_URL.replace(/\/+$/, "") + path, {
        ...options, method, headers, body, credentials: "include"
      });
    } catch (_) {
      throw new Error("Could not reach MoneyX server. Check the API URL and make sure the backend is running.");
    }
    const contentType = response.headers.get("content-type") || "";
    const payload = contentType.includes("application/json") ? await response.json().catch(() => ({})) : await response.text();
    if (response.status === 401 && !location.pathname.endsWith("login.html")) {
      sessionStorage.removeItem("moneyx_user");
      location.href = "login.html";
      throw new Error("Your session has expired. Please sign in again.");
    }
    if (!response.ok) {
      const detail = payload && typeof payload === "object" ? (payload.detail || payload.message) : payload;
      if (Array.isArray(detail)) {
        const messages = detail.map(error => {
          const location = Array.isArray(error.loc) ? error.loc.slice(1).join(".") : "";
          return `${location ? `${location}: ` : ""}${error.msg || "Invalid value."}`;
        });
        throw new Error(messages.join(" "));
      }
      throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status}).`);
    }
    if (payload && typeof payload === "object" && payload.csrf_token) {
      setCsrf(payload.csrf_token);
    } else if (response.headers.get("X-CSRF-Token")) {
      setCsrf(response.headers.get("X-CSRF-Token"));
    }
    return payload;
  }

  const listContributions = id => request(`/groups/${encodeURIComponent(id)}/contributions`);
  const createContribution = (id, data) => request(`/groups/${encodeURIComponent(id)}/contributions`, { method: "POST", body: data });
  listContributions.list = listContributions;
  listContributions.create = createContribution;

  window.MoneyXAPI = {
    request,
    auth: {
      register: data => request("/auth/register", { method: "POST", body: data }),
      login: data => request("/auth/login", { method: "POST", body: data }),
      logout: () => request("/auth/logout", { method: "POST" }),
      me: () => request("/auth/me"),
      forgot: data => request("/auth/forgot-password", { method: "POST", body: data }),
      reset: data => request("/auth/reset-password", { method: "POST", body: data }),
      verify: data => request("/auth/verify-email", { method: "POST", body: data }),
      resendVerification: data => request("/auth/resend-verification", { method: "POST", body: data })
    },
    groups: {
      list: () => request("/groups"),
      create: data => request("/groups", { method: "POST", body: data }),
      get: id => request(`/groups/${encodeURIComponent(id)}`),
      leave: id => request(`/groups/${encodeURIComponent(id)}/leave`, { method: "POST" }),
      invite: id => request(`/groups/${encodeURIComponent(id)}/invitations`, { method: "POST", body: {} }),
      join: data => request("/invitations/join", { method: "POST", body: data })
    },
    contributions: listContributions,
    createContribution,
    expenses: {
      list: (id, query = "") => request(`/groups/${encodeURIComponent(id)}/expenses${query}`),
      create: (id, data) => request(`/groups/${encodeURIComponent(id)}/expenses`, { method: "POST", body: data }),
      reverse: (id, expenseId, data) => request(`/groups/${encodeURIComponent(id)}/expenses/${encodeURIComponent(expenseId)}/reverse`, { method: "POST", body: data })
    },
    budgets: {
      current: id => request(`/groups/${encodeURIComponent(id)}/budgets/current`),
      history: id => request(`/groups/${encodeURIComponent(id)}/budgets/history`)
    },
    savings: {
      group: id => request(`/groups/${encodeURIComponent(id)}/savings`),
      mine: id => request(`/groups/${encodeURIComponent(id)}/savings/me`),
      deposit: (id, data) => request(`/groups/${encodeURIComponent(id)}/savings/deposit`, { method: "POST", body: data }),
      withdraw: (id, data) => request(`/groups/${encodeURIComponent(id)}/savings/withdraw`, { method: "POST", body: data }),
      transactions: (id, query = "") => request(`/groups/${encodeURIComponent(id)}/savings/transactions${query}`)
    },
    dashboard: id => request(`/groups/${encodeURIComponent(id)}/dashboard`),
    reports: id => request(`/groups/${encodeURIComponent(id)}/reports/monthly`)
  };
  setCsrf();
})();