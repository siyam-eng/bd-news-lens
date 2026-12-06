---
status: accepted
---

# Optimistic UI and Local-First Visitor Sync

We preserve immediate `0 ms` optimistic UI updates with revision counters and snapshot rollback for authenticated **Members**, and extend the same instant interaction model to unauthenticated **Visitors** via `localStorage`-backed **Study State**, **Annotations**, and client-side Markdown export that auto-merge once into a Member's database account upon sign-up or sign-in.

## Considered Options

- **Read-only Visitor mode (gating highlights and bookmarks behind login)**: Simpler client state, but forces every curious reader to create an account before trying inline highlighting or saving an editorial.
- **Local-first Visitor mode + one-time auto-merge on auth**: Visitors highlight, take notes, toggle read/bookmark flags, and export their Essay Notebook immediately in `localStorage`; signing up or signing in posts those items once to `/api/auth/sync-visitor`, clears `localStorage` only after server confirmation, and switches seamlessly to optimistic DB-backed syncing.

## Consequences

- Remote Neon Postgres write latency never blocks reading, highlighting, or editing notes in the browser.
- Concurrent optimistic edits remain race-safe via per-field revision counters and pending-create ID mapping in `editorialSession.ts`.
- Visitor `localStorage` data is never silently discarded on transient network errors during sign-in sync; clearing happens strictly after `200 OK` from `/api/auth/sync-visitor`.
