import 'leaflet/dist/leaflet.css';
import { useQuery } from '@tanstack/react-query';
import type { FeatureCollection, MultiPolygon, Polygon } from 'geojson';
import { geoJSON } from 'leaflet';
import { useMemo } from 'react';
import { GeoJSON, MapContainer, ScaleControl } from 'react-leaflet';
import { risk, risks } from '../format';
import { Empty, Loading } from '../shared';
import type { AlertRow } from '../types';

type DistrictProperties = { id: string; name: string };
type Boundaries = FeatureCollection<Polygon | MultiPolygon, DistrictProperties>;

export default function DistrictMap({ state, rows, selected, onSelect }: {
  state: string; rows: AlertRow[]; selected: string; onSelect: (id: string) => void;
}) {
  const geometry = useQuery({
    queryKey: ['district-map', state],
    queryFn: async ({ signal }) => {
      const response = await fetch(import.meta.env.BASE_URL + 'maps/' + encodeURIComponent(state) + '.geojson', { signal });
      if (!response.ok) throw new Error('District boundaries are unavailable.');
      return await response.json() as Boundaries;
    },
    staleTime: Infinity,
  });
  const bounds = useMemo(() => geometry.data ? geoJSON(geometry.data).getBounds() : null, [geometry.data]);
  const byDistrict = useMemo(() => new Map(rows.map((row) => [row.district_id, row])), [rows]);

  if (geometry.isPending) return <div className="map-skeleton"><Loading label="Loading district boundaries" /></div>;
  if (!geometry.data || !bounds?.isValid()) {
    return <Empty>Map boundaries are unavailable for this state. Use the district picker or rankings below.</Empty>;
  }

  return (
    <div className="district-map" role="group" aria-label="District choropleth map">
      <MapContainer bounds={bounds} boundsOptions={{ padding: [16, 16] }} scrollWheelZoom={false}
        attributionControl={false} zoomSnap={0.25} zoomDelta={0.5} minZoom={4} maxZoom={12}>
        <GeoJSON data={geometry.data} style={(feature) => {
          const id = feature?.properties.id || '';
          return {
            color: id === selected ? '#19392f' : '#fbfcf8',
            weight: id === selected ? 2.8 : 1.1,
            fillOpacity: id === selected ? 1 : 0.85,
            fillColor: risks[risk(byDistrict.get(id))].color,
          };
        }} onEachFeature={(feature, layer) => {
          const name = document.createElement('span');
          name.textContent = feature.properties.name;
          layer.bindTooltip(name, { sticky: true });
          layer.on('click', () => onSelect(feature.properties.id));
        }} />
        <ScaleControl imperial={false} position="bottomleft" />
      </MapContainer>
      <a className="map-attribution" href="https://creativecommons.org/licenses/by/2.5/in/"
        target="_blank" rel="noreferrer">DataMeet · CC BY 2.5 India</a>
    </div>
  );
}
