import { useQuery } from '@tanstack/react-query';
import { Activity, ChartNoAxesCombined, ChevronDown, Clock3, FlaskConical, Gauge } from 'lucide-react';
import { useState } from 'react';
import {
  CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { api } from './api';
import { day, fixed, label, percent } from './format';
import { Empty, Failure, Loading, Saved, SectionTitle } from './shared';
import type { Evaluation, ForecastMetric, PhaseMetrics } from './types';

const displayModel: Record<string, string> = {
  climatology: 'Climatology', persistence: 'Persistence', rf: 'Random forest', xgb: 'XGBoost', lstm: 'LSTM',
};
const modelName = (id: string) => displayModel[id] || label(id);

function RainfallCharts({ metrics }: { metrics: ForecastMetric[] }) {
  const axes = { fontSize: 11, fill: 'var(--muted)' };
  const lines = [...metrics].sort((left, right) => left.lead - right.lead);
  const tooltip = { background: 'var(--surface)', borderColor: 'var(--line)', color: 'var(--text)' };
  return (
    <div className="evaluation-charts">
      <div>
        <h3>MAE skill by lead day</h3>
        <p>Positive values beat the comparison model.</p>
        <div className="evaluation-plot" role="img" aria-label="MAE skill compared with climatology and persistence. Values are given in the table below.">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={lines} margin={{ left: 0, right: 20, top: 12, bottom: 0 }}>
              <CartesianGrid vertical={false} strokeDasharray="4 5" stroke="var(--line)" />
              <XAxis dataKey="lead" axisLine={false} tickLine={false} tick={axes} tickFormatter={(value) => 'D' + value} />
              <YAxis width={48} axisLine={false} tickLine={false} tick={axes} tickFormatter={(value) => percent(value)} />
              <Tooltip formatter={(value) => percent(Number(value), 1)} contentStyle={tooltip} />
              <Legend />
              <ReferenceLine y={0} stroke="var(--muted)" />
              <Line name="vs climatology" dataKey="skill_vs_climatology" stroke="var(--chart)" strokeWidth={2.5} isAnimationActive={false} />
              <Line name="vs persistence" dataKey="skill_vs_persistence" stroke="var(--scatter)" strokeDasharray="5 4" strokeWidth={2.5} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div>
        <h3>Rainfall interval calibration</h3>
        <p>Observed coverage of the nominal 80% interval.</p>
        <div className="evaluation-plot" role="img" aria-label="Observed 80 percent interval coverage by lead day. Values are given in the table below.">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={lines} margin={{ left: 0, right: 20, top: 12, bottom: 0 }}>
              <CartesianGrid vertical={false} strokeDasharray="4 5" stroke="var(--line)" />
              <XAxis dataKey="lead" axisLine={false} tickLine={false} tick={axes} tickFormatter={(value) => 'D' + value} />
              <YAxis width={48} domain={[0, 1]} axisLine={false} tickLine={false} tick={axes} tickFormatter={(value) => percent(value)} />
              <Tooltip formatter={(value) => percent(Number(value), 1)} contentStyle={tooltip} />
              <ReferenceLine y={0.8} stroke="var(--muted)" strokeDasharray="5 4" />
              <Line name="Observed coverage" dataKey="coverage_80" stroke="var(--chart)" strokeWidth={2.5} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}

function RainfallMetrics({ forecast }: { forecast: NonNullable<Evaluation['prediction']> }) {
  const states = Array.from(new Set(forecast.test_metrics.map((row) => row.region))).sort();
  const [region, setRegion] = useState(states[0] || '');
  const [model, setModel] = useState('selected');
  const rows = (model === 'selected' ? forecast.selected_test_metrics :
    forecast.test_metrics.filter((row) => row.model === model)).filter((row) => row.region === region);

  return (
    <section className="card">
      <SectionTitle icon={<ChartNoAxesCombined size={20} />} title="Rainfall forecast performance"
        description={'Held-out years ' + forecast.test_years.join('–')} />
      <div className="metric-controls">
        <label>State<span className="select-wrap">
          <select value={region} onChange={(event) => setRegion(event.target.value)}>
            {states.map((id) => <option key={id} value={id}>{label(id)}</option>)}
          </select><ChevronDown size={15} aria-hidden="true" />
        </span></label>
        <label>Model<span className="select-wrap">
          <select value={model} onChange={(event) => setModel(event.target.value)}>
            <option value="selected">Validation-selected by lead</option>
            {forecast.candidates.map((id) => <option key={id} value={id}>{modelName(id)}</option>)}
          </select><ChevronDown size={15} aria-hidden="true" />
        </span></label>
      </div>
      {rows.length ? <>
        <RainfallCharts metrics={rows} />
        <div className="table-scroll metric-table" role="region" tabIndex={0} aria-label="Rainfall performance metrics">
          <table>
            <caption className="sr-only">Rainfall model performance for each forecast lead</caption>
            <thead><tr>
              <th scope="col">Lead</th><th scope="col">Model</th><th scope="col">MAE (mm)</th><th scope="col">RMSE (mm)</th><th scope="col">R²</th>
              <th scope="col">Coverage</th><th scope="col">Width (mm)</th><th scope="col">Skill vs clim.</th><th scope="col">Skill vs pers.</th>
              <th scope="col">POD</th><th scope="col">FAR</th><th scope="col">CSI</th><th scope="col">Brier</th>
            </tr></thead>
            <tbody>{rows.map((row) => <tr key={row.lead}>
              <th scope="row">Day {row.lead}</th><td>{modelName(row.model)}</td><td>{fixed(row.mae, 2)}</td><td>{fixed(row.rmse, 2)}</td><td>{fixed(row.r2, 2)}</td>
              <td>{percent(row.coverage_80, 1)}</td><td>{fixed(row.width_mm)}</td><td>{percent(row.skill_vs_climatology, 1)}</td><td>{percent(row.skill_vs_persistence, 1)}</td>
              <td>{percent(row.heavy_pod, 1)}</td><td>{percent(row.heavy_far, 1)}</td><td>{percent(row.heavy_csi, 1)}</td><td>{fixed(row.heavy_brier, 3)}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </> : <Empty>No saved scores for this combination.</Empty>}
    </section>
  );
}

function DetectionMetrics({ regions }: { regions: Record<string, PhaseMetrics> }) {
  const states = Object.keys(regions).sort();
  const [region, setRegion] = useState(states.includes('kerala') ? 'kerala' : states[0] || '');
  const selected = regions[region];
  const hybrid = selected?.hybrid;

  return (
    <section className="card">
      <SectionTitle icon={<Activity size={20} />} title="Monsoon phase detection" description="Hybrid rule and classifier output" />
      <div className="metric-controls"><label>Detection scope<span className="select-wrap">
        <select value={region} onChange={(event) => setRegion(event.target.value)}>
          {states.map((key) => <option key={key} value={key}>{label(key)}</option>)}
        </select><ChevronDown size={15} aria-hidden="true" />
      </span></label></div>
      {hybrid ? <>
        <p className="inline-note">Reference labels use {selected.source_for_phase_metrics}.</p>
        <div className="table-scroll matrix" role="region" tabIndex={0} aria-label="Phase confusion matrix">
          <table>
            <caption>Confusion matrix · Rows are reference phases</caption>
            <thead><tr><th scope="col">Reference ↓ / Predicted →</th>{selected.phase_labels.map((name) => <th key={name} scope="col">{label(name)}</th>)}</tr></thead>
            <tbody>{hybrid.confusion_matrix.map((row, i) => <tr key={i}>
              <th scope="row">{label(selected.phase_labels[i])}</th>
              {row.map((value, j) => <td className={i === j && value > 0 ? 'diagonal' : undefined} key={j}>{value.toLocaleString('en-IN')}</td>)}
            </tr>)}</tbody>
          </table>
        </div>
        <div className="table-scroll metric-table" role="region" tabIndex={0} aria-label="Per-phase precision and recall">
          <table>
            <caption>Per-phase scores</caption>
            <thead><tr><th scope="col">Phase</th><th scope="col">Precision</th><th scope="col">Recall</th><th scope="col">F1</th><th scope="col">Days</th></tr></thead>
            <tbody>{Object.entries(hybrid.per_phase).map(([phase, values]) => <tr key={phase}>
              <th scope="row">{label(phase)}</th><td>{percent(values.precision, 1)}</td><td>{percent(values.recall, 1)}</td><td>{fixed(values.f1, 2)}</td><td>{values.support}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </> : <Empty>No comparable phase labels are available for this scope.</Empty>}
    </section>
  );
}

export default function EvaluationPage({ demo }: { demo: boolean }) {
  const evaluation = useQuery({
    queryKey: ['evaluation', demo],
    queryFn: ({ signal }) => api.evaluation(demo, signal),
  });
  const data = evaluation.data?.data;
  return (
    <>
      <div className="page-heading route-heading"><h1>Model evaluation</h1><p>Held-out forecast scores, phase comparisons, and API timing.</p></div>
      {evaluation.isPending && <Loading label="Loading evaluation reports" />}
      {evaluation.error && <Failure error={evaluation.error} retry={() => { void evaluation.refetch(); }} />}
      {evaluation.data?.saved && <Saved />}
      {data && <div className="report-stack">
        {data.prediction ? <RainfallMetrics key={data.prediction.run_id} forecast={data.prediction} /> :
          <section className="card"><SectionTitle icon={<Gauge size={20} />} title="Rainfall forecast performance" /><Empty>The prediction report is unavailable.</Empty></section>}
        {data.detection ? <DetectionMetrics key={data.detection.run_id} regions={data.detection.regions} /> :
          <section className="card"><SectionTitle icon={<Activity size={20} />} title="Monsoon phase detection" /><Empty>The detection report is unavailable.</Empty></section>}
        <section className="card">
          <SectionTitle icon={<FlaskConical size={20} />} title="Pipeline ablation"
            description="Verified workflow, standalone predictor, and single-prompt LLM" />
          {data.ablation?.rows.length ? (<>
            <p className="inline-note">{data.ablation.baseline_model
              ? "Tool-free model " + data.ablation.baseline_model + ". "
              : "Tool-free model results are unavailable. "}
              {data.ablation.manual_reviewer ? "Human actionability ratings recorded." : "Human actionability ratings pending."}
            </p>
            <div className="table-scroll" role="region" tabIndex={0} aria-label="Ablation scores">
              <table>
                <thead><tr><th scope="col">Variant</th><th scope="col">Cases</th><th scope="col">Numeric faithfulness</th><th scope="col">Citation validity</th><th scope="col">Consistency</th><th scope="col">Actionability</th><th scope="col">Median latency (ms)</th></tr></thead>
                <tbody>{data.ablation.rows.map((row) => <tr key={row.variant}>
                  <th scope="row">{label(row.variant)}</th><td>{row.n}</td><td>{percent(row.numeric_faithfulness, 1)}</td><td>{percent(row.citation_validity, 1)}</td><td>{percent(row.internal_consistency, 1)}</td><td>{fixed(row.actionability)}</td><td>{fixed(row.latency_ms)}</td>
                </tr>)}</tbody>
              </table>
            </div>
          </>) : <Empty>No ablation results have been published yet.</Empty>}
        </section>
        <section className="card">
          <SectionTitle icon={<Clock3 size={20} />} title="API latency" description={data.latency && 'Archive issue date ' + day(data.latency.issue_date, true) || undefined} />
          {data.latency ? <>
            <p className="inline-note">{data.latency.workload} · Target p95 {fixed(data.latency.target_ms / 1000, 0)} s</p>
            <div className="table-scroll" role="region" tabIndex={0} aria-label="API latency metrics">
              <table>
                <thead><tr><th scope="col">Operation</th><th scope="col">Samples</th><th scope="col">Median (ms)</th><th scope="col">p95 (ms)</th></tr></thead>
                <tbody>{Object.entries(data.latency.endpoints).map(([name, speed]) => <tr key={name}>
                  <th scope="row">{label(name)}</th><td>{speed.n}</td><td>{fixed(speed.median_ms)}</td><td>{fixed(speed.p95_ms)}</td>
                </tr>)}</tbody>
              </table>
            </div>
          </> : <Empty>The latency report is unavailable.</Empty>}
        </section>
      </div>}
    </>
  );
}
