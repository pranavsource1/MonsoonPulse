import { useQuery } from '@tanstack/react-query';
import {
  ArrowUpRight, BookOpen, ChartNoAxesCombined, CircleHelp, Cloud, CloudLightning, CloudRain,
  History, LayoutDashboard, MapPin, MessageSquareText, Moon, Sun, Sunset,
} from 'lucide-react';
import { lazy, Suspense, useEffect, useState } from 'react';
import { Link, NavLink, Route, Routes, useLocation, useSearchParams } from 'react-router-dom';
import { api, replayDate } from './api';
import { day, india, validDate } from './format';
import { Dashboard } from './dashboard/Dashboard';
import { Loading } from './shared';
import { WeatherBackground } from './weather/WeatherBackground';
import {
  deriveWeatherScene, getTimeOfDay, timeOfDayLabel,
  type TimeOfDay, type WeatherMood, type WeatherScene,
} from './weather/weatherScene';

const Chat = lazy(() => import('./Chat'));
const EvaluationPage = lazy(() => import('./Evaluation'));
const Methodology = lazy(() => import('./Methodology'));
const demoDefault = import.meta.env.VITE_DEMO_MODE === 'true';

function readPreference(key: string) {
  try {
    return localStorage.getItem('monsoon-' + key);
  } catch {
    return null;
  }
}
function writePreference(key: string, value: string) {
  try {
    localStorage.setItem('monsoon-' + key, value);
  } catch {
    // Keep the current session usable when browser storage is unavailable.
  }
}

const navigation = [
  { to: '/', name: 'Dashboard', icon: LayoutDashboard },
  { to: '/chat', name: 'Weather chat', icon: MessageSquareText },
  { to: '/evaluation', name: 'Model evaluation', icon: ChartNoAxesCombined },
  { to: '/methodology', name: 'Methodology', icon: BookOpen },
];
export const imd = 'https://mausam.imd.gov.in/';

const moodPreviews: Record<WeatherMood, WeatherScene> = {
  clear: { mood: 'clear', rainIntensity: 0, cloudCover: 0.26, lightning: 0, label: 'Clear' },
  cloudy: { mood: 'cloudy', rainIntensity: 0, cloudCover: 0.86, lightning: 0, label: 'Overcast · Pre-rain' },
  rain: { mood: 'rain', rainIntensity: 0.55, cloudCover: 0.84, lightning: 0, label: 'Rain' },
  storm: { mood: 'storm', rainIntensity: 0.92, cloudCover: 0.96, lightning: 0.75, label: 'Heavy storm' },
};
const moodCycle: (WeatherMood | 'auto')[] = ['auto', 'cloudy', 'rain', 'storm', 'clear'];
const timeCycle: (TimeOfDay | 'auto')[] = ['auto', 'day', 'twilight', 'night'];

function WeatherIcon({ mood }: { mood: WeatherMood }) {
  if (mood === 'storm') return <CloudLightning size={15} aria-hidden="true" />;
  if (mood === 'rain') return <CloudRain size={15} aria-hidden="true" />;
  if (mood === 'cloudy') return <Cloud size={15} aria-hidden="true" />;
  return <Sun size={15} aria-hidden="true" />;
}

function TimeIcon({ timeOfDay }: { timeOfDay: TimeOfDay }) {
  if (timeOfDay === 'night') return <Moon size={15} aria-hidden="true" />;
  if (timeOfDay === 'twilight') return <Sunset size={15} aria-hidden="true" />;
  return <Sun size={15} aria-hidden="true" />;
}

export function App() {
  const [demo, setDemo] = useState(() => {
    const saved = readPreference('demo');
    return saved == null ? demoDefault : saved === 'true';
  });
  const [dark, setDark] = useState(() => {
    const saved = readPreference('theme');
    return saved == null ? window.matchMedia('(prefers-color-scheme: dark)').matches : saved === 'dark';
  });
  const [toast, setToast] = useState('');
  const [district, setDistrict] = useState('karnataka/mysuru');
  const [weatherOverride, setWeatherOverride] = useState<WeatherMood | 'auto'>('auto');
  const [liveTimeOfDay, setLiveTimeOfDay] = useState<TimeOfDay>(() => getTimeOfDay());
  const [timeOverride, setTimeOverride] = useState<TimeOfDay | 'auto'>('auto');
  const { pathname } = useLocation();
  const [params, setParams] = useSearchParams();
  const explicitIssue = pathname === '/' ? validDate(params.get('issue')) : undefined;
  const issue = demo ? replayDate : undefined;
  const displayedIssue = explicitIssue || issue;
  const section = navigation.find((item) => item.to === pathname)?.name;

  useEffect(() => {
    const timer = window.setInterval(() => setLiveTimeOfDay(getTimeOfDay()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const forecastQuery = useQuery({
    queryKey: ['dashboard', 'forecast', district, displayedIssue],
    queryFn: ({ signal }) => api.weather('forecast', district, displayedIssue, signal),
  });
  const statusQuery = useQuery({
    queryKey: ['dashboard', 'status', district, displayedIssue],
    queryFn: ({ signal }) => api.weather('status', district, displayedIssue, signal),
  });
  const liveScene = deriveWeatherScene(forecastQuery.data?.data, statusQuery.data?.data);
  const activeScene = weatherOverride === 'auto' ? liveScene : moodPreviews[weatherOverride];
  const activeTimeOfDay = timeOverride === 'auto' ? liveTimeOfDay : timeOverride;

  function cycleWeatherPreview() {
    const idx = moodCycle.indexOf(weatherOverride);
    const next = moodCycle[(idx + 1) % moodCycle.length];
    setWeatherOverride(next);
    setToast(next === 'auto' ? `Live weather sky: ${liveScene.label}` : `Sky preview: ${moodPreviews[next].label}`);
  }

  function cycleTimePreview() {
    const idx = timeCycle.indexOf(timeOverride);
    const next = timeCycle[(idx + 1) % timeCycle.length];
    setTimeOverride(next);
    setToast(next === 'auto' ? `Live time of day: ${timeOfDayLabel(liveTimeOfDay)}` : `Time preview: ${timeOfDayLabel(next)}`);
  }

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    writePreference('theme', dark ? 'dark' : 'light');
  }, [dark]);
  useEffect(() => {
    document.title = section ? section + ' | Monsoon Atlas' : 'Monsoon Atlas';
    window.scrollTo({ top: 0 });
  }, [pathname, section]);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(''), 3400);
    return () => window.clearTimeout(timer);
  }, [toast]);

  function chooseMode(historical: boolean) {
    writePreference('demo', String(historical));
    setDemo(historical);
    if (explicitIssue) {
      const next = new URLSearchParams(params);
      next.delete('issue');
      setParams(next, { replace: true, preventScrollReset: true });
    }
    setToast(historical ? 'Historical demo enabled.' : 'Live weather enabled.');
  }

  return (
    <>
      <WeatherBackground scene={activeScene} timeOfDay={activeTimeOfDay} />
      <a href="#main" className="skip-link">Skip to content</a>
      <div className="app-shell">
        <aside className="sidebar">
          <Link to="/" className="brand">
            <span className="brand-mark"><CloudRain aria-hidden="true" size={23} /></span>
            <span>Monsoon <b>Atlas</b><small>Weather decision support</small></span>
          </Link>
          <nav aria-label="Main navigation" className="side-nav">
            {navigation.map(({ to, name, icon: Icon }) => (
              <NavLink to={to} end={to === '/'} key={to}>
                <Icon size={19} aria-hidden="true" /><span>{name}</span>
              </NavLink>
            ))}
          </nav>
          <div className="sidebar-bottom">
            <a href={imd} target="_blank" rel="noreferrer">
              <CircleHelp size={17} aria-hidden="true" /><span>Official IMD warnings</span>
              <ArrowUpRight size={14} aria-hidden="true" />
            </a>
          </div>
        </aside>
        <div className="workspace">
          <header className="topbar">
            <span className="top-location"><MapPin size={17} aria-hidden="true" />{india}</span>
            <div className="top-actions">
              <button
                type="button"
                className="weather-pill"
                onClick={cycleWeatherPreview}
                title="Active 3D weather sky (click to preview moods)"
                aria-label={`Weather background: ${activeScene.label}. Click to cycle preview`}
              >
                <WeatherIcon mood={activeScene.mood} />
                <span>{activeScene.label}</span>
                {weatherOverride !== 'auto' && <small>Preview</small>}
              </button>
              <button
                type="button"
                className="weather-pill"
                onClick={cycleTimePreview}
                title="Time of day sky (click to preview Day, Twilight, Night)"
                aria-label={`Time of day: ${timeOfDayLabel(activeTimeOfDay)}. Click to cycle preview`}
              >
                <TimeIcon timeOfDay={activeTimeOfDay} />
                <span>{timeOfDayLabel(activeTimeOfDay)}</span>
                {timeOverride !== 'auto' && <small>Preview</small>}
              </button>
              <div className="mode-picker" role="group" aria-label="Weather data mode">
                <button type="button" aria-pressed={!displayedIssue} onClick={() => chooseMode(false)}>Live</button>
                <button type="button" aria-pressed={!!displayedIssue} onClick={() => chooseMode(true)}>Historical demo</button>
              </div>
              <button type="button" className="icon-button" aria-label={dark ? 'Use light theme' : 'Use dark theme'} onClick={() => setDark(!dark)}>
                {dark ? <Sun size={19} aria-hidden="true" /> : <Moon size={19} aria-hidden="true" />}
              </button>
            </div>
          </header>
          <main id="main" className="workspace-content" tabIndex={-1}>
            {displayedIssue && (
              <div className="replay-banner">
                <History size={18} aria-hidden="true" />
                <span><strong>{demo ? 'Historical demo' : 'Historical replay'}</strong> <span className="replay-divider" aria-hidden="true">·</span> Issue date {day(displayedIssue, true)}</span>
                {!explicitIssue && <span className="replay-note">Archived IMD data</span>}
              </div>
            )}
            <Suspense fallback={<Loading label="Loading page" />}>
              <Routes>
                <Route path="/" element={<Dashboard demo={!!displayedIssue} issue={displayedIssue} onDistrict={setDistrict} />} />
                <Route path="/chat" element={<Chat key={issue || 'live'} issue={issue} defaultRegion={district} />} />
                <Route path="/evaluation" element={<EvaluationPage demo={demo} />} />
                <Route path="/methodology" element={<Methodology />} />
                <Route path="*" element={<div className="page-heading"><h1>Page unavailable</h1><Link to="/">Open the dashboard</Link></div>} />
              </Routes>
            </Suspense>
            <footer className="app-footer">
              <span>Decision support prototype. Follow official IMD warnings.</span>
              <Link to="/methodology">Data and methodology <ArrowUpRight size={14} aria-hidden="true" /></Link>
            </footer>
          </main>
        </div>
      </div>
      <div className="toast-region" role="status" aria-live="polite">{toast && <span>{toast}</span>}</div>
    </>
  );
}
