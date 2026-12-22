import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import type { SalesStatsParams } from '../../api/adminSalesStats';
import { salesStatsApi } from '../../api/adminSalesStats';
import { SALES_STATS } from '../../constants/salesStats';
import { useCurrency } from '../../hooks/useCurrency';
import { BanknotesIcon, PercentIcon, RepeatIcon } from '../../components/icons';
import { StatCard } from '../stats';

import { SimpleAreaChart } from './SimpleAreaChart';
import { StatsTabSkeleton } from './StatsTabSkeleton';

interface RenewalsTabProps {
  params: SalesStatsParams;
}

export function RenewalsTab({ params }: RenewalsTabProps) {
  const { t } = useTranslation();
  const { formatWithCurrency } = useCurrency();

  const { data, isLoading, isError } = useQuery({
    queryKey: ['sales-stats', 'renewals', params],
    queryFn: () => salesStatsApi.getRenewals(params),
    staleTime: SALES_STATS.STALE_TIME,
    placeholderData: keepPreviousData,
  });

  if (isLoading) {
    return <StatsTabSkeleton />;
  }

  if (isError || !data) {
    return <div className="py-8 text-center text-error-400">{t('admin.salesStats.loadError')}</div>;
  }

  const dailyData = data.daily.map((item) => ({
    date: item.date,
    value: item.count,
  }));

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <StatCard
          label={t('admin.salesStats.renewals.total')}
          value={data.total_renewals}
          icon={<RepeatIcon className="h-5 w-5" />}
          tone="success"
        />
        <StatCard
          label="Доля продлений в продажах подписок"
          value={`${data.renewal_rate}%`}
          icon={<PercentIcon className="h-5 w-5" />}
          tone="accent"
        />
        <StatCard
          label={t('admin.salesStats.renewals.revenue')}
          value={formatWithCurrency(data.total_revenue_kopeks / SALES_STATS.KOPEKS_DIVISOR, 0)}
          icon={<BanknotesIcon className="h-5 w-5" />}
          tone="success"
        />
      </div>

      <SimpleAreaChart
        data={dailyData}
        title={t('admin.salesStats.renewals.dailyChart')}
        chartId="renewals-daily"
        valueLabel={t('admin.salesStats.renewals.renewals')}
        color={SALES_STATS.BAR_COLORS[2]}
      />
    </div>
  );
}
