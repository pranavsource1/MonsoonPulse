import { useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarDays, ChevronDown, CloudRain, MapPin, RefreshCw } from 'lucide-react';
import { useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { Empty, Failure, Saved } from '../shared';
import type { StateGroup } from '../types';
import { AdvisoryCard } from './AdvisoryCard';
import { AlertsCard } from './AlertsCard';
import { ForecastCard } from './ForecastCard';
import { PhaseCard } from './PhaseCard';

const pilotDistricts: Record<string, string> = {
  karnataka: 'karnataka/mysuru',
  kerala: 'kerala/wayanad',
};
const preferredDistrict = (state: StateGroup | undefined) => state && (
  state.districts.find((district) => district.id === pilotDistricts[state.id])?.id ||
  state.districts[0]?.id
);

export function Dashboard({ demo, issue, onDistrict }: { demo: boolean; issue?: string; onDistrict: (id: string) => void }) {
  const [params, setParams] = useSearchParams();
  const queryClient = useQueryClient();
  useEffect(() => {
    if (issue) return;
    const formatter = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' });
    let localDay = formatter.format(new Date());
    function checkDay() {
      const today = formatter.format(new Date());
      if (today !== localDay) {
        localDay = today;
        void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
      }
    }
    const timer = window.setInterval(checkDay, 60_000);
    window.addEventListener('focus', checkDay);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', checkDay);
    };
  }, [issue, queryClient]);
  const regions = useQuery({
    queryKey: ['dashboard', 'regions', demo],
    queryFn: ({ signal }) => api.regions(demo, signal),
  });
  const states = regions.data?.data.states || [];
  const state = states.find((item) => item.id === params.get('state')) ||
    states.find((item) => item.id === 'karnataka') || states[0];
  const district = state?.districts.find((item) => item.id === params.get('district')) ||
    state?.districts.find((item) => item.id === preferredDistrict(state));
  useEffect(() => {
    if (district) onDistrict(district.id);
  }, [district, onDistrict]);

  function select(stateId: string, districtId: string | undefined) {
    const next = new URLSearchParams({ state: stateId });
    if (districtId) next.set('district', districtId);
    if (params.has('issue')) next.set('issue', params.get('issue')!);
    setParams(next, { preventScrollReset: true });
  }

  return (
    <>
      <div className="dashboard-intro">
        <div className="page-heading">
          <h1>Weather dashboard</h1>
          <p>Southwest monsoon conditions and seven-day district outlooks.</p>
        </div>
        {!issue && <div className="date-tag"><CalendarDays size={16} aria-hidden="true" />Latest completed day</div>}
      </div>
      <div className="filter-strip">
        <span className="filter-icon" aria-hidden="true"><MapPin size={21} /></span>
        <label>State
          <span className="select-wrap">
            <select value={state?.id || ''} disabled={!state} onChange={(event) => {
              const target = states.find((item) => item.id === event.target.value);
              if (target) select(target.id, preferredDistrict(target));
            }}>
              {!state && <option value="">{regions.isPending ? 'Loading states…' : 'Unavailable'}</option>}
              {states.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </span>
        </label>
        <label>District
          <span className="select-wrap">
            <select value={district?.id || ''} disabled={!district} onChange={(event) => {
              if (state) select(state.id, event.target.value);
            }}>
              {!district && <option value="">Unavailable</option>}
              {state?.districts.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </span>
        </label>
        <button className="secondary-button refresh-button" type="button" onClick={() => {
          void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
        }} aria-label="Refresh dashboard" title="Refresh dashboard">
          <RefreshCw size={16} aria-hidden="true" /><span>Refresh</span>
        </button>
      </div>
      {regions.data?.saved && <Saved />}
      {regions.error && <Failure error={regions.error} retry={() => { void regions.refetch(); }} />}
      {state && district ? (
        <div className="dashboard-grid">
          <ForecastCard district={district} issue={issue} />
          <PhaseCard district={district} state={state} issue={issue} />
          <AlertsCard key={state.id} state={state} district={district} issue={issue} onSelect={(id) => select(state.id, id)} />
          <AdvisoryCard district={district} issue={issue} />
        </div>
      ) : regions.isPending ? (
        <div className="dashboard-grid" aria-busy="true">
          <div className="card dashboard-placeholder"><CloudRain size={26} aria-hidden="true" />Loading dashboard…</div>
          <div className="card dashboard-placeholder" aria-hidden="true" />
        </div>
      ) : !regions.error && <Empty>No regions have prepared weather data.</Empty>}
    </>
  );
}
