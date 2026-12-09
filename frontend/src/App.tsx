import {
  ArrowUpRight, BookOpen, ChartNoAxesCombined, CircleHelp, CloudRain,
  History, LayoutDashboard, MapPin, MessageSquareText, Moon, Sun,
} from 'lucide-react';
import { lazy, Suspense, useEffect, useState } from 'react';
import { Link, NavLink, Route, Routes, useLocation, useSearchParams } from 'react-router-dom';
import { replayDate } from './api';
import { day, india, validDate } from './format';
import { Dashboard } from './dashboard/Dashboard';
import { Loading } from './shared';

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
  const { pathname } = useLocation();
  const [params, setParams] = useSearchParams();
  const explicitIssue = pathname === '/' ? validDate(params.get('issue')) : undefined;
  const issue = demo ? replayDate : undefined;
  const displayedIssue = explicitIssue || issue;
  const section = navigation.find((item) => item.to === pathname)?.name;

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
