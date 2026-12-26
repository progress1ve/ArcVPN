import { type FormEvent, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { adminProfitApi, type ProfitExpense } from '@/api/adminProfit';
import { resolveAdminBackTarget } from '@/components/admin/AdminBackButton';
import { SectionHeading } from '@/components/admin/SectionHeading';
import { StatCard } from '@/components/stats';
import { rubles } from '@/arcvpn/profileFormat';
import { usePermissionStore } from '@/store/permissions';
import './adminFinance.css';

const categories: Record<string, string> = {
  hosting: 'Хостинг',
  cdn: 'CDN',
  advertising: 'Реклама',
  other: 'Прочее',
};

const today = () => new Date(Date.now() + 3 * 3600000).toISOString().slice(0, 10);
const monthLabel = (month: string) =>
  new Date(month + '-01T12:00Z').toLocaleDateString('ru-RU', {
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  });

export default function AdminProfit() {
  const navigate = useNavigate();
  const location = useLocation();
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const selected = params.get('month') || '';
  const month = /^\d{4}-(0[1-9]|1[0-2])$/.test(selected) ? selected : today().slice(0, 7);
  const scope = params.get('scope') === 'all' ? 'all' : 'month';
  const page = Math.max(1, Math.floor(Number(params.get('page')) || 1));
  const canEdit = usePermissionStore((s) => s.hasPermission('expenses:manage'));
  const [confirm, setConfirm] = useState<ProfitExpense | null>(null);
  const [message, setMessage] = useState('');
  function change(values: Record<string, string>) {
    setConfirm(null);
    setMessage('');
    setParams({ month, scope, ...values }, { replace: true, state: location.state });
  }
  const report = useQuery({
    queryKey: ['admin-profit', month, scope, page],
    queryFn: () => adminProfitApi.get(month, page, scope),
  });
  const refresh = () => client.invalidateQueries({ queryKey: ['admin-profit'] });
  const removeExpense = useMutation({
    mutationFn: adminProfitApi.remove,
    onSuccess: async () => {
      setConfirm(null);
      setMessage('Расход удалён');
      await refresh();
    },
  });
  const data = report.data;
  const chartMax = Math.max(
    1,
    ...(data?.monthly ?? []).flatMap((m) => [m.recognized_revenue_rub, m.expenses_rub]),
  );
  const [focus, setFocus] = useState('');
  const point =
    data?.monthly.find((m) => m.month === focus) ?? data?.monthly[data.monthly.length - 1];
  return (
    <div className="finance-page animate-fade-in space-y-5 pb-12">
      <div className="ops-heading flex-wrap">
        <SectionHeading
          title="Прибыль"
          description="Доход от подписок и расходы · МСК"
          onBack={() => navigate(resolveAdminBackTarget(location.state, '/admin'))}
        />
        <input
          aria-label="Месяц отчёта"
          type="month"
          value={month}
          onChange={(e) => {
            if (e.target.value) {
              setFocus('');
              change({ month: e.target.value });
            }
          }}
          className="max-w-full rounded-xl bg-dark-800 px-3 py-2 text-sm"
        />
      </div>
      {message && (
        <p className="text-sm text-success-400" role="status">
          {message}
        </p>
      )}
      {report.isError && (
        <div role="alert" className="card flex flex-wrap items-center justify-between gap-3">
          Не удалось загрузить отчёт.{' '}
          <button className="ops-return" onClick={() => report.refetch()}>
            Повторить
          </button>
        </div>
      )}
      {report.isLoading && <p role="status">Загружаем отчёт…</p>}
      {data && (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <StatCard
              label="Выручка за месяц"
              value={rubles(data.summary.month_revenue_rub)}
              tone="success"
            />
            <StatCard
              label="Расходы"
              value={rubles(data.summary.month_expenses_rub)}
              tone="warning"
            />
            <StatCard
              label="Прибыль по учтённым расходам"
              value={rubles(data.summary.month_net_rub)}
              tone={data.summary.month_net_rub >= 0 ? 'accent' : 'error'}
            />
          </div>
          <section className="card space-y-3">
            <h2 className="text-lg font-semibold">Доход и расходы за 12 месяцев</h2>
            <p className="text-sm text-dark-400">
              Рублёвые оплаты за подписки распределяются по месяцам срока действия. Пополнения и
              дополнительные услуги исключены.
            </p>
            <div className="finance-bars" role="group" aria-label="Динамика прибыли">
              {data.monthly.map((item) => (
                <button
                  key={item.month}
                  type="button"
                  aria-pressed={point?.month === item.month}
                  onClick={() => setFocus(item.month)}
                  aria-label={monthLabel(item.month) + ', прибыль ' + rubles(item.net_profit_rub)}
                >
                  <span aria-hidden="true">
                    <i
                      className="bg-success-500"
                      style={{ height: (item.recognized_revenue_rub / chartMax) * 100 + '%' }}
                    />
                    <i
                      className="bg-warning-500"
                      style={{ height: (item.expenses_rub / chartMax) * 100 + '%' }}
                    />
                  </span>
                  {item.month.slice(5)}
                </button>
              ))}
            </div>
            {point && (
              <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm" role="status">
                <strong>{monthLabel(point.month)}</strong>
                <span>
                  <i className="mr-2 inline-block h-2 w-2 rounded-full bg-success-500" />
                  Доход {rubles(point.recognized_revenue_rub)}
                </span>
                <span>
                  <i className="mr-2 inline-block h-2 w-2 rounded-full bg-warning-500" />
                  Расходы {rubles(point.expenses_rub)}
                </span>
                <span>Прибыль {rubles(point.net_profit_rub)}</span>
              </div>
            )}
          </section>
        </>
      )}
      <div
        className={
          'grid gap-4 ' + (canEdit ? 'lg:grid-cols-[minmax(290px,0.8fr)_minmax(0,1.2fr)]' : '')
        }
      >
        {canEdit && (
          <ExpenseForm
            onSaved={async (date) => {
              change({ month: date.slice(0, 7), scope: 'month' });
              setMessage('Расход добавлен');
              await refresh();
            }}
          />
        )}
        {data && (
          <section className="card min-w-0">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-semibold">
                Расходы · {data.total ?? data.expenses.length}
              </h2>
              <div className="ops-segment" role="group" aria-label="Период расходов">
                <button
                  type="button"
                  aria-pressed={scope === 'month'}
                  onClick={() => change({ scope: 'month' })}
                >
                  За месяц
                </button>
                <button
                  type="button"
                  aria-pressed={scope === 'all'}
                  onClick={() => change({ scope: 'all' })}
                >
                  Все
                </button>
              </div>
            </div>
            {data.expenses.length === 0 && <p className="ops-empty">Расходов за этот период нет</p>}
            {data.expenses.map((expense) => (
              <div key={expense.id}>
                <div className="finance-expense">
                  <div>
                    <p className="font-medium">{expense.title}</p>
                    <p className="text-sm text-dark-400">
                      {categories[expense.category] || 'Прочее'} ·{' '}
                      {expense.recurring_monthly ? 'ежемесячно с ' : ''}
                      {expense.incurred_on.split('-').reverse().join('.')}
                    </p>
                  </div>
                  <strong>{rubles(expense.amount_rub)}</strong>
                  {canEdit && !confirm && (
                    <button
                      className="ops-return"
                      aria-label={'Удалить ' + expense.title}
                      disabled={removeExpense.isPending}
                      onClick={() => {
                        removeExpense.reset();
                        setMessage('');
                        setConfirm(expense);
                      }}
                    >
                      Удалить
                    </button>
                  )}
                </div>
                {canEdit && confirm?.id === expense.id && (
                  <div className="space-y-2 py-2 text-sm">
                    <p>
                      Удалить «{expense.title}» на {rubles(expense.amount_rub)}
                      {expense.recurring_monthly ? ' из всех месяцев' : ''}? Отменить удаление
                      нельзя.
                    </p>
                    {removeExpense.isError && (
                      <p role="alert" className="text-error-400">
                        Не удалось удалить расход. Обновите список перед повтором.
                      </p>
                    )}
                    <div className="flex flex-wrap gap-2">
                      <button
                        className="ops-return"
                        disabled={removeExpense.isPending}
                        onClick={() => setConfirm(null)}
                      >
                        Отмена
                      </button>
                      <button
                        className="ops-return"
                        disabled={removeExpense.isPending}
                        onClick={() => removeExpense.mutate(expense.id)}
                      >
                        {removeExpense.isPending ? 'Удаляем…' : 'Подтвердить удаление'}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ))}
            {data.pages > 1 && (
              <div className="ops-pager">
                <button
                  disabled={data.page <= 1}
                  onClick={() => change({ page: String(data.page - 1) })}
                >
                  Назад
                </button>
                <span>
                  {data.page} / {data.pages}
                </span>
                <button
                  disabled={data.page >= data.pages}
                  onClick={() => change({ page: String(data.page + 1) })}
                >
                  Далее
                </button>
              </div>
            )}
          </section>
        )}
      </div>
    </div>
  );
}

function ExpenseForm({ onSaved }: { onSaved: (date: string) => Promise<void> }) {
  const [title, setTitle] = useState('');
  const [amount, setAmount] = useState('');
  const [category, setCategory] = useState('hosting');
  const [incurredOn, setIncurredOn] = useState(today);
  const [recurring, setRecurring] = useState(false);
  const [error, setError] = useState('');
  const create = useMutation({
    mutationFn: adminProfitApi.create,
    onSuccess: async (_, expense) => {
      setTitle('');
      setAmount('');
      setRecurring(false);
      await onSaved(expense.incurred_on);
    },
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (create.isPending) return;
    const value = amount.trim().replace(',', '.');
    const amountRub = Number(value);
    if (!title.trim()) {
      setError('Укажите название расхода.');
      return;
    }
    if (!/^\d+(?:\.\d{1,2})?$/.test(value) || amountRub <= 0 || amountRub > 100_000_000) {
      setError('Укажите сумму от 0,01 до 100 000 000 ₽ с точностью до копеек.');
      return;
    }
    setError('');
    create.mutate({
      title: title.trim(),
      category,
      amount_rub: amountRub,
      incurred_on: incurredOn,
      recurring_monthly: recurring,
      note: null,
    });
  }
  return (
    <form className="card min-w-0 self-start" onSubmit={submit}>
      <fieldset className="min-w-0 space-y-4" disabled={create.isPending}>
        <legend className="text-lg font-semibold">Добавить расход</legend>
        <label className="grid gap-1 text-sm">
          Название
          <input
            required
            maxLength={100}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Например, аренда сервера"
            className="input"
          />
        </label>
        <label className="grid gap-1 text-sm">
          Сумма, ₽
          <input
            required
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            className="input"
          />
        </label>
        <label className="grid gap-1 text-sm">
          Категория
          <select value={category} onChange={(e) => setCategory(e.target.value)} className="input">
            {Object.entries(categories).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-sm">
          Дата
          <input
            required
            type="date"
            value={incurredOn}
            onChange={(e) => setIncurredOn(e.target.value)}
            className="input"
          />
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={recurring}
            onChange={(e) => setRecurring(e.target.checked)}
          />
          Повторять ежемесячно
        </label>
        {(error || create.isError) && (
          <p role="alert" className="text-sm text-error-400">
            {error || 'Сохранение не подтверждено. Проверьте список перед повтором.'}
          </p>
        )}
        <button className="ops-primary w-full" type="submit">
          {create.isPending ? 'Сохраняем…' : 'Добавить расход'}
        </button>
      </fieldset>
    </form>
  );
}
