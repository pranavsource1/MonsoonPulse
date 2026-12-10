import type { RunResult } from '../types';

export type WeatherMood = 'clear' | 'cloudy' | 'rain' | 'storm';
export type TimeOfDay = 'day' | 'twilight' | 'night';
export type AppSection = 'dashboard' | 'chat' | 'evaluation' | 'methodology';

export type SectionAtmosphere = {
  sunX: number;
  sunY: number;
  moonX: number;
  moonY: number;
  cloudOffsetX: number;
  cloudOffsetY: number;
};

const SECTION_ATMOSPHERE: Record<AppSection, SectionAtmosphere> = {
  dashboard: { sunX: 0.44, sunY: 0.28, moonX: 0.40, moonY: 0.27, cloudOffsetX: -0.22, cloudOffsetY: 0.0 },
  chat: { sunX: 0.10, sunY: 0.32, moonX: 0.08, moonY: 0.30, cloudOffsetX: 0.16, cloudOffsetY: 0.04 },
  evaluation: { sunX: -0.24, sunY: 0.27, moonX: -0.22, moonY: 0.26, cloudOffsetX: 0.52, cloudOffsetY: -0.02 },
  methodology: { sunX: -0.50, sunY: 0.23, moonX: -0.46, moonY: 0.22, cloudOffsetX: 0.86, cloudOffsetY: 0.03 },
};

export function sectionFromPath(pathname: string): AppSection {
  if (pathname.startsWith('/chat')) return 'chat';
  if (pathname.startsWith('/evaluation')) return 'evaluation';
  if (pathname.startsWith('/methodology')) return 'methodology';
  return 'dashboard';
}

export function getSectionAtmosphere(section: AppSection): SectionAtmosphere {
  return SECTION_ATMOSPHERE[section];
}

export type WeatherScene = {
  mood: WeatherMood;
  rainIntensity: number;
  cloudCover: number;
  lightning: number;
  label: string;
};

/** Determine day / twilight / night from the current local (or IST) hour. */
export function getTimeOfDay(date: Date = new Date()): TimeOfDay {
  const hour = date.getHours();
  if (hour >= 6 && hour < 17) return 'day';
  if ((hour >= 5 && hour < 6) || (hour >= 17 && hour < 19)) return 'twilight';
  return 'night';
}

export function timeOfDayLabel(timeOfDay: TimeOfDay): string {
  if (timeOfDay === 'day') return 'Day';
  if (timeOfDay === 'twilight') return 'Twilight';
  return 'Night';
}

const heavyCategories = new Set(['heavy', 'very_heavy', 'extremely_heavy']);
const wetPhases = new Set(['onset', 'active']);

function clamp(value: number, min = 0, max = 1): number {
  return Math.min(max, Math.max(min, value));
}

/** Derive the 3D atmospheric scene from the latest forecast and monsoon status. */
export function deriveWeatherScene(
  forecast?: RunResult | null,
  status?: RunResult | null,
): WeatherScene {
  const first = forecast?.forecasts?.[0];
  const observed = status?.observations?.[0];
  const phase = status?.phase?.phase;

  const forecastMm = first?.median_mm ?? 0;
  const observedMm = observed?.rainfall_mm ?? 0;
  const rainMm = Math.max(forecastMm, observedMm);
  const heavyProb = first?.heavy_probability ?? 0;
  const category = first?.median_category ?? '';

  if (rainMm >= 35 || heavyProb >= 0.45 || heavyCategories.has(category)) {
    const intensity = clamp(0.68 + (rainMm - 35) / 110 + heavyProb * 0.25, 0.68, 1);
    return {
      mood: 'storm',
      rainIntensity: intensity,
      cloudCover: 0.96,
      lightning: clamp(0.35 + heavyProb * 0.65, 0.35, 1),
      label: 'Heavy storm',
    };
  }

  if (rainMm >= 2.5 || heavyProb >= 0.18) {
    const intensity = clamp(0.28 + (rainMm - 2.5) / 45 + heavyProb * 0.35, 0.28, 0.72);
    return {
      mood: 'rain',
      rainIntensity: intensity,
      cloudCover: clamp(0.72 + intensity * 0.2, 0.72, 0.92),
      lightning: 0,
      label: 'Rain',
    };
  }

  if (rainMm >= 0.3 || heavyProb >= 0.06 || (phase != null && wetPhases.has(phase))) {
    return {
      mood: 'cloudy',
      rainIntensity: 0,
      cloudCover: 0.84,
      lightning: 0,
      label: 'Overcast · Pre-rain',
    };
  }

  return {
    mood: 'clear',
    rainIntensity: 0,
    cloudCover: 0.44,
    lightning: 0,
    label: 'Clear',
  };
}
