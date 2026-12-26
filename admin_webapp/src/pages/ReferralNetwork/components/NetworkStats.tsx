import { uiLocale } from '@/utils/uiLocale';
import { useTranslation } from 'react-i18next';
import type { NetworkGraphData } from '@/types/referralNetwork';
import { formatKopeksToRubles } from '../utils';

interface NetworkStatsProps {
  data: NetworkGraphData;
  className?: string;
}

export function NetworkStats({ data, className }: NetworkStatsProps) {
  const { t } = useTranslation();

  const metrics = [
    ['totalUsers', data.total_users.toLocaleString(uiLocale())],
    ['totalReferrers', data.total_referrers.toLocaleString(uiLocale())],
    ['totalCampaigns', data.total_campaigns.toLocaleString(uiLocale())],
    ['subscriptionRevenue', formatKopeksToRubles(data.total_subscription_revenue_kopeks) + ' ₽'],
  ];
  return (
    <dl className={`arc-network-summary ${className ?? ''}`}>
      {metrics.map(([key, value]) => (
        <div key={key}>
          <dt>{t(`admin.referralNetwork.stats.${key}`)}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
