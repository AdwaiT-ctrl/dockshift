"use strict";
(() => {
  let worker,
    activeMode,
    sequence = 0;
  const requests = new Map();
  function stop(reason) {
    worker?.terminate();
    worker = undefined;
    for (const request of requests.values()) request.reject(new Error(reason));
    requests.clear();
  }
  window.dockShiftDemo = (url, mode) => {
    if (mode !== activeMode) stop("Source changed.");
    if (!worker) {
      activeMode = mode;
      worker = new Worker("./worker.mjs", { type: "module" });
      worker.onerror = () => stop("Planner could not start. Reload in a current browser.");
      worker.onmessage = ({ data: { id, result, error } }) => {
        const request = requests.get(id);
        if (!request) return;
        requests.delete(id);
        if (error) request.reject(new Error(error));
        else request.resolve(result);
      };
    }
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      requests.set(id, { resolve, reject });
      worker.postMessage({ id, url, mode });
    });
  };
})();
