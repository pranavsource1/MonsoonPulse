import type { AlertRow, Persona } from './types';

export const personas: Record<Persona, string> = {
  farmer: 'Farmer',
  municipal_officer: 'Municipal officer',
  reservoir_operator: 'Reservoir operator',
  student_researcher: 'Student researcher',
};

const words = new Intl.DisplayNames(['en-IN'], { type: 'region', fallback: 'none' });
export const india = words.of('IN') || 'India';

export function label(value: string) {
  return value.replaceAll(/[_-]/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
}
export function validDate(value: string | null) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined;
  const date = new Date(value + 'T00:00:00Z');
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
    ? value : undefined;
}

export function day(value: string | null | undefined, year = false) {
  if (!value) return 'Unavailable';
  return new Intl.DateTimeFormat('en-IN', {
    day: 'numeric', month: 'short', ...(year ? { year: 'numeric' } : {}), timeZone: 'UTC',
  }).format(new Date(value.slice(0, 10) + 'T00:00:00Z'));
}
export function observedAt(value: string) {
  return new Intl.DateTimeFormat('en-IN', {
    day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit',
    timeZone: 'Asia/Kolkata', timeZoneName: 'short',
  }).format(new Date(value));
}
export function percent(value: number | null | undefined, digits = 0) {
  return value == null ? '—' : (value * 100).toFixed(digits) + '%';
}
export function fixed(value: number | null | undefined, digits = 1) {
  return value == null ? '—' : value.toFixed(digits);
}

export const risks = {
  unavailable: { text: 'No ranking', color: '#88988d' },
  below: { text: 'Below threshold', color: '#57927e' },
  watch: { text: 'Heavy-rain risk', color: '#d8aa40' },
  high: { text: 'Very heavy median', color: '#df7953' },
  severe: { text: 'Extremely heavy median', color: '#a16498' },
};
export function risk(row: AlertRow | undefined): keyof typeof risks {
  if (!row) return 'unavailable';
  if (row.median_category === 'extremely_heavy') return 'severe';
  if (row.median_category === 'very_heavy') return 'high';
  return row.meets_alert_threshold || row.median_category === 'heavy' ? 'watch' : 'below';
}
