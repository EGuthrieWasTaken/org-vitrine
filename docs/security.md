# Security checklist

This is the threat-model walk for the advisor web view: each risk the design accepts, and each
surface that could leak private organization data, matched to the tests that fail if its control
breaks. It is a checklist for the owner to read before a release and for a reviewer to extend when a
new field, route or setting appears.

How to read it:

- A row is covered when the tests it names exist and pass. `tests/test_docs_references.py` fails if a
  named test does not exist, and `tests/test_security_doc.py` fails if a risk or a leak surface of
  the design has no row, or a row names no test.
- "Residual" is what no test in this repository can show. Those items need the real backend, the
  real network or a person, and they are listed so nobody mistakes a green run for more than it is.
- The design is `openspec/changes/add-advisor-web-view/design.md`: the risks are its "Risks and
  Trade-offs" and the leak surfaces are the table in decision 5.

If you add a field, a tool call, a route, a setting or a log line, find its row here first. If there
is none, add the row and the test before the change.

## Risks

<!-- security-doc:risks -->

| Risk | Control | Tests | Residual |
|---|---|---|---|
| Credential boundary not met in letter by the same-repository layout | Layout B (a dedicated repository) is the recommended target. Layout A mounts the repository root read-only with only its `.git` and the org folder writable and refuses to pull changes outside that folder, the web service never sees the deploy key, and an unexpected change in the clone stops the writer before any commit | `tests/test_deploy_templates.py::test_layout_a_is_strict_and_layout_b_is_the_dedicated_repository`, `tests/test_deploy_templates.py::test_only_the_backend_mounts_the_org_clone_and_the_key_files`, `tests/test_deploy_templates.py::test_the_service_never_sees_the_deploy_key_or_the_tunnel_token`, `tests/test_comment_writer.py::test_an_unexpected_change_in_the_clone_stops_everything_before_a_commit`, `tests/test_backend_contract_check.py::test_software_write_boundary_is_a_warning_not_a_failure`, `tests/test_status_page.py::test_the_backend_write_boundary_is_shown_in_fixed_words` | Whether the backend enforces its write scope in the kernel or only in software is the backend's own property. The owner's status page shows which it reports |
| Strict scope wedges layout A on unrelated pushes | The page keeps its last snapshot, comments stay queued and are never lost, the status page names the state and the steps, and a host-side pull or reset clears it | `tests/test_comment_writer.py::test_a_global_failure_keeps_the_comment_queued_and_is_reported`, `tests/test_sync_step.py::test_a_failed_write_does_not_stop_the_page_from_refreshing`, `tests/test_status_page.py::test_a_conflict_shows_the_state_the_age_of_the_oldest_comment_and_the_steps`, `tests/test_status_page.py::test_every_state_has_recovery_steps_that_match_the_document`, `tests/test_host_scripts.py::test_the_pull_brings_in_what_the_owner_pushed_outside_the_org_folder`, `tests/test_host_scripts.py::test_a_clone_stuck_for_longer_than_the_delay_is_reset_to_the_remote` | The host scripts are tested against local git repositories, not against the owner's remote |
| Prompt injection through comments | Every comment line is stored behind a prefix, the marker is one fixed header the service writes, a forged marker is only text, and the commit message never holds comment text. The agent-side sentence is in [comments](comments.md) | `tests/test_comment_format.py::test_every_dangerous_line_is_stored_behind_the_prefix`, `tests/test_comment_format.py::test_no_line_of_the_note_after_the_header_can_start_a_heading_or_drawer`, `tests/test_comment_abuse.py::test_a_comment_that_imitates_the_marker_is_one_comment_by_the_real_author`, `tests/test_comment_abuse.py::test_the_note_text_is_what_the_spec_says`, `tests/test_comment_writer.py::test_the_commit_message_never_holds_comment_text_or_titles`, `tests/test_comment_writer.py::test_no_write_tool_other_than_add_note_changes_task_data` | An agent that reads the logbook still reads the text, and no prefix makes a model immune to a persuasive sentence. The owner reviews what agents do |
| Leakage through a field nobody thought of | The public item is built from named fields, so a new backend field has no path to a template. The canary crawl visits every route as every role | `tests/test_projection_visibility.py::test_the_public_item_allow_list_is_exactly_this`, `tests/test_projection_visibility.py::test_a_field_the_backend_adds_does_not_reach_the_public_item`, `tests/test_projection_codec.py::test_every_public_field_is_stored_so_a_new_field_cannot_be_forgotten`, `tests/test_leak_crawl.py::test_every_route_as_every_role_leaks_nothing`, `tests/test_leak_crawl.py::test_the_crawl_visits_every_route_for_every_role`, `tests/test_leak_crawl.py::test_the_crawl_fails_when_a_canary_is_in_a_rendered_field` | The canaries cover the fields of the fixture. A real file with a field the fixture lacks is covered by the allow-list, not by a canary |
| Id drift | A comment is aimed at an item by its backend id and checked again by title and creation date. A refiled item is found; a renamed one holds the comment for the owner, who can reattach or dismiss it | `tests/test_comment_writer.py::test_a_refiled_item_is_found_again_by_title_and_created`, `tests/test_comment_writer.py::test_a_renamed_item_holds_the_comment_and_writes_nothing`, `tests/test_comment_writer.py::test_the_owner_can_reattach_a_held_comment_to_another_item`, `tests/test_status_page.py::test_reattach_to_an_item_that_does_not_exist_changes_nothing`, `tests/test_comment_ui.py::test_a_held_comment_tells_its_author_it_is_waiting_for_the_owner` | Id behavior on the real backend is an assumption of the spike (group 2) |
| Backend rate budget | The client budget is half of the backend's limit, a 429 lowers the rate, unchanged files cost no item reads, and the backend is on an internal network with no published port | `tests/test_rate_budget.py::test_budget_is_half_of_the_backend_limit_by_default`, `tests/test_rate_budget.py::test_no_minute_ever_exceeds_the_budget`, `tests/test_rate_budget.py::test_429_with_retry_after_is_honored_and_lowers_the_rate`, `tests/test_read_cycle.py::test_an_unchanged_file_costs_no_item_reads`, `tests/test_read_cycle.py::test_a_cold_start_with_300_items_stays_within_the_budget_and_loads_progressively`, `tests/test_deploy_templates.py::test_no_host_port_is_published_anywhere` | The real backend's limit and its counting of calls are assumptions of the spike |
| Cloudflare dependency | The second provider needs no third party. Both providers give the same roles and the same refusals. The accounts provider has no self-registration, hashed passwords, a second factor and a host-prefixed cookie | `tests/test_provider_selection.py::test_the_accounts_provider_is_selected_by_the_setting`, `tests/test_provider_selection.py::test_the_login_pages_do_not_exist_under_cloudflare_access`, `tests/test_provider_selection.py::test_turning_the_second_factor_off_warns_at_every_start`, `tests/test_accounts_web.py::test_there_is_no_self_registration`, `tests/test_accounts_web.py::test_the_session_cookie_is_host_prefixed_secure_httponly_and_lax`, `tests/test_access_provider.py::test_alg_none_is_refused`, `tests/test_access_provider.py::test_a_bare_identity_header_is_not_trusted` | The accounts provider is internet-facing login code. Keeping the image patched is the owner's job ([operations](operations.md)) |
| Backend contract drift | The service checks the backend's tool list, its settings and its write boundary at startup and stops in a named state on a mismatch, and while that lasts everyone but the owner is shown no items and cannot comment. A restart runs the check again before the page is trusted. The backend image is pinned by version | `tests/test_backend_contract_check.py::test_a_missing_tool_is_misconfigured`, `tests/test_backend_contract_check.py::test_a_missing_parameter_is_misconfigured`, `tests/test_backend_contract_check.py::test_an_unreachable_backend_raises_instead_of_reporting_ready`, `tests/test_misconfigured_view.py::test_non_owners_see_no_items_while_the_backend_does_not_match`, `tests/test_misconfigured_view.py::test_a_comment_is_refused_and_nothing_is_queued_while_the_backend_does_not_match`, `tests/test_runtime.py::test_a_restart_against_a_backend_that_no_longer_matches_shows_non_owners_nothing`, `tests/test_runtime.py::test_a_restart_tries_a_stored_misconfiguration_again`, `tests/test_deploy_templates.py::test_images_are_pinned_and_a_moving_tag_is_refused`, `tests/test_deploy_templates.py::test_the_backend_image_in_the_example_has_a_version_tag` | The check runs against the in-process fake here. Task 10.2 runs it against the real backend |
| One process holds both tokens | The write client is imported only by the sync package, the web and auth code never name the write token, and no tool but the one note write can change task data | `tests/test_write_boundary.py::test_only_the_sync_package_imports_the_writer`, `tests/test_write_boundary.py::test_web_and_auth_code_never_mention_the_write_token`, `tests/test_write_boundary.py::test_write_tools_are_named_only_in_the_writer_and_contract_modules`, `tests/test_write_boundary.py::test_only_known_backend_tools_are_named_anywhere`, `tests/test_comment_writer.py::test_no_write_tool_other_than_add_note_changes_task_data`, `tests/test_backend_client.py::test_the_token_never_appears_in_debug_logs`, `tests/test_backend_client.py::test_token_is_never_in_the_url` | This is structure, not isolation: a code-execution bug in the service would reach both tokens. That is why layout B is recommended and why the two clients are kept apart in code |

## Leak surfaces

<!-- security-doc:surfaces -->

Each row is a line of the table in decision 5. The first column is the backend field or place, and
the rule is the design's.

| Surface | Rule | Tests |
|---|---|---|
| `path` | Dropped at the adapter; used only to build a one-way matching key | `tests/test_projection_tree.py::test_the_tree_holds_no_path_strings`, `tests/test_minimum_fetch.py::test_no_private_string_is_in_the_database`, `tests/test_pages.py::test_no_canary_and_no_backend_id_on_any_page`, `tests/test_leak_surfaces.py::test_the_state_inside_a_stale_error_never_reaches_the_database_or_the_logs` |
| `line` | Never forwarded | `tests/test_projection_visibility.py::test_a_field_the_backend_adds_does_not_reach_the_public_item`, `tests/test_projection_visibility.py::test_the_public_item_allow_list_is_exactly_this` |
| `cookie`, `child_count` | Never forwarded; progress is computed from visible items only | `tests/test_projection_visibility.py::test_a_field_the_backend_adds_does_not_reach_the_public_item`, `tests/test_projection_tree.py::test_a_hidden_child_does_not_change_the_figure`, `tests/test_projection_tree.py::test_an_item_without_visible_descendants_has_no_progress` |
| `properties` | The allow-list excludes all; read only to decide visibility and matching | `tests/test_projection_visibility.py::test_an_archived_item_never_exposes_archive_properties`, `tests/test_leak_crawl.py::test_every_route_as_every_role_leaks_nothing`, `tests/test_minimum_fetch.py::test_no_private_string_is_in_the_database` |
| `body`, non-comment logbook notes | Never shown; only marked advisor comments are read from the logbook | `tests/test_leak_crawl.py::test_every_route_as_every_role_leaks_nothing`, `tests/test_read_cycle.py::test_the_advisor_comment_is_read_from_the_logbook`, `tests/test_pages.py::test_comment_text_is_escaped_never_markup` |
| `tags`, `inherited_tags` | Only tags on the allow-list setting are shown, never the shared or hide tag | `tests/test_projection_visibility.py::test_only_allow_listed_tags_are_shown_and_never_the_shared_or_hide_tags`, `tests/test_leak_crawl.py::test_tags_are_not_shown_on_any_page` |
| `settings` in list results | Used for startup checks, never forwarded | `tests/test_leak_surfaces.py::test_backend_settings_never_reach_the_database_the_logs_or_the_report`, `tests/test_status_page.py::test_contract_problems_are_listed_as_codes`, `tests/test_status_page.py::test_an_error_code_that_is_not_a_short_word_is_never_printed` |
| `stale` error JSON | Never forwarded; errors shown to people are fixed strings | `tests/test_leak_surfaces.py::test_the_state_inside_a_stale_error_never_reaches_the_database_or_the_logs`, `tests/test_backend_client.py::test_stale_error_carries_the_state_but_never_prints_it`, `tests/test_backend_client.py::test_error_text_from_the_backend_is_not_in_the_exception_message` |
| `git_status`, `git_log` | The owner's status page shows only counts and states, never raw output | `tests/test_leak_surfaces.py::test_a_git_status_listing_never_reaches_the_database_or_the_logs`, `tests/test_leak_surfaces.py::test_the_service_has_no_way_to_ask_for_the_commit_log`, `tests/test_leak_surfaces.py::test_the_web_and_auth_code_import_only_the_contract_report_from_the_backend_package`, `tests/test_status_page.py::test_the_page_leaks_nothing_private` |
| File names, ids in error pages | Error handlers return fixed text with a request id | `tests/test_error_pages.py::test_an_internal_error_on_a_real_page_is_a_fixed_page`, `tests/test_error_pages.py::test_a_missing_item_or_address_is_the_same_fixed_page`, `tests/test_leak_crawl.py::test_an_internal_error_on_every_page_leaks_nothing`, `tests/test_web_foundation.py::test_an_internal_error_is_a_fixed_page_with_no_exception_text`, `tests/test_pages.py::test_the_unknown_key_and_a_backend_id_both_get_the_same_not_found_page` |
| Logs | Request ids, public keys and error codes only; never titles, bodies or backend payloads | `tests/test_minimum_fetch.py::test_no_log_line_has_a_private_string_a_title_or_a_backend_id`, `tests/test_error_pages.py::test_a_backend_failure_shows_a_fixed_notice_and_logs_only_a_code`, `tests/test_sync_state.py::test_an_unexpected_exception_never_leaks_its_text_into_the_code`, `tests/test_leak_surfaces.py::test_a_git_status_listing_never_reaches_the_database_or_the_logs` |

## Controls the table does not list

These are not leak surfaces but they decide who may see or do what, so the walk covers them too.

| Control | Tests |
|---|---|
| Who the person is: the signed token is checked, a bare header or query value is not trusted | `tests/test_access_provider.py::test_a_token_signed_by_another_key_is_refused`, `tests/test_access_provider.py::test_only_rs256_is_accepted`, `tests/test_access_provider.py::test_an_email_in_the_query_or_a_cookie_is_ignored` |
| What the person may do: three roles, one table, checked again on every request | `tests/test_permissions.py::test_each_role_has_exactly_its_permissions`, `tests/test_web_foundation.py::test_a_role_change_takes_effect_on_the_next_request`, `tests/test_settings_page.py::test_nobody_else_can_change_roles` |
| Forged requests: a token bound to the person, and a same-origin check | `tests/test_csrf_primitives.py::test_a_token_is_bound_to_the_identity`, `tests/test_settings_page.py::test_a_post_without_the_token_changes_nothing`, `tests/test_accounts_web.py::test_the_pre_login_forms_need_proof_that_they_come_from_this_site` |
| Oversized requests: a hard cap, applied before the body is read in full | `tests/test_body_limit.py::test_a_streamed_body_without_a_length_is_cut_off_at_the_limit`, `tests/test_body_limit.py::test_a_declared_length_over_the_limit_is_refused_even_if_the_body_is_short` |
| Comment floods: per-person hourly and daily limits and a full outbox | `tests/test_comment_service.py::test_the_hourly_limit_refuses_the_next_comment_until_the_hour_passes`, `tests/test_comment_service.py::test_a_full_outbox_refuses_new_comments`, `tests/test_comment_abuse.py::test_a_storm_stops_at_the_limits_and_the_file_gets_exactly_the_accepted_comments` |
| What a commenter sees of other people's comments: the audience rule | `tests/test_audience.py::test_with_own_scope_each_commenter_sees_only_their_own`, `tests/test_audience.py::test_viewers_who_may_not_read_comments_see_none` |
| The container and its deployment: non-root, read-only, no capabilities, no published port, no secret in the image | `tests/test_dockerfile.py::test_the_process_runs_as_a_numeric_non_root_user`, `tests/test_deploy_templates.py::test_every_container_is_locked_down`, `tests/test_deploy_templates.py::test_secrets_reach_the_service_as_files_not_values`, `tests/test_container_smoke.py` |
| The repository itself: no real host, address, address-book entry or key in git | `tests/test_hygiene_check.py::test_the_whole_repository_is_clean`, `tests/test_workflow_hygiene.py::test_third_party_actions_are_pinned_to_a_commit` |

## What this checklist cannot show

- **The real backend.** Every backend test runs against an in-process fake that encodes the assumed
  contract ([backend contract](backend-contract.md)). Whether the real one behaves the same is task
  10.2 and the group 2 spike.
- **The real network.** Nothing here proves that the backend is unreachable from the internet, only
  that the templates publish no port and put the backend on an internal network.
- **A person at the keyboard.** The owner's choices (who gets which role, which items carry the
  shared tag, whether the hide tag is on) are theirs. The status page warns when everything is
  visible, and that is the only automatic check on them.
- **A green CI run.** The workflows are tested for pinned actions and read-only permissions, but not
  run here. The release candidate's run is the proof.

## Related

- [Architecture](architecture.md): the modules these tests belong to.
- [Backend contract](backend-contract.md): the assumptions that the backend tests rest on.
- [Comments](comments.md): the comment format, its limits and the agent-side sentence.
- [Access](access.md): choosing the login provider.
- [Operations](operations.md): rotating keys, upgrading and recovering.
