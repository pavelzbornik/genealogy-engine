// Leaflet map that preserves page scrolling (Ctrl/Cmd + wheel zooms, two fingers drag on touch)
import L from 'leaflet';

export function gestureMap(el: HTMLElement, options: Record<string, unknown> = {}) {
  const touch = window.matchMedia('(pointer: coarse)').matches;
  const map = L.map(el, { scrollWheelZoom: false, dragging: !touch, tap: false, ...options });
  const hint = L.DomUtil.create('div', 'fmap-hint', el);
  const lang = (document.documentElement.lang || 'cs').slice(0, 2);
  const modKey = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl';
  hint.textContent = touch
    ? (lang === 'fr' ? 'Déplacez la carte avec deux doigts' : lang === 'en' ? 'Use two fingers to move the map' : 'Mapu posunete dvěma prsty')
    : (lang === 'fr'
      ? `Maintenez ${modKey} + molette pour zoomer`
      : lang === 'en'
      ? `Hold ${modKey} + scroll to zoom the map`
      : `Pro přiblížení mapy držte ${modKey} a točte kolečkem`);
  let hintTimer = 0;
  const showHint = () => {
    hint.classList.add('on');
    clearTimeout(hintTimer);
    hintTimer = window.setTimeout(() => hint.classList.remove('on'), 1200);
  };
  el.addEventListener(
    'wheel',
    (e) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const p = map.mouseEventToContainerPoint(e as unknown as MouseEvent);
        map.setZoomAround(p, map.getZoom() + (e.deltaY < 0 ? 1 : -1));
      } else showHint();
    },
    { passive: false }
  );
  if (touch) {
    el.addEventListener('touchstart', (e) => {
      if (e.touches.length > 1) map.dragging.enable();
      else map.dragging.disable();
    }, { passive: true });
    el.addEventListener('touchmove', (e) => {
      if (e.touches.length === 1) showHint();
    }, { passive: true });
    el.addEventListener('touchend', () => map.dragging.disable(), { passive: true });
  }
  return map;
}
