import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import JSZip from 'jszip';

const server = await createServer({ configFile: './vite.config.ts', server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom' });
try {
  const { parseLocalFile, parsePasted, buildStandaloneHtml, markdownToHtml } = await server.ssrLoadModule('/src/services/conversation.ts');
  const fixture = await readFile('samples/chatgpt-sample.json', 'utf8');
  const imported = await parseLocalFile(new File([fixture], 'conversations.json', { type: 'application/json' }));
  assert.equal(imported.messages.length, 2, 'ChatGPT export parser returns both messages');
  assert.equal(imported.messages[0].role, 'user', 'message order and role are retained');
  assert.match(imported.messages[1].content, /E=mc\^2/, 'formula source is retained');

  const markdown = parsePasted('User: Describe this.\n\nAssistant:\nEnergy: $E=mc^2$\n\n| Name | Value |\n| --- | --- |\n| alpha | 2 |\n\n```js\nconst x = 2;\n```', 'markdown');
  assert.equal(markdown.report.table_count, 1, 'table separator is not counted as a second table');
  assert.equal(markdown.report.code_block_count, 1, 'fenced code block is counted');
  const rendered = markdownToHtml(markdown.messages[1].content);
  assert.match(rendered, /<table>/, 'Markdown table becomes semantic HTML');
  assert.match(rendered, /<pre><code/, 'code fences remain code blocks');

  const zip = new JSZip();
  zip.file('conversations.json', fixture);
  const zipped = await zip.generateAsync({ type: 'uint8array' });
  const zipConversation = await parseLocalFile(new File([zipped], 'chat-export.zip', { type: 'application/zip' }));
  assert.equal(zipConversation.messages.length, 2, 'ZIP export is parsed in browser memory');

  const standalone = buildStandaloneHtml(markdown, 'Offline chat', { theme: 'professional', pageSize: 'A4', fontSize: 11, timestamps: true, pageNumbers: true });
  assert.match(standalone, /<!doctype html>/i, 'HTML output is a complete document');
  assert.match(standalone, /<table>/, 'HTML export preserves tables');
  assert.match(standalone, /<math/, 'common LaTeX formula exports as local MathML');
  assert.doesNotMatch(standalone, /https:\/\/(?:fonts\.googleapis|cdn\.jsdelivr)/i, 'HTML export has no remote fonts or scripts');
  console.log('Browser conversion smoke checks passed: ChatGPT JSON, Markdown/table/code, ZIP import, standalone offline HTML.');
} finally {
  await server.close();
}
