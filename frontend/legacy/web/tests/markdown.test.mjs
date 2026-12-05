import assert from "node:assert/strict";
import test from "node:test";

import { renderMarkdown } from "../modules/markdown.js";

test("pipeline headings render at their own level", () => {
  const html = renderMarkdown("# Role\n\n## About\n\n### Perks\n\n**Bold line**");
  assert.match(html, /<h1 class="md-h1">Role<\/h1>/);
  assert.match(html, /<h2 class="md-h2">About<\/h2>/);
  assert.match(html, /<h3 class="md-h3">Perks<\/h3>/);
  assert.match(html, /<p class="md-p"><strong>Bold line<\/strong><\/p>/);
  assert.match(renderMarkdown("### C#"), /<h3 class="md-h3">C#<\/h3>/);
});

test("nested bullets become nested lists", () => {
  const html = renderMarkdown("- Analyst\n  - *Overview:* data\n    - deeper\n- Second");
  assert.equal(
    html,
    '<ul class="md-ul"><li class="md-li">Analyst\n'
      + '<ul class="md-ul"><li class="md-li"><em>Overview:</em> data\n'
      + '<ul class="md-ul"><li class="md-li">deeper</li></ul></li></ul></li>'
      + '<li class="md-li">Second</li></ul>',
  );
});

test("a bullet holding only a list is lifted into one list", () => {
  const html = renderMarkdown("- - Learn\n  - Train\n    - deeper\n- After");
  assert.equal(
    html,
    '<ul class="md-ul"><li class="md-li">Learn</li><li class="md-li">Train\n'
      + '<ul class="md-ul"><li class="md-li">deeper</li></ul></li><li class="md-li">After</li></ul>',
  );
});

test("numbered and bulleted lists stay separate", () => {
  const html = renderMarkdown("3. Apply\n4. Send:\n- CV");
  assert.match(html, /^<ol class="md-ol" start="3"><li class="md-li">Apply<\/li><li class="md-li">Send:<\/li><\/ol>\n<ul class="md-ul"><li class="md-li">CV<\/li><\/ul>$/);
});

test("pipe tables render with a header row", () => {
  const html = renderMarkdown("| **Level** | Rate |\n| --- | --- |\n| Bachelors | $27.50 |");
  assert.match(html, /<thead><tr><th><strong>Level<\/strong><\/th><th>Rate<\/th><\/tr><\/thead>/);
  assert.match(html, /<tbody><tr><td>Bachelors<\/td><td>\$27.50<\/td><\/tr><\/tbody>/);
});

test("unescaped underscores and asterisks inside words stay literal", () => {
  const html = renderMarkdown("Use systems_v2 and snake_case_name; 5*3 and 2*4.");
  assert.equal(html, '<p class="md-p">Use systems_v2 and snake_case_name; 5*3 and 2*4.</p>');
});

test("links, autolinks and bare URLs open externally and unsafe schemes do not link", () => {
  const html = renderMarkdown("[Apply](https://a.example/x_y) <https://b.example> see https://c.example/p. [bad](javascript:alert(1))");
  assert.match(html, /<a href="https:\/\/a.example\/x_y"[^>]*>Apply ↗<\/a>/);
  assert.match(html, /<a href="https:\/\/b.example"[^>]*>https:\/\/b.example ↗<\/a>/);
  assert.match(html, /<a href="https:\/\/c.example\/p"[^>]*>https:\/\/c.example\/p ↗<\/a>\./);
  assert.doesNotMatch(html, /href="javascript/);
});

test("leftover source HTML becomes text and breaks, never markup", () => {
  const html = renderMarkdown('Summary<br>Care?<br>No\n<p><span style="x">Pay</span></p><script>x()</script><img src=x onerror=y>');
  assert.doesNotMatch(html, /<(span|script|img|p style)/);
  assert.match(html, /Summary<br \/>Care\?<br \/>No<br \/>Pay/);
  assert.equal(renderMarkdown("<p>Code:&nbsp;0096 R&amp;D &lt;b&gt; &#233;</p>"), '<p class="md-p">Code: 0096 R&amp;D &lt;b&gt; é</p>');
});

test("code fences keep their HTML escaped", () => {
  const html = renderMarkdown("```html\n<div>hi</div>\n```");
  assert.equal(html, '<pre class="md-code-block"><code>&lt;div&gt;hi&lt;/div&gt;</code></pre>');
});
