import { useQuery } from '@tanstack/react-query';
import {
  ArrowUpRight, BookOpen, ChartNoAxesCombined, CircleHelp, Cloud, CloudLightning, CloudRain,
  History, LayoutDashboard, MapPin, MessageSquareText, Moon, Sun, Sunset,
} from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, NavLink, Route, Routes, useLocation, useSearchParams } from 'react-router-dom';
import { api, replayDate } from './api';
import { day, india, validDate } from './format';
import { Dashboard } from './dashboard/Dashboard';
import { Loading } from './shared';
import { WeatherBackground } from './weather/WeatherBackground';
import {
  deriveWeatherScene, getTimeOfDay, sectionFromPath, timeOfDayLabel,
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
  { to: '/chat', name: 'Weather Chat', icon: MessageSquareText },
  { to: '/evaluation', name: 'Model Evaluation', icon: ChartNoAxesCombined },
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
    return saved == null ? true : saved === 'dark';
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
  const activeIndex = Math.max(0, navigation.findIndex((item) => item.to === pathname));
  const section = navigation.find((item) => item.to === pathname)?.name;
  const activeSection = sectionFromPath(pathname);

  const prevIndexRef = useRef(activeIndex);
  const direction = activeIndex === prevIndexRef.current ? 'none' : activeIndex > prevIndexRef.current ? 'forward' : 'backward';
  useEffect(() => {
    prevIndexRef.current = activeIndex;
  }, [activeIndex]);

  const navRef = useRef<HTMLElement | null>(null);
  const [indicator, setIndicator] = useState({ left: 0, width: 0, ready: false });

  const syncIndicator = useCallback(() => {
    const nav = navRef.current;
    if (!nav) return;
    const active = nav.querySelector<HTMLElement>('a[aria-current="page"]');
    if (!active) {
      setIndicator((prev) => (prev.ready ? { ...prev, ready: false } : prev));
      return;
    }
    setIndicator({ left: active.offsetLeft, width: active.offsetWidth, ready: true });
  }, []);

  useLayoutEffect(() => {
    syncIndicator();
  }, [pathname, syncIndicator]);

  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    window.addEventListener('resize', syncIndicator);
    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(syncIndicator);
      observer.observe(nav);
    }
    return () => {
      window.removeEventListener('resize', syncIndicator);
      observer?.disconnect();
    };
  }, [syncIndicator]);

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
    document.title = section ? section + ' | MonsoonPulse' : 'MonsoonPulse';
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' });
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
      <WeatherBackground scene={activeScene} timeOfDay={activeTimeOfDay} section={activeSection} />
      <a href="#main" className="skip-link">Skip to content</a>
      <div className="app-shell">
        <header className="macos-dock-shell">
          <div className="macos-dock">
            <div className="dock-brand-group">
              <Link to="/" className="brand">
                <span className="brand-mark"><CloudRain aria-hidden="true" size={20} /></span>
                <span>Monsoon<b>Pulse</b><small>Weather intelligence</small></span>
              </Link>
              <span className="dock-location" title={india}>
                <MapPin size={13} aria-hidden="true" />
                <span>{india}</span>
              </span>
            </div>

            <nav aria-label="Main navigation" className="dock-nav" ref={navRef}>
              {indicator.ready && (
                <span
                  className="dock-indicator"
                  aria-hidden="true"
                  style={{
                    width: `${indicator.width}px`,
                    transform: `translate3d(${indicator.left}px, 0, 0)`,
                  }}
                />
              )}
              {navigation.map(({ to, name, icon: Icon }) => (
                <NavLink to={to} end={to === '/'} key={to}>
                  <Icon size={16} aria-hidden="true" />
                  <span>{name}</span>
                </NavLink>
              ))}
            </nav>

            <div className="dock-actions">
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
              <a
                href={imd}
                target="_blank"
                rel="noreferrer"
                className="imd-pill"
                title="Official India Meteorological Department warnings"
                aria-label="Official IMD warnings"
              >
                <CircleHelp size={15} aria-hidden="true" />
                <span>IMD</span>
                <ArrowUpRight size={13} aria-hidden="true" />
              </a>
              <button
                type="button"
                className="icon-button dock-theme-btn"
                aria-label={dark ? 'Use light theme' : 'Use dark theme'}
                onClick={() => setDark(!dark)}
              >
                {dark ? <Sun size={17} aria-hidden="true" /> : <Moon size={17} aria-hidden="true" />}
              </button>
            </div>
          </div>
        </header>

        <div className="workspace">
          <main id="main" className="workspace-content" tabIndex={-1}>
            {displayedIssue && (
              <div className="replay-banner">
                <History size={18} aria-hidden="true" />
                <span><strong>{demo ? 'Historical demo' : 'Historical replay'}</strong> <span className="replay-divider" aria-hidden="true">·</span> Issue date {day(displayedIssue, true)}</span>
                {!explicitIssue && <span className="replay-note">Archived IMD data</span>}
              </div>
            )}
            <div key={pathname} className="route-stage" data-direction={direction}>
              <Suspense fallback={<Loading label="Loading page" />}>
                <Routes>
                  <Route path="/" element={<Dashboard demo={!!displayedIssue} issue={displayedIssue} onDistrict={setDistrict} />} />
                  <Route path="/chat" element={<Chat key={issue || 'live'} issue={issue} defaultRegion={district} />} />
                  <Route path="/evaluation" element={<EvaluationPage demo={demo} />} />
                  <Route path="/methodology" element={<Methodology />} />
                  <Route path="*" element={<div className="page-heading"><h1>Page unavailable</h1><Link to="/">Open the dashboard</Link></div>} />
                </Routes>
              </Suspense>
            </div>
            <footer className="app-footer">
              <span>Decision support prototype. Follow official IMD warnings.</span>
              <div className="footer-links">
                <a href={imd} target="_blank" rel="noreferrer">Official IMD warnings <ArrowUpRight size={14} aria-hidden="true" /></a>
                <Link to="/methodology">Data and methodology <ArrowUpRight size={14} aria-hidden="true" /></Link>
              </div>
            </footer>
          </main>
        </div>
      </div>
      <div className="toast-region" role="status" aria-live="polite">{toast && <span>{toast}</span>}</div>
    </>
  );
}
