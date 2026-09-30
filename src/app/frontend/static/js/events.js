"use strict";

// One lazy connection per document, shared by core pages and extensions.
(() => {
  const listeners = new Map();
  const states = new Set();
  let socket = null;
  let timer = null;
  let delay = 1000;
  let paused = false;
  let denied = false;
  let state = "disconnected";

  function call(handler, value) {
    try { Promise.resolve(handler(value)).catch(console.error); }
    catch (error) { console.error(error); }
  }
  function setState(value) {
    state = value;
    for (const handler of [...states]) call(handler, value);
  }
  function wanted() { return listeners.size > 0 || states.size > 0; }
  function close() {
    clearTimeout(timer);
    timer = null;
    const previous = socket;
    socket = null;
    previous?.close();
  }
  function retry() {
    if (!wanted() || paused || denied) return;
    setState("reconnecting");
    timer = setTimeout(() => { timer = null; connect(); }, delay);
    delay = Math.min(delay * 2, 30000);
  }
  function connect() {
    if (socket || timer || paused || denied || !wanted()) return;
    setState("connecting");
    let current;
    try {
      current = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    } catch { retry(); return; }
    socket = current;
    current.onopen = () => {
      if (socket !== current) return;
      delay = 1000;
      current.send(JSON.stringify({version: 1, type: "hello"}));
      setState("connected");
    };
    current.onmessage = ({data}) => {
      if (socket !== current) return;
      let envelope;
      try { envelope = JSON.parse(data); } catch { return; }
      if (envelope?.version !== 1 || envelope.type !== "event"
          || typeof envelope.event?.name !== "string") return;
      for (const handler of [...(listeners.get(envelope.event.name) || [])]) {
        call(handler, envelope.event);
      }
    };
    current.onclose = ({code}) => {
      if (socket !== current) return;
      socket = null;
      if (code === 1008) {
        denied = true;
        setState("unauthorized");
      } else retry();
    };
  }
  function cleanup() {
    if (wanted()) return;
    close();
    delay = 1000;
    setState("disconnected");
  }
  window.appEvents = Object.freeze({
    subscribe(name, handler) {
      if (typeof name !== "string" || !name || typeof handler !== "function") {
        throw new TypeError("An event name and handler are required.");
      }
      const subscription = (value) => handler(value);
      if (!listeners.has(name)) listeners.set(name, new Set());
      listeners.get(name).add(subscription);
      connect();
      return () => {
        const entries = listeners.get(name);
        entries?.delete(subscription);
        if (!entries?.size) listeners.delete(name);
        cleanup();
      };
    },
    onState(handler) {
      if (typeof handler !== "function") throw new TypeError("A handler is required.");
      const subscription = (value) => handler(value);
      states.add(subscription);
      call(subscription, state);
      connect();
      return () => { states.delete(subscription); cleanup(); };
    },
    get state() { return state; },
  });
  window.addEventListener("pagehide", () => {
    paused = true;
    close();
    setState("disconnected");
  });
  window.addEventListener("pageshow", ({persisted}) => {
    if (!persisted) return;
    paused = false;
    connect();
  });
})();
