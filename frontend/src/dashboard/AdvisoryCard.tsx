import { useQuery } from '@tanstack/react-query';
import { ChevronDown, ShieldCheck, Workflow } from 'lucide-react';
import { useState } from 'react';
import { api } from '../api';
import { personas } from '../format';
import { AdvisoryContent, Empty, Failure, FreshnessNote, GraphFallback, Loading, Saved, SectionTitle } from '../shared';
import type { District, Persona } from '../types';
import { AuditDrawer } from '../AuditDrawer';

export function AdvisoryCard({ district, issue }: { district: District; issue?: string }) {
  const [persona, setPersona] = useState<Persona>('farmer');
  const [runId, setRunId] = useState<string | null>(null);
  const advisory = useQuery({
    queryKey: ['dashboard', 'advisory', district.id, persona, issue],
    queryFn: ({ signal }) => api.advisory(district.id, persona, issue, signal),
  });
  const result = advisory.data?.data;
  return (
    <section className="card advisory-card" aria-label="Verified advisory">
      <SectionTitle icon={<ShieldCheck size={20} />} title="Verified advisory" description={district.name + ' · Source-grounded guidance'} />
      <label className="persona-select">Advisory audience
        <span className="select-wrap">
          <select value={persona} onChange={(event) => setPersona(event.target.value as Persona)}>
            {Object.entries(personas).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
          <ChevronDown size={15} aria-hidden="true" />
        </span>
      </label>
      {advisory.isPending && <Loading label="Checking advisory evidence" />}
      {advisory.error && <Failure error={advisory.error} retry={() => { void advisory.refetch(); }} />}
      {advisory.data?.saved && <Saved />}
      {result && <FreshnessNote result={result} />}
      {result?.outcome === 'FALLBACK' && <GraphFallback result={result} />}
      {result?.advisory && <AdvisoryContent advisory={result.advisory} />}
      {result && !result.advisory && result.outcome !== 'FALLBACK' && <Empty>No advisory is available for this request.</Empty>}
      {result && (
        <button type="button" className="secondary-button drawer-button" onClick={() => setRunId(result.run_id)}>
          <Workflow size={17} aria-hidden="true" />Why this advice?
        </button>
      )}
      {runId && <AuditDrawer runId={runId} onClose={() => setRunId(null)} />}
    </section>
  );
}
