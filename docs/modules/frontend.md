# Frontend Module

## Architecture

The renderer lives in `frontend/` and runs as a single React 19 application. TypeScript is strict. esbuild bundles `src/main.tsx` and its CSS imports into content-hashed files in `dist/assets/`, generates `dist/index.html`, copies `public/`, and writes third-party notices to `dist/licenses.txt`. Build output and installed dependencies are ignored by Git. D3 and TopoJSON come from the locked npm dependencies; geographic data stays versioned in `public/geo/`.

```text
frontend/
├── build.mjs                 # production build or --watch
├── public/                   # appearance bootstrap, icons, geographic data
├── scripts/check-boundaries.mjs
└── src/
    ├── main.tsx              # one React root, desktop bridge and settings startup
    ├── app/                  # shell, hash routing, feature registry, CSS order
    ├── shared/
    │   ├── lib/              # HTTP, SSE, Markdown, formatting, observable stores
    │   ├── hooks/            # debounce, pagination, action feedback
    │   ├── ui/               # menus, field errors, confirmations and toasts
    │   ├── posting/          # job cards, search, filters and reader
    │   ├── career/           # resume uploads, writing fields and actions
    │   ├── events.ts         # typed cross-feature notifications
    │   └── styles/           # shared presentation
    └── features/
        ├── jobs/             # public search, map and desktop sync status
        ├── waterlooworks/    # campus search, connection and sync
        ├── applications/    # pipeline, records and public bookmark interface
        ├── profile/         # autosave editor, import and candidate sources
        ├── resume/          # ATS score and job match
        ├── cover-letter/    # generation and exports
        ├── interview/       # questions, recording, analysis and history
        ├── assistant/       # conversations, streaming, approvals and memory
        └── settings/        # appearance, AI configuration and secure secrets
```

Each feature owns its page, components, API functions, model, state and styles. Other features and the app import its public `index.ts`. `app → features → shared` is the dependency direction; shared never imports a feature. Cross-feature notifications use `shared/events.ts`. Only `shared/lib/http.ts` calls `fetch`; request construction and endpoint strings belong in feature API modules (`api.ts`, plus Profile's `resumeApi.ts`). A feature can call another feature's exported API without reaching inside its directory. `app/styles.ts` is the explicit exception that assembles feature CSS in the established cascade order.

Pages mount on their first visit and remain mounted when hidden, preserving form drafts. This is lazy mounting within a single bundle, not runtime code splitting. Hash routes retain existing links, including `#public-jobs`, `#public-jobs/map`, `#waterlooworks`, `#applications`, `#resume-ats`, `#job-match`, `#cover-letter`, `#interview-coach`, `#assistant`, `#profile` and `#settings`.

FastAPI serves the built renderer and API on the same origin. Electron keeps the existing loopback/token security model and restricted preload bridge. Forge copies `frontend/dist` to the packaged `Resources/dist` (macOS) or `resources/dist` (Windows). Python's desktop runtime resolves the repository build in development and the packaged resource directory in releases. The entry HTML uses `no-store`; successful hashed assets are immutable; unhashed public assets revalidate regularly.

## Development and checks

```sh
npm ci --prefix frontend
npm --prefix frontend run build
# In a separate terminal while editing:
npm --prefix frontend run dev
# Start the existing FastAPI sidecar with an explicit disposable DATABASE_URL.
make frontend-check
make check
```

The watch command rebuilds files; refresh the same-origin page to load changes. It does not create a separate API origin. `make frontend-check` runs TypeScript, architectural boundaries, behavior tests, the production build, Electron syntax checks and packaging tests. `make contract` scans TypeScript API references against FastAPI's OpenAPI paths. Backend-only tests and contract tooling can import the app before building the renderer; serving the UI still requires a build.

## Feature behavior

Public Jobs and WaterlooWorks share the posting UI but retain separate APIs and data. Search supersedes stale requests, resets cursors and supports infinite scrolling. The shared reader loads full details, validates application links, exposes bookmarks, and sends a typed job context to career tools. The map requests geographic distribution and selects a public-jobs country/region filter. A last-viewed job context remains available to the Assistant attachment picker.

WaterlooWorks polls connection and run status. Sync choices include postings, submitted applications, or both. When both are selected, posting collection completes before submitted applications are synchronized. Successful application sync broadcasts `applications:changed`. Source-board, opportunity-type, work-mode, location and posted-date filters retain the previous contracts.

Applications owns bookmarks and the backend stage vocabulary. Its pipeline supports persistent URL filters, numbered paging, bulk changes/deletion, custom records, detail editing, history and CSV export. The public `BookmarkButton` shares state with job lists and recommendation cards.

Profile edits autosave with stable record keys and field validation. Resume imports produce reviewable drafts that can be applied or discarded. Career tools share Profile/PDF candidate sources, job handoff and field feedback. ATS scoring and matching remain deterministic; optional commentary, cover-letter generation and interview generation use the selected AI provider.

Assistant owns conversation creation, selection/deletion, streamed replies, recommendation cards, pending-action review, and career memory. At most five jobs are attached, distinguished by source and ID. Switching conversations invalidates old requests; stopping generation keeps a partial response. Streams must contain a final result. History restores message-associated tool cards and pending approvals. Approvals require explicit review before writes; completed Tracker/Profile mutations broadcast the corresponding feature event. Attachment, memory and job-detail panels preserve the conversation beside them. Narrow layouts show one pane at a time.

## State and rendering safety

React renders ordinary text. The shared Markdown renderer escapes HTML and filters unsafe URL schemes before job descriptions or generated text are inserted. Field errors stay beside their controls, destructive operations use confirmation sheets, and errors use contextual toasts. API errors preserve readable backend validation details.

AI settings remain local because each generation request carries its configuration. Electron encrypts API keys through the OS secure store and persists only non-secret settings in local storage; browser development retains the existing local fallback. Server-backed data remains authoritative in PostgreSQL/SQLite. Stores and `useSyncExternalStore` coordinate feature state; there is no new global state framework.

## Migration scope

The old prerendered HTML, React islands and imperative DOM feature modules have been removed. Existing API routes, CSS classes and user-facing workflows are retained. The backend DDD migration is a separate follow-up; this frontend migration changes backend code only where necessary to serve and package the new build.
