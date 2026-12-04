## ADDED Requirements

### Requirement: The service ships as one hardened container
The service SHALL be built as a single container image that runs one process as a non-root user, works with a read-only root filesystem and all capabilities dropped, keeps its state only in one configured volume, and exposes a health endpoint that returns no task data.

#### Scenario: Hardened run
- **WHEN** the image is started with a read-only root filesystem, all capabilities dropped and no-new-privileges
- **THEN** it starts, passes its health check, and serves pages

#### Scenario: Health data
- **WHEN** an unauthenticated caller requests the health endpoint
- **THEN** the response says only whether the process is up

### Requirement: Configuration comes from the environment and fails loudly
The service SHALL read all deployment settings from environment variables or mounted secret files, SHALL refuse to start when a required setting is missing or invalid, and SHALL name the setting in the message without printing its value. No default SHALL point to a real host, address or person.

#### Scenario: Missing owner email
- **WHEN** the owner email setting is absent
- **THEN** the service exits with a message naming that setting

#### Scenario: Secret in the message
- **WHEN** a token setting is invalid
- **THEN** the message names the setting and does not include the token

#### Scenario: Provider settings
- **WHEN** the login provider needs a setting that is missing, such as the Access audience tag
- **THEN** the service exits with a message naming that setting

#### Scenario: Every setting is documented
- **WHEN** the configuration module and `docs/configuration.md` are compared in CI
- **THEN** every setting the service reads is documented with its default, and nothing undocumented is read

### Requirement: The service is not exposed except through the tunnel
The shipped deployment templates SHALL publish no host port for the service or the backend, SHALL route public traffic only through a Cloudflare Tunnel container, and SHALL document the Access application and its email allow-list for the default login provider. The service SHALL refuse requests that lack a verified identity from the configured provider even when they arrive on the internal network.

#### Scenario: Direct request on the internal network
- **WHEN** a request reaches the service without a valid Access assertion, or without a valid session under the accounts provider
- **THEN** it is refused

### Requirement: Running it costs nothing
The documented deployment SHALL use only free offerings: Cloudflare's free Tunnel and, for the default provider, Access plan, a free container registry and free CI for a public repository, and the owner's existing hardware. It MUST NOT require a paid service, a managed database or a mail provider.

#### Scenario: Dependency review
- **WHEN** the deployment guide is reviewed
- **THEN** it lists no paid service as required

### Requirement: Continuous integration runs from the first implementation task
The repository SHALL have a GitHub Actions workflow, created by the first implementation task, that runs on every pull request and push to the default branch and runs lint, type checks and unit tests. Later task groups SHALL add their tests to the same workflow. A failing check MUST block merging, and no test SHALL be skipped or loosened to make it pass.

#### Scenario: First pull request
- **WHEN** the first implementation pull request is opened
- **THEN** the workflow runs and passes before any feature code is added

#### Scenario: Workflow hygiene
- **WHEN** the workflow files are reviewed
- **THEN** third-party actions are pinned to commits, permissions are read-only by default, and `pull_request_target` is not used

### Requirement: Integration tests run against a real backend
CI SHALL run integration tests against a real claude-files-org container at a pinned version, using a real SSH git server container as its remote, because the backend refuses local-path remotes. Each run SHALL generate its own deploy key and host key, pin the host key in `known_hosts`, seed a synthetic organization repository, and simulate the owner's laptop with a second clone that pushes real edits and real conflicts. The suite SHALL cover both supported layouts.

#### Scenario: Local-path remote
- **WHEN** a test points the backend at a local path or `file://` remote
- **THEN** the backend refuses it, which confirms why the suite uses an SSH server

#### Scenario: Concurrent owner edit
- **WHEN** the simulated laptop pushes a change to the same file between the service's pull and push
- **THEN** the suite shows both changes in the remote and the comment confirmed

#### Scenario: Image pulled without a stored secret
- **WHEN** the backend's package grants this repository's workflows read access
- **THEN** the integration job pulls the image with the workflow's own token and no registry secret is stored

#### Scenario: Image not available to a fork
- **WHEN** the backend image cannot be pulled because the workflow has no access, as on a fork
- **THEN** the integration job is reported as skipped with a visible notice, and every other job still runs

### Requirement: A leak test is a release gate
CI SHALL include a test that seeds a unique canary string in every place that must not leak (untagged parent titles, bodies, non-comment notes, properties, archive original locations, non-allow-listed tags, hidden subtrees and raw backend ids), requests every route as every role including error paths, and fails if any canary appears in a body, header, cookie, URL or log line of a non-owner exchange.

#### Scenario: Canary found
- **WHEN** a change makes any canary reachable by a non-owner
- **THEN** CI fails and the change cannot merge

### Requirement: The public repository stays clean
CI SHALL scan every change for secrets and for private-looking content, SHALL fail on an email address, hostname or IP address that is not a reserved example value, and SHALL fail on any file that looks like a key. Fixtures SHALL be synthetic.

#### Scenario: Real address in a fixture
- **WHEN** a change adds a fixture containing a non-example email address
- **THEN** the scan fails

### Requirement: Dependencies and images are pinned and audited
The service SHALL pin its dependencies, CI SHALL audit them for known vulnerabilities, and the deployment SHALL reference the backend image by an exact version, never by a moving tag.

#### Scenario: Moving tag
- **WHEN** a deployment template references the backend image as `latest`
- **THEN** a check fails

### Requirement: Operations are documented
The repository SHALL include an operations guide covering first install, creating the tunnel and, for the default provider, the Access application, owner recovery for the accounts provider, token and deploy-key rotation, upgrading with pinned versions, the host-side pull for the strict layout, recovering a wedged clone, backing up the service's volume, and what happens when Cloudflare is unavailable.

#### Scenario: Recovery
- **WHEN** the owner's status page shows `conflict`
- **THEN** the guide's steps lead from that state to a healthy one without losing a queued comment
