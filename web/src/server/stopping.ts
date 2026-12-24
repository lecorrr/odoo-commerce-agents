let stop: AbortController | undefined;

/** Fires when the container is asked to stop. A stream never ends by itself and would hold it up. */
export function stopping(): AbortSignal {
  if (!stop) {
    const controller = new AbortController();
    process.once("SIGTERM", () => controller.abort());
    stop = controller;
  }
  return stop.signal;
}
