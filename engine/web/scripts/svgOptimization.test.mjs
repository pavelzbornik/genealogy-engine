import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { optimize } from 'svgo';

// SVGO loads the overridden selector packages through both import and require.
const require = createRequire(import.meta.url);
for (const [format, optimizeSvg] of [['ESM', optimize], ['CommonJS', require('svgo').optimize]]) {
  test(`SVGO inlines a child selector only on the matching circle (${format})`, () => {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg">
      <style>g > circle.mark { fill: red }</style>
      <g><circle class="mark" r="5"/><circle r="2"/></g>
    </svg>`;
    const { data } = optimizeSvg(svg, { plugins: ['inlineStyles'] });
    assert.doesNotMatch(data, /<style/);
    const circles = data.match(/<circle\b[^>]*>/g);
    assert.equal(circles.length, 2);
    assert.match(circles[0], /style="fill:red"/);
    assert.doesNotMatch(circles[1], /fill/);
  });
}
