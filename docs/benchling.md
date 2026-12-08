# Benchling protocol importer

Convert a Benchling Protocol — Protocol resource, Workflow Task, or
Notebook Entry — into a Rhylthyme program you can follow as a live
timeline at the bench.

> **Status: Phase 4 shipped.** CLI + offline mode (Phase 1), full
> protocol/workflow/entry coverage with multi-track instrument split
> (Phase 2), AES-GCM token storage with connect/disconnect UI
> (Phase 3), web URL-paste import + MCP `import_from_source: "benchling"`
> (Phase 4). Phase 5 adds /connect-page discovery polish and an
> import cache. Connecting and importing in the web app is covered in the
> user guide: [docs.rhylthyme.com/web-app/benchling](https://docs.rhylthyme.com/web-app/benchling/).

---

## Where this stands

**Have an enterprise Benchling account? We'd like to hear from you:
[support@rhylthyme.com](mailto:support@rhylthyme.com?subject=Benchling%20enterprise%20account).**
We don't currently have an enterprise tenant to test with, and working with
a lab that does is the next step for this integration.

Benchling makes API access and Benchling Apps available to enterprise tenants
only, so live import needs an enterprise account either way. Offline
conversion of a saved Benchling response needs no account.

| How you connect | Status |
| --- | --- |
| **Offline / CLI** with a saved response | Available. |
| **Personal API token** | Available, not yet confirmed on a live tenant. rhylthyme-importers 0.4.8 and later send tokens as HTTP Basic, as Benchling documents; earlier versions send `Bearer`. If a token is refused, tell us. |
| **Sign in with Benchling** | Not available yet. The code is written, but the Rhylthyme app isn't registered with Benchling, which takes an enterprise tenant. The button stays hidden until it is. |

---

## What's the user experience?

You have three entry points after a one-time connect:

| Entry point | Where | When to use |
| --- | --- | --- |
| **Settings → Benchling** | Web app | Connect / disconnect your tenant (one-time). |
| **Upload modal URL paste** | Web app | Paste a Benchling protocol URL. Auto-detects the tenant. |
| **`import_from_source: "benchling"`** | Claude Desktop / MCP | Search your library by keyword; import a protocol by id or URL. |

All three go through the same Phase-1/2 importer, so the resulting
Rhylthyme program is identical regardless of which path you came in by.

---

## Quickstart (live mode)

There are two ways to connect: **Sign in with Benchling** (OAuth), when
your tenant has installed the Rhylthyme app, or a **personal API token**.
Both need an enterprise Benchling tenant. Today, use the API token: see
[Where this stands](#where-this-stands).

### Sign in with Benchling

*Not available yet. This describes how it will work once the Rhylthyme app is
registered with Benchling.*

Sign in to lab.rhylthyme.com, open **Edit profile**, scroll to
**Benchling (optional)**, type your tenant subdomain and click **Sign in
with Benchling**. Benchling asks you to approve, then sends you back
connected. Rhylthyme acts as you: it can read only what you can read, and
Benchling's audit log shows the Rhylthyme app next to your name.

- Your Benchling admin has to install the Rhylthyme app on the tenant
  first. GxP tenants can't use it (Benchling offers delegated sign-in only
  to apps in its current app format), so use an API token there.
- The sign-in renews itself while you use it; after 30 days without an
  import, sign in again.
- Disconnect deletes Rhylthyme's copy. Benchling has no way for an app to
  revoke a sign-in; it stops working within 30 days, or at once if your
  admin uninstalls the app.

### Or: 1. Generate a Benchling API token

In Benchling: **Settings → Account → Workspace API tokens → Create
token**. Copy the token immediately; Benchling won't show it again.
Benchling expires keys created after August 7, 2026 after 30 days, so you'll
need to create a new one and reconnect when yours runs out.

### 2. Connect Benchling in Rhylthyme

Sign in to lab.rhylthyme.com, click your avatar → **Edit profile**,
scroll to **Benchling (optional)**, and paste:

- **Tenant subdomain** — e.g. `acme` for `acme.benchling.com`
- **Personal API token** — what you just generated

Rhylthyme validates the token against `GET /api/v2/users/me` on your
tenant before storing anything. From version 0.4.8, API keys are sent the way
Benchling documents them, as HTTP Basic (the key as user name, empty password);
earlier versions send them as `Bearer`. OAuth access tokens are sent as
`Bearer`. On success you'll see
*"Connected as Your Name @ acme.benchling.com"* with a Disconnect
button.

### 3. Use one of the entry points

**Paste a URL in the Rhylthyme upload box**
```
https://acme.benchling.com/.../protocols/prot_abc/edit
```
Rhylthyme detects the tenant from the URL, looks up your stored token,
and converts the protocol on the fly.

**From Claude Desktop with the lab MCP installed**
```
Search my Benchling library for Western blot protocols
→ import_from_source({source:"benchling", action:"search", query:"Western blot", token: <your Rhylthyme login token>})
```
Then to import a specific match:
```
→ import_from_source({source:"benchling", action:"import", query:"<protocol_id>", token})
→ visualize_schedule(program)
```

---

## Offline / CLI mode

For development, scripting, or when the live API isn't reachable, the
CLI accepts a saved Benchling Protocol JSON file. The importer module
is the same code path; only the data source differs.

```bash
# Save a Benchling response (or use the bundled fixture)
curl -sS -H "Authorization: Bearer <YOUR_TOKEN>" \
     "https://<TENANT>.benchling.com/api/v2/protocols/<PROTOCOL_ID>" \
     > my-protocol.json

# Convert to a Rhylthyme program
rhylthyme-import-benchling \
  --from-file my-protocol.json \
  --tenant acme \
  --output my-protocol.rhyl.json
```

Bundled fixtures (good for end-to-end demos with no Benchling access):

| Fixture | Shape | Demonstrates |
| --- | --- | --- |
| `pcr-protocol.json` | Protocol | Multi-track split (Bench / Thermocycler / Gel box / UV imager) |
| `workflow-task-elisa.json` | Workflow Task | `fields.Instrument` extraction + missing-duration → indefinite |
| `notebook-entry-blot.json` | Notebook Entry | Block-typed entries; text blocks ignored |
| `missing-durations.json` | Protocol | Three duration paths: explicit / parametric / unparseable |

---

## What gets converted

See the auto-generated [field-mapping doc](benchling-field-mapping.md)
for the exact table — that file is regenerated by `make docs` from the
live normalizer source.

The short version:

- **Three shapes supported**: Protocol resource, Workflow Task, Notebook
  Entry. Detected by `object_type` (with structural fallback when
  missing).
- **Durations** come from `duration_seconds` → `duration_minutes` →
  the `duration` sub-object → parametric `for N minutes` / `incubate 30
  minutes` in the description. Unparseable steps become `indefinite`
  with a `triggerName` so you mark-complete at the bench.
- **Instruments** become parallel tracks (one per distinct instrument)
  plus `resourceConstraint` entries. Steps without instruments land on
  a default "Bench" track.
- **Predecessors** chain via `afterStep` triggers; the first step gets
  `programStart`. Cross-track dependencies render as dashed edges in
  Rhylthyme's DAG view.

---

## Security & privacy

- **Tokens are AES-GCM encrypted at rest.** The encryption key
  (`BENCHLING_KEY_ENCRYPTION_KEY`) is a 32-byte server env var; the
  plaintext token only exists in memory during a single request. For
  Sign in with Benchling that covers both the access token (15 minutes)
  and the single-use refresh token (30 days).
- **No INSERT policy** on `user_benchling` for the public roles — the
  table is server-write-only via the service role. Users can SELECT /
  UPDATE / DELETE only their own row via RLS.
- **Validation before persistence**: the connect endpoint calls
  Benchling's `users/me` first and writes the row only if Benchling
  accepts the token.
- **Disconnect leaves Benchling's side untouched** — Rhylthyme can't
  revoke a token on your tenant. To fully sever the link, also delete
  the token in Benchling → Settings → Account → API tokens.

---

## Operational notes

### The client's `token` argument

`token` is either a bare OAuth access token (sent as `Bearer <token>`) or a
whole Authorization value starting with `Basic ` or `Bearer `. For an API
key pass `client.basic_auth(key)`. `client.ACCEPTS_AUTHORIZATION_HEADER`
is `True` from this version on, so a caller can tell whether the installed
importer takes a whole value; older versions always sent `Bearer <token>`.

Token storage, the encryption key and the import cache belong to the
rhylthyme-server deployment and are documented there, not in this package.
Converted programs are cached per `(tenant, protocol_id, revision)`, so a
repeat import of an unchanged protocol skips the live Benchling round-trip.

---

## Error handling

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| "Token encryption unavailable" on connect | `BENCHLING_KEY_ENCRYPTION_KEY` not set on the server | Add the env var, redeploy |
| "Benchling rejected the credentials" | Wrong tenant subdomain, revoked token, expired token | Generate a fresh token in Benchling and reconnect |
| "You haven't connected `<tenant>.benchling.com` yet" on URL paste | The URL's tenant differs from your connected tenant | Connect that tenant too, or paste a URL on the connected one |
| `import_from_source: "benchling"` returns "Benchling import requires a Rhylthyme access token" | MCP call missing the `token` argument | Call `login` first; pass the returned token as `token` |
| 502 from `/api/url` for a Benchling URL | Live Benchling fetch failed (network, 4xx) | The error body usually carries the Benchling status code; check the protocol id and your token's scope |
| `429` from `import_from_source` | Benchling rate-limited the request | Wait a moment and retry; v1 has no client-side backoff |
