import { useCallback, useEffect, useState } from 'react';
import { useLocation, useSearchParams } from 'react-router';

type Changes = Record<string, string | number>;

/** Search edits stay local until idle. Filter changes commit the current text immediately. */
export function useQueueFilters() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const search = (params.get('search') || '').slice(0, 100);
  const [input, setInput] = useState(search);
  const offset = Number(params.get('cursor'));
  const cursor = Number.isSafeInteger(offset) && offset > 0 ? offset : 0;
  const option = (key: string, values: string[], fallback = '') => {
    const value = params.get(key);
    return value && values.includes(value) ? value : fallback;
  };
  const update = useCallback((changes: Changes) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries({ cursor: 0, search: input, ...changes })) {
      if (value) next.set(key, String(value));
      else next.delete(key);
    }
    if ('search' in changes) setInput(String(changes.search));
    setParams(next, { replace: true });
  }, [input, params, setParams]);

  useEffect(() => setInput(search), [search]);
  useEffect(() => {
    if (input === search) return;
    const timer = window.setTimeout(() => update({ search: input }), 240);
    return () => window.clearTimeout(timer);
  }, [input, search, update]);
  const setCursor = useCallback((offset: number) => update({ cursor: offset }), [update]);
  return {
    option, input, setInput, search, cursor, update, setCursor,
    suffix: location.search,
    backTo: location.pathname + location.search,
  };
}
