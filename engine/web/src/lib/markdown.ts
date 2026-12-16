/**
 * Lightweight, safe Markdown-to-HTML renderer for stories and news stored in SQLite `stories`.
 * Strips YAML frontmatter and internal HTML comments (`<!-- ... -->`).
 */
export interface ParsedMarkdown {
  frontmatter: Record<string, string>;
  title: string;
  lead: string;
  bodyHtml: string;
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** A URL is safe when it is relative or uses http(s), mailto or tel. Browsers ignore whitespace and control characters in a scheme. */
function safeUrl(url: string): boolean {
  const compact = url.replace(/[\u0000-\u0020\u007f]/g, '').toLowerCase();
  const scheme = compact.match(/^([a-z][a-z0-9+.-]*):/);
  return !scheme || ['http', 'https', 'mailto', 'tel'].includes(scheme[1]);
}

export function renderInline(line: string): string {
  // Finished images and links are held as \u0001N\u0001 placeholders, so no later pass can match inside their tags.
  const held: string[] = [];
  const hold = (html: string) => `\u0001${held.push(html) - 1}\u0001`;
  // A held tag (ours, or sourceHtml's \u0000 links) inside an attribute would end it early: such syntax stays text.
  const holdsTag = (s: string) => /[\u0000\u0001]/.test(s);
  const emphasis = (s: string) =>
    s
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>')
      .replace(/`([^`]+)`/g, '<code>$1</code>');
  // The line is escaped first, so alt, text and url hold no raw quotes or angle brackets.
  let out = escapeHtml(line.replace(/\u0001/g, ''));
  // Images ![alt](url)
  out = out.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_m, alt, url) => {
    if (holdsTag(alt) || holdsTag(url)) return _m;
    if (!safeUrl(url)) return alt;
    return hold(`<img src="${url}" alt="${alt}" loading="lazy" style="border-radius:8px;border:1px solid var(--line);margin:0.5rem 0" />`);
  });
  // Links [text](url); the text keeps its emphasis and may hold an image.
  out = out.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_m, text, url) => {
    if (holdsTag(url)) return _m;
    if (!safeUrl(url)) return text;
    const ext = /^https?:\/\//i.test(url) ? ' target="_blank" rel="noopener"' : '';
    return hold(`<a href="${url}"${ext}>${emphasis(text)}</a>`);
  });
  out = emphasis(out);
  while (/\u0001\d+\u0001/.test(out)) out = out.replace(/\u0001(\d+)\u0001/g, (_m, i) => held[Number(i)]);
  return out;
}

export function parseStoryMarkdown(raw: string, fallbackTitle = ''): ParsedMarkdown {
  let text = (raw || '').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
  const frontmatter: Record<string, string> = {};

  if (text.startsWith('---\n')) {
    const end = text.indexOf('\n---\n', 4);
    if (end !== -1) {
      const fmBlock = text.slice(4, end);
      text = text.slice(end + 5);
      for (const line of fmBlock.split('\n')) {
        const m = line.match(/^([a-zA-Z0-9_-]+):\s*(.*)$/);
        if (m) {
          frontmatter[m[1]] = m[2].trim().replace(/^["']|["']$/g, '');
        }
      }
    }
  }

  // Strip internal HTML comments
  text = text.replace(/<!--[\s\S]*?-->/g, '');

  let title = frontmatter.title || fallbackTitle;
  const lead = frontmatter.lead || '';
  const lines = text.split('\n');
  const html: string[] = [];
  let inList = false;
  let para: string[] = [];

  const flushPara = () => {
    if (para.length > 0) {
      html.push(`<p>${renderInline(para.join(' '))}</p>`);
      para = [];
    }
  };
  const closeList = () => {
    if (inList) {
      html.push('</ul>');
      inList = false;
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    const trimmed = line.trim();
    if (!trimmed) {
      flushPara();
      closeList();
      continue;
    }
    if (trimmed.startsWith('# ')) {
      flushPara();
      closeList();
      if (!title) title = trimmed.slice(2).trim();
      continue;
    }
    if (trimmed.startsWith('### ')) {
      flushPara();
      closeList();
      html.push(`<h3>${renderInline(trimmed.slice(4).trim())}</h3>`);
      continue;
    }
    if (trimmed.startsWith('## ')) {
      flushPara();
      closeList();
      html.push(`<h2>${renderInline(trimmed.slice(3).trim())}</h2>`);
      continue;
    }
    if (trimmed.startsWith('> ')) {
      flushPara();
      closeList();
      html.push(`<blockquote class="note">${renderInline(trimmed.slice(2).trim())}</blockquote>`);
      continue;
    }
    if (/^[-*]\s+/.test(trimmed)) {
      flushPara();
      if (!inList) {
        html.push('<ul>');
        inList = true;
      }
      html.push(`<li>${renderInline(trimmed.replace(/^[-*]\s+/, ''))}</li>`);
      continue;
    }
    closeList();
    para.push(trimmed);
  }
  flushPara();
  closeList();

  return { frontmatter, title, lead, bodyHtml: html.join('\n') };
}
