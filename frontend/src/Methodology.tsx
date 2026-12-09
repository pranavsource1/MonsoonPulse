import {
  Activity, ArrowDown, ArrowRight, ArrowUpRight, BookOpen, ChartNoAxesCombined,
  Database, FileCheck2, ShieldCheck, Workflow,
} from 'lucide-react';
import { SectionTitle } from './shared';

const stages = [
  { icon: Database, title: 'Weather inputs', description: 'Daily IMD rainfall and temperature grids aggregate to district features. Optional Open-Meteo inputs provide provisional observations.' },
  { icon: Activity, title: 'Detect and forecast', description: 'Rainfall rules and a classifier estimate monsoon phase. Models selected by validation scores generate seven district forecast leads.' },
  { icon: BookOpen, title: 'Ground advice', description: 'The retrieval step searches reviewed public guidance for the chosen audience and matches recommendations to citations.' },
  { icon: ShieldCheck, title: 'Verify', description: 'The verifier checks provenance, numerical claims, forecast conflicts, and freshness. Unresolved conflicts return a fallback.' },
  { icon: FileCheck2, title: 'Publish and audit', description: 'FastAPI serves verified outputs and the run trace. Scheduled forecasts populate the district dashboard cache.' },
];

const sources = [
  { title: 'IMD Pune gridded archive', detail: 'Daily rainfall and temperature products', url: 'https://www.imdpune.gov.in/lrfindex.php' },
  { title: 'IMD operational onset criteria', detail: 'Rainfall, westerlies, and outgoing longwave radiation', url: 'https://mausam.imd.gov.in/responsive/monsooninformation_onset.php' },
  { title: 'DataMeet Community Maps', detail: 'Census 2011 district boundaries · CC BY 2.5 India', url: 'https://github.com/datameet/maps/tree/b3fbbde595310b397a55d718e0958ce249a4fa1f/Districts' },
  { title: 'Open-Meteo forecast API', detail: 'Optional provisional previous-day inputs', url: 'https://open-meteo.com/en/docs' },
];

export default function Methodology() {
  return (
    <>
      <div className="page-heading route-heading"><h1>Methodology</h1><p>An agentic AI framework for monsoon detection, rainfall prediction and weather-based decision support.</p></div>
      <div className="report-stack">
        <section className="card">
          <SectionTitle icon={<Workflow size={20} />} title="How a request is processed" />
          <ol className="architecture">
            {stages.map(({ icon: Icon, title, description }, index) => (
              <li key={title}>
                <div className="architecture-node">
                  <span className="card-icon"><Icon size={20} aria-hidden="true" /></span>
                  <h3>{title}</h3><p>{description}</p>
                </div>
                {index < stages.length - 1 && <><ArrowRight className="flow-right" size={17} aria-hidden="true" /><ArrowDown className="flow-down" size={17} aria-hidden="true" /></>}
              </li>
            ))}
          </ol>
        </section>
        <div className="method-grid">
          <section className="card">
            <SectionTitle icon={<Database size={20} />} title="Data sources" />
            <ul className="source-list">
              {sources.map((item) => (
                <li key={item.title}><div><strong>{item.title}</strong><p>{item.detail}</p></div>
                  <a className="icon-button" aria-label={'Open ' + item.title} href={item.url} target="_blank" rel="noreferrer"><ArrowUpRight size={17} aria-hidden="true" /></a>
                </li>
              ))}
            </ul>
          </section>
          <section className="card">
            <SectionTitle icon={<ChartNoAxesCombined size={20} />} title="Study limitations" />
            <ul className="limitations">
              <li>District averages can miss intense local rainfall, especially in the Western Ghats.</li>
              <li>Rainfall-only phase estimates use gridded proxies. Full criteria require wind and radiation inputs.</li>
              <li>Seasonal confidence and coverage depend on the saved validation scope. A historical replay uses the trained registry as it exists today.</li>
              <li>Census 2011 map boundaries differ from current administrative boundaries.</li>
              <li>Guidance comes from the registered agricultural, flood preparedness and reservoir references. Each recommendation links to its source passage.</li>
            </ul>
          </section>
        </div>
        <section className="card methodology-warning">
          <ShieldCheck size={22} aria-hidden="true" />
          <div><h2>Decision support prototype</h2><p>For official forecasts and warnings, follow the India Meteorological Department.</p></div>
          <a className="secondary-button" href="https://mausam.imd.gov.in/" target="_blank" rel="noreferrer">Open IMD <ArrowUpRight size={16} aria-hidden="true" /></a>
        </section>
      </div>
    </>
  );
}
