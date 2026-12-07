import { useQuery } from '@tanstack/react-query';
import { ChartNoAxesCombined, ChevronDown, CloudRain, Droplets } from 'lucide-react';
import { lazy, Suspense } from 'react';
import { api } from '../api';
import { day, fixed, percent } from '../format';
import { Empty, Failure, FreshnessNote, GraphFallback, Loading, Saved, SectionTitle } from '../shared';
import type { District } from '../types';

const ForecastChart = lazy(() => import('./ForecastChart'));

export function ForecastCard({ district, issue }: { district: District; issue?: string }) {
  const forecast = useQuery({
    queryKey: ['dashboard', 'forecast', district.id, issue],
    queryFn: ({ signal }) => api.weather('forecast', district.id, issue, signal),
  });
  const result = forecast.data?.data;
  const days = result?.forecasts;
  const first = days?.[0];

  return (
    <section className="card forecast-card" aria-label="Rainfall forecast">
      <SectionTitle icon={<ChartNoAxesCombined size={21} />} title="7-day rainfall forecast" description={district.name + ', ' + district.state} />
      {forecast.isPending && <Loading label="Loading rainfall forecast" />}
      {forecast.error && <Failure error={forecast.error} retry={() => { void forecast.refetch(); }} />}
      {forecast.data?.saved && <Saved />}
      {result && <FreshnessNote result={result} />}
      {result?.outcome === 'FALLBACK' && <GraphFallback result={result} />}
      {result && result.outcome !== 'FALLBACK' && !first && <Empty>No verified lead days available.</Empty>}
      {first && days && (
        <>
          <div className="forecast-kpis">
            <div>
              <span className="stat-icon"><CloudRain size={17} aria-hidden="true" /></span>
              <div><span className="stat-label">Median · {day(first.valid_date)}</span><strong>{fixed(first.median_mm)} <small>mm</small></strong></div>
            </div>
            <div>
              <span className="stat-icon chance-icon"><Droplets size={17} aria-hidden="true" /></span>
              <div><span className="stat-label">Heavy rain · {day(first.valid_date)}</span><strong>{percent(first.heavy_probability, 1)}</strong></div>
            </div>
          </div>
          <Suspense fallback={<div className="chart-placeholder"><Loading label="Loading forecast charts" /></div>}>
            <ForecastChart days={days} />
          </Suspense>
          <details className="details-block">
            <summary>Daily forecast values <ChevronDown size={16} aria-hidden="true" /></summary>
            <div className="table-scroll" tabIndex={0} role="region" aria-label="Daily forecast table">
              <table>
                <caption className="sr-only">Daily district rainfall in millimetres and heavy-rain probability</caption>
                <thead><tr><th scope="col">Day</th><th scope="col">Low</th><th scope="col">Median</th><th scope="col">High</th><th scope="col">Heavy rain</th></tr></thead>
                <tbody>{days.map((item) => (
                  <tr key={item.lead}><th scope="row">{day(item.valid_date)}</th><td>{fixed(item.low_mm)}</td><td>{fixed(item.median_mm)}</td><td>{fixed(item.high_mm)}</td><td>{percent(item.heavy_probability, 1)}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  );
}
