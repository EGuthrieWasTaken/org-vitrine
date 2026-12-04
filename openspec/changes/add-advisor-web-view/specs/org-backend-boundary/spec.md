## ADDED Requirements

### Requirement: The service holds only the backend's two tokens
The service SHALL hold exactly these backend credentials: a read-only bearer token and a read-write bearer token for a dedicated claude-files-org instance. It MUST NOT hold a git deploy key, a git host token, a Cloudflare API token, an SSH key, or a credential for any other system that can read or write outside the org folder.

#### Scenario: Image and configuration inspection
- **WHEN** the built image and its documented configuration are inspected
- **THEN** they contain no deploy key, no `known_hosts` file for the git host, and no setting that names a git host credential

#### Scenario: Secrets are not in the repository
- **WHEN** the repository's secret scan runs on every change
- **THEN** it finds no token, key or password, and fails the build if it does

### Requirement: Only the sync worker can write
The service SHALL use the read-only token for every read, SHALL give the read-write token only to the sync worker, and SHALL call exactly one backend tool that changes task data: the add-note tool. A test SHALL fail if any other module imports the write client or if a call to any other `org_*` write tool exists in the code base.

#### Scenario: Request handler holds no write token
- **WHEN** the web layer handles any request
- **THEN** it has no access to the read-write token

#### Scenario: A new write tool appears in code
- **WHEN** a change adds a call to a backend tool such as set-state or reschedule
- **THEN** the boundary test fails

### Requirement: The backend is reachable only by the service
The documented deployment SHALL give the backend no published port and SHALL place it on a Docker network that only the service shares. The backend's public hostname setting SHALL be the internal name and port the service uses, so that the backend's Host check is active.

#### Scenario: Port scan from the host network
- **WHEN** the deployment is started from the shipped templates
- **THEN** the backend publishes no port, and a request to it from the edge network fails

#### Scenario: Wrong Host header
- **WHEN** a request to the backend carries a Host header other than the configured internal name
- **THEN** the backend answers 421, and the contract test records it

### Requirement: Calls use the bearer header and no browser input
Every backend call SHALL carry `Authorization: Bearer <token>`. The service MUST NOT forward a `Host`, `Origin`, `Cookie`, `Authorization` or `X-Forwarded-*` header from a browser request to the backend, and MUST NOT put a token in a URL or log.

#### Scenario: Browser headers
- **WHEN** a browser request with its own Host and Cookie causes a sync
- **THEN** the backend call carries the configured internal Host and only the bearer header

#### Scenario: Logs
- **WHEN** debug logging is enabled and a full flow runs
- **THEN** no token value appears in any log line

### Requirement: The shared rate limit is respected
The service SHALL treat the backend's rate limit as one budget shared by everything that calls it. It SHALL limit its own calls to no more than half of the configured limit, SHALL bound concurrency, and SHALL back off on a 429 response, honoring a retry delay. The per-cycle number of calls SHALL be logged.

#### Scenario: Budget
- **WHEN** a cold sync needs more calls than the budget allows in one minute
- **THEN** it continues over several minutes and never exceeds the client budget

#### Scenario: Backend returns 429
- **WHEN** the backend answers 429
- **THEN** the service waits and lowers its rate instead of retrying at once

### Requirement: Startup verifies the backend's tools
Before reporting ready, the service SHALL list the backend's tools and check that every tool it calls exists with the parameters it passes. A missing tool or parameter SHALL make the service report `misconfigured` to the owner at startup instead of failing on the first request.

#### Scenario: Backend upgraded incompatibly
- **WHEN** a tool the service calls has lost a parameter
- **THEN** the service reports `misconfigured` at startup rather than failing on the first request

### Requirement: Startup verifies the backend's settings
The service SHALL check the backend's reported settings before reporting ready: the tag list includes the configured shared tag and, when set, the hide tag; the TODO keywords and timezone equal the configured expectation; and the archive files are in the allowed file list. A mismatch SHALL make the service report `misconfigured` to the owner and SHALL stop it from presenting data that may be misparsed.

#### Scenario: Missing tag
- **WHEN** the backend's tag list lacks `advisor`
- **THEN** the service reports `misconfigured`, names the setting to the owner, and shows non-owners no items

#### Scenario: Different keywords
- **WHEN** the backend's TODO keywords differ from the configured expectation
- **THEN** the service reports `misconfigured`

### Requirement: The git scope deployment is documented exactly
The repository SHALL document the exact backend settings for each supported layout: the strict same-repository layout with nested mounts and no outside-scope pulls, and the dedicated org repository layout. The documentation SHALL state what each layout protects and what it costs, SHALL state that a deploy key cannot be limited to a folder, and SHALL state that enabling outside-scope pulls is not supported by this service.

#### Scenario: Reading the guide
- **WHEN** an operator follows the deployment guide for the strict same-repository layout
- **THEN** the guide gives every setting from the design's table and states that the repository-wide key is a residual risk

#### Scenario: Reported boundary
- **WHEN** the backend reports a software-only write boundary in the strict layout
- **THEN** the owner's status page warns that the kernel boundary is not in force

### Requirement: Backend access is read in the smallest scope
The service SHALL list live items with the `advisor` tag filter applied by the backend, so untagged items never enter the service. It SHALL read archive files without that filter only to evaluate recorded tags, and SHALL discard everything about items that turn out not to be visible except their revision.

#### Scenario: Untagged live item
- **WHEN** a sync runs over a file with untagged items
- **THEN** the service's snapshot, database and logs contain none of their titles
