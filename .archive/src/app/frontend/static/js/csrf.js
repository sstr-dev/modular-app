// All same-origin browser writes use the current session's shared CSRF token.
(() => {
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, options) => {
    const request = new Request(input, options);
    const url = new URL(request.url);
    if (url.origin !== location.origin || ["GET", "HEAD", "OPTIONS"].includes(request.method)
        || request.headers.has("Authorization") || request.credentials === "omit"
        || url.pathname === "/api/v1/auth/login") {
      return originalFetch(request);
    }
    // No caching: another tab may have changed the logged-in account.
    const response = await originalFetch("/api/v1/auth/csrf", {
      credentials: "same-origin", cache: "no-store", signal: request.signal,
    });
    if (response.ok) {
      request.headers.set("X-CSRF-Token", (await response.json()).token);
    } else if (![401, 404].includes(response.status)) {
      throw new Error("Unable to obtain the session CSRF token. Sign in again.");
    }
    // Auth-disabled installations have no endpoint; anonymous writes still face API checks.
    return originalFetch(request);
  };
})();
