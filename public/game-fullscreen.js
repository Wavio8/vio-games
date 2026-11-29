export function setupGameFullscreen(stage, frame, expand, collapse) {
  const chrome = document.querySelectorAll(".topbar, .player-heading");
  let expanded = false;

  function updateControls() {
    const active = document.fullscreenElement === stage || stage.classList.contains("is-expanded");
    if (active === expanded) return;
    expanded = active;
    document.body.classList.toggle("game-expanded", active);
    expand.setAttribute("aria-expanded", String(active));
    collapse.hidden = !active;
    for (const element of chrome) element.inert = active;

    const canvas = active ? frame.contentDocument?.querySelector("canvas[tabindex]") : null;
    const target = active ? canvas ?? collapse : expand;
    target.focus({preventScroll: true});
  }

  function exitExpandedView() {
    stage.classList.remove("is-expanded");
    updateControls();
  }

  function onEscape(event) {
    if (event.key !== "Escape" || !stage.classList.contains("is-expanded")) return;
    event.preventDefault();
    event.stopPropagation();
    exitExpandedView();
  }

  expand.addEventListener("click", async () => {
    expand.disabled = true;
    try {
      if (document.fullscreenEnabled && stage.requestFullscreen) {
        await stage.requestFullscreen();
        return;
      }
    } catch {
      // A denied native request falls back to the visible viewport.
    } finally {
      expand.disabled = false;
    }
    stage.classList.add("is-expanded");
    updateControls();
  });

  collapse.addEventListener("click", () => {
    if (document.fullscreenElement === stage) {
      document.exitFullscreen();
    } else {
      exitExpandedView();
    }
  });

  document.addEventListener("fullscreenchange", updateControls);
  document.addEventListener("keydown", onEscape, true);
  frame.addEventListener("load", () => frame.contentDocument?.addEventListener("keydown", onEscape, true));
  expand.hidden = false;
}
