const element = (id) => document.getElementById(id);
const status = (text) => { element("auth-status").textContent = text; };
async function api(path, method = "GET", body) {
  const response = await fetch(`/api/v1/auth/${path}`, {
    method, credentials: "same-origin", headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (response.status === 401 && !element("login-form")) location.assign(`/login?next=${encodeURIComponent(location.pathname + location.search + location.hash)}`);
    throw new Error(typeof data.detail === "string" ? data.detail : "Check your input and try again.");
  }
  return response.status === 204 ? null : response.json();
}
function onForm(id, handler) {
  element(id)?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.currentTarget.querySelector('[type="submit"]');
    button.disabled = true;
    try { await handler(event.currentTarget); }
    catch (error) { status(error.message); }
    finally { button.disabled = false; }
  });
}
function permissionName(key) {
  const labels = {
    "auth:manage": "Manage users and roles (full administrator control)",
    "datastore:manage": "Manage all DataStore namespaces",
    "navigation:manage": "Manage navigation and application catalog",
    "workers:read": "View workers",
  };
  if (labels[key]) return labels[key];
  const parts = key.split(":");
  return parts[0] === "module" && parts.length === 3
    ? `${parts[1]}: ${parts[2] === "read" ? "View" : "Change"} module data` : key;
}
const permissionChoices = (permissions) => permissions.map(key => ({ key, name: permissionName(key) }));
function choices(id, values, selected = []) {
  element(id).replaceChildren(...values.map(({ key, name }) => {
    const label = document.createElement("label"); label.className = "auth-check"; label.title = key;
    const input = document.createElement("input"); input.type = "checkbox"; input.value = key;
    input.checked = selected.includes(key);
    label.append(input, document.createTextNode(` ${name}`)); return label;
  }));
}
const selected = (id) => [...element(id).querySelectorAll("input:checked")].map(input => input.value);
function button(text, action) {
  const result = document.createElement("button"); result.type = "button"; result.className = "auth-button";
  result.textContent = text;
  result.addEventListener("click", async () => {
    result.disabled = true;
    try { await action(); } catch (error) { status(error.message); }
    finally { result.disabled = false; }
  });
  return result;
}
function row(text, ...actions) {
  const node = document.createElement("div"); node.className = "auth-record";
  const label = document.createElement("span"); label.textContent = text;
  node.append(label, ...actions); return node;
}
onForm("login-form", async form => {
  await api("login", "POST", Object.fromEntries(new FormData(form)));
  let destination = "/";
  try {
    const next = new URLSearchParams(location.search).get("next");
    if (next?.startsWith("/")) {
      const url = new URL(next, location.origin);
      if (url.origin === location.origin && url.pathname !== "/login") {
        destination = url.pathname + url.search + url.hash;
      }
    }
  } catch { /* Invalid destinations fall back to the dashboard. */ }
  location.assign(destination);
});
if (element("auth-account")) {
  async function refresh() {
    const credentials = await api("credentials");
    element("credentials").replaceChildren(...credentials.map(item => row(
      `${item.name} · ${item.kind} · expires ${new Date(item.expires_at * 1000).toLocaleString()}${item.current ? " · this session" : ""}`,
      button("Revoke", async () => {
        if (!confirm(`Revoke ${item.name}?`)) return;
        await api(`credentials/${item.id}`, "DELETE");
        if (item.current) location.assign("/login"); else await refresh();
      }),
    )));
  }
  (async () => {
    const [me, permissions] = await Promise.all([api("me"), api("permissions")]);
    element("local-password-panel").hidden = me.has_local_password === false;
    element("external-signin-notice").hidden = me.has_local_password !== false;
    element("identity").textContent = `${me.display_name} (${me.username}) · Roles: ${me.roles.join(", ") || "None"}`;
    choices("key-permissions", permissionChoices(permissions));
    await refresh();
  })().catch(error => status(error.message));
  element("logout").addEventListener("click", async () => {
    try { await api("logout", "POST"); location.assign("/login"); }
    catch (error) { status(error.message); }
  });
  onForm("password-form", async form => {
    await api("password", "PUT", Object.fromEntries(new FormData(form)));
    location.assign("/login");
  });
  onForm("key-form", async form => {
    const data = Object.fromEntries(new FormData(form));
    const result = await api("keys", "POST", { ...data, days: Number(data.days), scopes: selected("key-permissions") });
    element("new-key").value = result.token; element("key-result").hidden = false;
    element("new-key").select(); status("API key created. Copy it before leaving this page.");
    await refresh();
  });
  element("dismiss-key").addEventListener("click", () => {
    element("new-key").value = ""; element("key-result").hidden = true;
  });
}
if (element("auth-admin")) {
  let roles = [], permissions = [];
  const userForm = element("user-form"), roleForm = element("role-form");
  function editUser(user) {
    for (const key of ["id", "username", "display_name"]) userForm.elements[key].value = user[key];
    userForm.elements.active.checked = user.active;
    userForm.elements.password.value = ""; userForm.elements.password.required = false;
    userForm.elements.password.disabled = user.has_local_password === false;
    element("user-password-field").hidden = user.has_local_password === false;
    element("user-password-help").hidden = user.has_local_password === false;
    choices("user-roles", roles.filter(role => role.key !== "guest").map(role => ({ key: role.key, name: role.name })), user.roles);
    element("user-heading").textContent = `Edit ${user.username}`; userForm.scrollIntoView({ block: "center" });
  }
  function editRole(role) {
    status(role.key === "guest" ? "Guest permissions apply to visitors without signing in. Only read access is allowed." : "");
    roleForm.elements.key.value = role.key; roleForm.elements.key.readOnly = true;
    roleForm.elements.name.value = role.name;
    roleForm.elements.custom_permissions.value = "";
    choices("role-permissions", permissionChoices(permissions.filter(key => role.key !== "guest" || key.endsWith(":read"))), role.permissions);
    element("role-heading").textContent = `Edit ${role.name}`; roleForm.scrollIntoView({ block: "center" });
  }
  async function refresh() {
    const result = await Promise.all([api("admin/users"), api("admin/roles"), api("permissions")]);
    const users = result[0]; roles = result[1]; permissions = result[2];
    element("users").replaceChildren(...users.map(user => row(
      `${user.display_name} (${user.username}) · ${user.active ? "Enabled" : "Disabled"} · ${user.roles.join(", ") || "No roles"}`,
      button("Edit", () => editUser(user)),
    )));
    element("roles").replaceChildren(...roles.map(role => row(role.name,
      ...(role.key === "admin" ? [] : [button("Edit", () => editRole(role))]),
      ...(["admin", "user", "guest", "api"].includes(role.key) ? [] : [button("Delete", async () => {
        if (!confirm(`Delete role ${role.name}? Assigned roles must be removed from users first.`)) return;
        await api(`admin/roles/${encodeURIComponent(role.key)}`, "DELETE"); await refresh();
      })]),
    )));
    choices("user-roles", roles.filter(role => role.key !== "guest").map(role => ({ key: role.key, name: role.name })), userForm.elements.id.value ? selected("user-roles") : ["user"]);
    choices("role-permissions", permissionChoices(permissions.filter(key => roleForm.elements.key.value !== "guest" || key.endsWith(":read"))), selected("role-permissions"));
  }
  userForm.addEventListener("reset", () => {
    element("user-heading").textContent = "Create local user";
    userForm.elements.password.required = true; userForm.elements.password.disabled = false;
    element("user-password-field").hidden = false;
    element("user-password-help").hidden = false;
    choices("user-roles", roles.filter(role => role.key !== "guest").map(role => ({ key: role.key, name: role.name })), ["user"]);
    queueMicrotask(() => {
      const input = document.querySelector('#user-roles input[value="user"]');
      if (input) input.checked = true;
    });
  });
  roleForm.addEventListener("reset", () => {
    element("role-heading").textContent = "Create role"; roleForm.elements.key.readOnly = false;
    choices("role-permissions", permissionChoices(permissions));
  });
  onForm("user-form", async form => {
    const data = Object.fromEntries(new FormData(form)), id = data.id; delete data.id;
    await api(`admin/users${id ? `/${id}` : ""}`, id ? "PUT" : "POST", {
      ...data, password: data.password || null, active: form.elements.active.checked, roles: selected("user-roles"),
    });
    form.reset(); await refresh(); status("User saved.");
  });
  onForm("role-form", async form => {
    const data = Object.fromEntries(new FormData(form));
    const custom = data.custom_permissions.split(/\r?\n/).map(key => key.trim()).filter(Boolean);
    await api(`admin/roles/${encodeURIComponent(data.key)}`, "PUT", {
      name: data.name, permissions: [...new Set([...selected("role-permissions"), ...custom])],
    });
    form.reset(); await refresh(); status("Role saved.");
  });
  refresh().catch(error => status(error.message));
}
