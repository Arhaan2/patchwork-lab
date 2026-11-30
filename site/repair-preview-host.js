"use strict";

(() => {
  const view = new URLSearchParams(location.search).get("view");
  if (view === "replay" || view === "lab") {
    if (window === window.top) document.documentElement.dataset.standaloneView = view;
    return;
  }

  const visual = document.getElementById("repair-visual");
  const frame = visual.querySelector("iframe");
  const fullReplay = visual.querySelector(".repair-full");

  window.addEventListener("message", (message) => {
    if (message.source !== frame.contentWindow || message.origin !== location.origin) return;
    const state = message.data;
    if (state?.type !== "evalsim:patchwork-preview") return;
    if (!Number.isFinite(state.height) || state.height < 1 || state.height > 5000) return;
    if (!Number.isInteger(state.event) || state.event < 1 || state.event > 12) return;

    frame.style.height = Math.ceil(state.height) + "px";
    frame.parentElement.dataset.ready = "";
    frame.removeAttribute("aria-hidden");
    frame.removeAttribute("tabindex");
    const destination = new URL(fullReplay.href);
    destination.searchParams.set("event", state.event);
    fullReplay.href = destination.href;
  });
  frame.src = frame.dataset.player;
})();
