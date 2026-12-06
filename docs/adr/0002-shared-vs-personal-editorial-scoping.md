---
status: accepted
---

# Shared vs. Personal Editorial Scoping and Per-Member Privacy

We partition `editorial_articles` using `owner_user_id` (`NULL` for **Shared Editorials**, non-null for **Personal Editorials**), isolate **Study State** (`editorial_study_state`) and **Annotations** (`editorial_annotations`) strictly per **Member**, and restrict Gemini LLM grading to Shared Editorials only.

## Considered Options

- **Separate tables for personal vs. shared editorials**: Duplicates grading, search, filtering, and annotation foreign-key logic across two schemas.
- **Single `editorial_articles` table with `owner_user_id` + per-user `editorial_study_state`**: Keeps one unified query, search, and annotation pipeline while enforcing visibility (`owner_user_id IS NULL OR owner_user_id = :user_id`), replacing the global `UNIQUE(url)` constraint with partial unique indexes scoped separately for Shared vs. per-owner Personal URLs.

## Consequences

- Regular Members can import URLs or paste essays as **Personal Editorials** without polluting the shared feed, colliding on shared URLs, or consuming shared Gemini API quota (Personal Editorials receive instant heuristic grading only).
- **Admins** choose **Shared** (default) or **Personal** visibility when importing or adding editorials manually.
- Pre-migration personal annotations and read/bookmark flags are tagged with a `'__legacy__'` owner sentinel and atomically claimed by the first bootstrapped Admin (`BDNEWS_ADMIN_EMAILS`) on initial sign-in.
- Even Admins cannot read, edit, or export another Member's Study State, Annotations, or Personal Editorials.
