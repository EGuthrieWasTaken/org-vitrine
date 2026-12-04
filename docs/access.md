# Access: who can open the pages

The service needs to know who is asking before it decides what they may see. It gets that from one
of two **login providers**, chosen by `AUTH_PROVIDER` when the service starts. Both hand the rest of
the service the same thing, a verified email address, so roles, the refusal page, the settings page
and forgery protection behave the same under either. The two are never mixed in one deployment.

## Which to choose

| | Cloudflare Access (recommended) | App-managed accounts |
|---|---|---|
| Passwords stored | None. | Argon2id hashes. |
| Login before the page | Cloudflare checks identity before a request reaches the service. | The login page is reachable by anyone, so it is code the service must defend. |
| Strong login | One-time PIN to the person's email, or any identity provider Access supports. | An authenticator-app code, on by default. |
| Email sending | Cloudflare does it. | None. Recovery needs no email. |
| Setup | An Access application and an email allow-list in Cloudflare, two settings here. | Two settings here, then invitations from the settings page. |
| Needs | A Cloudflare account and a tunnel. | Nothing outside the service. |

Choose **Cloudflare Access** unless you cannot use Cloudflare. It keeps strangers away from the
service entirely, and the service still checks the signed assertion on every request, so a
forged header gets nobody in. Choose **app-managed accounts** for a deployment that has no
Cloudflare account, or for local development and tests, and accept that the login page is exposed
to the internet.

## Both providers

- `AUTH_PROVIDER` is `access` (the default) or `accounts`.
- `OWNER_EMAIL` is the one owner. The owner is set in the configuration, so the settings page can
  never lock the owner out or remove the owner.
- `SECRET_KEY` signs forgery tokens and, under accounts, encrypts the second-factor secrets. Make one
  with the command below (at least 32 characters; the value is never printed back by the service).

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

- After login nothing differs: a person with no role gets the same fixed refusal page, a viewer
  cannot comment, and removing a role takes effect on the person's next request.
- Check the settings before starting. The command names each problem and never prints a value.

```bash
org-vitrine check-config
```

The owner adds people on the settings page (people and roles). Under Access the owner also adds the
same email to the Access policy (two gates, on purpose: Access decides who may reach the service,
the service decides what each person may do).

## Cloudflare Access

Settings: `ACCESS_TEAM_DOMAIN` and `ACCESS_AUD`. Both are required with this provider.

1. **Tunnel.** The service is published through a Cloudflare tunnel to its internal address. The
   tunnel is the only way in; do not publish the service's port on the host.
2. **Application.** In the Cloudflare Zero Trust dashboard, add a self-hosted Access application
   for the service's public hostname.
3. **Policy: the email allow-list.** Add a policy that allows only the people you invite, by exact
   email address, with the one-time PIN (or an identity provider) as the way to prove it. This is
   the outer gate. People who are not on it never reach the service.
4. **Find the audience tag.** Open the application in Access. Its overview shows the *Application
   Audience (AUD) Tag*, a long hexadecimal string. Put it in `ACCESS_AUD`.
5. **Find the team domain.** It is the name of your Zero Trust team followed by
   `.cloudflareaccess.com` (the dashboard shows the team name under its settings). Put the full
   host name, without `https://`, in `ACCESS_TEAM_DOMAIN`.
6. **Add the owner and the people** on the settings page, with the same email addresses.

What the service checks on every request, so you do not have to trust the network: the signed
assertion Access adds (`Cf-Access-Jwt-Assertion`), its signature against the team's published keys,
RS256 only, the audience tag, the issuer, and that it has not expired (30 seconds of leeway). A
request without a valid assertion is treated as signed out, and a header such as the plain email
header Cloudflare also adds is ignored. Service tokens carry no email and are refused.

If you remove a person, remove the role on the settings page (effective on their next request)
and also remove them from the Access policy.

## App-managed accounts

Settings, in addition to the shared ones: `PUBLIC_BASE_URL` (required with this provider),
`DEV_ALLOW_INSECURE_HTTP`, `ACCOUNTS_REQUIRE_TOTP`, `ACCOUNTS_INVITE_TTL_HOURS`,
`ACCOUNTS_SESSION_IDLE_HOURS`, `ACCOUNTS_SESSION_MAX_DAYS` and `TRUSTED_IP_HEADER`.

**Public address, https.** `PUBLIC_BASE_URL` is the address people open. It must be `https`, or the
service refuses to start and names the setting. `DEV_ALLOW_INSECURE_HTTP=true` lifts that for local
development only. The session cookie is `Secure`, so it works on `localhost` but not on a plain
`http` address anywhere else.

**Invitations; there is no registration.** The owner opens the settings page, fills in *Invite a
person* (email, display name, role) and gets a link that is shown once. Send it to the person by
any channel you trust. The link works once and expires after `ACCOUNTS_INVITE_TTL_HOURS` hours
(72 by default). Only a hash of it is stored, so nobody can read it back later. The person opens it,
chooses a password and, with the second factor on, sets up an authenticator app. There is no page to
create an account and no way to ask for one. If a link is lost or expires, reissue it.

**Passwords.** At least 12 characters and nothing else required: a few ordinary words are fine. A
password that appears in the bundled list of common passwords, or that equals the person's email
address, is refused. Passwords are stored only as Argon2id hashes with a salt each, and never shown
or logged.

**The second factor.** `ACCOUNTS_REQUIRE_TOTP` is on by default. After setting a password the person
sees a key and an address for their authenticator app (any app that supports time-based one-time
codes), and the account is not usable until they enter a valid code. Every login then needs the
password and a current code, and a code works once. The shared secret is stored encrypted with a key
derived from `SECRET_KEY`. Turning the setting off makes a password enough and the service logs a
warning every time it starts. If you turn it on after accounts exist, those accounts cannot sign in
until the owner reissues their invitation, because they have no second factor to check.

**Throttling.** After five wrong attempts in a row for one email (real or not) further attempts are
refused for a while, and the wait doubles with each further failure up to fifteen minutes. A wait
applies even to a correct password. One client address is limited separately, after twenty
failures, without locking any account. Every failure shows the same message and takes about as
long, whether the email is unknown, the password wrong or the code wrong.

**The client address and `TRUSTED_IP_HEADER`.** Behind a tunnel every connection comes from the
tunnel, so the service needs the real address from a header the tunnel adds. Name that header in
`TRUSTED_IP_HEADER` (Cloudflare adds `Cf-Connecting-Ip`). Set it only if the service can be reached
through the tunnel alone, because anyone who can reach the service directly could send that header
and choose the address that is counted. When the setting is empty every proxy header is ignored.

**Sessions.** A session is a random identifier in a cookie named `__Host-session`
(`Secure`, `HttpOnly`, `SameSite=Lax`); the database keeps only its hash. It ends after
`ACCOUNTS_SESSION_IDLE_HOURS` hours without use (12), after `ACCOUNTS_SESSION_MAX_DAYS` days
whatever the use (7), at sign-out, and the moment the person's role is removed or their login is
reset. Signing in again always starts a new identifier.

**Recovery needs no email, and the service has no mail setting.**

- *A person lost their authenticator or password:* on the settings page choose *Reissue invitation*
  for them. Their old password, code secret and sessions stop working at once, and they set up again
  from the new link.
- *The owner is locked out:* someone with access to the container runs the command below. It prints
  a single-use link for the configured owner (and ends the owner's old password, code secret and
  sessions). Open it, choose a new password and set up the authenticator again.

```bash
docker exec -it org-vitrine org-vitrine owner-reset
```

Change the container name to match yours. The command works only with `AUTH_PROVIDER=accounts`.

**Changing `SECRET_KEY`.** It encrypts every stored second-factor secret, so changing it makes them
unreadable: every person, the owner included, must be reissued. Plan a change like a reset of all
accounts.

**The audit list.** Logins, failed logins (with the email given, never a password or code),
invitations issued and used, resets, sign-outs and revoked sessions appear on the settings page
for the owner. A failure for something that is not an email address is recorded without the text,
and the start of a wait is recorded once.

## Related

- [configuration](configuration.md) lists every setting with its default.
- [messages](messages.md) lists the fixed sentences people see when signing in.
- [architecture](architecture.md) shows where the provider sits.
