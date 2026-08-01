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

## Root cause

The `vercel.json` is missing the critical SPA routing fallback rewrite. Vercel looks for a literal file named "login" in `dist/`, doesn't find it, and returns 404. React Router never gets loaded.

## Affected files

- `vercel.json` — missing SPA fallback rewrite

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

This ensures all non-API, non-file requests serve `index.html`, allowing React Router to handle client-side navigation.

## Regression test

After fix:
```bash
curl -I https://aitradingbotfrontendvps.vercel.app/login    # should be 200
curl -I https://aitradingbotfrontendvps.vercel.app/charts   # should be 200
```
