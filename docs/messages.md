# Messages

Every fixed message the service can show a person. They are plain sentences, the same wording every time, and none of them is built from a request, the task data, the backend's reply or an error. `tests/test_messages_doc.py` keeps this list in step with the code: a message that is added, changed or removed in the code must be changed here too.

If you change a message, keep it short, say what a person can do next, and avoid terms only the owner would know (tokens, tags, git). The owner's pages may name the service's own states because the owner has to act on them.

## Pages for a request that cannot be served

Each page has a heading and a sentence, and ends with the request id. They are the same for everyone, so a refusal never reveals whether a page exists. (The one exception is the "moved" page, which an address that once showed an item gets after the item is renamed or refiled; it is the same for everyone and names nothing about the item.) Nothing from the request, the data or an error is added to them.

- Sign in needed
- The service could not tell who you are. Open the page again through its sign-in link.
- You do not have access
- This page is not available to your account. If you think this is a mistake, ask the person who shared the page with you.
- Page not found
- There is nothing at this address. Go to the main page and look from there.
- This item has moved
- This item is no longer at this address. It may have moved or been removed. Go to the main page and look from there.
- Request not understood
- The request could not be understood. Go back and try again.
- Request not verified
- The request could not be verified. Go back, reload the page and try again.
- Request too large
- What you sent is larger than this page accepts.
- Too many requests
- Please wait a little and try again.
- Something went wrong
- The page could not be shown. Try again in a moment. If it keeps happening, tell the owner and give them the request id below.
- Invitation not usable
- This invitation link cannot be used. It may have been used already or may have expired. Ask the owner for a new one.

## Text on the freshness page

The notice at the top of every data page while the first read is still running.

- The list is still loading. More items will appear when the first read of the data finishes.

## Text on the list page

The main list.

- This page is not available right now. Please check again later.
- The first read of the data is still loading. Check again in a minute.
- Nothing has been shared yet.
- Read only. Archived work counts in its project's progress when it can be matched to the project.

## Text on the item page

One item.

- There are no comments yet.
- This item is archived, so comments are closed.

## Text on the settings page

The owner's page for people and roles.

- Copy this link now and send it to the person. It is not shown again.
- You are the owner (set in the configuration). The owner cannot be removed or demoted here. Changes apply on the person's next request.

## Text on the status page

The owner's status page.

- Nothing has been read yet.
- The backend does not match the settings:
- No comment needs a decision.
- Nothing has been changed yet.

## Text on the login page

The sign-in page of the app-managed accounts provider. Under Cloudflare Access there is no such page.

- Accounts are made by invitation. If you have no account, ask the person who shared this page with you.

## Text on the enroll page

Shown after a person sets a password, when the second factor is on.

- Your password is saved, but the account cannot be used until you enter a code. Add this account to an authenticator app by typing in the key below, or by opening the address.

## After a comment is sent

What a person is told after sending a comment. The limits in the sentences are the defaults and follow the settings (see [comments](comments.md)).

- Your comment was received. It shows as pending until it is saved to the task file.
- Please write something before sending.
- That comment is too long. The limit is 2000 characters. Please shorten it.
- That comment has too many lines. The limit is 30 lines. Please shorten it.
- You have sent as many comments as are allowed in an hour. Please try again later.
- You have sent as many comments as are allowed in a day. Please try again later.
- This item has reached the limit for comments.
- Comments cannot be accepted right now. Please try again later.
- Comments are closed on archived items.
- Your comment could not be sent.

## Settings page

Notices and refusals on the owner's page for people and roles.

- The person was added.
- The role was changed.
- The display name was changed.
- The person was removed.
- A name cannot contain square brackets, a vertical bar or hidden characters.
- A name must be between 1 and 40 characters long.
- Choose the role commenter or viewer.
- Enter a valid email address.
- That name is already used by someone else.
- That person is already on the list.
- The owner is set in the configuration and cannot be changed here.
- There is no such person.

## Signing in and accepting an invitation

What a person is told when a sign-in fails, is delayed, or a new password is refused. Every failed sign-in gets the first sentence, whether the email is unknown, the password is wrong or the code is wrong, so the page never says which.

- That email, password or code did not work.
- Too many attempts. Wait a while before trying again.
- That code did not match. Check the code and try again.
- That password is too common. Choose another.
- The password cannot be your email address.
- The two passwords are not the same.
- Use at least 12 characters.
- Use at most 1024 characters.

## Status page

Notices, steps and warnings on the owner's status page. The steps for each sync state are the same words as the table in [sync](sync.md).

- A sync was requested. It starts within a few seconds.
- A sync was requested a moment ago. Please wait half a minute before asking again.
- The comment was queued for the item you chose.
- The comment was dismissed.
- That comment cannot be moved to that item.
- That comment cannot be dismissed.
- Every item in the task file is shared. That usually means a tag was set on the whole file by mistake. Check the file's tags.
- Nothing.
- Wait; a large history takes a few cycles.
- Look at the backend container if it lasts.
- Resolve on the host, or reset the service's clone (docs/operations.md).
- Run the host-side pull.
- Inspect the clone on the host.
- Rotate the token or key, then "sync now".
- Fix the settings and restart, or "sync now".
- The item could not be found with certainty, or it is no longer shared, so the comment could not be placed.
- The comment could not be placed and needs a decision.
- The backend reports a software-only write boundary: the kernel boundary is not in force. See docs/deployment.md for the strict layout.
- The backend reports a write boundary enforced by the kernel.
- The backend did not report its write boundary.
- The backend reported a write boundary value this version does not recognize.

## Labels and sentences built from parts

Labels and sentences that a page builds from parts, so a person may see them with a name or a number beside them.

- This information may be out of date.
- Pending
- Waiting for the owner
- No comment has been saved yet.
- The backend has not been checked yet.
