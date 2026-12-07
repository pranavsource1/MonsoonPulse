import {
  Area, Bar, BarChart, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { day, fixed } from '../format';
import type { ForecastDay } from '../types';

export default function ForecastChart({ days }: { days: ForecastDay[] }) {
  const data = days.map((item) => ({
    day: day(item.valid_date),
    interval: [Number(item.low_mm.toFixed(1)), Number(item.high_mm.toFixed(1))],
    median: Number(item.median_mm.toFixed(1)),
    probability: Number((item.heavy_probability * 100).toFixed(1)),
  }));
  const peak = Math.max(...data.map((item) => item.probability));
  const probabilityLimit = [1, 5, 10, 25, 50, 100].find((cap) => cap >= peak) ?? 100;
  const axes = { fontSize: 11, fill: 'var(--muted)' };
  const margin = { top: 10, left: 1, right: 19, bottom: 0 };
  return (
    <div className="forecast-charts">
      <div className="plot-heading">
        <strong>Rainfall <span>(mm)</span></strong>
        <span><i className="legend-line" />Median</span>
        <span><i className="legend-band" />80% interval</span>
      </div>
      <div className="rain-plot" role="img" aria-label="Seven-day median rainfall line and low-to-high interval. Open daily forecast values for the data table.">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={margin}>
            <CartesianGrid vertical={false} strokeDasharray="4 5" stroke="var(--line)" />
            <XAxis dataKey="day" tick={axes} tickLine={false} axisLine={false} interval={0} minTickGap={0} />
            <YAxis width={31} tick={axes} tickLine={false} axisLine={false} />
            <Tooltip contentStyle={{ background: 'var(--surface)', borderColor: 'var(--line)', color: 'var(--text)' }} />
            <Area dataKey="interval" name="80% interval" stroke="none" fill="var(--band)" fillOpacity={1} isAnimationActive={false} />
            <Line dataKey="median" name="Median (mm)" stroke="var(--chart)" strokeWidth={2.5}
              dot={{ r: 3.7, strokeWidth: 2, fill: 'var(--surface)' }} activeDot={{ r: 5 }} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="plot-heading"><strong>Heavy-rain probability <span>(%)</span></strong></div>
      <div className="probability-plot" role="img" aria-label="Heavy-rain probability by lead day. Open daily forecast values for the data table.">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={margin}>
            <CartesianGrid vertical={false} strokeDasharray="4 5" stroke="var(--line)" />
            <XAxis dataKey="day" tick={axes} tickLine={false} axisLine={false} interval={0} minTickGap={0} />
            <YAxis width={31} tick={axes} tickLine={false} axisLine={false} ticks={[0, probabilityLimit / 2, probabilityLimit]} domain={[0, probabilityLimit]} />
            <Tooltip formatter={(value) => fixed(Number(value), 1) + '%'} contentStyle={{ background: 'var(--surface)', borderColor: 'var(--line)', color: 'var(--text)' }} />
            <Bar dataKey="probability" name="Heavy-rain probability" maxBarSize={26} fill="var(--bar)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
