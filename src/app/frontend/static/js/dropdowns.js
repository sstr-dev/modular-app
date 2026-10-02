"use strict";

// Native details/summary handles toggling; delegation also supports added components.
(() => {
  document.addEventListener("click", event => {
    for (const dropdown of document.querySelectorAll("details[data-dropdown][data-dropdown-close-outside][open]")) {
      if (!dropdown.contains(event.target)) dropdown.open = false;
    }
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !(event.target instanceof Element)) return;
    const dropdown = event.target.closest("details[data-dropdown][open]");
    if (!dropdown) return;
    event.preventDefault();
    event.stopPropagation();
    dropdown.open = false;
    dropdown.querySelector(":scope > summary")?.focus();
  }, true);
})();
