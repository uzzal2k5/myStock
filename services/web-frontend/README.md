# web-frontend

Backend-for-frontend (Node.js, Express, EJS) for the IT inventory platform.

* Login posts to the Identity service; the access and refresh tokens live only in the
  server-side session. The browser gets an `HttpOnly`, `SameSite=Lax` session cookie.
* `/api/v1/<service>/...` is proxied to the matching microservice with the session's
  bearer token and `X-Tenant-ID`. Client-supplied tenant, internal and auth headers are
  dropped, so a browser cannot switch tenants. Writes need the session CSRF token.
* Pages are schema-driven (`app/models/modules.js`): each module declares its API path,
  columns and create-form fields. Navigation is filtered by the token's permissions
  (display only; the services enforce RBAC).
* The dashboard polls `/api/v1/operations/dashboard/summary` every
  `DASHBOARD_POLL_SECONDS` (default 30).

## Layout

```
app/
  models/      module registry (API path, columns, form fields per module)
  services/    Identity service client
  routes/      login/logout, pages, /api proxy
  core/        config, session auth, CSRF
  templates/   EJS views
  static/      CSS and browser JS
  app.js       Express app factory; server.js starts it
tests/
```

```bash
cp .env.example .env   # fill SESSION_SECRET
npm install
npm start              # http://localhost:3000
npm test
```

The default session store is in-memory, which suits a single replica. For more than
one replica pass a shared store (for example `connect-redis`) to `createApp`.
