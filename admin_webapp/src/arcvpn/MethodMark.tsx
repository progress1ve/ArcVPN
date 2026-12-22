import card from './method-card.webp';
import cardStill from './method-card-still.webp';
import sbp from './method-sbp.webp';
import sbpStill from './method-sbp-still.webp';
import orbit from './method-orbit.webp';
import orbitStill from './method-orbit-still.webp';
import fold from './method-fold.webp';
import foldStill from './method-fold-still.webp';
import { Payment24Regular, Wallet24Regular, Star24Regular } from '@fluentui/react-icons';

const methods: Record<string, [string, string?, string?]> = {
  yookassa_qr: ['СБП', sbp, sbpStill], sbp: ['СБП', sbp, sbpStill],
  heleket: ['Crypto', orbit, orbitStill], crypto: ['Криптовалюта', orbit, orbitStill],
  cryptobot: ['CryptoBot', fold, foldStill], stars: ['Telegram Stars'],
  yookassa_card: ['Карта', card, cardStill], cards: ['Карта', card, cardStill],
  bank_card: ['Карта', card, cardStill], card: ['Карта', card, cardStill],
  yookassa_recurring: ['Автопродление'], yookassa: ['ЮKassa'],
  balance: ['Баланс'], trial: ['Триал'], demo: ['Демо'],
};
export const methodName = (key: string) => methods[key]?.[0] || key || 'Не указан';

export function MethodMark({ method, iconOnly }: { method: string; iconOnly?: boolean }) {
  const [, animation, still] = methods[method] || [];
  const Icon = method === 'stars' ? Star24Regular : method === 'balance' ? Wallet24Regular : Payment24Regular;
  return <span className="ops-method">
    {animation && still ? <picture>
      <source media="(prefers-reduced-motion: reduce)" srcSet={still} />
      <img alt="" src={animation} width={34} height={34} loading="lazy" />
    </picture> : <Icon aria-hidden />}
    {!iconOnly && methodName(method)}
  </span>;
}
