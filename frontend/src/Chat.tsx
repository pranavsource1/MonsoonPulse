import { ArrowRight, ChevronDown, CloudRain, MessageSquareText, Send, Square } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';
import { Link } from 'react-router-dom';
import { chat } from './api';
import { AuditDrawer } from './AuditDrawer';
import { day, label, personas } from './format';
import { AdvisoryContent, Failure, FreshnessNote, GraphFallback, Loading } from './shared';
import type { Persona, RunResult } from './types';

const prompts = [
  'Will it rain heavily in Mysuru this week?',
  'What is the monsoon phase in Kerala?',
  'What should a farmer in Wayanad do about rain?',
];
type Turn = {
  id: number; question: string; text: string; result?: RunResult; error?: Error; cancelled?: boolean;
};

function dashboardLink(result: RunResult) {
  const region = result.region;
  if (!region) return '/';
  const query = new URLSearchParams({ state: region.split('/')[0] });
  if (region.includes('/')) query.set('district', region);
  if (result.historical && result.data_freshness.status !== 'stale' && result.source_issue_date) {
    query.set('issue', result.source_issue_date);
  }
  return '/?' + query;
}

export default function Chat({ issue, defaultRegion }: { issue?: string; defaultRegion: string }) {
  const [message, setMessage] = useState('');
  const [persona, setPersona] = useState<Persona>('farmer');
  const [region, setRegion] = useState(defaultRegion);
  const location = region.split('/').reverse().map(label).join(', ');
  const [turns, setTurns] = useState<Turn[]>([]);
  const [active, setActive] = useState(false);
  const [announcement, setAnnouncement] = useState('');
  const [runId, setRunId] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);
  const count = useRef(0);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (turns.length) bottom.current?.scrollIntoView({ block: 'nearest' });
  }, [turns.length]);

  async function send(question: string) {
    question = question.trim();
    if (!question || request.current) return;
    const id = ++count.current;
    const controller = new AbortController();
    const patch = (values: Partial<Turn>) =>
      setTurns((items) => items.map((turn) => turn.id === id ? { ...turn, ...values } : turn));
    request.current = controller;
    setTurns((items) => [...items, { id, question, text: '' }]);
    setAnnouncement('Checking weather evidence.');
    setMessage('');
    setActive(true);
    let text = '';
    try {
      const suppliedDate = /\b\d{4}-\d{2}-\d{2}\b/.test(question);
      const result = await chat(question, suppliedDate ? undefined : issue, persona, (fragment) => {
        text += fragment;
        patch({ text });
      }, controller.signal, region);
      if (result.region && result.outcome !== 'FALLBACK') setRegion(result.region);
      patch({ result });
      setAnnouncement(result.assessment.checks.some((item) => item.name === 'request_unresolved')
        ? 'Chat guidance ready.' : result.outcome === 'FALLBACK' ? 'The verifier returned a fallback.' : 'Verified reply ready.');
    } catch (error) {
      if (controller.signal.aborted) {
        patch({ cancelled: true, text: '' });
        setAnnouncement('Weather request stopped.');
      } else {
        patch({ error: error instanceof Error ? error : new Error(String(error)), text: '' });
        setAnnouncement('The weather request failed.');
      }
    } finally {
      request.current = null;
      setActive(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void send(message);
  }
  function onMessageKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send(message);
    }
  }

  return (
    <>
      <div className="page-heading route-heading"><h1>Weather chat</h1><p>Ask about a district’s rainfall, monsoon phase, or guidance.</p></div>
      <div className="chat-grid">
        <section className="card chat-card" aria-label="Weather conversation">
          <div className="conversation">
            {!turns.length && (
              <div className="chat-empty">
                <span className="welcome-icon"><CloudRain size={31} aria-hidden="true" /></span>
                <h2>What’s the weather outlook?</h2>
                <p>Ask about {location}, or name another district.</p>
                <div className="prompt-list">
                  {prompts.map((prompt) => (
                    <button type="button" className="prompt-button" key={prompt} onClick={() => {
                      setMessage(prompt);
                      input.current?.focus();
                    }}>{prompt}<ArrowRight size={16} aria-hidden="true" /></button>
                  ))}
                </div>
              </div>
            )}
            <div className="conversation-turns" aria-label="Messages">
              {turns.map((turn) => (
                <div className="turn" key={turn.id}>
                  <p className="question">{turn.question}</p>
                  <article className="answer" aria-label="Weather reply">
                    <div className="answer-label"><CloudRain size={16} aria-hidden="true" />Monsoon Atlas</div>
                    {turn.error && <Failure error={turn.error} retry={() => { void send(turn.question); }} />}
                    {turn.cancelled && <p>Weather request stopped.</p>}
                    {!turn.result && !turn.text && !turn.error && !turn.cancelled && <Loading label="Checking weather evidence" />}
                    {turn.result?.outcome === 'FALLBACK' ? <GraphFallback result={turn.result} /> : (
                      turn.text && <p className="answer-text">{turn.text}</p>
                    )}
                    {turn.result && <>
                      {turn.result.requested_issue_date && <FreshnessNote result={turn.result} />}
                      {turn.result.advisory && <AdvisoryContent advisory={turn.result.advisory} showHeadline={false} />}
                      <div className="answer-actions">
                        {turn.result.region && <Link className="text-button" to={dashboardLink(turn.result)}>Open dashboard <ArrowRight size={15} aria-hidden="true" /></Link>}
                        <button className="text-button" type="button" onClick={() => setRunId(turn.result!.run_id)}>View verifier trace</button>
                      </div>
                    </>}
                  </article>
                </div>
              ))}
            </div>
            <div ref={bottom} />
          </div>
          <form className="chat-form" onSubmit={submit}>
            <label className="sr-only" htmlFor="weather-question">Weather question</label>
            <textarea id="weather-question" ref={input} rows={2} maxLength={1000} value={message}
              placeholder="Ask about rainfall in a district…" onKeyDown={onMessageKey}
              onChange={(event) => setMessage(event.target.value)} />
            <div className="chat-controls">
              <label className="chat-persona">Audience
                <span className="select-wrap">
                  <select value={persona} onChange={(event) => setPersona(event.target.value as Persona)}>
                    {Object.entries(personas).map(([id, title]) => <option key={id} value={id}>{title}</option>)}
                  </select>
                  <ChevronDown size={15} aria-hidden="true" />
                </span>
              </label>
              {active ? (
                <button type="button" className="secondary-button" onClick={() => request.current?.abort()}><Square size={16} aria-hidden="true" />Stop</button>
              ) : (
                <button type="submit" className="primary-button" disabled={!message.trim()}><Send size={16} aria-hidden="true" />Send</button>
              )}
            </div>
          </form>
          <div role="status" aria-live="polite" className="sr-only">{announcement}</div>
        </section>
        <aside className="card chat-help">
          <div className="card-icon"><MessageSquareText size={20} aria-hidden="true" /></div>
          <h2>How to ask</h2>
          <ul>
            <li>Your chat location is <strong>{location}</strong>. Name another district to switch.</li>
            <li>Add an issue date in YYYY-MM-DD format to request a specific archived day.</li>
            <li>Open a reply’s verifier trace to see the evidence, checks, and any fallback.</li>
          </ul>
          <p className="inline-note">{issue ? 'Default issue date ' + day(issue, true) : 'The default is the most recent completed local weather day.'}</p>
        </aside>
      </div>
      {runId && <AuditDrawer runId={runId} onClose={() => setRunId(null)} />}
    </>
  );
}
