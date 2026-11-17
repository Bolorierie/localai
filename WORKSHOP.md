# Notes for the Workshop

The Workshop reads this file at the start of every task, so the assistant knows the project without searching for it. Keep it short: every line costs room in a small model's memory.

## Where things live

- `frontend/` is Next.js 16 (App Router), React 19, TypeScript and Tailwind CSS 4.
  - `src/app/page.tsx` is the one screen. It switches between the views (home, chat, photos, workshop) and opens the Settings dialog.
  - `src/app/globals.css` holds the theme tokens and the Markdown styles.
  - `src/components/` has the parts of the screen:
    - layout and chat: `Sidebar`, `ChatHeader`, `ChatWindow` (the message list), `MessageBubble`, `ChatInput`
    - pages: `Home`, `PhotosPage`, `WorkshopPage`
    - settings: `SettingsDialog`, `ModelPicker`
    - `StepList`, the steps an answer or task took
    - `KoiPond`, the background
  - `src/lib/api.ts` has every call to the backend. `request(path, parse, options)` sends it and checks the answer with a `parse...` function.
  - `src/lib/types.ts` has the shared types.
  - `src/hooks/` has state shared by several components: `useChat`, `useAiSettings` (model, internet, keys), `useHealth`, `useKoiPond`.
- `backend/` is FastAPI with SQLite (SQLAlchemy).
  - `main.py` has all the endpoints.
  - `schemas.py` has the request and response shapes (Pydantic).
  - `models.py` has the database tables.
  - `settings.py` has the saved app settings.
- `tests/` holds the backend tests (pytest). They use a fake model, so they run offline.

## How to do common things

- **Colors.** Use the theme tokens as Tailwind classes, never hex colors in components. The tokens are `bg`, `panel`, `raised`, `line`, `ink`, `mute`, `accent`, `danger`, `ok`, `warn`, `violet` and `teal`. Examples: `bg-panel`, `text-mute`, `border-line`, `bg-accent/10`. To change a color everywhere, change the token in `globals.css` (`@theme { --color-... }`).
- **Icons** come from `lucide-react` (version 0.468), e.g. `import { Fish } from "lucide-react"`. Very new icon names may not exist in it.
- **Components** that use state, effects or the browser start with `"use client";`.
- **Settings dialog** (`SettingsDialog.tsx`).
  - Each group is a `<Section icon title>`, and an on/off option is a `<Switch checked onChange label>`.
  - Keep the existing sections when adding one.
- **A setting the backend should remember** (it changes what the assistant does) touches seven places:
  1. a default in `backend/settings.py` `DEFAULTS`
  2. a field in `SettingsUpdate` and `SettingsResponse` in `schemas.py`
  3. the `/settings` endpoints in `main.py`
  4. `AppSettings` in `types.ts`
  5. `parseSettings` in `api.ts`
  6. a setter in `useAiSettings.ts`
  7. the control in `SettingsDialog.tsx`
- **A look-only preference** (theme, background, layout) stays in the browser. Copy `src/hooks/useKoiPond.ts`: localStorage plus `useSyncExternalStore`, wrapped in try/catch.
- **A new database column:**
  - add it in `models.py`
  - add an `add_column(...)` line in `main.py`'s `lifespan`, so older databases get it too
- **Text in the app** is short, plain English that tells people what happens.

## Rules

- You can't change these files: `backend/workshop.py`, `agent.py`, `tools.py`, `web.py`, `keys.py`, the existing tests, `frontend/package.json` and the setup files. You also can't change this file.
- No new npm or Python packages: they can't be installed from the Workshop.
- Change only what the task needs. Don't rewrite or reorder code around it, and never drop existing features, settings or sections.
- New backend behavior gets a new test file in `tests/` (existing tests can't be changed).
