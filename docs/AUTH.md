# Accounts, the five roles, and what they can reach

How access control works in this application: who exists, what each role may do, which
page needs which permission, and what is still missing. `app/auth.py` is the code;
`tests/test_auth.py` asserts the matrix and the gate.

## The five roles

The names and permissions come from the 12 December 01:16 specification, section 5B. An
earlier master document used different names (Road Inspector, Manager); that one is
superseded by the message, and this file follows the message.

| Role | What it may do | Permissions |
| --- | --- | --- |
| **Administrator** | Manage users and system settings. Full access. | all eight |
| **Inspector** | Create and conduct inspections. | `inspect.create`, `view.dashboards`, `view.reports`, `view.records` |
| **Engineer** | Review detections and severity. | `review.detections`, `view.dashboards`, `view.reports`, `view.records` |
| **Supervisor** | Approve reports and maintenance priorities. | `reports.approve`, `view.dashboards`, `view.reports`, `view.records` |
| **Viewer** | Read authorized reports and dashboards. | `view.dashboards`, `view.reports` |

Eight permissions, each named for what a person does rather than for a widget:
`inspect.create`, `review.detections`, `reports.approve`, `users.manage`,
`settings.manage`, `view.dashboards`, `view.reports`, `view.records`.

## Which page needs which permission

Every page the application can route to is mapped, and **a page with no mapping is
refused**. That is the deliberate failure mode: a page added later without an entry is
closed, not open, and a test fails so somebody notices rather than discovering it in a
demonstration.

| Page | Permission |
| --- | --- |
| Dashboard, Analytics, Map and location, Road condition index, Road trends, About | `view.dashboards` |
| New inspection, Camera snapshot, Video (optional), Survey mode, Labelling (Egyptian set) | `inspect.create` |
| Review, Defect register | `review.detections` |
| Risk alerts | `reports.approve` |
| History, Reports, Model card | `view.reports` |
| Roads and segments | `view.records` |
| Threshold trade-off, Backup and sync | `settings.manage` |

The sidebar only offers the pages the signed-in role may open, and the same check runs
again before the page is routed to. A navigation list is a convenience; the check is the
access control.

## The first account, and how the mode changes

The application will not invent an administrator. Until somebody creates one, it runs in
**open demonstration mode**, described below. Create the first account from the machine
that holds the database:

```bash
python -m app.auth create --username eslam --name "Eslam Hassan" --role Administrator
python -m app.auth list
python -m app.auth role --username eslam --role Supervisor
```

As soon as one account exists the application switches to **accounts mode**: the sidebar
shows a sign-in form instead of the demonstration banner, and nothing is reachable without
a role.

Passwords are hashed with PBKDF2-HMAC-SHA256, 240,000 iterations, a 16-byte per-user salt,
compared in constant time, and stored as `pbkdf2_sha256$iterations$salt$hash` so the
parameters travel with the hash. No new dependency: it is all standard library.

## Open demonstration mode, and why it exists

The deployed application is what the project is demonstrated with, and a login wall in
front of it would break the demonstration. So while the user store is empty:

* the sidebar says **"Open demonstration: no accounts exist yet"**, in the interface and
  not only in this file;
* the application acts as one labelled identity, `demo (no accounts configured)`, which
  holds the Inspector role, so an inspection can still be run and every record it writes
  is attributed to that name;
* the administrative pages (Backup and sync, Threshold trade-off) are **refused**, because
  a demonstration store should not be restorable or reconfigured by whoever opens the
  link;
* setting `RIP_DEMO_READ_ONLY=1` turns the same mode read-only, which is what a public
  deployment that should never accept a write wants. Every dashboard, report and register
  stays available; the inspection pages are refused with that reason.

Both switches are stated in the sidebar and on the About page, so a person looking at a
deployment can tell a secured installation from an open demonstration without reading this
file.

## What the access log records

Every sign-in, failed sign-in, role change, user creation, deletion and disable is
appended to `auth_events` with the actor, the role and the time. The table is append-only
by trigger: SQLite refuses to update or delete a row, so the log cannot be tidied up after
the fact. Inspections written through the interface carry the signed-in display name in
`created_by`.

## What is still missing

Named here rather than left to be discovered:

* **No password reset flow.** An administrator can create a new account or change a role;
  a forgotten password is a new account.
* **No lockout and no rate limiting** on sign-in attempts. Failures are logged, but
  nothing stops a patient guesser.
* **No session expiry** beyond closing the browser tab, and no "remember me" choice.
* **No per-record ownership.** A Viewer sees every record in the database, which is what
  "authorized reports and dashboards" means for one organisation on one machine.
* **The API is a separate surface.** It keeps its own two scopes (`read`, `write`) and is
  not wired to these users. Unifying them is the next step, and `docs/API.md` says the
  scopes are not a permission model.
* **Multi-tenant separation** does not exist: there is one database, so there is one
  organisation.
