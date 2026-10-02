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
      const visible = {link: method === "link", release: method === "github-release-zip",
        repository: method === "github-repo-files", github: method.startsWith("github-"),
        archive: method !== "link"};
      label.hidden = !visible[type];
    }
    field("repository").required = method.startsWith("github-");
    field("asset").required = method === "github-release-zip";
    field("files").required = method === "github-repo-files";
    actions.hidden = !selected;
    for (const button of actions.querySelectorAll("button")) {
      button.hidden = button.dataset.appAction === "rollback" ? !current?.can_rollback : !current?.install.type.startsWith("github-");
    }
    upload.hidden = !selected || current?.install.type !== "zip";
  };
  const open = (id = null, app = null) => {
    selected = id; current = app;
    form.reset();
    document.getElementById("application-repository-files").replaceChildren();
    fileRequest++;
    field("id").value = id || "";
    field("id").readOnly = Boolean(id);
    field("method").disabled = Boolean(id);
    if (app) {
      for (const key of ["name", "description", "category", "url", "homepage"]) field(key).value = app[key] || "";
      field("method").value = app.install.type;
      field("repository").value = app.source.repo;
      field("asset").value = app.install.asset;
      field("files").value = app.install.type === "github-repo-files" ? app.install.asset : "";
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
    const button = form.querySelector('[type="submit"]'); button.disabled = true;
    const id = field("id").value;
    const method = field("method").value;
    const payload = {
      name: field("name").value, description: field("description").value,
      category: field("category").value || "Apps", homepage: field("homepage").value,
      url: method === "link" ? field("url").value : "", iframe: field("embedded").checked,
      install: {type: method, asset: method === "github-repo-files" ? field("files").value.trim() : field("asset").value, strip_dir: field("strip_dir").value, entry: field("entry").value},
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
  let fileRequest = 0;
  const fileList = document.getElementById("application-repository-files");
  const selectedFiles = () => new Set(field("files").value.split("\n").filter(Boolean));
  document.getElementById("application-load-files").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const repo = field("repository").value.trim();
    const sequence = ++fileRequest;
    button.disabled = true;
    status.textContent = "Loading repository files…";
    try {
      const result = await request(`/api/v1/webapps/repository-files?repo=${encodeURIComponent(repo)}`);
      if (sequence !== fileRequest || repo !== field("repository").value.trim()) return;
      const selectedPaths = selectedFiles();
      fileList.replaceChildren(...result.files.map(({path}) => {
        const label = document.createElement("label");
        const input = document.createElement("input");
        input.type = "checkbox"; input.value = path; input.checked = selectedPaths.has(path);
        input.addEventListener("change", () => {
          const paths = selectedFiles();
          if (input.checked) paths.add(path); else paths.delete(path);
          const value = [...paths].join("\n");
          if (value.length > 200) {
            input.checked = !input.checked;
            status.textContent = "Selected file paths must fit within 200 characters.";
            return;
          }
          field("files").value = value;
        });
        label.append(input, document.createTextNode(` ${path}`));
        return label;
      }));
      status.textContent = "Select the HTML entry and its required assets, then save.";
    } catch (error) { if (sequence === fileRequest) status.textContent = error.message; }
    finally { button.disabled = false; }
  });
  field("repository").addEventListener("input", () => { fileRequest++; fileList.replaceChildren(); });
  field("files").addEventListener("input", () => {
    const paths = selectedFiles();
    for (const input of fileList.querySelectorAll("input")) input.checked = paths.has(input.value);
  });
  field("method").addEventListener("change", updateFields);
  document.getElementById("application-new").addEventListener("click", () => open());
  window.applicationEditor = {open};
  updateFields();
})();
