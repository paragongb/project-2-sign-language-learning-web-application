# Handly on Cloudflare Containers

This Worker forwards requests to Handly's Django application. The Dockerfile uses the parent Django directory as its build context and collects the static files during the build.

## Run locally

On Windows, run the full Wrangler preview in WSL with Docker Desktop's WSL integration enabled. PowerShell can run the unit tests and Docker-backed dry run.

1. Start Docker Desktop in Linux-container mode. From this directory run `npm ci`.
2. For a full local preview, use a test PostgreSQL database with Django's migrations applied. Create `.dev.vars` in this directory with these values. Use a test-only secret key and keep the file out of Git.

   ```dotenv
   DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
   DATABASE_URL=postgresql://user:password@host/handly_test?sslmode=require
   SECRET_KEY=replace-with-a-test-only-secret
   ```

3. Run `npm run dev -- --local-protocol=https`. Open the HTTPS address printed by Wrangler. Django requires HTTPS for login and other form submissions.

Run `npm test` for the Worker routing tests and `npm run check` for TypeScript and Wrangler's Docker-backed dry run.

## Deploy

1. Set `DJANGO_ALLOWED_HOSTS` in `wrangler.jsonc` to your Worker hostname, such as `handly-cloudflare.your-subdomain.workers.dev`. Use comma-separated hostnames if you also add a custom domain.
2. From the parent Django directory, run `.\.venv\Scripts\python.exe setup_cloud_database.py` in PowerShell. Paste your hosted PostgreSQL connection URL at the hidden prompt and choose your administrator credentials. The script applies the migrations and saves the database URL and a Django secret key in the private `.env.production` file in this directory.
3. From this directory, with Docker running and Wrangler signed in, run `npm run deploy -- --secrets-file .env.production`.

`GET /health` checks whether Django can answer requests. Use a database-backed page such as Lessons to verify PostgreSQL connectivity. The Worker provides the public host and HTTPS scheme to Django and preserves the original response, including redirects and session cookies.
