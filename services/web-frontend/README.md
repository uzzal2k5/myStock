# web-frontend

Backend-for-frontend (Node.js, Express, EJS) for myStock.

* Login posts to the Identity service; the access and refresh tokens live only in the
  server-side session. The browser gets an `HttpOnly`, `SameSite=Lax` session cookie.
* `/api/v1/<service>/...` is proxied to the matching microservice with the session's
  bearer token and `X-Tenant-ID`. Client-supplied tenant, internal and auth headers are
  dropped, so a browser cannot switch tenants. Writes need the session CSRF token.
* Pages are schema-driven (`app/models/modules.js`): each module declares its API path,
  columns and create-form fields. Navigation is filtered by the token's permissions
  (display only; the services enforce RBAC).
* Every module screen shares one layout: a collapsible "Add new" panel on the left
  (`templates/partials/split-add-start.ejs` / `split-add-end.ejs`, collapsed by default to
  a slim rail) and the records list on the right, which widens when the panel is collapsed.
  `static/js/app.js` wires every `[data-split]` container and fires `split:toggle`.
  Generic modules (`templates/module.ejs`) add search, filters and a details dialog with
  Update and Delete; Vault Service and Procurement have their own screens on the same layout.
* Settings is a group of pages (`app/models/settings-sections.js`), listed under Settings in
  the sidebar: General, Sign-in configuration and Audit log (Tenant Administrators),
  SMTP configuration, Configuration data (VM operating systems) and Advanced settings.
* The dashboard polls `/api/v1/operations/dashboard/summary` every
  `DASHBOARD_POLL_SECONDS` (default 30).
* Every signed-in page shares the chrome in `templates/partials/header.ejs` / `footer.ejs`
  (behaviour in `static/js/chrome.js`): the myStock brand opens an About dialog, the bell shows
  the caller's notifications (`/api/v1/communications/notifications`, unread count polled every
  `NOTIFICATION_POLL_SECONDS`, default 60), the profile panel shows `/api/v1/identity/me` with Sign out,
  Settings collapses in the sidebar, and the footer's "Developed by PipaOps" opens the in-app
  PipaOps Contact page (`/pipaops`; the sign-in page links `PIPAOPS_CONTACT_URL` instead). Menu icons
  live in `models/icons.js`.
* Partial navigation (`static/js/nav.js`): clicks on in-app links and the header search fetch the page
  with `X-myStock-Nav: partial`; the server renders only `.page-body` (title, active menu key and page
  scripts as data attributes) and the script swaps it in with the History API. Header, sidebar, footer,
  open menus and the bell's polling stay as they are; a skeleton shows in the content area if a page
  takes longer than 140 ms. Page scripts register with `myStock.page((scope) => …)` instead of
  `DOMContentLoaded`: they run again on every visit, and must pass `scope.signal` to document/window
  listeners and use `scope.every()` for intervals so nothing keeps running after the page is left.
  A new deploy (asset hash), a sign-in redirect or a network error falls back to a normal page load.
* PipaOps Contact page (`/pipaops`): marketing copy in `models/pipaops.js`; contact details come only
  from `PIPAOPS_PHONE`, `PIPAOPS_EMAIL`, `PIPAOPS_WHATSAPP`, `PIPAOPS_ADDRESS` (+ optional
  `PIPAOPS_MAP_URL`) and `PIPAOPS_WEBSITE_URL`; each is validated and hidden when unset or malformed.
  The inquiry form posts to the communication service (`POST /api/v1/communications/vendor-inquiries`),
  which stores every inquiry and also emails it to `PIPAOPS_INQUIRY_EMAIL` through the tenant's SMTP.
* Settings → Personalize Tenant Domain (`/settings/domain`): Tenant Administrators save a portal domain,
  confirm it by typing it again, publish a DNS TXT record and verify it; a verified domain pre-fills
  the Tenant ID on the sign-in page.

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
