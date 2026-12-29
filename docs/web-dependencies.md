# Updating SVGO

Astro installs SVGO for an optional SVG optimizer that this site leaves
disabled. SVGO 4.1.0 requests css-select 6 and css-what 7. Those ranges
exclude css-what 8.1.0 and domutils 4.1.0, the first patched versions.
The [web manifest](../engine/web/package.json) pins SVGO to 4.1.0 and
overrides its selector dependencies. css-select 7 accepts both patched
versions, so domutils needs no separate override.

Check new SVGO releases and changes to Astro's SVGO range. Remove the pin
when that range allows a release that supports both patched versions.
In `engine/web`, regenerate the lockfile and run `npm ci`. Check every copy
with `npm ls --all css-what domutils` and repeat with `--package-lock-only`.
Run `npm test` and `npm run test:privacy`. The
[SVG test](../engine/web/scripts/svgOptimization.test.mjs) checks selector
matching through both the ES module and CommonJS entry points.
