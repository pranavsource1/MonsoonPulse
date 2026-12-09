import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';

async function checkAccessibility(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
  expect(result.violations.map((violation) => ({
    rule: violation.id,
    targets: violation.nodes.map((node) => node.target),
  }))).toEqual([]);
}

async function checkViewport(page: Page) {
  expect(await page.evaluate(() =>
    document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1,
  )).toBe(true);
}

async function preferReplay(page: Page) {
  await page.addInitScript(() => {
    if (localStorage.getItem('monsoon-demo') == null) localStorage.setItem('monsoon-demo', 'true');
  });
}

test('dashboard uses real archived weather and supports keyboard inspection', async ({ page }, info) => {
  await preferReplay(page);
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Weather dashboard' })).toBeVisible();
  const forecast = page.getByRole('region', { name: 'Rainfall forecast' });
  await expect(forecast.getByText('Mysuru, Karnataka')).toBeVisible();
  await expect(forecast.getByRole('img', { name: /Seven-day median/ }).locator('.recharts-line-curve')).toBeVisible();
  await expect(page.getByRole('group', { name: 'District choropleth map' }).locator('path').first()).toBeVisible();
  await expect(page.getByRole('button', { name: 'Why this advice?' })).toBeVisible();
  await checkViewport(page);
  await checkAccessibility(page);
  await page.screenshot({ path: info.outputPath('dashboard.png'), fullPage: true });

  await page.getByRole('combobox', { name: 'State', exact: true }).selectOption('kerala');
  await expect(page.getByRole('combobox', { name: 'District', exact: true })).toHaveValue('kerala/wayanad');
  await expect(forecast.getByText('Wayanad, Kerala')).toBeVisible();
  await forecast.getByText('Daily forecast values').press('Enter');
  await expect(forecast.getByRole('row')).toHaveCount(8);
  await page.getByRole('combobox', { name: 'Inspect district' }).selectOption('kerala/idukki');
  await expect(forecast.getByText('Idukki, Kerala')).toBeVisible();

  const audit = page.getByRole('button', { name: 'Why this advice?' });
  await audit.press('Enter');
  const dialog = page.getByRole('dialog', { name: 'Why this advice?' });
  await expect(dialog.getByRole('heading', { name: 'Verifier checks' })).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Close audit trace' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(audit).toBeFocused();
  await page.getByRole('button', { name: 'Use dark theme' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await checkAccessibility(page);
});

test('chat streams verified weather, follows context and cites its guidance', async ({ page }) => {
  await preferReplay(page);
  await page.goto('/chat');
  const field = page.getByRole('textbox', { name: 'Weather question' });
  await page.getByRole('button', { name: 'Will it rain heavily in Mysuru this week?' }).click();
  await expect(field).toHaveValue('Will it rain heavily in Mysuru this week?');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.getByText(/median rainfall forecast/)).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open dashboard' })).toHaveAttribute('href', '/?state=karnataka&district=karnataka%2Fmysuru&issue=2021-08-01');
  await field.fill('How can I protect my maize crop from heavy rain?');
  await page.getByRole('button', { name: 'Send' }).click();
  const reply = page.getByRole('article', { name: 'Weather reply' }).last();
  await expect(reply.locator('.citation').first()).toBeVisible({ timeout: 20_000 });
  await reply.locator('.citation summary').first().click();
  await expect(reply.getByRole('link', { name: 'Open source' }).first()).toBeVisible();
  await field.fill('hi');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.getByText('Chat guidance', { exact: true })).toBeVisible();
  await checkViewport(page);
  await checkAccessibility(page);
});

test('evaluation and methodology render saved reports and responsive layouts', async ({ page }) => {
  const response = page.waitForResponse((item) => item.url().endsWith('/api/v1/evaluation'));
  await page.goto('/evaluation');
  const report = await (await response).json();
  await expect(page.getByText('Held-out years ' + report.prediction.test_years.join('–'))).toBeVisible();
  await expect(page.getByRole('table', { name: 'Rainfall model performance for each forecast lead' }).getByRole('row')).toHaveCount(8);
  await expect(page.getByRole('table', { name: /Confusion matrix/ })).toBeVisible();
  if (report.ablation?.rows.length) {
    const ablation = page.getByRole('region', { name: 'Ablation scores' });
    await expect(ablation.getByRole('row')).toHaveCount(report.ablation.rows.length + 1);
  } else {
    await expect(page.getByText('No ablation results have been published yet.')).toBeVisible();
  }
  await checkViewport(page);
  await checkAccessibility(page);
  await page.getByRole('link', { name: 'Methodology', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'How a request is processed' })).toBeVisible();
  await checkViewport(page);
  await checkAccessibility(page);
});

test('demo reloads saved weather when the API is unreachable', async ({ page }) => {
  await preferReplay(page);
  await page.goto('/');
  const forecast = page.getByRole('region', { name: 'Rainfall forecast' });
  await expect(forecast.getByText('Median · 2 Aug')).toBeVisible();
  await page.route('**/api/v1/**', (route) => route.abort());
  await page.reload();
  await expect(forecast.getByText('Saved replay from this browser')).toBeVisible();
  await expect(forecast.getByText('Median · 2 Aug')).toBeVisible();
  await page.getByRole('button', { name: 'Live', exact: true }).click();
  await expect(page.getByRole('alert').getByText('Couldn’t load weather data')).toBeVisible();
});

test('Live clears a dated replay and chat uses the selected district', async ({ page }) => {
  test.skip(process.env.MONSOON_E2E_LIVE !== '1', 'Uses the real Open-Meteo feed.');
  await page.goto('/?state=kerala&district=kerala%2Fwayanad&issue=2021-08-01');
  const forecast = page.getByRole('region', { name: 'Rainfall forecast' });
  await expect(forecast.getByText('Median · 2 Aug')).toBeVisible();
  const fresh = page.waitForResponse((r) =>
    r.url().endsWith('/api/v1/forecast/kerala/wayanad') && r.ok());
  await page.getByRole('button', { name: 'Live', exact: true }).click();
  const result = await (await fresh).json();
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
  const expected = new Date(today + 'T00:00:00Z');
  expected.setUTCDate(expected.getUTCDate() - 1);
  expect(result.source_issue_date).toBe(expected.toISOString().slice(0, 10));
  expect(result.historical).toBe(false);
  expect(result.forecasts).toHaveLength(7);
  await expect(forecast.getByText('Median · 2 Aug')).toHaveCount(0);
  expect(new URL(page.url()).searchParams.has('issue')).toBe(false);
  await expect(page.getByText('Daily rainfall estimate', { exact: false })).toBeVisible();
  await page.getByRole('link', { name: 'Weather chat' }).click();
  await page.getByRole('textbox', { name: 'Weather question' }).fill('How is the weather tomorrow?');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.getByText('In Wayanad on ' + result.forecasts[1].valid_date, { exact: false })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open dashboard' })).not.toHaveAttribute('href', /issue=/);
  await page.getByRole('button', { name: 'Historical demo', exact: true }).click();
  await expect(page.getByRole('article', { name: 'Weather reply' })).toHaveCount(0);
});
