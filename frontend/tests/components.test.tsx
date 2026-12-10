import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { BrowserRouter } from 'react-router-dom';
import { expect, it, vi } from 'vitest';
import { App } from '../src/App';
import { AdvisoryContent, FreshnessNote, GraphFallback } from '../src/shared';
import type { Advisory, Alerts, RunResult } from '../src/types';

const advisory: Advisory = {
  headline: 'Rainfall outlook',
  persona: 'farmer',
  confidence: null,
  guidance_status: 'grounded',
  recommendations: [{ text: 'Inspect drainage.', rationale: 'Keep drainage clear.', citations: ['guide:one'] }],
  citations: [{ chunk_id: 'guide:one', doc_id: 'guide', title: 'Public drainage guide',
    publisher: 'Publisher', url: 'https://example.org/drainage', page: 4, section: 'Drainage' }],
  facts: [],
  caveats: [],
};
const replay: RunResult = {
  run_id: 'fixture', created_at: '2021-08-02T00:00:00Z', outcome: 'APPROVED_WITH_CAVEATS',
  region: 'kerala/wayanad', requested_issue_date: '2021-08-02', source_issue_date: '2021-08-01',
  source: 'IMD_ARCHIVE', historical: true, data_freshness: { status: 'stale', observed_at: null },
  notices: [], advisory, forecasts: [], phase: null, assessment: { checks: [], confidence: null, components: {} },
};

it('pairs each recommendation with an expandable citation', async () => {
  const user = userEvent.setup();
  render(<AdvisoryContent advisory={advisory} />);
  const row = screen.getByRole('listitem');
  expect(within(row).getByText('Inspect drainage.')).toBeVisible();
  const summary = within(row).getByText('Public drainage guide');
  expect(summary.closest('details')).not.toHaveAttribute('open');
  await user.click(summary);
  expect(summary.closest('details')).toHaveAttribute('open');
  expect(within(row).getByRole('link', { name: 'Open source' })).toHaveAttribute('href', 'https://example.org/drainage');
});

it('labels a stale replay with the actual issue date', () => {
  render(<FreshnessNote result={replay} />);
  expect(screen.getByText('Stale')).toBeVisible();
  expect(screen.getByText('Issued 1 Aug 2021')).toBeVisible();
  expect(screen.queryByText('Issued 2 Aug 2021')).not.toBeInTheDocument();
});

it('shows the verifier fallback and the supplied notice', () => {
  render(<GraphFallback result={{ ...replay, outcome: 'FALLBACK', notices: ['Check IMD advice.'] }} />);
  expect(screen.getByText('Verifier fallback')).toBeVisible();
  expect(screen.getByText('Check IMD advice.')).toBeVisible();
});

it('switches the dashboard from its default pilot district to another state', async () => {
  const user = userEvent.setup();
  const regions = { states: [
    { id: 'karnataka', name: 'Karnataka', districts: [{ id: 'karnataka/mysuru', name: 'Mysuru', state: 'Karnataka' }] },
    { id: 'kerala', name: 'Kerala', districts: [{ id: 'kerala/wayanad', name: 'Wayanad', state: 'Kerala' }] },
  ] };
  const alerts: Alerts = {
    requested_issue_date: '2021-08-01', historical: true, alert_threshold: 0.2,
    districts: [], notices: [], scopes: [],
  };
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const path = String(url);
    let payload: unknown = replay;
    if (path.endsWith('/regions')) payload = regions;
    if (path.includes('/alerts?')) payload = alerts;
    if (path.endsWith('.geojson')) payload = { type: 'FeatureCollection', features: [] };
    return new Response(JSON.stringify(payload));
  }));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={queryClient}><BrowserRouter><App /></BrowserRouter></QueryClientProvider>);
  const state = screen.getByRole('combobox', { name: 'State' });
  await screen.findByRole('option', { name: 'Karnataka' });
  expect(state).toHaveValue('karnataka');
  await user.selectOptions(state, 'kerala');
  expect(screen.getByRole('combobox', { name: 'District' })).toHaveValue('kerala/wayanad');
  expect(location.search).toContain('state=kerala');
});

it('navigates between all sections via the floating dock and updates atmospheric section state', async () => {
  const user = userEvent.setup();
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const path = String(url);
    let payload: unknown = replay;
    if (path.endsWith('/regions')) {
      payload = {
        states: [{ id: 'karnataka', name: 'Karnataka', districts: [{ id: 'karnataka/mysuru', name: 'Mysuru', state: 'Karnataka' }] }],
      };
    } else if (path.includes('/alerts?')) {
      payload = { requested_issue_date: '2021-08-01', historical: true, alert_threshold: 0.2, districts: [], notices: [], scopes: [] };
    } else if (path.endsWith('/evaluation')) {
      payload = { prediction: null, detection: null, latency: null, ablation: null };
    } else if (path.endsWith('.geojson')) {
      payload = { type: 'FeatureCollection', features: [] };
    }
    return new Response(JSON.stringify(payload));
  }));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={queryClient}><BrowserRouter><App /></BrowserRouter></QueryClientProvider>);

  const nav = screen.getByRole('navigation', { name: 'Main navigation' });
  expect(document.documentElement.dataset.section).toBe('dashboard');

  await user.click(within(nav).getByRole('link', { name: 'Weather Chat' }));
  expect(await screen.findByRole('heading', { name: 'Weather chat' })).toBeVisible();
  expect(document.documentElement.dataset.section).toBe('chat');

  await user.click(within(nav).getByRole('link', { name: 'Model Evaluation' }));
  expect(await screen.findByRole('heading', { name: 'Model evaluation' })).toBeVisible();
  expect(document.documentElement.dataset.section).toBe('evaluation');

  await user.click(within(nav).getByRole('link', { name: 'Methodology' }));
  expect(await screen.findByRole('heading', { name: 'Methodology' })).toBeVisible();
  expect(document.documentElement.dataset.section).toBe('methodology');

  await user.click(within(nav).getByRole('link', { name: 'Dashboard' }));
  expect(await screen.findByRole('heading', { name: 'Weather dashboard' })).toBeVisible();
  expect(document.documentElement.dataset.section).toBe('dashboard');
});
