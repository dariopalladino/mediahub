import { useCallback, useEffect, useRef, useState } from "react";

interface State<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

/** Minimal data-fetching hook with a stale-response guard and manual refresh. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [state, setState] = useState<State<T>>({ data: null, loading: true, error: null });
  const idRef = useRef(0);

  const run = useCallback(() => {
    const id = ++idRef.current;
    setState((s) => ({ ...s, loading: true, error: null }));
    fn()
      .then((data) => {
        if (id === idRef.current) setState({ data, loading: false, error: null });
      })
      .catch((e: unknown) => {
        if (id === idRef.current) setState({ data: null, loading: false, error: e instanceof Error ? e.message : "Request failed" });
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    run();
  }, [run]);

  return { ...state, refresh: run };
}
