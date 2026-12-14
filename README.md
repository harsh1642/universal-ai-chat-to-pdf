# Universal AI Chat to PDF Converter

A free, static web app for turning AI chat exports into standalone HTML or printable PDFs. The GitHub Pages site processes uploads and pasted conversations inside the visitor's browser; it needs no API keys, hosted backend, account, or paid service.

## Use the GitHub Pages website

Create a new GitHub repository for this project, push this folder to its `main` branch, then open **Settings → Pages** and choose **GitHub Actions** as the deployment source. The included workflow type-checks and tests the app, builds it with the repository-relative URL, and deploys it. After the first successful run the site is at:

```text
https://<your-github-name>.github.io/<repository-name>/
```

On GitHub Pages, uploads, paste, message editing/reordering, standalone HTML export, and print-to-PDF work locally in the browser. To save a PDF, choose **Print / Save PDF**, then select **Save as PDF** in the browser's print dialog. No conversation is sent to the Pages server.

### Static-site URL import limitation

GitHub Pages is a static host, so it has no server to safely fetch arbitrary conversation URLs. Browsers also block many cross-site share pages through CORS, and a static client cannot apply the backend's DNS/IP checks against private networks. URL import is therefore unavailable on the Pages site. Download a provider export and upload it, or paste the conversation. The optional local FastAPI service retains guarded URL retrieval for desktop/local setups.

## Local browser development

Requires Node.js 20+ and npm.

```sh
npm install
npm run dev
```

Open the Vite URL. The static browser workflow works without Python. `npm run build` creates the static site in `dist/`; `npm run preview` serves that build locally. A base path is configurable with `VITE_BASE_PATH`, as done by the Pages workflow.

## Imports and exports

- **Files:** ChatGPT JSON exports, generic JSON with message arrays, HTML/HTM, Markdown, TXT, DOCX, and ZIP. ZIP files are read in browser memory and never extracted to disk.
- **Paste:** text, Markdown, HTML, links, tables, code blocks, image data URLs, and common LaTeX expressions.
- **Review:** edit, reorder, and remove messages; include/exclude user or assistant messages; set title, theme, page size, font size, timestamps, and page-number print styling.
- **HTML:** download a self-contained document with inline styles, sanitized content, locally embedded image data, and MathML for common formulas.
- **PDF:** open the browser's print dialog using print-specific styles. The browser provides the final PDF destination and pagination.

Image URLs that are not already embedded are shown as placeholders rather than fetched automatically. This avoids leaking conversation context to third-party image hosts. Some provider-specific export shapes and complex LaTeX commands may need a different export or manual review.

## Optional local URL backend and desktop shell

The FastAPI service supports public URL retrieval with redirect validation, private/reserved IP blocking, size/time limits, and local PDF generation through Playwright. It is optional for the GitHub Pages workflow.

```sh
python3 -m venv .venv
source .venv/bin/activate             # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
python -m playwright install chromium
uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

The Electron shell in development uses that local service for URL fetching and direct PDF downloads. Run Vite and the backend, then `npm run desktop`. Electron Builder targets macOS DMG and Windows NSIS with `npm run desktop:package`; packaged computers still need Python and Playwright Chromium installed. The Pages site does not use Electron.

## Checks

```sh
npm run typecheck
npm run test:client
npm test
npm run build
```

The browser smoke tests check ChatGPT export parsing, Markdown tables/code/MathML, ZIP handling, and standalone HTML output. Python tests cover core JSON/Markdown/DOCX parsing. With all backend requirements and Playwright Chromium installed, the same Python suite also runs sanitizer, URL security, MathML, HTML export, and multi-page PDF-content integration checks. `samples/chatgpt-sample.json` is included for manual review.

## Privacy

There is no database, analytics, tracking, or remote AI processing. On the Pages site, conversation files stay in browser memory. A URL is fetched only when the optional local backend is explicitly configured and the user submits it. The backend defaults to loopback in the documented setup.
