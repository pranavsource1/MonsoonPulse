import { describe, expect, it } from 'vitest';
import {
  deriveWeatherScene,
  getSectionAtmosphere,
  getTimeOfDay,
  sectionFromPath,
} from '../src/weather/weatherScene';
import type { ForecastDay, RunResult } from '../src/types';

function makeResult(overrides: Partial<ForecastDay> = {}, phase?: string, observedMm?: number): RunResult {
  const forecast: ForecastDay = {
    district_id: 'karnataka/mysuru',
    issue_date: '2021-08-01',
    valid_date: '2021-08-02',
    lead: 1,
    model: 'xgb',
    point_mm: 0,
    low_mm: 0,
    median_mm: 0,
    high_mm: 0,
    heavy_probability: 0,
    median_category: 'below_heavy',
    ...overrides,
  };
  return {
    run_id: 'test',
    created_at: '2021-08-01T00:00:00Z',
    outcome: 'APPROVED',
    region: 'karnataka/mysuru',
    requested_issue_date: '2021-08-01',
    source_issue_date: '2021-08-01',
    source: 'IMD',
    historical: false,
    data_freshness: { status: 'current', observed_at: null },
    notices: [],
    forecasts: [forecast],
    phase: phase
      ? {
          region: 'karnataka',
          date: '2021-08-01',
          phase,
          rule_phase: phase,
          mode: 'FULL_CRITERIA',
          confidence: 0.9,
          criteria: [],
          caveats: [],
        }
      : null,
    observations:
      observedMm != null
        ? [{ district_id: 'karnataka/mysuru', date: '2021-08-01', rainfall_mm: observedMm, high_c: 28, low_c: 21 }]
        : undefined,
    advisory: null,
    assessment: { checks: [], confidence: 0.9, components: {} },
  };
}

describe('deriveWeatherScene', () => {
  it('returns clear when rainfall and probability are minimal', () => {
    const scene = deriveWeatherScene(makeResult({ median_mm: 0.1, heavy_probability: 0.01 }));
    expect(scene.mood).toBe('clear');
    expect(scene.rainIntensity).toBe(0);
  });

  it('returns cloudy (dark before-rain vibe) on overcast or active-monsoon dry days', () => {
    const scene = deriveWeatherScene(
      makeResult({ median_mm: 0.8, heavy_probability: 0.07 }),
      makeResult({}, 'active'),
    );
    expect(scene.mood).toBe('cloudy');
    expect(scene.rainIntensity).toBe(0);
    expect(scene.cloudCover).toBeGreaterThan(0.75);
  });

  it('returns rain when rainfall meets rainy-day threshold', () => {
    const scene = deriveWeatherScene(makeResult({ median_mm: 12.4, heavy_probability: 0.22 }));
    expect(scene.mood).toBe('rain');
    expect(scene.rainIntensity).toBeGreaterThan(0.25);
    expect(scene.lightning).toBe(0);
  });

  it('returns storm with lightning on heavy monsoon downpours', () => {
    const scene = deriveWeatherScene(
      makeResult({ median_mm: 72, heavy_probability: 0.65, median_category: 'heavy' }),
    );
    expect(scene.mood).toBe('storm');
    expect(scene.rainIntensity).toBeGreaterThan(0.65);
    expect(scene.lightning).toBeGreaterThan(0.3);
  });
});

describe('getTimeOfDay', () => {
  it('classifies day, twilight, and night hours', () => {
    expect(getTimeOfDay(new Date(2026, 5, 10, 12, 0))).toBe('day');
    expect(getTimeOfDay(new Date(2026, 5, 10, 18, 0))).toBe('twilight');
    expect(getTimeOfDay(new Date(2026, 5, 10, 22, 0))).toBe('night');
    expect(getTimeOfDay(new Date(2026, 5, 10, 3, 0))).toBe('night');
  });
});

describe('section atmosphere parallax', () => {
  it('maps routes to sections and moves celestial bodies opposite to clouds', () => {
    expect(sectionFromPath('/')).toBe('dashboard');
    expect(sectionFromPath('/chat')).toBe('chat');
    expect(sectionFromPath('/evaluation')).toBe('evaluation');
    expect(sectionFromPath('/methodology')).toBe('methodology');

    const dash = getSectionAtmosphere('dashboard');
    const chat = getSectionAtmosphere('chat');
    const evalSec = getSectionAtmosphere('evaluation');
    const method = getSectionAtmosphere('methodology');

    expect(dash.sunX).toBeGreaterThan(chat.sunX);
    expect(chat.sunX).toBeGreaterThan(evalSec.sunX);
    expect(evalSec.sunX).toBeGreaterThan(method.sunX);

    expect(dash.moonX).toBeGreaterThan(chat.moonX);
    expect(chat.moonX).toBeGreaterThan(evalSec.moonX);
    expect(evalSec.moonX).toBeGreaterThan(method.moonX);

    expect(dash.cloudOffsetX).toBeLessThan(chat.cloudOffsetX);
    expect(chat.cloudOffsetX).toBeLessThan(evalSec.cloudOffsetX);
    expect(evalSec.cloudOffsetX).toBeLessThan(method.cloudOffsetX);
  });
});
