import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { Dismiss24Regular, Search24Regular, ChevronRight24Regular } from '@fluentui/react-icons';
import { usePermissionStore } from '@/store/permissions';
import { getUsers } from './api';
import { destinations } from './navigation';

type Person = {
  telegram_id: number;
  username?: string;
  first_name?: string;
  friend_subscription_id?: number;
};

export function AdminSearch({ close }: { close: () => void }) {
  const has = usePermissionStore((s) => s.hasPermission);
  const dialog = useRef<HTMLDialogElement>(null);
  const [input, setInput] = useState('');
  const [term, setTerm] = useState('');
  const text = input.trim();
  const person = text.replace(/^@/, '');
  const searching = person.length >= 2 && !text.startsWith('#') && has('users:read');
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    node.showModal();
    return () => node.close();
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(person), 280);
    return () => window.clearTimeout(timer);
  }, [person]);
  const result = useQuery({
    queryKey: ['admin-quick-search', term],
    queryFn: () => getUsers({ search: term, limit: 5 }),
    enabled: searching && term === person,
    staleTime: 15000,
    gcTime: 60000,
    retry: false,
  });
  const matches = destinations.filter(
    (d) => has(d.permission) && d.name.toLowerCase().includes(text.toLowerCase()),
  );
  const users: Person[] = (result.data?.users || [])
    .filter((u: Person) => u.telegram_id && !u.friend_subscription_id)
    .slice(0, 5);
  const encoded = encodeURIComponent(text);
  const shortcuts = [
    { name: 'Все пользователи', to: '/admin/users?search=', permission: 'users:read' },
    { name: 'Платежи', to: '/admin/payments?period=all&search=', permission: 'payments:read' },
    { name: 'Тикеты', to: '/admin/tickets?search=', permission: 'tickets:read' },
  ].filter((d) => has(d.permission) && (!text.startsWith('#') || d.permission === 'payments:read'));
  return (
    <dialog
      ref={dialog}
      className="ops-palette"
      aria-label="Поиск по панели"
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
      onKeyDown={(e) => {
        if (!['ArrowDown', 'ArrowUp'].includes(e.key)) return;
        const links = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('input,a'));
        const i = links.indexOf(document.activeElement as HTMLElement);
        links[(i + (e.key === 'ArrowDown' ? 1 : links.length - 1)) % links.length]?.focus();
        e.preventDefault();
      }}
    >
      <div>
        <div className="flex items-center gap-2 p-3">
          <Search24Regular aria-hidden />
          <input
            aria-label="Что найти"
            autoFocus
            maxLength={80}
            type="text"
            placeholder={
              has('payments:read') ? 'Раздел, имя, ID или № платежа' : 'Раздел, имя или ID'
            }
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === 'Enter' &&
                text &&
                (!searching || (term === person && !result.isFetching))
              )
                dialog.current?.querySelector('a')?.click();
            }}
          />
          <button aria-label="Закрыть поиск" onClick={close}>
            <Dismiss24Regular />
          </button>
        </div>
        <div className="ops-search-results">
          {matches.length > 0 && (
            <>
              <p>Разделы</p>
              {matches.map((d) => (
                <Link key={d.to} to={d.to} onClick={close}>
                  {d.name}
                  <ChevronRight24Regular />
                </Link>
              ))}
            </>
          )}
          {searching &&
            (term !== person || result.isLoading ? (
              <p role="status">Ищем пользователей…</p>
            ) : result.isError ? (
              <p role="alert">Поиск пользователей недоступен</p>
            ) : (
              users.length > 0 && (
                <>
                  <p>Пользователи</p>
                  {users.map((u) => (
                    <Link key={u.telegram_id} to={'/admin/users/' + u.telegram_id} onClick={close}>
                      <span>{u.username ? '@' + u.username : u.first_name || 'Пользователь'}</span>
                      <small>{u.telegram_id}</small>
                    </Link>
                  ))}
                </>
              )
            ))}
          {text &&
            (shortcuts.length > 0 ? (
              <>
                <p>Искать «{text}»</p>
                {shortcuts.map((d) => (
                  <Link key={d.to} to={d.to + encoded} onClick={close}>
                    {d.name}
                    <ChevronRight24Regular />
                  </Link>
                ))}
              </>
            ) : (
              !matches.length && <p>Совпадений нет</p>
            ))}
        </div>
      </div>
    </dialog>
  );
}
