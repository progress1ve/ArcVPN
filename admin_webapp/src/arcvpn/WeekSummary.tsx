import { Link } from 'react-router';
import { adminDateParts, rubles } from './profileFormat';

type Totals = { previous: number; orders: number; buyers: number; rub: number; usd?: number; stars: number; latest: string };
type Day = { day: string; orders: number; rub: number };
export type WeekData = { weekly?: Totals[]; daily?: Day[] };

export function WeekSummary({ data, compact = false }: { data?: WeekData; compact?: boolean }) {
  const current = data?.weekly?.find((r) => !r.previous);
  const previous = data?.weekly?.find((r) => r.previous);
  const total = current?.rub ?? 0;
  const latest = adminDateParts(current?.latest);
  if (!data?.weekly) return null;
  const days = Array.from({ length: 7 }, (_, index) => {
    const date = new Date(Date.now() - (6 - index) * 86400000 + 10800000);
    const day = date.toISOString().slice(0, 10);
    const row = data.daily?.find((item) => item.day === day);
    return { day, count: row?.orders || 0, rub: row?.rub || 0,
      label: date.toLocaleDateString('ru-RU', { weekday: 'short', timeZone: 'UTC' }) };
  });
  const max = Math.max(1, ...days.map((day) => day.count));
  const content = <>
    <div className="ops-revenue">
      <span>Оплаты за 7 дней · МСК</span>
      <strong key={total}>{rubles(total)}{current?.usd ? ' + ' + current.usd + ' USD' : ''}{current?.stars ? ' + ' + current.stars + ' Stars' : ''}</strong>
      <small>Предыдущие 7 дней · {rubles(previous?.rub ?? 0)}{previous?.usd ? ' + ' + previous.usd + ' USD' : ''}{previous?.stars ? ' + ' + previous.stars + ' Stars' : ''}</small>
    </div>
    <div className="ops-orders">
      <span>Успешные оплаты</span>
      <strong>{current?.orders ?? 0}</strong>
      <small>{latest ? `Последняя · ${latest.date} в ${latest.time}` : 'Пока нет оплат'}</small>
    </div>
    <div className="ops-bars" aria-label="Количество оплат по дням">
      {days.map((day) => <div key={day.day} title={`${day.day} · ${rubles(day.rub)}`}>
        <span>{day.count}</span>
        <i style={{ height: 3 + 40 * day.count / max }} data-empty={!day.count} />
        <small>{day.label}</small>
      </div>)}
    </div>
  </>;
  return compact
    ? <Link to="/admin/payments?period=week&status=successful" className="ops-week">{content}</Link>
    : <section className="ops-week" aria-label="Обзор оплат за неделю">{content}</section>;
}
