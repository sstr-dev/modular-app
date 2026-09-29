"use strict";
(() => {
  const form = document.getElementById("application-form");
  if (!form) return;
  const field = (name) => form.elements.namedItem(name);
  const status = document.getElementById("application-status");
  const panel = document.getElementById("application-editor");
  const actions = document.getElementById("application-actions");
  const upload = document.getElementById("application-upload");
  let selected = null;
  let current = null;
  const request = async (url, options = {}) => {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail));
    return data;
  };
  const updateFields = () => {
    const method = field("method").value;
    for (const label of form.querySelectorAll("[data-app-field]")) {
      const type = label.dataset.appField;
      label.hidden = type === "link" ? method !== "link" : type === "release" ? method !== "github-release-zip" : method === "link";
    }
    field("repository").required = field("asset").required = method === "github-release-zip";
    actions.hidden = !selected;
    for (const button of actions.querySelectorAll("button")) {
      button.hidden = button.dataset.appAction === "rollback" ? !current?.can_rollback : current?.install.type !== "github-release-zip";
    }
    upload.hidden = !selected || current?.install.type !== "zip";
  };
  const open = (id = null, app = null) => {
    selected = id; current = app;
    form.reset();
    field("id").value = id || "";
    field("id").readOnly = Boolean(id);
    field("method").disabled = Boolean(id);
    if (app) {
      for (const key of ["name", "description", "category", "url", "homepage"]) field(key).value = app[key] || "";
      field("method").value = app.install.type;
      field("repository").value = app.source.repo;
      field("asset").value = app.install.asset;
      field("strip_dir").value = app.install.strip_dir;
      field("entry").value = app.install.entry;
      field("interval").value = app.update.interval;
      field("embedded").checked = app.iframe;
    }
    status.textContent = app ? (app.install.type === "link" ? "Existing service: no installation needed." : `Installed version: ${app.version || "Not installed yet"}`) : "New application: fill in the details and save.";
    panel.open = true; updateFields();
  };
  const refreshed = async (message) => {
    const apps = await request("/api/v1/webapps");
    open(selected, apps[selected]);
    status.textContent = message;
    document.dispatchEvent(new CustomEvent("application-saved", {detail: {id: selected}}));
  };
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button"); button.disabled = true;
    const id = field("id").value;
    const method = field("method").value;
    const payload = {
      name: field("name").value, description: field("description").value,
      category: field("category").value || "Apps", homepage: field("homepage").value,
      url: method === "link" ? field("url").value : "", iframe: field("embedded").checked,
      install: {type: method, asset: field("asset").value, strip_dir: field("strip_dir").value, entry: field("entry").value},
      source: {repo: field("repository").value}, update: {interval: Number(field("interval").value)},
    };
    try {
      await request(`/api/v1/webapps/${encodeURIComponent(id)}`, {method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
      selected = id; await refreshed("Application saved.");
    } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; }
  });
  actions.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-app-action]");
    if (!button || !selected) return;
    const buttons = [...actions.querySelectorAll("button")];
    buttons.forEach((item) => { item.disabled = true; });
    status.textContent = "Operation in progress…";
    try {
      await request(`/api/v1/webapps/${selected}/actions/${button.dataset.appAction}?force=true`, {method: "POST"});
      await refreshed("Operation completed.");
    } catch (error) { status.textContent = error.message; }
    finally { buttons.forEach((item) => { item.disabled = false; }); }
  });
  upload.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = upload.elements.namedItem("archive").files[0];
    if (!selected || !file || file.size > 100 * 1024 * 1024) { status.textContent = "Select a ZIP file no larger than 100 MiB."; return; }
    const button = upload.querySelector("button"); button.disabled = true;
    try {
      await request(`/api/v1/webapps/${selected}/zip?name=${encodeURIComponent(current.name)}`, {method: "POST", headers: {"Content-Type": "application/zip"}, body: file});
      upload.reset(); await refreshed("ZIP installed.");
    } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; }
  });
  field("method").addEventListener("change", updateFields);
  document.getElementById("application-new").addEventListener("click", () => open());
  window.applicationEditor = {open};
  updateFields();
})();
