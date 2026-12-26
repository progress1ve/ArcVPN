import { type FormEvent, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AdminBackButton } from '@/components/admin';
import { useNotify } from '@/platform/hooks/useNotify';
import { copyToClipboard } from '@/utils/clipboard';
import { usePermissionStore } from '@/store/permissions';
import { Link } from 'react-router';
import { useReferralNetworkStore } from '@/store/referralNetwork';
import { useQueueFilters } from './useQueueFilters';
import { adminDate, adminUtcDate } from './profileFormat';
import {
  createMarketingCampaign,
  createMarketingPromocode,
  getMarketing,
  resetReferralNetwork,
  updateMarketingCampaign,
  updateMarketingPromocode,
} from './api';

const pageSize = 20;

type CampaignItem = {
  id: number;
  name: string;
  code: string;
  link?: string | null;
  is_active: boolean;
  arrivals?: number;
  paying_users?: number;
  paid_orders?: number;
  repeat_paid_orders?: number;
  conversion_percent?: number;
  trial_duration_days?: number;
  entry_bonus_days?: number;
  payment_bonus_days?: number;
};

type PromocodeItem = {
  id: number;
  code: string;
  discount_type: 'fixed' | 'percent';
  discount_percent?: number;
  discount_rub?: number;
  used_count?: number;
  max_uses: number;
  expires_at: string;
  expires_at_utc?: string | null;
  expired?: boolean | null;
  is_active: boolean;
};

const promoLabels = {
  active: 'Активен',
  disabled: 'Выключен',
  exhausted: 'Лимит исчерпан',
  expired: 'Срок истёк',
  invalid: 'Проверьте срок',
};

function promoState(item: PromocodeItem) {
  const until = adminUtcDate(item.expires_at_utc ?? item.expires_at);
  if (!until) return 'invalid';
  if (item.expired || until.getTime() <= Date.now()) return 'expired';
  if ((item.used_count || 0) >= item.max_uses) return 'exhausted';
  return item.is_active ? 'active' : 'disabled';
}

async function copy(value: string, notify: ReturnType<typeof useNotify>) {
  try {
    await copyToClipboard(value);
    notify.success('Скопировано');
  } catch {
    notify.error('Не удалось скопировать');
  }
}

export default function ArcMarketing() {
  const queryClient = useQueryClient();
  const notify = useNotify();
  const { option, input, setInput, update, search, cursor, setCursor, backTo } = useQueueFilters();
  const tab = option('tab', ['promocodes']) ? 'promocodes' : 'links';
  const canEdit = usePermissionStore(s => s.hasPermission(tab === 'links' ? 'campaigns:manage' : 'promocodes:manage'));
  const status = option('status', tab === 'links' ? ['active', 'disabled'] : Object.keys(promoLabels));
  const sort = option('sort', tab === 'links' ? ['arrivals', 'paying_users', 'conversion_percent'] : ['used_count', 'expires_at']);
  const [showForm, setShowForm] = useState(false);
  const [campaign, setCampaign] = useState({
    name: '',
    code: '',
    entry_bonus_days: '0',
    payment_bonus_days: '0',
  });
  const [promocode, setPromocode] = useState({
    code: '',
    discount_type: 'fixed',
    discount_value: '',
    max_uses: '100',
    duration_days: '30',
  });
  const query = useQuery({
    queryKey: ['arc-marketing', tab],
    queryFn: ({ signal }) => getMarketing(tab, signal),
    refetchInterval: tab === 'promocodes' ? 60000 : false,
  });

  const refresh = () => {
    if (tab === 'links') {
      resetReferralNetwork();
      queryClient.invalidateQueries({ queryKey: ['referral-network'] });
    }
    return queryClient.invalidateQueries({ queryKey: ['arc-marketing'] });
  };
  const changeStatus = useMutation({
    mutationFn: ({ id, active }: { id: number; active: boolean }) =>
      (tab === 'links' ? updateMarketingCampaign : updateMarketingPromocode)(id, { is_active: active }),
    onSuccess: async () => {
      await refresh();
      notify.success('Статус изменён');
    },
    onError: () => notify.error('Не удалось изменить статус. Проверьте права и повторите попытку.'),
  });
  const createCampaign = useMutation({
    mutationFn: () => createMarketingCampaign({ ...campaign, entry_bonus_days: Number(campaign.entry_bonus_days), payment_bonus_days: Number(campaign.payment_bonus_days) }),
    onSuccess: () => {
      notify.success('Рекламная ссылка создана');
      setShowForm(false);
      setCampaign({ name: '', code: '', entry_bonus_days: '0', payment_bonus_days: '0' });
      update({ search: '', status: '', sort: '' });
      return refresh();
    },
    onError: () => notify.error('Не удалось создать ссылку. Проверьте код и название.'),
  });
  const createPromocode = useMutation({
    mutationFn: () => createMarketingPromocode({ ...promocode, discount_value: Number(promocode.discount_value), max_uses: Number(promocode.max_uses), duration_days: Number(promocode.duration_days) }),
    onSuccess: () => {
      notify.success('Промокод создан');
      setShowForm(false);
      setPromocode({
        code: '',
        discount_type: 'fixed',
        discount_value: '',
        max_uses: '100',
        duration_days: '30',
      });
      update({ search: '', status: '', sort: '' });
      return refresh();
    },
    onError: () => notify.error('Не удалось создать промокод. Проверьте поля и уникальность кода.'),
  });
  const busy = changeStatus.isPending || createCampaign.isPending || createPromocode.isPending;
  const needle = search.toLocaleLowerCase().trim();
  const campaigns = useMemo(() => {
    const items = (query.data?.campaigns || []) as CampaignItem[];
    const matches = items.filter(item => (!status || !!item.is_active === (status === 'active')) &&
      [item.name, item.code, item.link].some(text => text?.toLocaleLowerCase().includes(needle)));
    if (sort === 'arrivals' || sort === 'paying_users' || sort === 'conversion_percent') {
      matches.sort((a, b) => (b[sort] || 0) - (a[sort] || 0));
    }
    return matches;
  }, [query.data, status, sort, needle]);
  const promocodes = useMemo(() => {
    const items = (query.data?.promocodes || []) as PromocodeItem[];
    const matches = items.filter(item => (!status || promoState(item) === status) &&
      item.code.toLocaleLowerCase().includes(needle));
    if (sort === 'used_count') matches.sort((a, b) => (b.used_count || 0) - (a.used_count || 0));
    if (sort === 'expires_at') {
      const time = (item: PromocodeItem) => adminUtcDate(item.expires_at_utc ?? item.expires_at)?.getTime() ?? Infinity;
      matches.sort((a, b) => time(a) - time(b));
    }
    return matches;
  }, [query.data, query.dataUpdatedAt, status, sort, needle]);
  const total = tab === 'links' ? campaigns.length : promocodes.length;
  const start = Math.min(cursor, Math.max(0, Math.floor((total - 1) / pageSize) * pageSize));
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!canEdit || busy) return;
    tab === 'links' ? createCampaign.mutate() : createPromocode.mutate();
  };

  return (
    <div className="ops-marketing">
      <header className="mb-6 flex flex-wrap items-center gap-3">
        <AdminBackButton />
        <div className="min-w-0 flex-1 basis-52">
          <h1 className="text-2xl font-bold text-dark-50">Маркетинг</h1>
          <p className="mt-1 text-sm text-dark-400">
            {tab === 'links' ? 'Регистрации и покупки новых пользователей по рекламным ссылкам' : 'Скидки, сроки и лимиты использования'}
          </p>
        </div>
        {canEdit && <button className="ops-primary ops-find" disabled={busy} onClick={() => setShowForm((value) => !value)}>
          {showForm ? 'Закрыть' : tab === 'links' ? 'Создать ссылку' : 'Создать промокод'}
        </button>}
      </header>

      <div className="ops-segment mb-5">
        {(
          [
            ['links', 'Рекламные ссылки'],
            ['promocodes', 'Промокоды'],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            disabled={busy}
            onClick={() => {
              if (value === tab) return;
              update({ tab: value, status: '', sort: '', search: '' });
              setShowForm(false);
            }}
            aria-pressed={tab === value}
          >
            {label}
          </button>
        ))}
      </div>

      {showForm && canEdit && (
        <form
          onSubmit={submit}
          className="mb-5 rounded-2xl border border-dark-700 bg-dark-900/80 p-4 sm:p-5"
        >
          {tab === 'links' ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="text-sm text-dark-300">
                Название
                <input
                  required
                  maxLength={100}
                  className="input mt-2"
                  value={campaign.name}
                  onChange={(e) => setCampaign({ ...campaign, name: e.target.value })}
                  placeholder="Telegram · сентябрь"
                />
              </label>
              <label className="text-sm text-dark-300">
                Код ссылки
                <input
                  pattern="[A-Za-z0-9_\-]{4,40}"
                  maxLength={40}
                  title="От 4 до 40 латинских букв, цифр, дефисов или подчёркиваний"
                  className="input mt-2"
                  value={campaign.code}
                  onChange={(e) => setCampaign({ ...campaign, code: e.target.value })}
                  placeholder="telegram_sep (можно оставить пустым)"
                />
              </label>
              <label className="text-sm text-dark-300">
                Дней за регистрацию
                <input
                  min={0}
                  max={365}
                  type="number"
                  className="input mt-2"
                  value={campaign.entry_bonus_days}
                  onChange={(e) =>
                    setCampaign({ ...campaign, entry_bonus_days: e.target.value })
                  }
                />
              </label>
              <label className="text-sm text-dark-300">
                Дней после первой оплаты
                <input
                  min={0}
                  max={365}
                  type="number"
                  className="input mt-2"
                  value={campaign.payment_bonus_days}
                  onChange={(e) =>
                    setCampaign({ ...campaign, payment_bonus_days: e.target.value })
                  }
                />
              </label>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <label className="text-sm text-dark-300">
                Код
                <input
                  required
                  pattern="[A-Za-z0-9_\-]{3,32}"
                  maxLength={32}
                  title="От 3 до 32 латинских букв, цифр, дефисов или подчёркиваний"
                  className="input mt-2 uppercase"
                  value={promocode.code}
                  onChange={(e) =>
                    setPromocode({ ...promocode, code: e.target.value.toUpperCase() })
                  }
                  placeholder="START20"
                />
              </label>
              <label className="text-sm text-dark-300">
                Тип скидки
                <select
                  className="input mt-2"
                  value={promocode.discount_type}
                  onChange={(e) => setPromocode({ ...promocode, discount_type: e.target.value })}
                >
                  <option value="fixed">Рубли</option>
                  <option value="percent">Проценты</option>
                </select>
              </label>
              <label className="text-sm text-dark-300">
                Размер скидки
                <input
                  required
                  min={1}
                  max={promocode.discount_type === 'percent' ? 100 : 1000000}
                  type="number"
                  className="input mt-2"
                  value={promocode.discount_value}
                  onChange={(e) =>
                    setPromocode({ ...promocode, discount_value: e.target.value })
                  }
                />
              </label>
              <label className="text-sm text-dark-300">
                Лимит использований
                <input
                  required
                  min={1}
                  max={999999999999999}
                  type="number"
                  className="input mt-2"
                  value={promocode.max_uses}
                  onChange={(e) => setPromocode({ ...promocode, max_uses: e.target.value })}
                />
              </label>
              <label className="text-sm text-dark-300">
                Срок, дней
                <input
                  required
                  min={1}
                  max={3650}
                  type="number"
                  className="input mt-2"
                  value={promocode.duration_days}
                  onChange={(e) =>
                    setPromocode({ ...promocode, duration_days: e.target.value })
                  }
                />
              </label>
            </div>
          )}
          <div className="mt-5 flex justify-end">
            <button
              disabled={busy || (tab === 'links' && !campaign.name.trim())}
              className="ops-primary disabled:opacity-50"
            >
              {busy ? 'Сохраняем…' : 'Создать'}
            </button>
          </div>
        </form>
      )}

      <div className="ops-feedback-filters mb-4 flex flex-wrap gap-2">
        <input type="search" aria-label="Поиск в маркетинге" className="input min-w-0 flex-1"
          placeholder={tab === 'links' ? 'Название, код или ссылка' : 'Код промокода'}
          maxLength={100} value={input} onChange={(e) => setInput(e.target.value)} />
        <select className="input w-auto" aria-label="Статус" value={status} onChange={e => update({ status: e.target.value })}>
          <option value="">Все статусы</option>
          <option value="active">Активные</option>
          <option value="disabled">Выключенные</option>
          {tab === 'promocodes' && <>
            <option value="expired">Срок истёк</option>
            <option value="exhausted">Лимит исчерпан</option>
            <option value="invalid">Проверить срок</option>
          </>}
        </select>
        <select className="input w-auto" aria-label="Сортировка" value={sort} onChange={e => update({ sort: e.target.value })}>
          <option value="">Сначала новые</option>
          {tab === 'links' ? <>
            <option value="arrivals">Больше регистраций</option>
            <option value="paying_users">Больше покупателей</option>
            <option value="conversion_percent">Выше конверсия</option>
          </> : <>
            <option value="used_count">Чаще используют</option>
            <option value="expires_at">Скоро истекают</option>
          </>}
        </select>
      </div>
      {query.isLoading && <div role="status" className="py-16 text-center text-dark-400">Загрузка…</div>}
      {query.isError && (
        <div role="alert" className="rounded-xl border border-error-500/30 bg-error-500/10 p-5 text-error-300">
          Не удалось загрузить маркетинг.{' '}
          <button className="underline" onClick={() => query.refetch()}>
            Повторить
          </button>
        </div>
      )}

      {query.data && !query.isError && !total && (
        <div className="rounded-xl bg-dark-900 p-6 text-center text-sm text-dark-400">
          {needle || status ? <>По этим фильтрам ничего не найдено.{' '}
            <button className="text-accent-300" onClick={() => update({ status: '', search: '' })}>Сбросить</button>
          </> : tab === 'links' ? 'Рекламных ссылок пока нет' : 'Промокодов пока нет'}
        </div>
      )}
      {!query.isLoading && !query.isError && tab === 'links' && (
        <div className="space-y-3">
          {campaigns.slice(start, start + pageSize).map((item) => (
            <article key={item.id} className="rounded-xl border border-dark-700 bg-dark-900/70 p-4">
              <div className="flex flex-wrap items-start gap-3">
                <div className="min-w-0 flex-1 basis-52">
                  <div className="flex items-center gap-2">
                    <h2 className="truncate font-semibold text-dark-100">{item.name}</h2>
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs ${item.is_active ? 'bg-success-500/15 text-success-400' : 'bg-dark-700 text-dark-400'}`}
                    >
                      {item.is_active ? 'Активна' : 'Выключена'}
                    </span>
                  </div>
                  <p className="mt-1 break-all font-mono text-xs text-dark-400">
                    {item.link || `ad_${item.code}`}
                  </p>
                </div>
                <button
                  className="ops-refresh"
                  onClick={() => copy(item.link || `ad_${item.code}`, notify)}
                >
                  {item.link ? 'Копировать ссылку' : 'Копировать код'}
                </button>
                {canEdit && <button
                  className="ops-refresh"
                  disabled={busy}
                  onClick={() => changeStatus.mutate({ id: item.id, active: !item.is_active })}
                >
                  {item.is_active ? 'Выключить' : 'Включить'}
                </button>}
              </div>
              <div className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
                <Metric label="Регистрации" value={item.arrivals ?? '—'} />
                <Metric label="Покупатели" value={item.paying_users ?? '—'} />
                <Metric label="Конверсия" value={item.arrivals && item.conversion_percent != null
                  ? item.conversion_percent.toLocaleString('ru-RU') + '%' : '—'} />
                <Metric label="Покупки" value={item.paid_orders ?? '—'} />
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs leading-5 text-dark-400">
                {item.repeat_paid_orders != null && <span>Повторных покупок · {item.repeat_paid_orders}</span>}
                <span>{item.trial_duration_days ? `Триал · ${item.trial_duration_days} дн.` : `За регистрацию · ${item.entry_bonus_days || 0} дн.`}</span>
                <span>За первую оплату · {item.payment_bonus_days || 0} дн.</span>
                {!!item.arrivals && <Link className="text-accent-300" to="/admin/referral-network" state={{ backTo }}
                  onClick={() => {
                    const graph = useReferralNetworkStore.getState();
                    graph.clearScope();
                    graph.addScope({ type: 'campaign', id: item.id, label: item.name });
                  }}>Реферальная сеть →</Link>}
              </div>
            </article>
          ))}
        </div>
      )}

      {!query.isLoading && !query.isError && tab === 'promocodes' && (
        <div className="space-y-3">
          {promocodes.slice(start, start + pageSize).map((item) => {
            const state = promoState(item);
            return (
            <article
              key={item.id}
              className="grid min-w-0 items-center gap-3 rounded-xl border border-dark-700 bg-dark-900/70 p-4 md:grid-cols-[minmax(0,1fr)_auto]"
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <h2 className="break-all font-semibold text-dark-100">{item.code}</h2>
                  <span className={`text-xs ${state === 'active' ? 'text-success-400' : 'text-dark-400'}`}>
                    {promoLabels[state]}
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-dark-300">
                  <span>Скидка {item.discount_type === 'percent' ? `${item.discount_percent}%` : `${item.discount_rub} ₽`}</span>
                  <span>Использовано {item.used_count || 0} из {item.max_uses}</span>
                  {state !== 'invalid' && <span className="text-dark-400">До {adminDate(item.expires_at_utc ?? item.expires_at)} МСК</span>}
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <button className="ops-refresh" onClick={() => copy(item.code, notify)}>Копировать</button>
                {canEdit && (state === 'active' || state === 'disabled') && <button
                  className="ops-refresh"
                  disabled={busy}
                  onClick={() => changeStatus.mutate({ id: item.id, active: !item.is_active })}
                >
                  {item.is_active ? 'Выключить' : 'Включить'}
                </button>}
              </div>
            </article>
          );})}
        </div>
      )}
      {total > pageSize && !query.isError && <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-sm text-dark-400">
        <span>{start + 1}–{Math.min(total, start + pageSize)} из {total}</span>
        <div className="flex gap-2">
          <button className="ops-refresh" disabled={!start} onClick={() => setCursor(Math.max(0, start - pageSize))}>Назад</button>
          <button className="ops-refresh" disabled={start + pageSize >= total} onClick={() => setCursor(start + pageSize)}>Далее</button>
        </div>
      </div>}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-lg bg-dark-800/70 px-3 py-2">
      <div className="text-xs text-dark-500">{label}</div>
      <div className="mt-1 font-semibold text-dark-100">{value}</div>
    </div>
  );
}
