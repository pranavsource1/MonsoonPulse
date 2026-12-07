import { useQuery } from '@tanstack/react-query';
import { ChevronDown, Map, TriangleAlert } from 'lucide-react';
import { lazy, Suspense } from 'react';
import { api } from '../api';
import { day, fixed, percent, risk, risks } from '../format';
import { Failure, Loading, Saved, SectionTitle } from '../shared';
import type { District, StateGroup } from '../types';

const DistrictMap = lazy(() => import('./DistrictMap'));

export function AlertsCard({ state, district, issue, onSelect }: {
  state: StateGroup; district: District; issue?: string; onSelect: (id: string) => void;
}) {
  const alerts = useQuery({
    queryKey: ['dashboard', 'alerts', state.id, issue],
    queryFn: ({ signal }) => api.alerts(state.id, issue, signal),
  });
  const data = alerts.data?.data;
  const rows = data?.districts || [];
  const current = rows.find((row) => row.district_id === district.id);
  const thresholdReached = rows.filter((row) => row.meets_alert_threshold).length;
  const legend = risk(current);

  return (
    <section className="card alerts-card" aria-label="District alert map">
      <SectionTitle icon={<Map size={20} />} title="District alert map" description={state.name + ' · Next three forecast days'}
        action={data && rows.length > 0 && <span className="risk-count"><TriangleAlert size={15} aria-hidden="true" />{thresholdReached} at or above threshold</span>} />
      {alerts.data?.saved && <Saved />}
      {alerts.isPending && <Loading label="Loading alert rankings" />}
      {alerts.error && <Failure error={alerts.error} retry={() => { void alerts.refetch(); }} />}
      {data?.notices.map((notice) => <p className="inline-note" key={notice}>{notice}</p>)}
      {data?.scopes.some((scope) => scope.data_freshness.status === 'provisional') && (
        <p className="inline-note">These rankings use provisional weather inputs.</p>
      )}
      <Suspense fallback={<div className="map-skeleton"><Loading label="Loading district map" /></div>}>
        <DistrictMap state={state.id} rows={rows} selected={district.id} onSelect={onSelect} />
      </Suspense>
      <ul className="risk-legend" aria-label="Rainfall alert legend">
        {Object.values(risks).map((item) => <li key={item.text}><i style={{ background: item.color }} />{item.text}</li>)}
      </ul>
      <div className="district-detail">
        <label className="district-pick">Inspect district
          <span className="select-wrap">
            <select value={district.id} onChange={(event) => onSelect(event.target.value)}>
              {state.districts.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </span>
        </label>
        <div className="district-stat">
          <span className="badge"><i style={{ background: risks[legend].color }} />{risks[legend].text}</span>
          {current && <p><strong>{percent(current.heavy_probability, 1)}</strong> heavy-rain probability on {day(current.valid_date)} · {fixed(current.median_mm)} mm median</p>}
        </div>
      </div>
      {data && rows.length > 0 && <details className="details-block">
        <summary>District rankings · {percent(data.alert_threshold)} threshold <ChevronDown size={16} aria-hidden="true" /></summary>
        <div className="table-scroll" tabIndex={0} role="region" aria-label="District rankings">
          <table>
            <thead><tr><th scope="col">District</th><th scope="col">Peak date</th><th scope="col">Probability</th><th scope="col">Level</th></tr></thead>
            <tbody>{rows.map((row) => {
              const location = state.districts.find((item) => item.id === row.district_id);
              return <tr key={row.district_id}><th scope="row"><button type="button" className="text-button" onClick={() => onSelect(row.district_id)}>{location?.name || row.district_id}</button></th>
                <td>{day(row.valid_date)}</td><td>{percent(row.heavy_probability, 1)}</td><td>{risks[risk(row)].text}</td></tr>;
            })}</tbody>
          </table>
        </div>
      </details>}
    </section>
  );
}
