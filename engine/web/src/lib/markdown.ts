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
    .replace(/>/g, '&gt;');
}

export function renderInline(line: string): string {
  let out = escapeHtml(line);
  // Images ![alt](url)
  out = out.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_m, alt, url) => {
    const safeUrl = url.replace(/"/g, '&quot;');
    return `<img src="${safeUrl}" alt="${alt}" loading="lazy" style="border-radius:8px;border:1px solid var(--line);margin:0.5rem 0" />`;
  });
  // Links [text](url)
  out = out.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_m, text, url) => {
    const safeUrl = url.replace(/"/g, '&quot;');
    const ext = /^https?:\/\//i.test(safeUrl) ? ' target="_blank" rel="noopener"' : '';
    return `<a href="${safeUrl}"${ext}>${text}</a>`;
  });
  // Bold **text**
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  // Italic *text*
  out = out.replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>');
  // Inline code `text`
  out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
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
