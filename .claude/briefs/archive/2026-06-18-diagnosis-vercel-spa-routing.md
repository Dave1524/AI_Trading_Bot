# Diagnosis: Vercel SPA Routing 404 on React Router paths

**Track:** Frontend (universal)  
**Date:** 2026-06-18  
**Reported symptom:** 404 errors when visiting `https://aitradingbotfrontendvps.vercel.app/login` and other non-root paths

## Reproduction

```bash
# Root path works (200)
curl -I https://aitradingbotfrontendvps.vercel.app/
# HTTP/2 200

# Sub-paths fail (404)
curl -I https://aitradingbotfrontendvps.vercel.app/login
# HTTP/2 404 
# x-vercel-error: NOT_FOUND
```

Valid paths tested:
- ✅ GET `/` → 200 (index.html served)
- ✅ GET `/assets/index-*.js` → 200 (static assets work)
- ❌ GET `/login` → 404 (SPA route not caught)
- ❌ GET `/charts` → 404 (would fail same way)

## Root cause

The `vercel.json` is missing the critical SPA routing fallback rewrite. 

**Current config** (`vercel.json` line 2-4):
```json
{
  "rewrites": [
    { "source": "/api/:path*", "destination": "http://138.201.88.30:8000/api/:path*" }
  ]
}
```

**Problem:** When Vercel receives a request for `/login`, it looks for a literal file named "login" in the `dist/` directory. It doesn't exist, so Vercel returns 404 before React Router ever gets a chance to handle client-side navigation.

**What should happen:** All non-file requests (like `/login`, `/charts`, etc.) should be rewritten to `/index.html`, which loads the React app. React Router then handles the navigation based on the URL.

## Data flow trace

```
GET /login
  ↓
Vercel looks for file dist/login (NOT FOUND)
  ↓
Returns 404 to client (BROKEN — should rewrite to index.html)
  ↓
React Router never loads, user sees error
```

**Correct flow:**
```
GET /login
  ↓
Vercel rewrites to /index.html (if not a real file)
  ↓
Returns dist/index.html (200)
  ↓
React app loads, React Router handles /login navigation ✓
```

## Affected files

- `vercel.json` — missing SPA fallback rewrite; currently only handles `/api/:path*`

## Suggested fix

Update `vercel.json` to add a catch-all fallback rewrite for SPA routes:

```json
{
  "rewrites": [
    { "source": "/api/:path*", "destination": "http://138.201.88.30:8000/api/:path*" },
    { "source": "/(.*)", "destination": "/index.html" }
  ]
}
```

**Why this works:**
- The first rewrite catches API routes and proxies them to the VPS
- The second rewrite catches EVERYTHING ELSE (including `/login`, `/charts`, etc.) and serves `index.html`
- The browser's URL stays as `/login`, but the file served is `index.html`
- React Router on the client sees the URL as `/login` and renders the correct page
- Note: Vercel evaluates rewrites top-to-bottom; the API rewrite matches first, other paths fall through to the catch-all

## Regression test

After deploying the fix:
```bash
# All these should return 200 + valid index.html content
curl -I https://aitradingbotfrontendvps.vercel.app/login
curl -I https://aitradingbotfrontendvps.vercel.app/charts
curl -I https://aitradingbotfrontendvps.vercel.app/hyperliquid

# API rewrites still work
curl -I https://aitradingbotfrontendvps.vercel.app/api/health
```

## Related concerns

- **API endpoint returning 405:** The `/api/health` endpoint returns 405 METHOD_NOT_ALLOWED (tested via curl -I which sends HEAD). This is likely a separate issue with the endpoint definition, not the routing. The frontend's Fetch will use GET/POST correctly.
- **Vercel caching:** The Vercel response shows `x-vercel-cache: HIT` on root; once fixed, clear the cache (or Vercel will auto-invalidate after 60s).
