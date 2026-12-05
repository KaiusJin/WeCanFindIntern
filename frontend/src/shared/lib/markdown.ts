// Markdown to HTML for job descriptions and assistant replies.
//
// Job descriptions come from intern-ingestion-pipeline's HTML-to-Markdown converter:
// "#"/"##"/"###" headings, bold and italics, "-" bullets nested by indentation,
// numbered lists, pipe tables and links. Nothing there is backslash-escaped, so
// "systems_v2" and "5*3" must stay literal. Some sources still leave raw HTML in the
// text; it is reduced to line breaks and bullets, never rendered. Every piece of text
// is HTML-escaped before any markup is added, so the result is safe to inject.
import { escapeHtml } from "./html";

const LIST_MARKER = /^(\s*)([-*+]|\d{1,9}[.)])(?:\s+(.*))?$/;
const HEADING = /^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$/;
const RULE = /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/;
const FENCE = /^ {0,3}```/;
const TABLE_DIVIDER = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/;
const LINK_SUFFIX = " ↗";

function indentOf(line: string): number {
  return (line.match(/^\s*/)?.[0] ?? "").replace(/\t/g, "    ").length;
}

function isBlank(line: string): boolean {
  return !line.trim();
}

// Raw HTML left by a source: <br> and block ends become line breaks, <li> a bullet,
// autolinks stay, every other tag is dropped and entities are decoded (the text is
// escaped again when rendered).
function reduceHtml(text: string): string {
  // Code fences (assistant replies) may show HTML on purpose.
  if (text.includes("```") || !/<\/?[a-z][^>]*>/i.test(text)) return text;
  return text
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<li\b[^>]*>/gi, "\n- ")
    .replace(/<\/(p|div|li|ul|ol|h[1-6]|tr|table)>/gi, "\n")
    .replace(/<(?!https?:\/\/|mailto:)\/?[a-z][^>]*>/gi, "")
    .replace(/&(nbsp|amp|lt|gt|quot|apos|#\d{1,6}|#x[\da-f]{1,5});/gi, (entity, name: string) => {
      const named = ({ nbsp: " ", amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" } as Record<string, string>)[name.toLowerCase()];
      if (named) return named;
      const code = name[1].toLowerCase() === "x" ? Number.parseInt(name.slice(2), 16) : Number.parseInt(name.slice(1), 10);
      return code > 0 && code < 0x110000 ? String.fromCodePoint(code) : entity;
    });
}

function safeUrl(url: string): string {
  return /^(https?:\/\/|mailto:)/i.test(url) ? url : "";
}

function link(url: string, label: string): string {
  return `<a href="${escapeHtml(url)}" target="_blank" rel="noreferrer" class="md-link">${label}${LINK_SUFFIX}</a>`;
}

function renderInline(raw: string): string {
  const tokens: string[] = [];
  const hold = (html: string) => `\u0000${tokens.push(html) - 1}\u0000`;
  let text = String(raw).replace(/\u0000/g, "");

  // Code spans, links and URLs are set aside first so emphasis never reaches inside them.
  text = text.replace(/`([^`\n]+)`/g, (_, code: string) => hold(`<code class="md-inline-code">${escapeHtml(code)}</code>`));
  text = text.replace(/\[([^\]\n]+)\]\(\s*<?([^\s)>]+)>?(?:\s+"[^"]*")?\s*\)/g, (match, label: string, url: string) => {
    const href = safeUrl(url);
    return href ? hold(link(href, renderInline(label))) : match;
  });
  text = text.replace(/<((?:https?:\/\/|mailto:)[^\s<>]+)>/gi, (_, url: string) => hold(link(url, escapeHtml(url))));
  text = text.replace(/\bhttps?:\/\/[^\s<>()\u0000]+[^\s<>()\u0000.,;:!?'"*_]/gi, (url) => hold(link(url, escapeHtml(url))));

  text = escapeHtml(text);
  text = text.replace(/\*\*(?=\S)([\s\S]*?\S)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^\w])__(?=\S)([\s\S]*?\S)__(?!\w)/g, "$1<strong>$2</strong>");
  text = text.replace(/(^|[^\w*])\*(?=[^\s*])([^*\n]*?[^\s*])\*(?![\w*])/g, "$1<em>$2</em>");
  text = text.replace(/(^|[^\w])_(?=[^\s_])([^_\n]*?[^\s_])_(?!\w)/g, "$1<em>$2</em>");
  text = text.replace(/~~(?=\S)([^~\n]*?\S)~~/g, "<del>$1</del>");
  return text.replace(/\u0000(\d+)\u0000/g, (_, index: string) => tokens[Number(index)]);
}

function splitRow(line: string): string[] {
  let row = line.trim();
  if (row.startsWith("|")) row = row.slice(1);
  if (row.endsWith("|") && !row.endsWith("\\|")) row = row.slice(0, -1);
  return row.split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, "|"));
}

function isTableStart(lines: string[], index: number): boolean {
  return lines[index].includes("|") && index + 1 < lines.length && TABLE_DIVIDER.test(lines[index + 1]) && lines[index + 1].includes("-");
}

type Block = { html: string; next: number };

function renderTable(lines: string[], start: number): Block {
  const header = splitRow(lines[start]);
  let index = start + 2;
  const rows: string[][] = [];
  while (index < lines.length && !isBlank(lines[index]) && lines[index].includes("|")) {
    rows.push(splitRow(lines[index]));
    index += 1;
  }
  const cells = (row: string[], tag: string) => header.map((_, column) => `<${tag}>${renderInline(row[column] ?? "")}</${tag}>`).join("");
  const body = rows.map((row) => `<tr>${cells(row, "td")}</tr>`).join("");
  const html = `<div class="md-table-wrap"><table class="md-table"><thead><tr>${cells(header, "th")}</tr></thead><tbody>${body}</tbody></table></div>`;
  return { html, next: index };
}

function listKind(marker: string): "ol" | "ul" {
  return /\d/.test(marker) ? "ol" : "ul";
}

// One list: siblings share a marker kind and sit at or near the first item's indent;
// anything indented deeper (nested lists, continuation text) belongs to the item above.
function renderList(lines: string[], start: number): Block {
  const [, lead, marker] = lines[start].match(LIST_MARKER)!;
  const base = indentOf(lead);
  const kind = listKind(marker);
  const items: { html: string; startNumber: number }[] = [];
  let index = start;
  while (index < lines.length) {
    const match = lines[index].match(LIST_MARKER);
    if (!match || indentOf(match[1]) > base + 1 || listKind(match[2]) !== kind) break;
    const contentIndent = indentOf(match[1]) + match[2].length + 1;
    const body = [match[3] ?? ""];
    index += 1;
    while (index < lines.length) {
      const line = lines[index];
      if (isBlank(line)) {
        let next = index + 1;
        while (next < lines.length && isBlank(lines[next])) next += 1;
        if (next < lines.length && indentOf(lines[next]) > base) {
          body.push("");
          index = next;
          continue;
        }
        break;
      }
      if (indentOf(line) <= base) break;
      body.push(line.slice(Math.min(indentOf(line), contentIndent)));
      index += 1;
    }
    const startNumber = kind === "ol" ? Number.parseInt(match[2], 10) : 1;
    items.push({ html: renderBlocks(body, { tight: true }), startNumber });
    // A blank line between siblings is allowed; anything else ends the list.
    let next = index;
    while (next < lines.length && isBlank(lines[next])) next += 1;
    const sibling = next < lines.length && lines[next].match(LIST_MARKER);
    if (!sibling || indentOf(sibling[1]) > base + 1 || listKind(sibling[2]) !== kind) break;
    index = next;
  }
  const first = items[0]?.startNumber ?? 1;
  const startAttr = kind === "ol" && first !== 1 ? ` start="${first}"` : "";
  const html = `<${kind} class="md-${kind}"${startAttr}>${items.map((item) => `<li class="md-li">${item.html}</li>`).join("")}</${kind}>`;
  return { html, next: index };
}

function startsBlock(lines: string[], index: number): boolean {
  const line = lines[index];
  return HEADING.test(line) || RULE.test(line) || FENCE.test(line) || LIST_MARKER.test(line) || /^\s*>/.test(line) || isTableStart(lines, index);
}

function renderBlocks(lines: string[], { tight = false } = {}): string {
  const output: string[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (isBlank(line)) {
      index += 1;
      continue;
    }
    if (FENCE.test(line)) {
      const code: string[] = [];
      index += 1;
      while (index < lines.length && !FENCE.test(lines[index])) code.push(lines[index++]);
      index += 1;
      output.push(`<pre class="md-code-block"><code>${escapeHtml(code.join("\n"))}</code></pre>`);
      continue;
    }
    const heading = line.match(HEADING);
    if (heading) {
      const level = heading[1].length;
      output.push(`<h${level} class="md-h${level}">${renderInline(heading[2])}</h${level}>`);
      index += 1;
      continue;
    }
    if (RULE.test(line)) {
      output.push('<hr class="md-hr" />');
      index += 1;
      continue;
    }
    if (isTableStart(lines, index)) {
      const table = renderTable(lines, index);
      output.push(table.html);
      index = table.next;
      continue;
    }
    if (LIST_MARKER.test(line) && LIST_MARKER.exec(line)![3] !== undefined) {
      const list = renderList(lines, index);
      output.push(list.html);
      index = list.next;
      continue;
    }
    if (/^\s*>/.test(line)) {
      const quoted: string[] = [];
      while (index < lines.length && /^\s*>/.test(lines[index])) quoted.push(lines[index++].replace(/^\s*>\s?/, ""));
      output.push(`<blockquote class="md-blockquote">${renderBlocks(quoted)}</blockquote>`);
      continue;
    }
    const paragraph = [line.trim()];
    index += 1;
    while (index < lines.length && !isBlank(lines[index]) && !startsBlock(lines, index)) paragraph.push(lines[index++].trim());
    const inline = paragraph.map(renderInline).join("<br />");
    output.push(tight && output.length === 0 ? inline : `<p class="md-p">${inline}</p>`);
  }
  return output.join("\n");
}

// "- - item" comes from <li><ul>...</ul></li>: a bullet holding nothing but a list.
// Its list is lifted into the outer one so a row shows one bullet, not two.
function liftBareNestedBullets(lines: string[]): string[] {
  const output = [...lines];
  for (let index = 0; index < output.length; index += 1) {
    const match = output[index].match(/^(\s*)[-*+]\s+([-*+]\s+.*)$/);
    if (!match) continue;
    const base = indentOf(match[1]);
    output[index] = match[1] + match[2];
    for (let next = index + 1; next < output.length; next += 1) {
      if (isBlank(output[next])) continue;
      if (indentOf(output[next]) <= base) break;
      output[next] = output[next].replace(/^ {1,2}/, "");
    }
  }
  return output;
}

export function renderMarkdown(rawText: string | null | undefined): string {
  if (!rawText) return "";
  const text = reduceHtml(String(rawText).replace(/\r\n?/g, "\n")).replace(/\n{3,}/g, "\n\n").trim();
  return renderBlocks(liftBareNestedBullets(text.split("\n")));
}
