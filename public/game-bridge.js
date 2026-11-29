(() => {
  const fetchAsset = window.fetch.bind(window);
  const gamePath = location.pathname.replace(/index\.html$/, "").replace(/\/?$/, "/");

  window.fetch = async (input, options) => {
    const response = await fetchAsset(input, options);
    if (response.status !== 401) return response;
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    const method = options?.method ?? (input instanceof Request ? input.method : "GET");
    if (method.toUpperCase() !== "GET" || url.origin !== location.origin || !url.pathname.startsWith(gamePath)) {
      return response;
    }
    try {
      const {ensureSession} = await import("/ui/session.js");
      if (await ensureSession()) return fetchAsset(input, options);
    } catch (error) {
      console.warn("Could not renew game session", error);
    }
    return response;
  };

  const errorPanel = document.getElementById("game-error");
  const retry = document.querySelector("[data-game-retry], #retry-game");
  const errorMessage = document.querySelector("[data-game-error-message], #game-error p");
  retry?.addEventListener("click", async () => {
    try {
      const {ensureSession} = await import("/ui/session.js");
      if (await ensureSession()) {
        location.reload();
        return;
      }
      window.top.location.href = "/?next=" + encodeURIComponent(location.pathname.replace("/games/", "/play/").split("/").slice(0, 3).join("/"));
    } catch {
      if (errorMessage) errorMessage.textContent = "Проверьте подключение и попробуйте ещё раз.";
    }
  });
  if (errorPanel) {
    window.showGameError = (error) => {
      console.error(error);
      errorPanel.hidden = false;
    };
  }
})();
