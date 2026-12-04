# Backend contract

How the service calls the dedicated claude-files-org instance (design.md decisions 2 and 11),
and which test covers each behavior. Test references are checked by
`tests/test_docs_references.py`: a test named here must exist.

The backend's behavior is taken from its code and README as summarized in design.md. Anything
not yet run against the real backend is listed under "Not yet verified" and is **not** claimed
as a behavior.

## Calls

| Behavior | Test |
|---|---|
| A call is one JSON-RPC `tools/call` POST to `/mcp`, with `Authorization: Bearer` and fixed `Content-Type` and `Accept` headers | `tests/test_backend_client.py::test_tool_call_is_one_json_rpc_post_to_mcp_with_only_the_bearer_header` |
| `Host` is the configured internal name and port; no `X-Api-Key`, `Cookie`, `Origin` or `X-Forwarded-*` is ever sent | `tests/test_backend_client.py::test_host_header_is_the_configured_internal_name_and_nothing_is_forwarded` |
| The token is never in the URL | `tests/test_backend_client.py::test_token_is_never_in_the_url` |
| The token is never in a log line, even with debug logging | `tests/test_backend_client.py::test_the_token_never_appears_in_debug_logs` |
| A base URL with credentials, a query or no host is refused | `tests/test_backend_client.py::test_base_url_with_credentials_or_query_is_refused` |
| `structuredContent` is preferred over the text content | `tests/test_backend_client.py::test_structured_content_is_preferred_when_present` |
| `tools/list` returns the tool descriptions | `tests/test_backend_client.py::test_list_tools_returns_the_tool_descriptions` |

## Errors

| Behavior | Test |
|---|---|
| Each tool error code maps to a typed exception (`stale`, `not_found`, `unsafe_structure`, the git codes, `auth_failed`, `network`, `timeout`, unknown codes) | `tests/test_backend_client.py::test_tool_error_codes_map_to_typed_exceptions` |
| A `stale` error keeps the item's state for the worker but never prints it | `tests/test_backend_client.py::test_stale_error_carries_the_state_but_never_prints_it` |
| Backend error text is never in an exception message | `tests/test_backend_client.py::test_error_text_from_the_backend_is_not_in_the_exception_message` |
| A malformed reply is a protocol error | `tests/test_backend_client.py::test_malformed_replies_raise_a_protocol_error` |
| HTTP 401 and 403 are `auth_failed`, 421 is a rejected Host | `tests/test_backend_client.py::test_http_statuses_map_to_typed_exceptions` |
| HTTP 429 carries `Retry-After` when present | `tests/test_backend_client.py::test_429_carries_retry_after` |
| HTTP 5xx, timeouts and connection failures are transient | `tests/test_backend_client.py::test_server_errors_are_transient`, `tests/test_backend_client.py::test_timeout_is_transient`, `tests/test_backend_client.py::test_connection_failure_is_transient` |

## The shared rate limit

The backend has one rate limit (default 600 a minute) shared by REST and `/mcp` and checked
before authentication, so even unauthenticated requests spend it. The service therefore keeps the
backend on an internal-only network, never lets a page view call it, and budgets itself.

| Behavior | Test |
|---|---|
| The budget is half of the configured limit, and a fraction above one half is refused | `tests/test_rate_budget.py::test_budget_is_half_of_the_backend_limit_by_default`, `tests/test_rate_budget.py::test_fraction_above_one_half_is_refused` |
| No 60-second window ever holds more calls than the budget (a sliding window, not a token bucket, so a burst plus a refill cannot exceed it) | `tests/test_rate_budget.py::test_no_minute_ever_exceeds_the_budget` |
| A 429 is honored (waits at least `Retry-After`) and lowers the rate, which then recovers | `tests/test_rate_budget.py::test_429_with_retry_after_is_honored_and_lowers_the_rate`, `tests/test_rate_budget.py::test_rate_recovers_after_a_quiet_period` |
| Concurrency is bounded | `tests/test_rate_budget.py::test_concurrency_is_bounded` |
| The number of calls per cycle is counted and logged | `tests/test_rate_budget.py::test_cycle_call_count_is_logged` |

## Who may call what

| Behavior | Test |
|---|---|
| Reads use the read-only token, writes the read-write token; only `org_vitrine.sync` (and the backend package itself) may import the write client | `tests/test_write_boundary.py::test_only_the_sync_package_imports_the_writer` |
| The code base names no backend tool other than the known read tools and `org_add_note`, `git_pull`, `git_commit`, `git_push` | `tests/test_write_boundary.py::test_only_known_backend_tools_are_named_anywhere` |
| A call to another write tool (for example set-state) is detected | `tests/test_write_boundary.py::test_scanner_catches_a_new_write_tool_call` |
| A commit without an explicit list of paths is refused by the writer | `tests/test_write_boundary.py::test_the_writer_refuses_a_commit_without_paths` |

## Startup check

Before reporting ready the service lists the backend's tools and settings (`backend/contract.py`).

| Behavior | Test |
|---|---|
| A matching backend is ready | `tests/test_backend_contract_check.py::test_a_matching_backend_is_ready` |
| Missing shared tag, missing hide tag (only when one is set) | `tests/test_backend_contract_check.py::test_missing_shared_tag_is_misconfigured`, `tests/test_backend_contract_check.py::test_missing_hide_tag_is_misconfigured_only_when_one_is_set` |
| Different TODO keywords or timezone | `tests/test_backend_contract_check.py::test_different_keywords_are_misconfigured`, `tests/test_backend_contract_check.py::test_different_timezone_is_misconfigured` |
| An archive file the backend does not serve | `tests/test_backend_contract_check.py::test_archive_file_that_is_not_served_is_misconfigured` |
| A missing tool or parameter | `tests/test_backend_contract_check.py::test_a_missing_tool_is_misconfigured`, `tests/test_backend_contract_check.py::test_a_missing_parameter_is_misconfigured` |
| A software-only write boundary is a warning | `tests/test_backend_contract_check.py::test_software_write_boundary_is_a_warning_not_a_failure` |
| An unreachable backend is not "ready" | `tests/test_backend_contract_check.py::test_an_unreachable_backend_raises_instead_of_reporting_ready` |

## Not yet verified against the real backend

These need the real claude-files-org container (task group 2), which could not run in the
environment that built this document. The client, the fake backend used by the unit tests
(`tests/support/fake_backend.py`) and the result parsers (`backend/models.py`) encode the
**assumed** shapes from design.md "Assumptions to verify" (1 to 12). Nothing above should be read
as confirmed against the real server until those contract tests exist and pass.

- The exact JSON shape of `org_list_items` and `org_get_item` results, including where the
  backend's `settings`, `today`, `path`, `properties` and logbook entries sit.
- Whether `/mcp` needs `initialize` first, and the exact shape of tool errors.
- The Host check (`421` for a wrong Host) and the refusal of the read-only token for write tools.
- What `git_commit` and `org_add_note` report about the files they touched.
