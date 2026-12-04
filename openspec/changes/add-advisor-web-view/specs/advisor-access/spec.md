## ADDED Requirements

### Requirement: The login provider is chosen by configuration
The service SHALL use exactly one login provider, chosen by the deployment's configuration: Cloudflare Access (the default) or app-managed accounts. Roles, the settings page, default deny, forgery protection and refusal pages SHALL be identical under both. An unknown provider name, or a missing setting that the chosen provider needs, MUST stop the service from starting with a message that names the setting.

#### Scenario: Default provider
- **WHEN** no provider is configured
- **THEN** the service uses Cloudflare Access

#### Scenario: Accounts provider
- **WHEN** the provider is set to app-managed accounts
- **THEN** logins are handled as the app-managed-accounts capability describes, and Access assertions are ignored

#### Scenario: Unknown or incomplete
- **WHEN** the provider name is unknown, or the Access provider is chosen without its audience tag or team
- **THEN** the service exits with a message naming the setting

#### Scenario: Same behavior
- **WHEN** the same person holds the same role under either provider
- **THEN** they see the same pages and receive the same refusals

### Requirement: Identity comes from a verified signed token
When the login provider is Cloudflare Access, the service SHALL establish who a request is from only by verifying the signed assertion that Cloudflare Access adds to it. It MUST NOT use any unsigned header, cookie or query value to identify a person.

#### Scenario: Bare identity header is not trusted
- **WHEN** a request carries `Cf-Access-Authenticated-User-Email: owner@example.com` but no valid signed assertion
- **THEN** the service refuses the request and treats the caller as unauthenticated

#### Scenario: Identity from a query value
- **WHEN** a request carries `?email=owner@example.com` or a cookie naming an email, with no valid signed assertion
- **THEN** the service ignores both and treats the caller as unauthenticated

### Requirement: The signed token is fully checked
The service SHALL verify the assertion's signature against the team's published keys and accept only the RS256 algorithm. It SHALL check that the audience equals the configured application tag, that the issuer equals the configured team, that the validity period holds with at most 30 seconds of leeway, and that an `email` claim is present.

#### Scenario: Valid token
- **WHEN** a request carries an unexpired assertion signed by a published key, with the configured audience and issuer and an `email` claim
- **THEN** the request is attributed to that email, lowercased

#### Scenario: Token that must be rejected
- **WHEN** the assertion is expired, has the wrong audience, has the wrong issuer, is signed by an unknown key, uses `alg: none`, uses an HMAC algorithm, or lacks an `email` claim
- **THEN** the service refuses the request and shows no task data

#### Scenario: Signing keys cannot be fetched
- **WHEN** the key set is unreachable and no cached key matches the token's key id
- **THEN** the service fails closed and refuses the request

#### Scenario: Forged key ids do not amplify
- **WHEN** many requests present tokens with distinct unknown key ids
- **THEN** the service refreshes the key set at most once per minimum interval

### Requirement: No access by default
A verified identity SHALL have no access unless a role has been assigned to it. A verified identity with no role MUST receive a refusal page that contains no task data and no information about what the service holds.

#### Scenario: Verified but unassigned
- **WHEN** a person with a valid token and no role requests the item list
- **THEN** the response is a fixed refusal page, and no item title, state or date appears in it

#### Scenario: Role removed while signed in
- **WHEN** the owner removes a person's role and that person makes their next request using a still-valid token
- **THEN** the request is refused

### Requirement: Three roles with fixed permissions
The service SHALL support exactly the roles owner, commenter and viewer. A viewer SHALL be able to read the advisor view, including comments. A commenter SHALL have the viewer's access and SHALL be able to submit comments. The owner SHALL have the commenter's access, the operational status pages and the settings page.

#### Scenario: Viewer cannot comment
- **WHEN** a viewer submits a comment
- **THEN** the service refuses it and stores nothing

#### Scenario: Commenter cannot open settings
- **WHEN** a commenter requests the settings page
- **THEN** the service refuses the request

#### Scenario: Owner sees status
- **WHEN** the owner opens the status page
- **THEN** it shows sync health, the comment outbox and comments waiting for attention

### Requirement: The owner is defined by configuration
The service SHALL take the owner's email from configuration, SHALL treat that email as owner regardless of the role table, and MUST NOT allow the settings page to remove or demote it.

#### Scenario: First start
- **WHEN** the service starts with an owner email configured and an empty role table
- **THEN** that person can sign in as owner and manage roles

#### Scenario: Attempt to remove the owner
- **WHEN** the owner tries to delete or demote their own configured entry on the settings page
- **THEN** the service refuses and the owner keeps access

### Requirement: Owner-only settings page manages roles
The settings page SHALL let the owner add a person by email with a display name and a role, change a person's role or display name, and remove a person. Every change MUST be recorded with who made it and when, and the record SHALL be visible to the owner. Changes SHALL take effect on the person's next request.

#### Scenario: Add a commenter
- **WHEN** the owner adds `advisor@example.org` with display name "Alex Sample" and role commenter
- **THEN** that person, once signed in through Access, can open the advisor view and submit comments

#### Scenario: Change recorded
- **WHEN** the owner changes a role
- **THEN** the audit list shows the previous role, the new role, the person and the time

#### Scenario: Non-owner cannot change roles
- **WHEN** a commenter sends a request that would change a role
- **THEN** the service refuses it and the role table is unchanged

### Requirement: Display names are safe to store
A display name SHALL be 1 to 40 characters, SHALL be unique among people without regard to case, and MUST NOT contain control characters, line breaks, square brackets or the pipe character, because it is written into the org file as the comment author. Only the owner SHALL set it.

#### Scenario: Unsafe name rejected
- **WHEN** the owner enters the display name `Alex] role: owner | x`
- **THEN** the service rejects the name and nothing is saved

#### Scenario: Duplicate name
- **WHEN** the owner gives a second person the display name "alex sample" while another person is named "Alex Sample"
- **THEN** the service refuses the name and nothing is saved

#### Scenario: Author cannot choose their label
- **WHEN** a commenter submits a comment with a form field that names a different author
- **THEN** the stored label is the display name from the role table

### Requirement: State-changing requests are protected against cross-site forgery
Every request that changes state SHALL require a token bound to the verified identity and SHALL require that the request's `Origin` or `Sec-Fetch-Site` shows the same origin. A request that lacks either MUST be refused without effect.

#### Scenario: Missing token
- **WHEN** a comment form is posted without the forgery token
- **THEN** the service refuses it and stores nothing

#### Scenario: Cross-site post
- **WHEN** a form on another site posts to the comment endpoint with the person's Access cookie attached
- **THEN** the service refuses it and stores nothing

### Requirement: Refusals reveal nothing
Refusal, error and not-found responses SHALL use fixed text and a request id. They MUST NOT include item titles, backend error text, paths, file names or backend ids.

#### Scenario: Unknown address
- **WHEN** a commenter requests an item address that does not exist or is not visible to them
- **THEN** the response is the same fixed not-found page for both cases
