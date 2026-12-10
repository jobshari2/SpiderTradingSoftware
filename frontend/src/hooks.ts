import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api';

/** Load data once (and on deps change); returns {data, error, loading, reload}. */
export function useLoad<T = any>(fn: () => Promise<T>, deps: any[] = [], pollMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const alive = useRef(true);
  const run = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const d = await fn();
      if (alive.current) {
        setData(d);
        setError('');
      }
    } catch (e: any) {
      if (alive.current) setError(e.message || String(e));
    } finally {
      if (alive.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    alive.current = true;
    run();
    let t: any;
    if (pollMs) t = setInterval(() => !document.hidden && run(true), pollMs);
    return () => {
      alive.current = false;
      if (t) clearInterval(t);
    };
  }, [run, pollMs]);
  return { data, error, loading, reload: () => run(), setData };
}

/** Run an action on demand (e.g. a scan): {run, data, error, busy}. */
export function useAction<T = any, A extends any[] = any[]>(fn: (...a: A) => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const run = useCallback(
    async (...a: A) => {
      setBusy(true);
      setError('');
      try {
        const d = await fn(...a);
        setData(d);
        return d;
      } catch (e: any) {
        setError(e.message || String(e));
        return null;
      } finally {
        setBusy(false);
      }
    },
    [fn],
  );
  return { run, data, error, busy, setData };
}

/** useState persisted in localStorage. */
export function useStored<T>(key: string, initial: T) {
  const [v, setV] = useState<T>(() => {
    try {
      const s = localStorage.getItem('sp:' + key);
      return s ? (JSON.parse(s) as T) : initial;
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem('sp:' + key, JSON.stringify(v));
    } catch {
      /* ignore */
    }
  }, [key, v]);
  return [v, setV] as const;
}

let groupsCache: Promise<any> | null = null;
export function useGroups() {
  const [g, setG] = useState<{ groups: { name: string; count: number; custom: boolean }[]; sectors: string[] } | null>(null);
  useEffect(() => {
    if (!groupsCache) groupsCache = api.get('/groups');
    groupsCache.then(setG).catch(() => (groupsCache = null));
  }, []);
  return g;
}
export function invalidateGroups() {
  groupsCache = null;
}

let indCache: Promise<any> | null = null;
export function useIndicators() {
  const [d, setD] = useState<any>(null);
  useEffect(() => {
    if (!indCache) indCache = api.get('/indicators');
    indCache.then(setD).catch(() => (indCache = null));
  }, []);
  return d as { indicators: any[]; candles: Record<string, string>; timeframes: string[] } | null;
}
