# Security

**Sessions.** Access tokens last 15 minutes and refresh tokens 14 days, both in HttpOnly cookies. Refresh tokens change on every use; using an old one ends the whole session. Only hashes are stored. Changing a password signs out other devices.

**Forged requests.** Cookies are `SameSite=Lax`, and every change must repeat the `siq_csrf` cookie in a header.

**Passwords.** Argon2id. The database role used for tenant requests cannot read the hash column.

**Organizations.** Row-level security on every tenant table, plus foreign keys that include the organization. A record from elsewhere answers 404.

**Permissions.** Checked on the server for every request. The browser only hides what would fail. Managers and agents can be adjusted, but never with powers over users, roles, billing or audit logs.

**Customers** see their own tickets and published public articles. Internal notes, internal articles and staff details are removed on the server, in live messages too.

**History.** Ticket events, audit logs and incident updates cannot be changed or deleted by the application role.

**Files.** Type is checked by content, size is limited, names are not used as paths, and downloads repeat the ticket's permission check.

**Limits.** Sign-in, password reset, AI and uploads are rate limited in Redis.

**AI.** See [AI design](ai-design.md). It acts with the person's permissions, and changes wait for approval.

## Demo mode

`DEMO_LOGIN=true` lets anyone enter three fixed sample accounts without a password. It is off by default, and a production start with it on fails. For a public show copy use `APP_ENV=demo`, a database with nothing real in it, and expect visitors to change the sample data.

## Before real customers

1. `APP_ENV=production`, `DEMO_LOGIN` unset, a random `JWT_SECRET_KEY` of 32 characters or more, https.
2. Set `FORWARDED_ALLOW_IPS` to your proxy's address. With `*`, a visitor can fake the address used for per-address limits and the audit log if the API is reachable directly. Limits per email address still hold.
3. Turn on database backups and try a restore.
4. Not included: two-step sign-in, single sign-on, virus scanning of files, and an outside penetration test.
