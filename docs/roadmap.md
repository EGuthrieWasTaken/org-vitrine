# Roadmap

Two changes are expected after `add-advisor-web-view`. Neither is built or specified in detail yet. This page records what each might need, so that the first change leaves room for them and does not paint them into a corner. Each would become its own OpenSpec change, with its own proposal, design, specs and tasks, when the owner decides to start it.

## What the first change leaves open

These seams are cheap now and expensive to add later. They are covered by tasks 4.1, 6.2, 6.3, 8.1, 8.2 and 10.3 of `add-advisor-web-view`.

| Seam | What it is | Which later change uses it |
|---|---|---|
| Typed work queue | The sync worker processes typed jobs (a comment is one type), not a comment-only loop. | Both |
| Reserved `attachments` field | `PublicItem` and the routes reserve an `attachments` namespace that renders nothing today. | Attachments |
| Tolerant comment parser | The parser ignores extra bracketed header lines between the marker and the body. | Attachments |
| Role table with room for permissions | Roles are a table keyed by email, and every check goes through one `can(user, action, item)` function, so a permission list can replace the three fixed roles. | Delegation |
| Audit table | Every owner action and every sensitive event is already recorded with who, when and what. | Both |
| Owner-only area | Operational pages already sit behind an owner check separate from the advisor view. | Delegation |
| Public item keys | Pages never contain backend ids, so how identity is derived can change without breaking pages. | Both |

## Change A: file attachments, stored outside git

### What it is for

An advisor should be able to attach a file to a comment (for example a marked-up draft), and the owner should be able to attach a file to an item for the advisor to open. Binary files do not belong in the org repository: they bloat history, cannot be merged, and would travel to every clone, including the owner's laptop.

### Sketch

- **Storage.** A separate volume on the same host, content-addressed by SHA-256, outside the git clone and outside the backend's served folder. The backend instance never sees these files.
- **Reference in the org file.** Only a short reference line is written into the comment note, as another bracketed header line, for example `[attachment a-1f2e3d4c | report.pdf | application/pdf | 120 KB]`. It holds no path and no URL, so a reader of the file cannot fetch anything from it. Which line formats the parser accepts is part of the comment format contract.
- **Access.** Downloads go only through the service, under the same roles and the same visibility check as the item they belong to. A file attached to an item that is no longer visible is no longer downloadable.
- **Upload limits.** A size cap, a type allow-list, a per-user and total quota, and a retention rule. Filenames are never used as paths.
- **Serving safely.** Always as a download (`Content-Disposition: attachment`), never inline, with a type taken from the allow-list and `X-Content-Type-Options: nosniff`. Images and PDFs get no active content rendered by the service. A virus scan with a free engine is a candidate.
- **Backup.** The volume is backed up separately from the SQLite database. Losing an attachment must not corrupt a comment; the reference line simply points to a missing file.

### Questions it will need answered

- Which types and sizes does the advisor actually need?
- May a commenter upload, or only the owner?
- How long are files kept, and what happens to them when an item is deleted or archived?
- Should the owner's laptop be able to fetch them, and how (the web page, or a small download script with a token)?

### What the first change must not do

Write file contents, file names or URLs into the org file, add a file store, or assume that a comment has only text. It must keep the comment note's header lines extensible.

## Change B: owner-only AI delegation

### What it is for

The owner wants to hand something to an AI agent from the same web interface. **What it should do is not decided.** The shapes below are candidates, not a plan.

| Candidate | Description | Main risk |
|---|---|---|
| Triage | Summarize new comments and suggest which items need attention. Read only. | Cost and data leaving the machine, if the model is remote. |
| Draft a reply | For a comment, produce a draft reply that the owner edits and posts as owner. | A comment can try to steer the draft. |
| Propose a task | Turn a comment into a proposed new item or a proposed change, shown to the owner for approval. | A proposal that looks reasonable and is not. |
| Delegate an item | Start an agent on an item, with the item's context. | The agent acts with real credentials. |

### Rules that hold for every candidate

- **Owner only.** A separate permission, never available to commenters or viewers, and never triggered by a commenter's input alone.
- **Comments are data.** Comment text reaches a model only as quoted, marked data. Nothing in a comment ever runs, is parsed as a command, or selects what the agent does. The first change already guarantees that the service itself never interprets a comment.
- **Human in the loop.** An agent proposes; the owner approves. No change to the org file happens without an explicit owner action.
- **Least privilege.** The agent gets its own credentials with the smallest scope that works, never the web service's backend tokens, and never a credential that can write outside the org folder.
- **Audit.** Every request, proposal and approval is recorded.
- **Cost.** The first change is free to run. A hosted model is not. This change must say what it costs, set a cap, and work with a local model if the owner wants it to remain free.

### Questions it will need answered

- What should it actually do (the table above)?
- Which model, and where does it run? Data sent to a hosted model leaves the owner's network.
- Where do proposals show up for approval (the status page's attention queue is the natural place)?
- Should an agent ever be able to act without an approval step, and for what?

### What the first change must not do

Pass comment text to any model, add any model or agent dependency, or make the sync worker's credentials available to anything else. It keeps the audit table, the owner-only area, the typed queue and the permission-ready role table (see the seam table above).

## Parked ideas

Not planned, recorded so they are not lost.

- Notification of new comments to the owner (an outbound webhook is the likely first step; proposal Question 2).
- App-managed accounts as an alternative to Cloudflare Access (design.md decision 3 describes the fallback).
- A push webhook from the git host to shorten the delay before a pull, if polling proves too slow.
- Per-item or per-person visibility beyond the three roles.
- Comment threads that the owner can reply to from the web, with replies labeled as the owner.
- Exporting a progress report as a document.
