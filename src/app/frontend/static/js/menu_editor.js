"use strict";
(() => {
  const tabs = [...document.querySelectorAll("[data-menu-section]")];
  const showSection = (name, updateUrl = true) => {
    if (!tabs.some(tab => tab.dataset.menuSection === name)) name = "entries";
    for (const tab of tabs) {
      const active = tab.dataset.menuSection === name;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      document.getElementById(tab.getAttribute("aria-controls")).hidden = !active;
    }
    if (name === "applications") document.getElementById("application-editor").open = true;
    if (updateUrl) {
      const url = new URL(location.href);
      url.hash = name;
      if (name !== "applications") url.searchParams.delete("application");
      history.replaceState(null, "", url);
    }
  };
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => showSection(tab.dataset.menuSection));
    tab.addEventListener("keydown", event => {
      let next;
      if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
      else if (event.key === "ArrowLeft") next = (index + tabs.length - 1) % tabs.length;
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = tabs.length - 1;
      else return;
      event.preventDefault(); tabs[next].focus(); showSection(tabs[next].dataset.menuSection);
    });
  });
  showSection(location.hash.slice(1) || (new URL(location.href).searchParams.has("application") ? "applications" : "entries"), false);
  window.addEventListener("hashchange", () => showSection(location.hash.slice(1), false));
  const orderForm = document.getElementById("menu-order-form");
  const orderMode = document.getElementById("menu-order-mode");
  const orderStatus = document.getElementById("menu-order-status");
  const saveOrder = document.getElementById("save-menu-order");
  const priorities = JSON.parse(orderForm.dataset.priorities);
  let orderChanged = false;
  let savingOrder = false;
  const updateOrderControls = () => {
    for (const list of orderForm.querySelectorAll("[data-order-list]")) {
      [...list.children].forEach((item, index) => {
        item.querySelector('[data-move="up"]').disabled = savingOrder || orderMode.value !== "manual" || index === 0;
        item.querySelector('[data-move="down"]').disabled = savingOrder || orderMode.value !== "manual" || index === list.children.length - 1;
      });
    }
  };
  orderForm.addEventListener("click", event => {
    const button = event.target.closest("button[data-move]");
    if (!button || button.disabled) return;
    const item = button.closest("li");
    const neighbor = button.dataset.move === "up" ? item.previousElementSibling : item.nextElementSibling;
    if (!neighbor) return;
    if (button.dataset.move === "up") neighbor.before(item);
    else neighbor.after(item);
    orderChanged = true;
    updateOrderControls();
    (button.disabled ? item.querySelector('button:not(:disabled)') : button)?.focus();
    orderStatus.textContent = "Unsaved order. Select Save order to apply it.";
  });
  orderMode.addEventListener("change", updateOrderControls);
  orderForm.addEventListener("submit", async event => {
    event.preventDefault();
    if (savingOrder) return;
    if (orderChanged) {
      for (const list of orderForm.querySelectorAll("[data-order-list]")) {
        [...list.children].forEach((item, index) => { priorities[item.dataset.orderKey] = index; });
      }
    }
    savingOrder = true; saveOrder.disabled = true; orderMode.disabled = true; updateOrderControls();
    orderStatus.textContent = "Saving…";
    try {
      const response = await fetch("/api/v1/menu/ordering", {
        method: "PUT", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({mode: orderMode.value, priorities}),
      });
      if (!response.ok) {
        const body = await response.json();
        throw new Error(typeof body.detail === "string" ? body.detail : "Could not save menu order.");
      }
      location.reload();
    } catch (error) {
      orderStatus.textContent = error.message;
      savingOrder = false; saveOrder.disabled = false; orderMode.disabled = false; updateOrderControls();
    }
  });
  updateOrderControls();
  const form = document.getElementById("menu-form");
  const status = document.getElementById("editor-status");
  const entries = document.getElementById("menu-entries");
  const save = document.getElementById("save-link");
  let selected = null;
  let dirty = false;
  let activeEntry = "";
  const saveState = document.getElementById("menu-save-state");
  const editHeading = document.getElementById("menu-edit-heading");
  const markDirty = () => {
    dirty = true;
    saveState.textContent = "Unsaved changes. Save to apply them for all users.";
  };
  const mayDiscard = () => !dirty || confirm("Discard unsaved changes to this menu entry?");
  const reloadSaved = () => {
    dirty = false;
    sessionStorage.setItem("menu-editor-feedback", "Changes saved.");
    location.reload();
  };
  form.addEventListener("input", event => { if (event.target.id !== "menu-entry-type") markDirty(); });
  form.addEventListener("invalid", event => {
    const details = event.target.closest("details");
    if (details) details.open = true;
  }, true);
  window.addEventListener("beforeunload", event => {
    if (dirty) { event.preventDefault(); event.returnValue = ""; }
  });
  const feedback = sessionStorage.getItem("menu-editor-feedback");
  if (feedback) { saveState.textContent = feedback; sessionStorage.removeItem("menu-editor-feedback"); }
  const entryType = document.getElementById("menu-entry-type");
  const entryPicker = document.getElementById("menu-entry-picker");
  const entrySelection = document.getElementById("menu-entry-selection");
  const updateEntrySelection = () => {
    const selectedPage = builtinPages.find(page => page.path === entryType.value);
    entrySelection.textContent = selectedPage?.title || "Create a custom link";
    for (const button of entryPicker.querySelectorAll("[data-page-path]")) {
      button.setAttribute("aria-pressed", String(button.dataset.pagePath === entryType.value));
    }
  };
  entryPicker.addEventListener("click", event => {
    const button = event.target.closest("button[data-page-path]");
    if (!button || button.disabled) return;
    entryType.value = button.dataset.pagePath;
    entryType.dispatchEvent(new Event("change"));
    entryPicker.open = false;
    entryPicker.querySelector("summary").focus();
  });
  entryPicker.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      entryPicker.open = false;
      entryPicker.querySelector("summary").focus();
    }
  });
  const pageInfo = document.getElementById("builtin-page-info");
  const customFields = document.getElementById("custom-menu-fields");
  const resetPage = document.getElementById("reset-page");
  let builtinPages = [];
  let apps = {};
  const manageApplication = document.getElementById("manage-application");
  const updateTarget = () => {
    const app = apps[field("application_id").value];
    const linked = Boolean(field("application_id").value);
    document.getElementById("menu-url-label").hidden = linked;
    field("url").required = !linked;
    if (app && !field("title").value) field("title").value = app.name;
    if (app && !selected && !field("group").value) field("group").value = `Apps / ${app.category || "Other"}`.slice(0, 100);
  };
  const loadApps = async () => {
    const selectedApp = field("application_id").value;
    try { apps = await request("/api/v1/webapps"); }
    catch { apps = {}; }
    field("application_id").replaceChildren(new Option("Custom URL", ""));
    for (const [id, app] of Object.entries(apps)) field("application_id").add(new Option(`${app.name} (${app.install.type})`, id));
    field("application_id").value = selectedApp;
    const managed = manageApplication.value;
    manageApplication.replaceChildren(new Option("Create a new application", ""), ...Object.entries(apps).map(([id, app]) => new Option(app.name, id)));
    manageApplication.value = managed;
    updateTarget();
  };
  const field = (name) => form.elements.namedItem(name);
  const source = document.getElementById("icon-source");
  const custom = document.getElementById("icon-custom");
  const options = form.querySelector(".icon-picker-options");
  const search = document.getElementById("icon-search");
  const variant = document.getElementById("icon-variant");
  let icons = [];
  const makeIcon = id => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "nav-icon");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(svg.namespaceURI, "use");
    use.setAttribute("href", `/static/images/heroicons.svg#${id}`);
    svg.append(use);
    return svg;
  };
  const updateIcon = () => {
    const value = field("icon").value;
    source.value = !value ? "auto" : value.startsWith("heroicons:") || value.startsWith("hi:") ? "heroicons" : value.startsWith("css:") ? "css" : "unicode";
    const css = source.value === "css";
    // Keep the catalogue immediately available for automatic icons too.
    document.getElementById("heroicon-controls").hidden = !["auto", "heroicons"].includes(source.value);
    document.getElementById("icon-custom-label").hidden = !["css", "unicode"].includes(source.value);
    custom.disabled = !["css", "unicode"].includes(source.value);
    custom.maxLength = css ? 28 : 32;
    custom.value = css ? value.slice(4) : source.value === "unicode" ? value : "";
    custom.setCustomValidity(css && !/^[a-zA-Z_][a-zA-Z0-9_-]*( +[a-zA-Z_][a-zA-Z0-9_-]*)*$/.test(custom.value) ? "Enter CSS class names separated by spaces." : "");
    document.getElementById("icon-custom-title").textContent = css ? "CSS classes" : "Unicode / emoji";
    custom.placeholder = css ? "fa-solid fa-house" : "⚙";
    document.getElementById("icon-help").textContent = css ? "Requires the matching icon stylesheet to be loaded in this app. Up to 28 characters." : "";
    const selectedIcon = icons.find(icon => icon.value === value);
    if (selectedIcon) variant.value = selectedIcon.variant;
    for (const button of options.querySelectorAll("[data-icon]")) button.setAttribute("aria-pressed", String(button.dataset.icon === value));
    const preview = document.getElementById("icon-preview");
    if (source.value === "heroicons") preview.replaceChildren(makeIcon(selectedIcon?.id || value.split(":")[1]));
    else if (css) {
      const icon = document.createElement("i");
      icon.className = custom.value;
      icon.setAttribute("aria-hidden", "true");
      preview.replaceChildren(icon);
    } else preview.textContent = value;
    document.getElementById("icon-description").textContent = selectedIcon?.name || (value ? source.value === "css" ? custom.value : "Custom icon" : "Automatic icon");
  };
  const renderIcons = () => {
    if (!icons.length) return;
    const matches = icons.filter(icon => icon.variant === variant.value && icon.name.includes(search.value.trim().toLowerCase().replaceAll(" ", "-")));
    const automatic = document.createElement("button");
    automatic.type = "button"; automatic.dataset.icon = ""; automatic.textContent = "Auto"; automatic.title = "Automatic icon";
    options.replaceChildren(automatic, ...matches.map(icon => {
      const button = document.createElement("button");
      button.type = "button"; button.dataset.icon = icon.value; button.title = icon.name;
      button.setAttribute("aria-label", `${icon.name} icon`);
      button.append(makeIcon(icon.id));
      return button;
    }));
    for (const button of options.children) button.setAttribute("aria-pressed", String(button.dataset.icon === field("icon").value));
    document.getElementById("icon-results").textContent = `${matches.length} icons · ${icons.length} across all styles`;
  };
  options.addEventListener("click", event => {
    const button = event.target.closest("button[data-icon]");
    if (!button) return;
    markDirty();
    field("icon").value = button.dataset.icon;
    if (!button.dataset.icon) field("icon_only").checked = false;
    updateIcon();
  });
  source.addEventListener("change", () => {
    markDirty();
    const mode = source.value;
    field("icon").value = mode === "heroicons" ? "heroicons:home" : mode === "css" ? "css:" : mode === "unicode" ? "⚙" : "";
    if (mode === "auto") field("icon_only").checked = false;
    updateIcon(); renderIcons();
    if (mode === "css" || mode === "unicode") custom.focus();
  });
  custom.addEventListener("input", () => {
    const css = source.value === "css";
    const value = custom.value;
    field("icon").value = css ? `css:${value}` : value;
    if (!value && !css) {
      document.getElementById("icon-preview").textContent = "";
    } else updateIcon();
    custom.setCustomValidity(css && !/^[a-zA-Z_][a-zA-Z0-9_-]*( +[a-zA-Z_][a-zA-Z0-9_-]*)*$/.test(value) ? "Enter CSS class names separated by spaces." : "");
  });
  search.addEventListener("input", renderIcons);
  variant.addEventListener("change", renderIcons);
  field("icon").addEventListener("input", updateIcon);
  updateIcon();
  fetch("/static/data/heroicons.json").then(response => {
    if (!response.ok) throw new Error("Icon catalogue unavailable");
    return response.json();
  }).then(data => { icons = data; updateIcon(); renderIcons(); }).catch(() => {
    document.getElementById("icon-results").textContent = "Full catalogue unavailable. Reload to retry; basic icons remain available.";
  });
  const reset = () => { selected = null; dirty = false; activeEntry = ""; form.reset();
    updateEntrySelection();
    saveState.textContent = "No unsaved changes.";
    editHeading.textContent = "Create a new link";
    document.getElementById("reset-link").textContent = "Discard changes";
    customFields.hidden = false; customFields.disabled = false;
    pageInfo.hidden = true; resetPage.hidden = true; field("icon").value = ""; updateIcon(); renderIcons(); updateTarget(); save.textContent = "Add link"; };
  const request = async (path, options = {}) => {
    const response = await fetch(path, options);
    if (response.status === 204) return;
    const body = await response.json();
    if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail));
    return body;
  };
  const loadBuiltinPages = async () => {
    try {
      builtinPages = await request("/api/v1/menu/pages");
      const group = document.createElement("optgroup");
      group.label = "Built-in pages: customize name and icon";
      group.append(...builtinPages.map(page => new Option(page.title, page.path)));
      entryType.replaceChildren(new Option("Create a custom link", ""), group);
      for (const button of entryPicker.querySelectorAll("[data-page-path]")) {
        button.disabled = Boolean(button.dataset.pagePath)
          && !builtinPages.some(page => page.path === button.dataset.pagePath);
      }
      updateEntrySelection();
    } catch (error) { status.textContent = error.message; }
  };
  entryType.addEventListener("change", () => {
    const page = builtinPages.find(page => page.path === entryType.value);
    if (!mayDiscard()) { entryType.value = activeEntry; updateEntrySelection(); return; }
    reset();
    if (!page) return;
    entryType.value = page.path;
    activeEntry = page.path;
    updateEntrySelection();
    editHeading.textContent = `Customize ${page.path.startsWith("group:") ? "menu group" : "built-in page"}: ${page.title}`;
    document.getElementById("reset-link").textContent = "Finish editing";
    field("title").value = page.title;
    field("icon").value = page.icon || "";
    field("icon_only").checked = page.icon_only;
    customFields.hidden = true; customFields.disabled = true;
    pageInfo.hidden = false;
    pageInfo.textContent = `${page.path.startsWith("group:") ? "Menu group" : "Built-in page"}: ${page.default_title}. These settings change only its menu name and icon.${page.overridden ? " Custom settings are saved." : ""}`;
    resetPage.hidden = !page.overridden;
    save.textContent = "Save page settings";
    updateIcon(); search.value = ""; renderIcons();
  });
  resetPage.addEventListener("click", async () => {
    if (!entryType.value || !confirm("Restore this entry's original name and icon?")) return;
    resetPage.disabled = true;
    try {
      await request(`/api/v1/menu/pages?${new URLSearchParams({path: entryType.value})}`, {method: "DELETE"});
      reloadSaved();
    } catch (error) { status.textContent = error.message; resetPage.disabled = false; }
  });
  const node = (tag, value, classes = "") => {
    const result = document.createElement(tag);
    result.textContent = value;
    result.className = classes;
    return result;
  };
  const load = async () => {
    try {
      const links = await request("/api/v1/menu");
      entries.replaceChildren();
      status.textContent = `${links.length} custom links. Select a built-in entry above to customize its name and icon.`;
      if (!links.length) entries.append(node("p", "No custom links yet. Create your first link using the form above.", "text-sm text-slate-400"));
      for (const link of links) {
        const card = node("article", "", "rounded-lg border border-slate-800 p-4");
        card.append(node("h2", link.title, "text-lg font-semibold"));
        card.append(node("p", `${link.group || "Main menu"} · Position ${link.position} · ${link.embedded ? "Embedded" : "New tab"} · ${link.enabled ? "Visible" : "Hidden"}`, "text-sm text-slate-400"));
        card.append(node("p", link.url, "break-all text-sm text-slate-400"));
        const edit = node("button", "Edit", "mt-3 rounded-lg border border-slate-700 px-3 py-2");
        edit.type = "button";
        edit.addEventListener("click", () => {
          if (!mayDiscard()) return;
          reset();
          selected = link.id;
          editHeading.textContent = `Edit link: ${link.title}`;
          document.getElementById("reset-link").textContent = "Finish editing";
          for (const key of ["title", "url", "group", "position", "icon"]) field(key).value = link[key] ?? "";
          for (const key of ["embedded", "enabled", "icon_only"]) field(key).checked = link[key];
          updateIcon(); search.value = ""; renderIcons();
          field("application_id").value = link.application_id || "";
          updateTarget();
          save.textContent = "Save changes";
          form.scrollIntoView({block: "start"});
          field("title").focus({preventScroll: true});
        });
        const remove = node("button", "Delete", "ml-2 rounded-lg border border-slate-700 px-3 py-2");
        remove.type = "button";
        remove.addEventListener("click", async () => {
          if (!mayDiscard()) return;
          if (!window.confirm(`Delete menu link “${link.title}”? Its application will be kept.`)) return;
          remove.disabled = true;
          try { await request(`/api/v1/menu/${link.id}`, {method: "DELETE"}); reloadSaved(); }
          catch (error) { status.textContent = error.message; remove.disabled = false; }
        });
        card.append(edit, remove);
        if (link.application_id && apps[link.application_id]) {
          const configure = node("button", "Configure app", "ml-2 rounded-lg border border-slate-700 px-3 py-2");
          configure.type = "button";
          configure.dataset.application = link.application_id;
          configure.addEventListener("click", () => {
            if (dirty && !mayDiscard()) return;
            dirty = false;
            edit.click();
            showSection("applications");
            manageApplication.value = link.application_id;
            window.applicationEditor.open(link.application_id, apps[link.application_id]);
            document.getElementById("application-editor").scrollIntoView({block: "start"});
          });
          card.append(configure);
        }
        entries.append(card);
      }
    } catch (error) { status.textContent = error.message; }
  };
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    saveState.textContent = "Saving…";
    if (entryType.value) {
      try {
        await request(`/api/v1/menu/pages?${new URLSearchParams({path: entryType.value})}`, {
          method: "PUT", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({title: field("title").value, icon: field("icon").value || null,
            icon_only: field("icon_only").checked}),
        });
        reloadSaved();
      } catch (error) { status.textContent = error.message; saveState.textContent = "Not saved. Please check your entries."; save.disabled = false; }
      return;
    }
    const payload = {
      icon: field("icon").value || null, icon_only: field("icon_only").checked,
      application_id: field("application_id").value || null,
      title: field("title").value, url: field("application_id").value ? "" : field("url").value,
      group: field("group").value || null, position: Number(field("position").value),
      embedded: field("embedded").checked, enabled: field("enabled").checked,
    };
    try {
      await request(selected ? `/api/v1/menu/${selected}` : "/api/v1/menu", {
        method: selected ? "PUT" : "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
      });
      reloadSaved();
    } catch (error) { status.textContent = error.message; saveState.textContent = "Not saved. Please check your entries."; save.disabled = false; }
  });
  document.getElementById("reset-link").addEventListener("click", () => { if (mayDiscard()) reset(); });
  field("application_id").addEventListener("change", updateTarget);
  document.getElementById("edit-application").addEventListener("click", () => {
    const id = field("application_id").value;
    showSection("applications");
    manageApplication.value = id;
    window.applicationEditor.open(id || null, apps[id] || null);
    document.getElementById("application-editor").scrollIntoView({block: "start"});
  });
  manageApplication.addEventListener("change", () => {
    const id = manageApplication.value;
    window.applicationEditor.open(id || null, apps[id] || null);
  });
  document.getElementById("application-new").addEventListener("click", () => { manageApplication.value = ""; });
  document.addEventListener("application-saved", async (event) => {
    await loadApps();
    field("application_id").value = event.detail.id;
    manageApplication.value = event.detail.id;
    updateTarget();
    await load();
    if (!entryType.value) markDirty();
  });
  window.addEventListener("DOMContentLoaded", async () => {
    await loadApps(); await load(); await loadBuiltinPages();
    const id = new URL(location.href).searchParams.get("application");
    if (id && apps[id]) {
      field("application_id").value = id; updateTarget();
      const existing = [...entries.querySelectorAll("[data-application]")].find(button => button.dataset.application === id);
      if (existing) existing.click();
      else {
        showSection("applications");
        manageApplication.value = id;
        window.applicationEditor.open(id, apps[id]);
        document.getElementById("application-editor").scrollIntoView({block: "start"});
      }
    }
  });
})();
