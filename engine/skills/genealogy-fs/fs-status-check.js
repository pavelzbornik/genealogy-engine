// FamilySearch status check. How to use it and what it can't see: status-check.md.
// Evaluate this file right after every page load, then `fsStatus.check({request: '/path/'})`.
(() => {
  const SITE = 'www.familysearch.org';
  const DEFAULT_SIZE = 250; // the browser keeps this many entries until prepare() raises it
  const SIZE = 5000;
  const BLOCK = /access denied|too many requests|just a moment|captcha|forbidden|unusual traffic/i;

  if (window.fsStatus) return window.fsStatus.prepare();

  const entries = () => performance.getEntriesByType('resource');
  const status = (e) => (typeof e.responseStatus === 'number' ? e.responseStatus : 0);
  const parse = (url) => { try { return new URL(url, `https://${SITE}`); } catch (e) { return null; } };
  const onSite = (url) => url !== null && url.host === SITE;
  // Paths can hold person IDs, names or tokens, so only these route words stay.
  const ROUTE = new Set(['', 'auth', 'images', 'orchestration', 'persons', 'platform', 'records', 'service', 'tree']);
  const safeUrl = (url) => (url === null ? '*' : `${url.protocol}//${url.host}`
    + url.pathname.split('/').map((s) => (ROUTE.has(s) ? s : '*')).join('/'));
  const under = (pathname, path) => pathname === path || pathname.startsWith(path.endsWith('/') ? path : `${path}/`);
  const address = () => `${location.pathname}#${new URLSearchParams(location.search).get('i')}`;

  // Kept in this closure for the life of the document; a new document needs the file again.
  let late = false;
  let full = false;
  let cleared = false;
  let first = null;
  let prepared = false;
  let since = 0;
  let checkedAddress = null;

  function prepare() {
    const list = entries();
    if (!prepared) {
      prepared = true;
      late = list.length >= DEFAULT_SIZE;
      first = list[0] || null;
      checkedAddress = address();
      performance.addEventListener('resourcetimingbufferfull', () => { full = true; });
      performance.setResourceTimingBufferSize(SIZE);
      const clear = performance.clearResourceTimings;
      performance.clearResourceTimings = () => { cleared = true; clear.call(performance); };
    } else {
      // The next image or page inside the same document: only requests from now on are its own.
      since = performance.now();
      checkedAddress = null;
    }
    return { prepared: !late, entries: list.length, samePage: since > 0 };
  }

  function sentry(refusals, reasons) {
    const root = window.__SENTRY__;
    if (!root) return false;
    let readable = false;
    try {
      for (const c of Object.values(root)) {
        for (const scope of [c?.defaultCurrentScope, c?.defaultIsolationScope, c?.stack?._isolationScope]) {
          if (!Array.isArray(scope?._breadcrumbs)) continue;
          readable = true;
          for (const crumb of scope._breadcrumbs) {
            const code = crumb.data?.status_code;
            if (code === undefined) continue;
            if (!Number.isFinite(Number(code))) reasons.add('sentry-unreadable');
            else if (Number(code) >= 400) {
              refusals.push({ status: Number(code), url: safeUrl(crumb.data.url ? parse(String(crumb.data.url)) : null), seen: 'sentry' });
            }
          }
        }
      }
    } catch (e) {
      readable = false;
    }
    if (!readable) reasons.add('sentry-unreadable');
    return true;
  }

  async function check({ request, waitMs = 10000 } = {}) {
    await new Promise((resolve) => setTimeout(resolve, waitMs));
    const refusals = [];
    const reasons = new Set();
    const list = entries().map((e) => ({ url: parse(e.name), status: status(e), start: e.startTime, name: e.name }));

    const page = performance.getEntriesByType('navigation')[0];
    const pageStatus = page ? status(page) : 0;
    if (pageStatus >= 400) refusals.push({ status: pageStatus, url: safeUrl(parse(page.name)), seen: 'page' });
    else if (pageStatus !== 200) reasons.add('page-status-unknown');

    for (const e of list) {
      if (e.status >= 400) refusals.push({ status: e.status, url: safeUrl(e.url), seen: 'request' });
    }
    if (list.some((e) => e.status === 0 && onSite(e.url))) reasons.add('status-0-on-site');
    if (late) reasons.add('prepared-late');
    if (full || list.length >= SIZE) reasons.add('list-full');
    // Look at the whole list: requests that began before the first entry but ended later sort in front of it.
    if (first && !list.some((e) => e.name === first.name && e.start === first.startTime)) cleared = true;
    if (cleared) reasons.add('list-cleared');

    if (checkedAddress !== null && checkedAddress !== address()) reasons.add('page-changed');
    else checkedAddress = address();

    const wanted = Array.isArray(request) ? request : [request];
    if (!wanted.length || !wanted.every((r) => typeof r === 'string' && /^\/[^/?#]+[^?#]*$/.test(r))) {
      reasons.add('no-request-named');
    } else {
      for (const path of wanted) {
        const own = list.filter((e) => onSite(e.url) && e.start >= since && under(e.url.pathname, path));
        if (!own.length) reasons.add('own-request-missing');
        else if (own.some((e) => e.status > 0 && e.status < 400 && e.status !== 200)) reasons.add('own-request-not-200');
      }
    }

    const text = document.body ? document.body.innerText : null;
    if (typeof text !== 'string') reasons.add('page-text-unreadable');
    else if (BLOCK.test(text)) reasons.add('block-text');

    const hasSentry = sentry(refusals, reasons);
    let verdict = 'ok';
    if (refusals.length) verdict = 'refused';
    else if (reasons.size) verdict = 'unknown';
    return {
      verdict,
      refusals: refusals.slice(0, 10),
      reasons: [...reasons],
      entries: list.length,
      otherHostsZero: list.filter((e) => e.status === 0 && !onSite(e.url)).length,
      sentry: hasSentry,
    };
  }

  window.fsStatus = { prepare, check };
  return prepare();
})()
