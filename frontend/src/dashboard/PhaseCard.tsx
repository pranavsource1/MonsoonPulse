import { useQuery } from '@tanstack/react-query';
import { Activity, CheckCircle2, ChevronDown, CircleMinus, XCircle } from 'lucide-react';
import { api } from '../api';
import { day, fixed, label } from '../format';
import { Empty, Failure, FreshnessNote, GraphFallback, Loading, Saved, SectionTitle } from '../shared';
import type { District, StateGroup } from '../types';

export function PhaseCard({ district, state, issue }: { district: District; state: StateGroup; issue?: string }) {
  const status = useQuery({
    queryKey: ['dashboard', 'status', district.id, issue],
    queryFn: ({ signal }) => api.weather('status', district.id, issue, signal),
  });
  const result = status.data?.data;
  const phase = result?.phase;
  const observed = result?.observations?.find((row) => row.district_id === district.id);

  return (
    <section className="card phase-card" aria-label="Monsoon status">
      <SectionTitle icon={<Activity size={20} />} title="Monsoon status" description="Gridded phase assessment" />
      {status.isPending && <Loading label="Loading monsoon status" />}
      {status.error && <Failure error={status.error} retry={() => { void status.refetch(); }} />}
      {status.data?.saved && <Saved />}
      {result && <FreshnessNote result={result} />}
      {result?.outcome === 'FALLBACK' && <GraphFallback result={result} />}
      {result && result.outcome !== 'FALLBACK' && !phase && (
        <div>
          {observed && <div className="phase-highlight">
            <p>{district.name} · Daily rainfall estimate</p>
            <strong className="phase-name">{fixed(observed.rainfall_mm)} mm</strong>
            {observed.low_c != null && observed.high_c != null &&
              <span>Daily temperature {fixed(observed.low_c)}–{fixed(observed.high_c)} °C</span>}
          </div>}
          <p className="inline-note">The IMD rainfall grid needed to assess the southwest monsoon phase is unavailable for this date.</p>
        </div>
      )}
      {phase && (
        <>
          <div className="phase-highlight">
            <p>{phase.region === state.id ? state.name + ' statewide phase' : district.name + ' phase'}</p>
            <strong className="phase-name">{label(phase.phase)}</strong>
            <div className="phase-meta">
              <span className="badge">{phase.mode === 'RAINFALL_ONLY' ? 'Rainfall only' : 'Full criteria'}</span>
              <span>{day(phase.date, true)}</span>
            </div>
          </div>
          <h3 className="subheading">Detection criteria</h3>
          {phase.criteria.length === 0 && <Empty>No criteria were evaluated.</Empty>}
          <ul className="criteria-list">{phase.criteria.map((item) => {
            const Icon = item.met === true ? CheckCircle2 : item.met === false ? XCircle : CircleMinus;
            const state = item.met === true ? 'Met' : item.met === false ? 'Not met' : 'Unavailable';
            return (
              <li key={item.name}>
                <Icon size={18} className={item.met === true ? 'criterion-pass' : 'criterion-other'} aria-hidden="true" />
                <div><strong>{label(item.name)}</strong>
                  <span>{state} · {typeof item.observed === 'number' ? fixed(item.observed, 2) : item.observed || '—'} <small>(target {item.threshold})</small></span>
                </div>
              </li>
            );
          })}</ul>
          {phase.caveats.length > 0 && <details className="details-block">
            <summary>Detection caveats <ChevronDown size={16} aria-hidden="true" /></summary>
            <ul>{phase.caveats.map((item) => <li key={item}>{item}</li>)}</ul>
          </details>}
        </>
      )}
    </section>
  );
}
