import { PageSkeleton, Skeleton } from '@/components/ui/skeleton';
import { useParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { adminRemnawaveApi } from '@/api/adminRemnawave';
import { AdminBackButton } from '@/components/admin';

export default function AdminRemnawaveSquadDetail() {
  const { uuid } = useParams();
  const query = useQuery({
    queryKey: ['admin-remnawave-squads'],
    queryFn: adminRemnawaveApi.getSquads,
  });
  const group = query.data?.items.find((s) => s.uuid === uuid);
  return (
    <section className="ops-controls">
      <div className="flex flex-wrap items-center gap-3">
        <AdminBackButton to="/admin/squads" />
        <h1>{group?.name || 'Группа доступа'}</h1>
      </div>
      {query.isLoading ? (
        <PageSkeleton variant="admin" leading={2} titleWidth="w-56">
          <Skeleton variant="card" className="h-28" />
        </PageSkeleton>
      ) : query.isError ? (
        <div role="alert" className="control-row">
          Не удалось загрузить список групп
          <button className="ops-refresh" onClick={() => query.refetch()}>
            Повторить
          </button>
        </div>
      ) : group ? (
        <div className="control-card">
          <h2>Пользователи · {group.members_count}</h2>
          <p>Точки входа · {group.inbounds_count}</p>
          {group.inbounds.map((inbound: Record<string, unknown>, i) => (
            <div className="control-row" key={i}>
              <strong>{String(inbound?.tag || 'Точка ' + (i + 1))}</strong>
              <span>
                {[inbound?.type, inbound?.network, inbound?.port].filter(Boolean).join(' · ')}
              </span>
            </div>
          ))}
        </div>
      ) : (
        <p>Группа не найдена</p>
      )}
    </section>
  );
}
