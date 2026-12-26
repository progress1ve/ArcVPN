import './adminFinance.css';
import { useCallback, useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ArrowClockwise24Regular, Search24Regular } from '@fluentui/react-icons';
import { SectionHeading } from '@/components/admin/SectionHeading';
import { backTo, resolveAdminBackTarget } from '@/components/admin/AdminBackButton';
import { getJson } from '@/arcvpn/api';
import { adminDateParts, rubles } from '@/arcvpn/profileFormat';
import { MethodMark, methodName } from '@/arcvpn/MethodMark';
import { usePermissionStore } from '@/store/permissions';
import { WeekSummary, paymentCurrencies, type WeekData } from '@/arcvpn/WeekSummary';

type Payment = {
  id: number;
  order_id: string;
  payment_type: string;
  status: string;
  tariff_name: string;
  amount_rub: number;
  amount_stars: number;
  amount_cents: number;
  telegram_id: number;
  fulfillment_status?: string;
  first_name?: string;
  username?: string;
  paid_at?: string;
  paid_at_iso?: string;
};
type FilterTotals = {
  sales: number;
  buyers: number;
  rub: number;
  usd: number;
  stars: number;
  refunds: number;
};
type Registry = WeekData & {
  totals?: FilterTotals;
  page?: number;
  items: Payment[];
  pages: number;
  total: number;
  methods: string[];
};
const states = {
  all: 'Все',
  successful: 'Оплачено',
  waiting: 'В ожидании',
  closed: 'Не прошли',
  refunded: 'Возвраты',
  review: 'Не выдано',
};
const labels: Record<string, string> = {
  paid: 'Оплачено',
  succeeded: 'Оплачено',
  pending: 'Ожидание',
  waiting: 'Ожидание',
  waiting_for_capture: 'Подтверждение',
  processing: 'В обработке',
  cancelled: 'Отменено',
  canceled: 'Отменено',
  failed: 'Ошибка',
  expired: 'Истекло',
  refunded: 'Возврат',
  refund: 'Возврат',
  partially_refunded: 'Частичный возврат',
};

function fulfillmentLabel(row: Payment) {
  if (!['paid', 'succeeded'].includes(row.status)) return null;
  switch (row.fulfillment_status) {
    case 'failed':
      return 'Ошибка выдачи';
    case 'pending':
      return 'Ожидает выдачи';
    case 'applied':
      return 'Исполнено';
    default:
      return null;
  }
}

function paymentAmount(row: Payment) {
  if (row.payment_type === 'stars') return row.amount_stars + ' Stars';
  if (row.payment_type === 'crypto' && !row.amount_rub)
    return (row.amount_cents / 100).toFixed(2) + ' USD';
  if (!row.amount_rub && row.amount_cents > 0) return 'Валюта не указана';
  return rubles(row.amount_rub);
}

function methodOrder(key: string) {
  if (key === 'yookassa_qr' || key === 'sbp') return 0;
  if (['yookassa_card', 'cards', 'card', 'bank_card'].includes(key)) return 1;
  return 2;
}

export default function AdminPayments() {
  const navigate = useNavigate();
  const canViewUsers = usePermissionStore((s) => s.hasPermission('users:read'));
  const location = useLocation();
  const embedded = location.pathname === '/admin/dashboard';
  const [params, setParams] = useSearchParams();
  const text = (params.get('search') || '').slice(0, 100);
  const [search, setSearch] = useState(text);
  const status = params.get('status') || 'all';
  const period = params.get('period') || 'week';
  const salesOnly = params.get('sales_only') === '1' && status === 'successful';
  const page = Math.max(1, Math.floor(Number(params.get('page')) || 1));
  const method = params.get('method') || '';
  const from = params.get('date_from') || '';
  const to = params.get('date_to') || '';
  const incomplete = period === 'custom' && !from && !to;
  const invalid = period === 'custom' && !!from && !!to && from > to;
  const change = useCallback(
    (fields: Record<string, string>) => {
      setParams(
        (old) => {
          const next = new URLSearchParams(old);
          next.delete('page');
          for (const [k, v] of Object.entries(fields)) v ? next.set(k, v) : next.delete(k);
          return next;
        },
        { replace: true, state: location.state },
      );
    },
    [setParams, location.state],
  );
  useEffect(() => {
    setSearch(text);
  }, [text]);
  useEffect(() => {
    if (search.trim() === text) return;
    const timer = setTimeout(() => change({ search: search.trim() }), 300);
    return () => clearTimeout(timer);
  }, [search, text, change]);
  const query = new URLSearchParams({ status, period, page: String(page), per_page: '25' });
  if (salesOnly) query.set('sales_only', '1');
  if (text) query.set('search', text);
  if (method) query.set('method', method);
  if (period === 'custom' && from) query.set('date_from', from);
  if (period === 'custom' && to) query.set('date_to', to);
  const listing = useQuery({
    queryKey: ['ops-payments', query.toString()],
    queryFn: () => getJson('/api/admin/payments?' + query) as Promise<Registry>,
    placeholderData: keepPreviousData,
    enabled: !invalid && !incomplete,
    refetchInterval: 60000,
  });
  const result = listing.data;
  const totals = result?.totals;
  const currentPage = result?.page ?? page;
  return (
    <div className="ops-payments">
      {!embedded && (
        <div className="ops-heading">
          <SectionHeading
            title="Платежи"
            description="История операций · МСК"
            onBack={() => navigate(resolveAdminBackTarget(location.state, '/admin'))}
          />
          <button
            type="button"
            className="ops-refresh"
            aria-label="Обновить платежи"
            disabled={listing.isFetching || invalid || incomplete}
            onClick={() => listing.refetch()}
          >
            <ArrowClockwise24Regular />
            <span>Обновить</span>
          </button>
        </div>
      )}
      <WeekSummary data={result} />
      <div className="ops-filters">
        <label className="ops-search">
          <Search24Regular />
          <input
            type="search"
            aria-label="Поиск платежей"
            value={search}
            maxLength={100}
            placeholder="Заказ, ID, @имя или почта"
            onChange={(e) => setSearch(e.target.value.replace(/^@/, ''))}
          />
        </label>
        <select
          aria-label="Период"
          value={period}
          onChange={(e) => change({ period: e.target.value, date_from: '', date_to: '' })}
        >
          <option value="24h">За 24 часа</option>
          <option value="week">За 7 дней</option>
          <option value="30d">За 30 дней</option>
          <option value="all">Всё время</option>
          <option value="custom">Выбрать даты</option>
        </select>
        <select
          aria-label="Способ оплаты"
          value={method}
          onChange={(e) => change({ method: e.target.value })}
        >
          <option value="">Все способы</option>
          {Array.from(new Set([...(result?.methods || []), method]))
            .filter(Boolean)
            .sort((a, b) => methodOrder(a) - methodOrder(b))
            .map((m) => (
              <option value={m} key={m}>
                {methodName(m)}
              </option>
            ))}
        </select>
        {period === 'custom' && (
          <div className="ops-dates">
            <label>
              С
              <input
                type="date"
                value={from}
                max={to}
                onChange={(e) => change({ date_from: e.target.value })}
              />
            </label>
            <label>
              По
              <input
                type="date"
                value={to}
                min={from}
                onChange={(e) => change({ date_to: e.target.value })}
              />
            </label>
          </div>
        )}
        <div className="finance-filter-row">
          <div className="ops-segment finance-status" role="group" aria-label="Статус платежа">
            {Object.entries(states).map(([key, title]) => (
              <button
                type="button"
                key={key}
                aria-pressed={status === key}
                onClick={() => change({ status: key, sales_only: '' })}
              >
                {title}
              </button>
            ))}
          </div>
          {(status !== 'all' || method || period !== 'week' || text) && (
            <button
              className="ops-reset"
              type="button"
              onClick={() => {
                setSearch('');
                setParams(embedded ? { section: 'payments' } : {}, {
                  replace: true,
                  state: location.state,
                });
              }}
            >
              Сбросить
            </button>
          )}
        </div>
        {status === 'successful' && (
          <label className="col-span-full flex items-center gap-2 text-sm text-dark-300">
            <input
              type="checkbox"
              checked={salesOnly}
              onChange={(e) => change({ sales_only: e.target.checked ? '1' : '' })}
            />
            Только продажи без пополнений, демо и нулевых сумм
          </label>
        )}
      </div>
      {incomplete ? (
        <p role="status">Выберите начало или конец периода.</p>
      ) : invalid ? (
        <p role="alert">Конец периода раньше начала.</p>
      ) : listing.isError ? (
        <p role="alert">Не удалось загрузить платежи. Обновите список.</p>
      ) : !result || listing.isPlaceholderData ? (
        <p role="status">Загружаем платежи…</p>
      ) : (
        <>
          <div className="ops-results flex flex-wrap items-baseline gap-x-4 gap-y-1" role="status">
            <span>Операций · {result.total}</span>
            {!!totals?.sales && (
              <>
                <span>Продаж · {totals.sales}</span>
                <span>Покупателей · {totals.buyers}</span>
                <strong className="text-dark-100">{paymentCurrencies(totals)}</strong>
              </>
            )}
            {!!totals?.refunds && (
              <span>Возвратов · {totals.refunds}. В строках указана исходная сумма заказа.</span>
            )}
          </div>
          <div className="ops-ledger" key={query.toString()}>
            {result.items.map((row) => {
              const stamp = adminDateParts(row.paid_at_iso || row.paid_at);
              const buyer = row.username
                ? '@' + row.username
                : row.first_name || String(row.telegram_id);
              const fulfillment = fulfillmentLabel(row);
              return (
                <article className="ops-payment" key={row.id}>
                  <div>
                    {canViewUsers && row.telegram_id ? (
                      <Link to={'/admin/users/' + row.telegram_id} {...backTo(location)}>
                        {buyer}
                      </Link>
                    ) : (
                      buyer
                    )}
                    <details className="finance-order">
                      <summary>
                        #{row.id} · {stamp ? stamp.date + ' в ' + stamp.time : 'Без даты'}
                      </summary>
                      <small className="[overflow-wrap:anywhere]">Заказ · {row.order_id}</small>
                      {row.fulfillment_status === 'failed' && (
                        <small>
                          Платёж прошёл, выдача не завершена. Проверьте подписку в профиле.
                        </small>
                      )}
                      {['paid', 'succeeded'].includes(row.status) &&
                        row.fulfillment_status === 'manual_review' && (
                          <small>
                            Оплата прошла. Выдача услуги подтверждена не полностью. Сверьте подписку
                            в профиле.
                          </small>
                        )}
                    </details>
                  </div>
                  <span className="ops-product">
                    {row.tariff_name || 'Покупка'}
                    {fulfillment && (
                      <small data-state={row.fulfillment_status}>{fulfillment}</small>
                    )}
                  </span>
                  <MethodMark method={row.payment_type} />
                  <div className="ops-amount">
                    <strong>{paymentAmount(row)}</strong>
                    <small data-state={row.status}>{labels[row.status] || row.status}</small>
                  </div>
                </article>
              );
            })}
            {!result.items.length && <p className="ops-empty">По этим условиям платежей нет.</p>}
          </div>
          {(currentPage > 1 || result.pages > 1) && (
            <div className="ops-pager">
              <button
                disabled={currentPage <= 1}
                onClick={() => change({ page: String(currentPage - 1) })}
              >
                Назад
              </button>
              <span>
                {currentPage} / {result.pages || 1}
              </span>
              <button
                disabled={currentPage >= result.pages}
                onClick={() => change({ page: String(currentPage + 1) })}
              >
                Далее
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
