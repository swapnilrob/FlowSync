import { useCallback, useEffect, useRef, useState } from "react";

// Poll an async fetcher while mounted and the tab is visible. Stops on unmount.
export function usePoll(fetcher, intervalMs, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [lastOk, setLastOk] = useState(null);
  const timer = useRef(null);
  const alive = useRef(true);

  const run = useCallback(async () => {
    try {
      const d = await fetcher();
      if (!alive.current) return;
      setData(d);
      setError(null);
      setLastOk(new Date());
    } catch (e) {
      if (alive.current) setError(e);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    alive.current = true;
    const tick = async () => {
      if (document.visibilityState === "visible") await run();
      if (alive.current) timer.current = setTimeout(tick, intervalMs);
    };
    tick();
    return () => {
      alive.current = false;
      clearTimeout(timer.current);
    };
  }, [run, intervalMs]);

  return { data, error, lastOk, refresh: run, setData };
}
