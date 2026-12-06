---
status: accepted
---

# Neon Auth with FastAPI JWKS Verification

We use **Neon Auth (Managed Better Auth)** with email and password sign-up (open self-signup, immediate login without an email verification gate, and 6-digit email codes for password resets) paired with **FastAPI JWKS JWT verification** and runtime `/api/auth/config` discovery, while retaining an explicit **SQLite-only local development bypass** when Neon Auth environment variables are unset.

## Considered Options

- **Built-in FastAPI session cookies in our app database**: Keeps everything inside SQLite and Postgres with zero external auth origins, but requires building and maintaining password hashing, email delivery for password resets, and session rotation ourselves.
- **Neon Auth (Managed Better Auth) + FastAPI JWKS**: Offloads password storage, session cookies, and 6-digit reset emails to Neon Auth on our existing `aws-us-east-2` Neon project, while FastAPI verifies short-lived EdDSA/JWT bearer tokens via cached JWKS and stores application `user_profiles` in our database.

## Consequences

- The Vite frontend discovers `neon_auth_url` at runtime from `GET /api/auth/config` instead of baking `VITE_NEON_AUTH_URL` at build time, so Heroku Config Vars apply without rebuilding the slug.
- Local offline development and pytest remain self-contained on SQLite via an explicit `local_bypass` mode (which acts as a local Admin and accepts test-user overrides), whereas Postgres deployments **never** enable `local_bypass` and always require valid JWTs for authenticated endpoints.
