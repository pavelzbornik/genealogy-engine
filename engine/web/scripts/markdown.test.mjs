import test from 'node:test';
import assert from 'node:assert/strict';
import { renderInline, parseStoryMarkdown } from '../src/lib/markdown.ts';

test('image alt text cannot break out of its attribute', () => {
  const html = renderInline('![x" onerror="alert(1)](missing.jpg)');
  assert.ok(!html.includes('" onerror="'), html);
  assert.match(html, /alt="x&quot; onerror=&quot;alert\(1\)"/);
});

test('links and images refuse script URLs', () => {
  for (const url of ['javascript:alert(1)', 'JavaScript:alert(1)', ' javascript:alert(1)', 'java\tscript:alert(1)', 'data:text/html,x', 'vbscript:x']) {
    const link = renderInline(`[click](${url})`);
    assert.ok(link.startsWith('click') && !link.includes('<a'), `${url}: ${link}`);
    assert.ok(!/<img/.test(renderInline(`![pic](${url})`)), url);
  }
});

test('safe links and images still render', () => {
  assert.equal(renderInline('[site](https://example.org/a?b=1&c=2)'), '<a href="https://example.org/a?b=1&amp;c=2" target="_blank" rel="noopener">site</a>');
  assert.equal(renderInline('[page](/lignee/fontanel)'), '<a href="/lignee/fontanel">page</a>');
  assert.equal(renderInline('[top](#a)'), '<a href="#a">top</a>');
  assert.equal(renderInline('[mail](mailto:a@example.org)'), '<a href="mailto:a@example.org">mail</a>');
  assert.match(renderInline('![a "b"](/media/x.jpg)'), /^<img src="\/media\/x\.jpg" alt="a &quot;b&quot;" /);
  assert.equal(renderInline('say "hi" & <b>'), 'say &quot;hi&quot; &amp; &lt;b&gt;');
  assert.equal(renderInline('**b** *i* `c`'), '<strong>b</strong> <em>i</em> <code>c</code>');
});

test('stories get the same protection', () => {
  const { bodyHtml } = parseStoryMarkdown('Text [x](javascript:alert(1)) and ![y" onload="z](a.jpg)\n');
  assert.ok(!bodyHtml.includes('javascript:'), bodyHtml);
  assert.ok(!bodyHtml.includes('" onload="'), bodyHtml);
});

test('a link inside image alt text cannot reach into the img tag', () => {
  const html = renderInline('![[x](a.jpg) [y](https://e.org/ z=1 onerror=alert(1) w=)');
  const tags = html.match(/<img[^>]*>/g) ?? [];
  for (const tag of tags) assert.ok(!/\sonerror=/.test(tag) && !/<a/.test(tag), html);
});

test('formatting inside link text still renders', () => {
  assert.equal(renderInline('[**b** text](/p)'), '<a href="/p"><strong>b</strong> text</a>');
  assert.equal(renderInline('see *[it](/p)*'), 'see <em><a href="/p">it</a></em>');
});

// Every attribute in the output must come from the renderer's own templates.
const ALLOWED = new Set(['href', 'target', 'rel', 'src', 'alt', 'loading', 'style']);
function assertOnlyTemplateAttributes(html) {
  for (const [, attrs] of html.matchAll(/<[a-z]+([^>]*)>/g)) {
    const names = [...attrs.replace(/"[^"]*"/g, '""').matchAll(/([^\s=/]+)=/g)].map((m) => m[1]);
    for (const n of names) assert.ok(ALLOWED.has(n), `${n} in ${html}`);
  }
}

test('a link address cannot hold another tag', () => {
  const html = renderInline('[x](![a](b onmouseover=alert`1` x=))');
  assert.ok(!html.includes('href="<'), html);
  assertOnlyTemplateAttributes(html);
});

test('nested and overlapping syntax keeps attributes to the templates', () => {
  for (const md of [
    '![[x](a.jpg) [y](https://e.org/ z=1 onerror=alert(1) w=)',
    '[![a](b.jpg)](/p)',
    '[`x`](/p `y` onmouseover=z)',
    '![*a*](b.jpg) [*c*](/d*e*)',
    '\u0001 0 \u0001 [x](/\u0001)',
  ]) assertOnlyTemplateAttributes(renderInline(md));
});
