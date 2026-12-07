import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { launch } from 'chrome-launcher';
import lighthouse from 'lighthouse';
import desktopConfig from 'lighthouse/core/config/desktop-config.js';

const url = process.argv[2] || 'http://127.0.0.1:4173/';
const categories = ['performance', 'accessibility', 'best-practices', 'seo'];
const output = resolve(import.meta.dirname, '../../reports/frontend');
const scores = [];
for (const [profile, config] of [['Mobile', undefined], ['Desktop', desktopConfig]]) {
  const chrome = await launch({ chromeFlags: ['--headless=new', '--disable-dev-shm-usage'] });
  try {
    const { lhr } = await lighthouse(url, { port: chrome.port, logLevel: 'error', onlyCategories: categories }, config);
    if (lhr.runtimeError) throw new Error(lhr.runtimeError.message);
    scores.push({
      profile,
      version: lhr.lighthouseVersion,
      audited_at: lhr.fetchTime,
      scores: Object.fromEntries(categories.map((name) => [name, Math.round(lhr.categories[name].score * 100)])),
      lcp_ms: Math.round(lhr.audits['largest-contentful-paint'].numericValue),
      cls: Number(lhr.audits['cumulative-layout-shift'].numericValue.toFixed(3)),
      failed_accessibility_audits: lhr.categories.accessibility.auditRefs.filter(
        (audit) => lhr.audits[audit.id].score === 0,
      ).map(({ id }) => ({
        id,
        selectors: lhr.audits[id].details?.items?.map((item) => item.node?.selector).filter(Boolean) || [],
      })),
    });
  } finally {
    await chrome.kill();
  }
}
const report = [
  '# Dashboard Lighthouse audit',
  '',
  'Production Vite preview with the local FastAPI backend and the historical demo enabled.',
  '',
  '| Profile | Performance | Accessibility | Best practices | SEO | LCP (ms) | CLS |',
  '| --- | ---: | ---: | ---: | ---: | ---: | ---: |',
  ...scores.map((row) => '| ' + [row.profile, ...Object.values(row.scores), row.lcp_ms, row.cls].join(' | ') + ' |'),
  '',
  ...scores.flatMap((row) => row.failed_accessibility_audits.map(({ id, selectors }) =>
    '- ' + row.profile + ' accessibility check ' + id + (selectors.length ? ' · ' + selectors.join(', ') : '') + '.')),
  ...(scores.some((row) => row.failed_accessibility_audits.length) ? [''] : []),
  'Lighthouse ' + scores[0].version + ' applies simulated conditions for each profile. Scores describe this local run.',
  '',
].join('\n');
await mkdir(output, { recursive: true });
await writeFile(resolve(output, 'lighthouse.json'), JSON.stringify({ url, scores }, null, 2) + '\n', 'utf8');
await writeFile(resolve(output, 'lighthouse.md'), report, 'utf8');
process.stdout.write(report);
