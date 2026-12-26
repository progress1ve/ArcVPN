import { Link, useLocation } from 'react-router';
import { backTo } from '@/components/admin/AdminBackButton';
import { adminDateParts, rubles } from './profileFormat';

type Totals = {
  previous: number;
  orders: number;
  buyers: number;
  rub: number;
  usd?: number;
  stars: number;
  latest: string;
};
type Day = { day: string; orders: number; rub: number };
export type WeekData = { weekly?: Totals[]; daily?: Day[] };

type Amounts = { rub: number; usd?: number; stars?: number };
function currencyParts(values?: Amounts) {
  const parts = [];
  if (values?.rub) parts.push(rubles(values.rub));
  if (values?.usd)
    parts.push(values.usd.toLocaleString('ru-RU', { minimumFractionDigits: 2 }) + ' USD');
  if (values?.stars) parts.push(values.stars.toLocaleString('ru-RU') + ' Stars');
  return parts.length ? parts : [rubles(0)];
}

export function paymentCurrencies(values?: Amounts) {
  return currencyParts(values).join(' + ');
}

export function WeekSummary({ data, compact = false }: { data?: WeekData; compact?: boolean }) {
  const location = useLocation();
  const current = data?.weekly?.find((r) => !r.previous);
  const previous = data?.weekly?.find((r) => r.previous);
  const [mainCurrency, ...otherCurrencies] = currencyParts(current);
  const latest = adminDateParts(current?.latest);
  if (!data?.weekly) return null;
  const days = Array.from({ length: 7 }, (_, index) => {
    const date = new Date(Date.now() - (6 - index) * 86400000 + 10800000);
    const day = date.toISOString().slice(0, 10);
    const row = data.daily?.find((item) => item.day === day);
    return {
      day,
      count: row?.orders || 0,
      label: date.toLocaleDateString('ru-RU', { weekday: 'short', timeZone: 'UTC' }),
    };
  });
  const max = Math.max(1, ...days.map((day) => day.count));
  const content = (
    <>
      <div className="ops-revenue">
        <span>Продажи за 7 дней</span>
        <strong key={mainCurrency} className="[overflow-wrap:anywhere]">
          {mainCurrency}
          {otherCurrencies.length > 0 && (
            <span className="block font-medium tracking-normal">{otherCurrencies.join(' · ')}</span>
          )}
        </strong>
        <small>Неделей ранее · {paymentCurrencies(previous)}</small>
      </div>
      <div className="ops-orders">
        <span>Успешные оплаты</span>
        <strong>
          {current?.orders ?? 0}
          <span className="block font-medium tracking-normal">
            Покупателей · {current?.buyers ?? 0}
          </span>
        </strong>
        <small>{latest ? `Последняя · ${latest.date} в ${latest.time}` : 'Пока нет оплат'}</small>
      </div>
      <div className="ops-bars" aria-label="Количество оплат по дням, МСК">
        {days.map((day) => (
          <div key={day.day} title={`${day.day} · оплат: ${day.count}`}>
            <span>{day.count}</span>
            <i style={{ height: 3 + (40 * day.count) / max }} data-empty={!day.count} />
            <small>{day.label}</small>
          </div>
        ))}
      </div>
    </>
  );
  return compact ? (
    <Link
      to="/admin/payments?period=week&status=successful&sales_only=1"
      {...backTo(location)}
      className="ops-week"
    >
      {content}
    </Link>
  ) : (
    <section className="ops-week" aria-label="Обзор оплат за неделю">
      {content}
    </section>
  );
}
