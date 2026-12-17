# Deploying a demo on Render (free plans)

`render.yaml` creates three things on Render:

| Render resource  | What it runs                                         |
|------------------|------------------------------------------------------|
| `sakhi-db`       | PostgreSQL with pgvector (free plan, expires after 30 days) |
| `sakhi-backend`  | FastAPI backend (`uvicorn main:app`)                 |
| `sakhi-frontend` | Next.js app (customer form and staff dashboard)      |

No secret is stored in the repository. You type the values marked
"sync: false" into the Render dashboard, and Render generates
`AUTH_SECRET` and `BACKEND_JWT_SECRET` (the frontend reads the backend's
`BACKEND_JWT_SECRET`, so the two always match).

On every start the backend runs `init_db.py`, `seed_db.py` and
`ingest_documents.py` before the server. They only add what is missing
(tables, categories and teams, policy documents) and never delete
anything, so a restart is safe. The embedding model is downloaded during
the build.

## 1. Push the code

The branch must contain `render.yaml`:

```bash
git push origin month-4-auth-stage-1
```

## 2. Create the Blueprint

1. Sign in at render.com with GitHub (free).
2. **New → Blueprint**, choose the `ai-assistant` repository and the
   branch `month-4-auth-stage-1`.
3. Render shows the three resources and asks for these values:

| Setting                         | Where it goes | Value                                            |
|---------------------------------|---------------|--------------------------------------------------|
| `GROQ_API_KEY`                  | backend       | your Groq API key                                |
| `STAFF_EMAILS`                  | backend **and** frontend | the same list, e.g. your Google email |
| `AUTH_GOOGLE_ID`, `AUTH_GOOGLE_SECRET` | frontend | the same Google OAuth client as locally     |
| `BACKEND_URL`                   | frontend      | `https://sakhi-backend.onrender.com`             |

4. Click **Apply**. The first deploy takes about 5–10 minutes.

## 3. Check the backend

Open `https://sakhi-backend.onrender.com/health/ready`. It should show
`{"status":"ready"}`.

If Render gave the backend a different address (shown at the top of the
service's page), copy it, open **sakhi-frontend → Environment**, set
`BACKEND_URL` to it and click **Save** (the frontend redeploys).

## 4. Allow the Render address in Google sign-in

Google Cloud Console → **APIs & Services → Credentials** → your OAuth
client:

- Authorized JavaScript origins: add `https://sakhi-frontend.onrender.com`
- Authorized redirect URIs: add
  `https://sakhi-frontend.onrender.com/api/auth/callback/google`

Use the frontend's real address if it differs. Keep the localhost
entries. Changes can take a few minutes.

## 5. Use it

Open `https://sakhi-frontend.onrender.com`, sign in with an email in
`STAFF_EMAILS`, and try `/customer` and the staff dashboard.

## Before a demo

Free services sleep after about 15 minutes without visits and take
about a minute to wake up. Five minutes before the demo, open the
backend's `/health/ready` and then the frontend, and submit one test
complaint.

## If something goes wrong

| Problem                                   | Fix                                                        |
|-------------------------------------------|------------------------------------------------------------|
| Google shows `redirect_uri_mismatch`      | Step 4: the redirect URI must match the frontend address exactly |
| "Not authorized" after signing in         | Add your email to `STAFF_EMAILS` in **both** services       |
| First complaint fails after a quiet period| The backend was waking up: wait a minute and submit again   |
| Backend build fails on the Python version | Set `PYTHON_VERSION` (backend → Environment) to the version from `python --version` on your Mac |
| Blueprint cannot create the database      | A free Render account has one free database; delete an unused one or choose another provider |
| Logs                                      | Each service's **Logs** tab (they never contain secrets or customer messages) |
