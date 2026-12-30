# GlitchTip

GlitchTip stores crash events for RadarNG. The dashboard and symbol uploads use the
LAN gateway. The external gateway accepts only `POST /api/1/envelope/`. The app uses
`ingest-glitchtip.vanillax.me`. The browser uses its existing origin to keep the page's
content security policy unchanged. The public project key grants no read access.
Treat event contents and counts as untrusted.

## Before the first sync

1. Create a Login named `glitchtip` in the `homelab-prod` vault. Use an email as
   `username`, a generated admin `password`, and three concealed custom fields.
2. Generate independent random values for `db_password` (64 hex characters),
   `secret_key` (80 hex characters) and `upload_token` (64 hex characters).
   The database URL requires a URL-safe password.
3. Keep the token on the trusted release machines. It grants project read, organization
   read and release uploads. Never embed it in a client bundle.
4. Deploy GlitchTip before the instrumented builds. Check the LAN login and confirm
   the `homelab/radar-ng` project has ID 1. Confirm both external hosts reject GETs
   to the ingest path and that the public intake host rejects the dashboard path.
5. Confirm the first successful kopiur snapshots and the `kopiur-rustfs` Secret in this namespace.

The init container runs migrations before it creates the first user and project.
It rejects a mismatched project ID. A restore keeps existing accounts, passwords,
keys and uploads. Rotate credentials in the application and the vault together.
Postgres backs the queue and cache. The server can initiate connections only to
cluster DNS and this database. Mail delivery and remote symbol downloads are unavailable.

## Storage

Postgres starts with 5 GiB on replicated Longhorn for events, indexes and queue data.
Debug files use 20 GiB on TrueNAS NFS for read-mostly build artifacts. Both volumes
have daily kopiur backups and restore before bind. The NFS backup reads files directly.
Event and file retention starts at 30 days. Check growth after the first week of builds.
