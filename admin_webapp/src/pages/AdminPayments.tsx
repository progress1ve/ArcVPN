import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { ArrowClockwise24Regular, Search24Regular } from '@fluentui/react-icons';
import { SectionHeading } from '@/components/admin/SectionHeading';
import { backTo } from '@/components/admin';
import { adminModuleJson } from '@/arcvpn/api';
import { adminDateParts, rubles } from '@/arcvpn/profileFormat';
import { MethodMark, methodName } from '@/arcvpn/MethodMark';
import { WeekSummary, type WeekData } from '@/arcvpn/WeekSummary';

type Payment = {
  id: number; order_id: string; payment_type: string; status: string; tariff_name: string;
  amount_rub: number; amount_stars: number; amount_cents: number; telegram_id: number;
  first_name?: string; username?: string; paid_at?: string; paid_at_iso?: string;
};
type Registry = WeekData & { items: Payment[]; pages: number; total: number; methods: string[] };
const states = { all: 'Все', successful: 'Оплачено', waiting: 'В ожидании', closed: 'Не прошли' };
const labels: Record<string, string> = {
  paid: 'Оплачено', succeeded: 'Оплачено', pending: 'Ожидание', waiting: 'Ожидание',
  waiting_for_capture: 'Подтверждение', processing: 'В обработке', cancelled: 'Отменено',
  canceled: 'Отменено', failed: 'Ошибка', expired: 'Истекло', refunded: 'Возврат',
};

function paymentAmount(row: Payment) {
  if (row.payment_type === 'stars') return row.amount_stars + ' Stars';
  if (row.payment_type === 'crypto' && !row.amount_rub) return (row.amount_cents / 100).toFixed(2) + ' USD';
  return rubles(row.amount_rub);
}

function methodOrder(key: string) {
  if (key === 'yookassa_qr' || key === 'sbp') return 0;
  if (['yookassa_card', 'cards', 'card', 'bank_card'].includes(key)) return 1;
  return 2;
}

export default function AdminPayments() {
  const navigate = useNavigate();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const text = params.get('search') || '';
  const [search, setSearch] = useState(text);
  const status = params.get('status') || 'all';
  const period = params.get('period') || 'week';
  const page = Math.max(1, Number(params.get('page')) || 1);
  const method = params.get('method') || '';
  const from = params.get('date_from') || '';
  const to = params.get('date_to') || '';
  const invalid = period === 'custom' && !!from && !!to && from > to;
  function change(fields: Record<string, string>) {
    setParams((old) => {
      const next = new URLSearchParams(old);
      next.delete('page');
      for (const [k,v] of Object.entries(fields)) v ? next.set(k,v) : next.delete(k);
      return next;
    }, { replace: true });
  }
  useEffect(() => { setSearch(text); }, [text]);
  useEffect(() => {
    if (search.trim() === text) return;
    const timer = setTimeout(() => change({ search: search.trim() }), 300);
    return () => clearTimeout(timer);
  }, [search, text]);
  const query = new URLSearchParams({ status, period, page: String(page), per_page: '25' });
  if (text) query.set('search', text);
  if (method) query.set('method', method);
  if (from) query.set('date_from', from);
  if (to) query.set('date_to', to);
  const listing = useQuery({
    queryKey: ['ops-payments', query.toString()],
    queryFn: () => adminModuleJson('/api/admin/payments?' + query, {
      items: [], methods: [], total: 0, pages: 0, weekly: [], daily: [],
    }) as Promise<Registry>,
    enabled: !invalid, refetchInterval: 60000,
  });
  const result = listing.data;
  return <div className="ops-payments">
    <div className="ops-heading">
      <SectionHeading title="Платежи" description="История операций · МСК" onBack={() => navigate('/admin')} />
      <button type="button" className="ops-refresh" aria-label="Обновить платежи" disabled={listing.isFetching || invalid}
        onClick={() => listing.refetch()}><ArrowClockwise24Regular /><span>Обновить</span></button>
    </div>
    <WeekSummary data={result} />
    <div className="ops-filters">
      <label className="ops-search"><Search24Regular />
        <input type="search" aria-label="Поиск платежей" value={search} maxLength={100}
          placeholder="Заказ, ID, @имя или почта" onChange={(e) => setSearch(e.target.value.replace(/^@/, ''))} />
      </label>
      <select aria-label="Период" value={period} onChange={(e) => change({ period: e.target.value, date_from: '', date_to: '' })}>
        <option value="24h">За 24 часа</option><option value="week">За 7 дней</option>
        <option value="30d">За 30 дней</option><option value="all">Всё время</option><option value="custom">Выбрать даты</option>
      </select>
      <select aria-label="Способ оплаты" value={method} onChange={(e) => change({ method: e.target.value })}>
        <option value="">Все способы</option>
        {Array.from(new Set([...(result?.methods || []), method])).filter(Boolean)
          .sort((a, b) => methodOrder(a) - methodOrder(b)).map((m) =>
          <option value={m} key={m}>{methodName(m)}</option>)}
      </select>
      {period === 'custom' && <div className="ops-dates">
        <label>С<input type="date" value={from} max={to} onChange={(e) => change({ date_from: e.target.value })} /></label>
        <label>По<input type="date" value={to} min={from} onChange={(e) => change({ date_to: e.target.value })} /></label>
      </div>}
      <div className="ops-segment" role="group" aria-label="Статус платежа">
        {Object.entries(states).map(([key, title]) =>
          <button type="button" key={key} aria-pressed={status === key} onClick={() => change({ status: key })}>{title}</button>)}
      </div>
      {(status !== 'all' || method || period !== 'week' || text) &&
        <button className="ops-reset" type="button" onClick={() => { setSearch(''); setParams({}); }}>Сбросить</button>}
    </div>
    {invalid ? <p role="alert">Конец периода раньше начала.</p> : listing.isError
      ? <p role="alert">Не удалось загрузить платежи. Обновите список.</p>
      : !result ? <p role="status">Загружаем платежи…</p> : <>
        <div className="ops-results" role="status">Операций · {result.total}</div>
        <div className="ops-ledger" key={query.toString()}>
          {result.items.map((row) => {
            const stamp = adminDateParts(row.paid_at_iso || row.paid_at);
            const buyer = row.username ? '@' + row.username : row.first_name || String(row.telegram_id);
            return <article className="ops-payment" key={row.id}>
              <div>{row.telegram_id ? <Link to={'/admin/users/' + row.telegram_id} {...backTo(location)}>{buyer}</Link> : buyer}
                <small>{row.order_id} · {stamp ? stamp.date + ' в ' + stamp.time : 'Без даты'}</small>
              </div>
              <span className="ops-product">{row.tariff_name || 'Покупка'}</span>
              <MethodMark method={row.payment_type} />
              <div className="ops-amount"><strong>{paymentAmount(row)}</strong>
                <small data-state={row.status}>{labels[row.status] || row.status}</small>
              </div>
            </article>;
          })}
          {!result.items.length && <p className="ops-empty">По этим условиям платежей нет.</p>}
        </div>
        {(page > 1 || result.pages > 1) && <div className="ops-pager">
          <button disabled={page <= 1} onClick={() => change({ page: String(page - 1) })}>Назад</button>
          <span>{page} / {result.pages || 1}</span>
          <button disabled={page >= result.pages} onClick={() => change({ page: String(page + 1) })}>Далее</button>
        </div>}
      </>}
  </div>;
}
