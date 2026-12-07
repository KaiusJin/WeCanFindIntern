# Frontend

React + TypeScript UI, bundled by esbuild into `frontend/dist`. The backend serves it.

## Layout

| Folder | Holds |
|---|---|
| `src/app` | App shell, navigation, page registry |
| `src/features/<name>` | One page each: `jobs`, `waterlooworks`, `applications`, `profile`, `resume`, `cover-letter`, `interview`, `assistant`, `knowledge`, `growth`, `settings`. `feedback` has no page: it sends interaction events and provides the preferences panel used in Settings |
| `src/shared` | Code used by several features: job list and filters (`posting`), career form fields, hooks, HTTP/SSE/markdown helpers, base styles |

A feature folder usually has `api.ts` (backend calls), `model.ts` (types and
pure logic), `store.ts` (state), the page component, and `styles/`.

## Rules

- `shared` imports only `shared`.
- `features` never import `app`.
- One feature imports another only through its `index.ts`.
- Only `api.ts` files call the HTTP client.
- Features signal each other through `shared/events.ts`; for example Knowledge
  and Growth emit `assistant:open-session` to show a workflow in the Assistant.

`scripts/check-boundaries.mjs` checks these rules.

## Commands

```sh
npm --prefix frontend run dev     # rebuild on change
npm --prefix frontend run check   # typecheck, boundaries, tests, build
```

`scripts/dev/verify_frontend_api_contract.py` checks that every API path used
here exists in the backend OpenAPI schema.
