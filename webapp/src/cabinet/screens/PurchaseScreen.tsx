import { useEffect, useState } from 'react'
import { CheckCircle, Plus, SlidersHorizontal } from '../components/Icons'
import { selectionHaptic } from '../../lib/telegram'
import { useCabinet } from '../hooks/useCabinet'
import { api } from '../lib/api'
import { discountFor, prepareOrder } from '../lib/offers'
import { money, monthLabel, products, terms, quotas } from '../lib/format'
import { Button, Header, Metric, Problem, Row, Segments, Stepper } from '../components/Controls'
import { PaymentMethodSheet } from '../components/PaymentMethodSheet'
import type { Account, Catalog, Plan, Product, Promo, Quote } from '../lib/contracts'

function useWinback(plan?: Plan) {
  const [checked, setChecked] = useState<{ plan: Plan; promo?: Promo }>()
  useEffect(() => {
    if (!plan) return
    let active = true
    api
      .promo(plan.id, 'ARCTRIAL20', plan.device_limit, plan.lte_quota_gb, false, plan.price_rub)
      .then((promo) => {
        if (active) setChecked({ plan, promo: promo.base_amount_rub === plan.price_rub ? promo : undefined })
      })
      .catch(() => {
        if (active) setChecked({ plan })
      })
    return () => {
      active = false
    }
  }, [plan])
  return plan && checked?.plan === plan ? checked : undefined
}

function useQuote(
  custom: boolean,
  months: number,
  devices: number,
  lte: number,
  personal: boolean,
  revision: Account,
) {
  const [attempt, retry] = useState(0)
  const [result, setResult] = useState<{ key: string; revision: Account; quote?: Quote }>()
  const key = [months, devices, lte, personal, attempt].join('/')
  useEffect(() => {
    if (!custom) return
    let stale = false
    const timer = setTimeout(async () => {
      try {
        const quote = await api.quote(months, devices, lte, personal)
        if (
          quote.period_months !== months ||
          quote.device_limit !== devices ||
          quote.lte_quota_gb !== lte ||
          !quote.price_rub
        ) {
          throw new Error('Invalid quote')
        }
        if (!stale) setResult({ key, revision, quote })
      } catch {
        if (!stale) setResult({ key, revision })
      }
    }, 140)
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [custom, key, months, devices, lte, personal, revision])
  const current = result?.key === key && revision === result.revision ? result : null
  return {
    quote: current?.quote,
    failed: Boolean(current && !current.quote),
    retry: () => retry((n) => n + 1),
  }
}

export function PurchaseScreen() {
  const {
    session: { account, catalog, refresh },
    nav,
  } = useCabinet()
  if (!catalog?.tariffs.length || !account)
    return (
      <section>
        <Header>Подписка</Header>
        <Problem retry={refresh}>Не удалось получить условия подписки.</Problem>
      </section>
    )
  return <Purchase account={account} catalog={catalog} custom={nav.page === 'custom-tariff'} />
}

function Purchase({ account, catalog, custom }: { account: Account; catalog: Catalog; custom: boolean }) {
  const { nav, payment, session } = useCabinet()
  const { entry, offer } = nav
  const discount = account.first_purchase_discount_offer
  const reminder = account.trial_pre_expiry_offer
  const early = Boolean(discount?.active && discount.early_schedule)
  const restricted = offer.restricted && !early
  const [product, setProduct] = useState<Product>(nav.startPlan?.product_code ?? entry.product)
  const [period, setPeriod] = useState(nav.startPlan?.period_months ?? entry.months)
  const [devices, setDevices] = useState(entry.devices)
  const [lte, setLte] = useState(quotas.includes(entry.lte) ? entry.lte : 45)
  const [sheet, setSheet] = useState(false)
  const winback = offer.winback && !custom
  const current = custom || restricted ? 'standard' : product
  const months = restricted ? 1 : period
  const plans = catalog.tariffs
    .filter((p) => p.product_code === current && terms.includes(p.period_months) && p.price_rub > 0)
    .sort((a, b) => a.period_months - b.period_months)
  const plan = plans.find((p) => p.period_months === months)
  const { quote, failed, retry } = useQuote(custom, months, devices, lte, early, account)
  const order = plan && (!custom || quote) ? prepareOrder(account, plan, restricted, quote) : null
  const base = order ? order.plan.price_rub * 100 : 0
  const checked = useWinback(winback ? plan : undefined)
  const promo = checked?.promo
  const amount = promo ? Math.round(promo.final_amount_rub * 100) : (order?.binding.expectedAmountCents ?? 0)
  const available =
    !restricted ||
    Boolean(
      plan &&
        ((discount?.active && discount.tariff_id === plan.id) ||
          (reminder?.eligible && reminder.tariff_id === plan.id)),
    )
  const wrongDiscount =
    offer.percent &&
    (!discount?.active || !discount.has_discount || offer.percent !== discount.discount_percent)
  const ineligible =
    (winback && checked && !promo) ||
    (offer.restricted &&
      (!available || wrongDiscount || (!early && offer.percent && !order?.binding.discountOfferCode)))
  const pendingMismatch = Boolean(
    discount?.active && discount.claimed_order_id && !order?.binding.discountOfferCode,
  )
  const catalogMode = () => {
    nav.setOffer({ restricted: false, percent: 0, winback: false })
  }
  function choosePeriod(term: number) {
    selectionHaptic()
    if (restricted || winback) catalogMode()
    setPeriod(term)
  }
  const action = () => (payment.awaiting ? payment.show() : setSheet(true))
  const choices = (Object.keys(products) as Product[]).map((key) => [key, products[key]] as const)
  return (
    <section className={session.access.active ? 'arc-purchase' : 'arc-purchase access-purchase'}>
      <Header>{custom ? 'Свой тариф' : 'Подписка'}</Header>
      {ineligible ? (
        <div className="arc-card offer-blocked" data-testid="trial-pre-expiry-unavailable">
          <h2>Предложение недоступно</h2>
          <p>Условия изменились или срок предложения истёк. Проверьте актуальные цены перед покупкой.</p>
          <Button onClick={catalogMode}>Открыть все тарифы</Button>
        </div>
      ) : (
        <>
          {custom ? (
            <>
              <div className="arc-card builder">
                <h2>Срок подписки</h2>
                <div className="arc-chips terms" role="group" aria-label="Срок подписки">
                  {terms.map((n) => (
                    <button key={n} aria-pressed={months === n} onClick={() => choosePeriod(n)}>
                      {n} мес.
                    </button>
                  ))}
                </div>
                <div className="stepper-row">
                  <h2>Устройства</h2>
                  <Stepper min={1} max={15} value={devices} change={setDevices} />
                </div>
                <h2>Трафик обхода</h2>
                <div className="arc-chips" role="group" aria-label="Трафик обхода">
                  {quotas.map((n) => (
                    <button
                      key={n}
                      aria-pressed={n === lte}
                      onClick={() => {
                        selectionHaptic()
                        setLte(n)
                      }}
                    >
                      {n} ГБ
                    </button>
                  ))}
                </div>
                <p>Основной трафик остаётся безлимитным.</p>
              </div>
              {failed && <Problem retry={retry}>Не удалось рассчитать стоимость тарифа.</Problem>}
              <div className="price-summary" aria-live="polite">
                {import.meta.env.DEV && <small>Демо · пример цены</small>}
                <span>За {monthLabel(months)}</span>
                <strong key={amount}>
                  {amount ? <Metric value={money(amount)} /> : failed ? '—' : 'Считаем…'}
                </strong>
                {base > amount && <del>{money(base)}</del>}
                {amount > 0 && months > 1 && (
                  <small>{money(Math.round(amount / 100 / months) * 100)} в месяц</small>
                )}
              </div>
            </>
          ) : (
            <>
              <Segments
                value={current}
                label="Выбор тарифа"
                options={choices}
                change={(key) => {
                  if (restricted || winback) catalogMode()
                  setProduct(key)
                  setPeriod(months)
                }}
              />
              <div className="arc-plans" role="group" aria-label="Срок подписки">
                {plans.map((item) => {
                  const price = item.price_rub * 100
                  const returning = promo && item === plan
                  const final = returning ? amount : (discountFor(account, item) ?? price)
                  const monthly = plans.find((p) => p.period_months === 1)?.price_rub
                  const saving = monthly
                    ? Math.floor(100 * (1 - item.price_rub / (monthly * item.period_months)))
                    : 0
                  return (
                    <button
                      key={item.id}
                      className="arc-plan"
                      aria-pressed={item.id === plan?.id}
                      onClick={() => {
                        if (item.id !== plan?.id) choosePeriod(item.period_months)
                      }}
                    >
                      <span>
                        {monthLabel(item.period_months)}
                        {item.id === plan?.id && <CheckCircle width={21} height={21} />}
                      </span>
                      <strong>
                        <Metric value={money(final)} />
                      </strong>
                      <small>
                        {item.period_months > 1
                          ? money(Math.round(final / 100 / item.period_months) * 100) + ' / мес.'
                          : 'за весь срок'}
                      </small>
                      {returning ? (
                        <em>−{promo.discount_label}</em>
                      ) : price > final ? (
                        <em>−{discount?.discount_percent}%</em>
                      ) : (
                        saving > 0 && <em>−{saving}%</em>
                      )}
                    </button>
                  )
                })}
              </div>
              {plan && (
                <dl className="arc-facts">
                  <div>
                    <dt>Основной трафик</dt>
                    <dd>Безлимит</dd>
                  </div>
                  <div>
                    <dt>Трафик обхода</dt>
                    <dd>{plan.lte_quota_gb ? plan.lte_quota_gb + ' ГБ' : 'Не включён'}</dd>
                  </div>
                  <div>
                    <dt>Устройства</dt>
                    <dd>До {plan.device_limit}</dd>
                  </div>
                </dl>
              )}
              <div className="arc-group plan-utilities">
                <Row
                  icon={SlidersHorizontal}
                  title="Создать свой тариф"
                  onClick={() => {
                    catalogMode()
                    nav.open('custom-tariff')
                  }}
                />
                {session.access.active && (
                  <Row
                    icon={Plus}
                    title="Докупить трафик или устройства"
                    onClick={() => nav.open('addons')}
                  />
                )}
              </div>
            </>
          )}
          {!plan && (
            <Problem retry={session.refresh}>Тариф на этот срок недоступен. Выберите другой срок.</Problem>
          )}
          {pendingMismatch && !payment.awaiting && (
            <Problem>Скидка закреплена за другим заказом. Проверьте предыдущий платёж.</Problem>
          )}
          {(early || restricted) && discount?.subtext && <p className="purchase-note">{discount.subtext}</p>}
          <Button
            className="purchase-confirm"
            disabled={
              !payment.awaiting &&
              (!order || !amount || pendingMismatch || session.refreshing || (winback && !checked))
            }
            onClick={action}
          >
            {payment.awaiting ? (
              'Проверить оплату'
            ) : winback && !checked && plan ? (
              'Проверяем скидку…'
            ) : (
              <>
                Выбрать способ оплаты
                {amount > 0 && (
                  <span>
                    <Metric value={money(amount)} />
                  </span>
                )}
              </>
            )}
          </Button>
          {sheet && order && (
            <PaymentMethodSheet
              order={order}
              close={() => setSheet(false)}
              initialPromo={promo}
              onRemovePromo={catalogMode}
              invalid={pendingMismatch || (winback && !promo)}
            />
          )}
        </>
      )}
    </section>
  )
}

export function AddonsScreen() {
  const {
    nav,
    session: { catalog, devices, access, refresh },
    payment,
  } = useCabinet()
  const data = catalog?.addons
  const max = data && devices ? Math.max(0, data.max_devices - devices.device_limit) : 0
  const [count, setCount] = useState(
    Math.min(
      max,
      payment.order?.addonDevices ?? (nav.entry.addDevice || nav.stack.includes('devices') ? 1 : 0),
    ),
  )
  const [lte, setLte] = useState(payment.order?.addonLteGb || 0)
  const [sheet, setSheet] = useState(false)
  const amount = data ? ((data.lte_prices_rub[lte] || 0) + count * data.device_price_rub) * 100 : 0

  return (
    <section className="arc-purchase arc-addons">
      <Header>Докупка</Header>
      {!access.active ? (
        <>
          <p>Дополнительные пакеты доступны при активной подписке.</p>
          <Button onClick={() => nav.open('tariffs')}>Оформить подписку</Button>
        </>
      ) : !data || !devices ? (
        <Problem retry={refresh}>Не удалось загрузить доступные пакеты.</Problem>
      ) : (
        <>
          <div className="arc-card builder">
            <h2>Трафик обхода</h2>
            <div className="arc-chips packs" role="group" aria-label="Дополнительный трафик">
              {Object.entries(data.lte_prices_rub).map(([gb, price]) => (
                <button
                  key={gb}
                  aria-pressed={lte === Number(gb)}
                  onClick={() => {
                    selectionHaptic()
                    setLte(lte === Number(gb) ? 0 : Number(gb))
                  }}
                >
                  {gb} ГБ<small>{money(price * 100)}</small>
                </button>
              ))}
            </div>
            <p>Дополнительный трафик действует месяц с активации. Основной трафик безлимитный.</p>
          </div>
          <div className="arc-card builder">
            <div className="stepper-row">
              <h2>Устройства</h2>
              <Stepper value={count} change={setCount} min={0} max={max} />
            </div>
            <p>
              {max
                ? money(data.device_price_rub * 100) + ' за место. Доступно ещё ' + max + '.'
                : 'Достигнут лимит устройств.'}
            </p>
          </div>
          <Button
            className="purchase-confirm"
            disabled={!payment.awaiting && (!amount || count > max)}
            onClick={() => (payment.awaiting ? payment.show() : setSheet(true))}
          >
            {payment.awaiting ? (
              'Проверить оплату'
            ) : (
              <>
                Выбрать способ оплаты
                {!!amount && (
                  <span>
                    <Metric value={money(amount)} />
                  </span>
                )}
              </>
            )}
          </Button>
          {sheet && (
            <PaymentMethodSheet
              order={{ kind: 'addon', lte, devices: count, amount }}
              close={() => setSheet(false)}
              invalid={count > max}
            />
          )}
        </>
      )}
    </section>
  )
}
