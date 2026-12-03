// Permanent "year place" tooltips for recently revealed points on year-slider maps
import L from 'leaflet';

export function syncLabels(
  group: L.LayerGroup,
  shown: Map<string, L.Tooltip>,
  want: Map<string, [L.LatLngExpression, string]>
) {
  for (const [key, tip] of shown) {
    if (!want.has(key)) {
      group.removeLayer(tip);
      shown.delete(key);
    }
  }
  for (const [key, [pos, html]] of want) {
    const tip = shown.get(key);
    if (tip) {
      if (tip.getContent() !== html) tip.setContent(html);
    } else {
      const t = L.tooltip({ permanent: true, direction: 'right', offset: [10, 0], className: 'year-label' })
        .setLatLng(pos)
        .setContent(html);
      group.addLayer(t);
      shown.set(key, t);
    }
  }
}
