import { useQuery } from '@tanstack/react-query';
import { CheckCircle2, ChevronDown, CircleMinus, X } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { api } from './api';
import { label } from './format';
import { Failure, Loading } from './shared';

export function AuditDrawer({ runId, onClose }: { runId: string; onClose: () => void }) {
  const panel = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = panel.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  const audit = useQuery({
    queryKey: ['audit', runId],
    queryFn: ({ signal }) => api.run(runId, signal),
    staleTime: Infinity,
  });
  const record = audit.data;
  return (
    <dialog className="audit-drawer" ref={panel} onClose={onClose} aria-labelledby="audit-title">
      <div className="drawer-header">
        <div><h2 id="audit-title">Why this advice?</h2><code>{runId}</code></div>
        <button type="button" className="icon-button" aria-label="Close audit trace" onClick={() => panel.current?.close()} autoFocus><X size={20} aria-hidden="true" /></button>
      </div>
      <div className="drawer-body">
        {audit.isPending && <Loading label="Loading audit trace" />}
        {audit.error && <Failure error={audit.error} retry={() => { void audit.refetch(); }} />}
        {record && <>
          <span className="badge">{label(record.result.outcome)}</span>
          <h3>Verifier checks</h3>
          <ul className="criteria-list">
            {record.result.assessment.checks.map((check) => {
              const Icon = check.passed ? CheckCircle2 : CircleMinus;
              return (
                <li key={check.name}>
                  <Icon size={18} className={check.passed ? 'criterion-pass' : 'criterion-other'} aria-hidden="true" />
                  <div><strong>{label(check.name)} · {check.passed ? 'Passed' : label(check.severity)}</strong><span>{check.reason}</span></div>
                </li>
              );
            })}
          </ul>
          <h3>Agent trace</h3>
          <ol className="agent-timeline">
            {record.events.map((event, index) => (
              <li key={index}><details className="details-block">
                <summary>{label(event.agent)} <span>Attempt {event.attempt}</span><ChevronDown size={16} aria-hidden="true" /></summary>
                <pre tabIndex={0}>{JSON.stringify(event.details, null, 2)}</pre>
              </details></li>
            ))}
          </ol>
        </>}
      </div>
    </dialog>
  );
}
