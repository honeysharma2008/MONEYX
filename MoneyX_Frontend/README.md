# MoneyX Frontend

Vanilla HTML, CSS and JavaScript frontend for MoneyX. No React, Node.js, build system or frontend framework.

## Included pages

- Login, registration, forgot/reset password and email verification
- Dashboard with group contributions, shared balances and recent expenses
- Groups, create/join groups and group details/invitations
- Expense entry and expense history
- Individual and group savings
- Monthly reports
- Settings and light/dark theme

## 1. Configure the backend

The frontend is configured to call the local API at `http://localhost:8001/api/v1`
because port 8000 is already used on this machine.
In Neon, copy the connection string for your project and place it in `DATABASE_URL`
inside `backend/.env`. Use Neon’s pooled connection URL for the running application.
Copy `backend/.env.example` to `backend/.env` first; the checked-in example URLs are
placeholders and must be replaced. URL-encode special characters in the database
password.

Set `TEST_DATABASE_URL` to a separate, dedicated test database. Never point it at the
production Neon database; the automated test setup clears its database.

Run the backend from the `backend` folder:

```powershell
py -m pip install -r requirements.txt
py -m alembic upgrade head
py -m uvicorn main:app --reload --host 127.0.0.1 --port 8001
```

The backend's default CORS origins allow `http://localhost:5500` and
`http://127.0.0.1:5500`. If you serve the frontend from another origin, add that
origin to `CORS_ORIGINS` in `backend/.env`.

## 2. Run the frontend

In a second terminal, serve this folder using Python's built-in static server:

```powershell
py -m http.server 5500
```

Open `http://localhost:5500/login.html`. Keep the hostname as `localhost` for both
frontend and API so the browser sends the session cookie correctly. Do not open the
HTML files using `file://`.

No Node.js is required.

Email verification and password-reset links are sent with Resend by default. Set
`RESEND_API_KEY` and `SMTP_FROM_EMAIL` in `backend/.env`; verify the sender domain with
Resend before sending. To use SMTP instead, set `EMAIL_PROVIDER=smtp` and configure
`SMTP_ENABLED`, `SMTP_HOST`, and the SMTP credentials. Missing or rejected provider
configuration is returned as an error rather than reported as a successful send.

## 3. Security notes

- The browser never connects directly to Neon.
- No database credentials or secret keys belong in this frontend.
- Authentication is expected to use HTTP-only cookies.
- `localStorage` is used only for the non-sensitive theme preference.
- The backend must enforce all permissions, financial calculations, group membership and savings ownership.
- The frontend is not a substitute for backend security.
