# Updating SVGO

Astro uses SVGO to optimize SVGs. SVGO 4.1.0 requests css-select 6 and
css-what 7. Those ranges exclude css-what 8.1.0 and domutils 4.1.0, the
first patched versions. The [web manifest](../engine/web/package.json)
overrides only SVGO 4.1.0's two selector dependencies. css-select 7 accepts
both patched versions, so domutils needs no separate override.

Remove the override when Astro resolves an SVGO release that supports both
patched versions. Regenerate the lockfile and run `npm ci` in `engine/web`.
Check every copy with `npm ls --all css-what domutils` and repeat with
`--package-lock-only`. Run `npm test` and `npm run test:privacy`. The
[SVG test](../engine/web/scripts/svgOptimization.test.mjs) checks selector
matching through both the ES module and CommonJS entry points.
