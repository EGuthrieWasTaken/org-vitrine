## ADDED Requirements

### Requirement: Accounts are created by invitation only
When the login provider is app-managed accounts, the service SHALL create an account only from a single-use invitation issued by the owner for one email address and one role. It MUST NOT offer self-registration. An invitation SHALL expire after a configured time (default 72 hours), SHALL be shown to the owner once, and MUST be stored only in a form that cannot be turned back into the link.

#### Scenario: Owner invites an advisor
- **WHEN** the owner issues an invitation for `advisor@example.org` as commenter
- **THEN** the settings page shows the link once, and the person who opens it can create an account for that email and role

#### Scenario: Link used twice
- **WHEN** an invitation link that was already used is opened again
- **THEN** the service refuses it with fixed text and creates nothing

#### Scenario: Link expired
- **WHEN** an invitation link is opened after its expiry
- **THEN** the service refuses it, and the owner can issue a new one

#### Scenario: Stored form
- **WHEN** the database file is inspected after an invitation was issued
- **THEN** the link's secret part appears nowhere in it

#### Scenario: No self-registration
- **WHEN** an unauthenticated visitor looks for a way to create an account
- **THEN** none exists, and a request to create one is refused

### Requirement: Passwords are hashed and checked
The service SHALL store a password only as an argon2id hash with a per-password salt, SHALL require at least 12 characters without composition rules, and SHALL refuse a password found in a bundled list of common passwords or equal to the account's email. It MUST NOT log or display a password.

#### Scenario: Weak password
- **WHEN** a person sets the password `password1234`
- **THEN** the service refuses it and asks for another

#### Scenario: Long passphrase
- **WHEN** a person sets a 20-character passphrase of ordinary words
- **THEN** the service accepts it

#### Scenario: Hash only
- **WHEN** the database and logs are inspected after a login
- **THEN** no password appears in either

### Requirement: A second factor is required by default
The service SHALL require a time-based one-time code (RFC 6238, 30-second steps, one step of tolerance) at enrollment and at every login, unless the deployment explicitly disables it, in which case the service SHALL log a warning at every start. A code SHALL be accepted once only. The service SHALL store the shared secret encrypted.

#### Scenario: Enrollment
- **WHEN** an invited person sets a password
- **THEN** the service shows the shared secret and its provisioning address, and the account is not usable until a valid code is entered

#### Scenario: Reused code
- **WHEN** the same code is submitted for two logins within its validity
- **THEN** the second is refused

#### Scenario: Disabled by configuration
- **WHEN** the second factor is disabled in the deployment
- **THEN** logins need only a password and the service logs a warning each time it starts

### Requirement: Login attempts are throttled and reveal nothing
The service SHALL delay further attempts for an account after five consecutive failures, with growing delays, and SHALL limit attempts per client address. A failed login SHALL give the same response whether the email is unknown, the password is wrong or the code is wrong, and SHALL take a similar time.

#### Scenario: Unknown email
- **WHEN** someone logs in with an email that has no account
- **THEN** the response is identical to a wrong password for a real account

#### Scenario: Guessing
- **WHEN** six wrong passwords are submitted for one account within a minute
- **THEN** the sixth and later attempts are delayed, even if one of them is correct

#### Scenario: Throttling is per account and per address
- **WHEN** one client address submits many attempts across many emails
- **THEN** the address is limited without locking any real account

### Requirement: Sessions are server-side and revocable
The service SHALL identify a logged-in person by a random session identifier in a cookie that is `Secure`, `HttpOnly` and `SameSite=Lax`, with the `__Host-` prefix, and SHALL store only a hash of the identifier. A session SHALL end after a configured idle time (default 12 hours) and a configured absolute time (default 7 days), at logout, and immediately when the person's role is removed or their credentials are reset. The identifier SHALL change at login.

#### Scenario: Role removed
- **WHEN** the owner removes a person's role while that person is signed in
- **THEN** their next request is refused and the session is gone

#### Scenario: Logout
- **WHEN** a person logs out
- **THEN** the session cannot be used again, even with the old cookie

#### Scenario: Fixation
- **WHEN** a session identifier is set before login
- **THEN** it is not valid after login

### Requirement: Recovery needs no email
The owner SHALL be able to reissue a person's invitation from the settings page, which invalidates that person's password, second factor and sessions. An operator with access to the container SHALL be able to issue a single-use invitation for the configured owner's email by a command. The service MUST NOT send email and MUST NOT have a mail setting.

#### Scenario: Advisor lost the authenticator
- **WHEN** the owner reissues the advisor's invitation
- **THEN** the old password, code secret and sessions stop working and the advisor can enroll again from the new link

#### Scenario: Owner locked out
- **WHEN** an operator runs the reset command for the configured owner
- **THEN** it prints a single-use link and the owner can set a new password and enroll again

### Requirement: The provider refuses insecure transport
The service SHALL serve login only when its configured public address is `https`, unless a development setting is on, and SHALL take a client address from a proxy header only when the deployment names that header as trusted.

#### Scenario: Plain public address
- **WHEN** the provider is app-managed accounts and the public address is `http`
- **THEN** the service refuses to start, naming the setting

#### Scenario: Spoofed client address
- **WHEN** no trusted proxy header is configured and a request carries `X-Forwarded-For`
- **THEN** the header is ignored for throttling

### Requirement: Account events are audited
The service SHALL record logins, failures, invitations issued and used, resets, logouts and revoked sessions with the time and the account, and SHALL show them to the owner. A record MUST NOT contain a password, a code or an invitation secret.

#### Scenario: Failed login recorded
- **WHEN** a login fails
- **THEN** the owner's audit list shows the time, the email given and that it failed, and no secret

### Requirement: The same roles and protections apply
An identity from this provider SHALL be an email address and SHALL go through the same role lookup, default-deny rule, settings page, forgery protection and refusal pages as an identity from Cloudflare Access.

#### Scenario: Same default deny
- **WHEN** a person with a valid account but no role requests the item list
- **THEN** the response is the same fixed refusal page as under the other provider
