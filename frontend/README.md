# Restock Radar dashboard

Next.js 16 (App Router, Cache Components) and React 19. Every page is a client component that calls the
FastAPI backend with the signed-in user's bearer token.

```powershell
npm install
npm run dev          # http://localhost:3000
npx tsc --noEmit; npx eslint src; npm run build
```

`NEXT_PUBLIC_API_BASE` sets the API URL (default `http://127.0.0.1:8000`). The dashboard's origin
must be listed in the backend's `CORS_ORIGINS`.

| Path | Purpose |
|---|---|
| `src/context/AuthContext.tsx` | Session (localStorage via `useSyncExternalStore`), `api()` helper, role checks |
| `src/lib/useApiData.ts` | Effect-safe data loading with `reload()` |
| `src/lib/store.ts` | Shelf and snapshot selection shared across pages |
| `src/components/AuthImage.tsx` | Loads protected `/media/...` images as blobs |
| `src/components/charts.tsx` | SVG line chart, bar list, confidence histogram (each with a table view) |
| `src/app/*` | Overview, Visual monitoring, History & alerts, AI assistant, Agents & approvals, Administration |

See `AGENTS.md`: this Next.js version differs from older releases, so read
`node_modules/next/dist/docs/` before changing framework-level code.
