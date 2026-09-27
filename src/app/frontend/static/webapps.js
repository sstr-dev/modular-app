"use strict";

(() => {
  const el = (id) => document.getElementById(id);
  const frames = new Map();
  let apps = {};
  let active = "";
  let checking = false;
  let stopped = false;
  const status = (text) => { el("apps-status").textContent = text; };
  const node = (tag, text, classes = "") => {
    const result = document.createElement(tag);
    result.textContent = text;
    result.className = classes;
    return result;
  };
  const request = async (url, options = {}) => {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail));
    return data;
  };
  const canOpen = (app) => app.install.type === "link" ? Boolean(app.url) : app.installed;
  const show = (slug) => {
    const app = apps[slug];
    if (slug && (!app || !canOpen(app) || !app.iframe)) return;
    if (slug && !frames.has(slug)) {
      const frame = document.createElement("iframe");
      frame.className = "embedded-page";
      frame.title = app.name;
      frame.src = app.open_url;
      frame.allow = "serial; usb; fullscreen";
      frame.referrerPolicy = "no-referrer";
      frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms allow-downloads allow-popups");
      frames.set(slug, frame);
      el("app-frames").append(frame);
    }
    for (const [key, frame] of frames) frame.hidden = key !== slug;
    el("app-dashboard").hidden = Boolean(slug);
    active = slug;
    el("app-switcher").value = slug;
    el("close-app").disabled = !slug;
    const url = new URL(location.href);
    if (slug) url.searchParams.set("app", slug); else url.searchParams.delete("app");
    history.replaceState(null, "", url);
    status(slug ? `${app.name} is open. If embedding is blocked, return to the dashboard and use Open in new tab.` : "");
  };
  const close = (slug) => {
    frames.get(slug)?.remove();
    frames.delete(slug);
    if (active === slug) show("");
  };
  const render = () => {
    const category = el("app-category").value;
    el("app-cards").replaceChildren();
    el("app-switcher").replaceChildren(new Option("Dashboard", ""));
    for (const [slug, app] of Object.entries(apps)) {
      if (canOpen(app) && app.iframe) el("app-switcher").add(new Option(app.name, slug));
      if (category && app.category !== category) continue;
      const card = node("article", "", "rounded-xl border border-slate-800 bg-slate-900 p-4");
      card.append(node("h2", app.name, "text-lg font-semibold text-white"));
      card.append(node("p", app.description, "mt-3 text-sm text-slate-400"));
      card.append(node("p", app.install.type === "link" ? (app.url || "Service URL not configured") : `Installed: ${app.version || "No"} · Latest: ${app.latest_version || "Not checked"}`, "mt-3 break-all text-sm text-slate-400"));
      if (app.error) card.append(node("p", app.error, "mt-3 text-sm text-slate-400"));
      const controls = node("div", "", "mt-3 flex flex-wrap gap-3");
      if (canOpen(app)) {
        const open = node("a", "Open", "rounded-lg border border-slate-700 px-3 py-2 text-sm");
        open.href = app.open_url; open.target = "_blank"; open.rel = "noopener noreferrer";
        open.addEventListener("click", (event) => {
          if (app.iframe && el("embed-apps").checked && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
            event.preventDefault(); show(slug);
          }
        });
        controls.append(open);
        const external = node("a", "↗", "rounded-lg border border-slate-700 px-3 py-2 text-sm text-teal-300");
        external.setAttribute("aria-label", `Open ${app.name} in new tab`);
        external.title = "Open in new tab";
        external.href = app.open_url; external.target = "_blank"; external.rel = "noopener noreferrer"; controls.append(external);
      }
      const configure = node("a", "Configure app", "rounded-lg border border-slate-700 px-3 py-2 text-sm");
      configure.href = `/settings/menu?application=${encodeURIComponent(slug)}`;
      controls.append(configure);
      card.append(controls); el("app-cards").append(card);
    }
    el("app-switcher").value = active;
  };
  const refresh = async () => {
    apps = await request("/api/v1/webapps");
    const previous = el("app-category").value;
    el("app-category").replaceChildren(new Option("All categories", ""));
    for (const category of [...new Set(Object.values(apps).map((app) => app.category))].sort()) {
      el("app-category").add(new Option(category, category));
    }
    el("app-category").value = previous;
    render();
  };
  const checkUpdates = async (force = false) => {
    if (checking || stopped) return;
    checking = true; el("check-apps").disabled = true;
    const failures = [];
    for (const [slug, app] of Object.entries(apps)) {
      if (stopped) break;
      if (!app.installed || app.install.type !== "github-release-zip") continue;
      try { await request(`/api/v1/webapps/${slug}/actions/check?force=${force}`, {method: "POST"}); }
      catch (error) { failures.push(`${app.name}: ${error.message}`); }
    }
    try { if (!stopped) await refresh(); }
    catch (error) { failures.push(error.message); }
    finally { checking = false; el("check-apps").disabled = false; }
    if (failures.length) status(failures.join(" · "));
  };
  el("app-category").addEventListener("change", render);
  el("app-switcher").addEventListener("change", () => show(el("app-switcher").value));
  el("close-app").addEventListener("click", () => close(active));
  el("check-apps").addEventListener("click", () => checkUpdates(true));
  try { el("embed-apps").checked = localStorage.getItem("webapps.embed") !== "false"; } catch {}
  el("embed-apps").addEventListener("change", () => {
    try { localStorage.setItem("webapps.embed", String(el("embed-apps").checked)); } catch {}
  });
  window.addEventListener("pagehide", () => { stopped = true; });
  refresh().then(() => {
    const slug = new URL(location.href).searchParams.get("app");
    if (slug && apps[slug] && !canOpen(apps[slug])) {
      location.replace(`/settings/menu?application=${encodeURIComponent(slug)}`);
      return;
    }
    else if (slug) show(slug);
    return checkUpdates();
  }).catch((error) => status(error.message));
})();
