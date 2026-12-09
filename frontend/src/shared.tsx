import { AlertCircle, Check, ChevronDown, Database, ExternalLink, Link2 } from 'lucide-react';
import type { ReactNode } from 'react';
import { ApiError } from './api';
import { day, fixed, label, observedAt, percent } from './format';
import type { Advisory, Citation, RunResult } from './types';

export function Loading({ label: text }: { label: string }) {
  return (
    <div className="skeleton" role="status">
      <span className="sr-only">{text}</span>
      <span /><span /><span />
    </div>
  );
}

export function Failure({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div className="notice notice-warning" role="alert">
      <AlertCircle size={19} aria-hidden="true" />
      <div>
        <strong>Couldn’t load weather data</strong>
        <p>{error.message}</p>
        {error instanceof ApiError && error.requestId && <small>Request {error.requestId}</small>}
        {retry && <button type="button" className="text-button" onClick={retry}>Try again</button>}
      </div>
    </div>
  );
}
export function Saved() {
  return <p className="saved-note"><Database size={15} aria-hidden="true" /> Saved replay from this browser</p>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty-state">{children}</div>;
}

export function SectionTitle({ icon, title, description, action }: {
  icon: ReactNode; title: string; description?: string; action?: ReactNode;
}) {
  return (
    <header className="card-heading">
      <div className="card-icon" aria-hidden="true">{icon}</div>
      <div className="card-title"><h2>{title}</h2>{description && <p>{description}</p>}</div>
      {action && <div className="card-action">{action}</div>}
    </header>
  );
}

export function FreshnessNote({ result }: { result: RunResult }) {
  const status = result.data_freshness.status;
  const tone = status === 'provisional' || status === 'stale' || status === 'unavailable' ? 'warning' : 'base';
  return (
    <div className={'freshness freshness-' + tone}>
      <span className="badge">{status === 'current' && result.historical ? 'Historical replay' : label(status)}</span>
      {result.source === 'OPEN_METEO_PROVISIONAL' && <span>Open-Meteo</span>}
      {result.source_issue_date && <span>Issued {day(result.source_issue_date, true)}</span>}
      {result.data_freshness.observed_at && <span>Observed {observedAt(result.data_freshness.observed_at)}</span>}
    </div>
  );
}

export function GraphFallback({ result }: { result: RunResult }) {
  const failure = result.assessment.checks.find((check) => check.severity === 'error');
  const title = failure?.name === 'request_unresolved' ? 'Chat guidance' :
    failure?.name === 'weather_unavailable' ? 'Weather data unavailable' : 'Verifier fallback';
  return (
    <div className="notice notice-warning">
      <AlertCircle size={19} aria-hidden="true" />
      <div><strong>{title}</strong><p>{failure?.reason || result.notices[0] || 'Forecast confidence is low. Check the latest official IMD bulletin.'}</p></div>
    </div>
  );
}

function citationLink(citation: Citation) {
  try {
    const url = new URL(citation.url);
    return ['https:', 'http:'].includes(url.protocol) ? url.href : undefined;
  } catch {
    return undefined;
  }
}

function CitationChip({ citation }: { citation: Citation }) {
  const href = citationLink(citation);
  return (
    <details className="citation">
      <summary><Link2 size={15} aria-hidden="true" />{citation.title}<ChevronDown size={15} aria-hidden="true" /></summary>
      <div>
        <p>{citation.publisher} · {citation.section}{citation.page != null && ' · Page ' + citation.page}</p>
        <p className="chunk-id">Passage {citation.chunk_id}</p>
        {href && <a href={href} target="_blank" rel="noreferrer">Open source <ExternalLink size={13} aria-hidden="true" /></a>}
      </div>
    </details>
  );
}

export function AdvisoryContent({ advisory, showHeadline = true }: { advisory: Advisory; showHeadline?: boolean }) {
  const citations = new Map(advisory.citations.map((citation) => [citation.chunk_id, citation]));
  const hasGuidance = advisory.recommendations.length > 0;
  const confidenceName = hasGuidance ? 'Advisory confidence' : 'Weather evidence confidence';
  return (
    <div className="advisory-content">
      {showHeadline && <h3>{advisory.headline}</h3>}
      <div className="confidence">
        <span>{confidenceName}</span>
        {advisory.confidence == null ? <strong>Unavailable</strong> : (
          <><meter min={0} max={1} value={advisory.confidence} aria-label={confidenceName} /><strong>{percent(advisory.confidence)}</strong></>
        )}
      </div>
      {hasGuidance && (
        <ul className="recommendations">{advisory.recommendations.map((item) => (
          <li key={item.text}>
            <div><Check size={17} aria-hidden="true" /><strong>{item.text}</strong></div>
            <p>{item.rationale}</p>
            {item.citations.map((id) => {
              const citation = citations.get(id);
              return citation ? <CitationChip key={id} citation={citation} /> : null;
            })}
          </li>
        ))}</ul>
      )}
      {advisory.facts.length > 0 && (
        <details className="details-block">
          <summary>Weather evidence <ChevronDown size={16} aria-hidden="true" /></summary>
          <dl className="evidence-list">
            {advisory.facts.slice(0, 8).map((fact, index) => (
              <div key={index}>
                <dt>{label(fact.name)}{fact.valid_date && <small>{day(fact.valid_date)}</small>}</dt>
                <dd>{typeof fact.value === 'number' ? (
                  fact.unit === 'probability' ? percent(fact.value, 1) : fixed(fact.value) + (fact.unit === 'mm' ? ' mm' : ' ' + fact.unit)
                ) : fact.value}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
      {advisory.caveats.length > 0 && (
        <details className="details-block">
          <summary>Caveats <ChevronDown size={16} aria-hidden="true" /></summary>
          <ul>{advisory.caveats.map((caveat) => <li key={caveat}>{caveat}</li>)}</ul>
        </details>
      )}
    </div>
  );
}
