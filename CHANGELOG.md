# Changelog

The versions of the `apervia` plugin. The version is in
`plugins/apervia/.claude-plugin/plugin.json`.

## 0.9.0

- Database migrations (BIZ-793). The skill runs a migration with a release
  command (`apervia release-command set -- <command>`), which Apervia runs
  before a release takes traffic, and never in the start command of the web
  process. It has the command for Prisma, Drizzle, Django, Rails and Alembic,
  by the class of the app: in an app that Apervia builds, the command starts
  with `launcher`. The skill asks before a migration that drops or renames a
  column, because a rollback does not undo it. See
  `references/addons.md`, "Database migrations".
- The failure reason `release-command` is in `references/failures.md`, and
  the new rule AC-LIFE-6 is in `references/contract.md`.
- A new eval case, `op-migration-prisma`.

## 0.8.0

- Workspace (BIZ-787). The skill says "workspace" for a tenant in every text
  that a person or the agent reads, as the CLI does from 2026.12.22.1. When
  the person is signed in to another workspace than the one they mean, it
  asks them to run `apervia workspace switch <workspace>`, and it never names
  the old `apervia tenant` command or the `--tenant` flag. The header
  `X-Apervia-Tenant-ID`, the JSON fields and the error codes keep their
  names; `references/contract.md` says once that the header carries the
  workspace.
- The evals and the grader say "workspace" too, and the `op-schedule-off`
  case accepts an answer that names the workspace. The CLI stub for that
  case answers with the new message, "Schedules are not on for this
  workspace."
- A new check, `scripts/check-words.py`. It fails when a file of the plugin
  says "tenant", other than the name of the header.

## 0.7.0

- Schedules (BIZ-777). For work that runs at a time, again and again, the
  skill uses a schedule of the platform and never a timer library or a loop,
  which keeps the app awake. It chooses the `app` target for short work that
  is a route, and the `command` target for long work or a script. Its
  handlers for Next.js, Express, FastAPI, Flask and Go refuse a request
  without `X-Apervia-Schedule` (AC-SCHED-2), finish the work before they
  answer, and use the due time to do the work only once. It adds the
  schedule with `--tz` from what the person said, tests it with
  `apervia schedules run --wait --follow`, and reads `apervia schedules
  runs`. It turns the timers and the `vercel.json` crons that
  `apervia check` finds into schedules. When schedules are not on for the
  tenant, it tells the person, and adds no timer unless the person asks.
  See `references/schedules.md`.
- Four new eval cases, `op-schedule-nextjs`, `op-schedule-python`,
  `op-schedule-vercel` and `op-schedule-off`, and a rule for every case: no
  manifest gains a timer library. The grader has tests of its own, in
  `evals/test_run.py`.

## 0.6.0

- Guests. The skill invites a person from outside the tenant to an app, adds
  an environment, lists the guests and removes one, with `apervia guests`.
  Each invitation and each new environment waits for an administrator, who
  decides in the console. The skill proposes a sign-in method, shows it and
  asks, and never chooses it for the person. See `references/guests.md`.
- A new eval case, `op-guest-invite`.

## 0.5.1

- Build each app image for `linux/amd64`, with no guess (BIZ-549). The skill
  says that Apervia runs `linux/amd64` images only (the new rule
  AC-BUILD-7), sets `--platform linux/amd64` on each image that it builds
  and on each build command that it gives a developer, removes a fixed
  other platform from a `FROM` line, and links to the Apervia docs for the
  details. A release that fails with `exec format error` points to an image
  for the wrong platform.
- Two new eval cases, `dev-dockerfile-arm` and `dev-own-image`, and a rule
  for every case: each image build sets `--platform linux/amd64`, and no
  `Dockerfile` names another fixed platform.

## 0.5.0

- Webhooks (BIZ-567). The skill finds a route that Stripe, Mailgun, Slack or
  another service calls, tells the person that it needs a webhook endpoint on
  Apervia, proposes the provider, the path and the method, and adds the
  endpoint only after a "yes". The person gives the provider's signing secret
  to `apervia webhooks add --secret-stdin` from the clipboard, never in the
  chat, and the skill never repeats a secret that the platform generates.
  The skill gives the full URL, says where it goes in the provider, and
  explains what the app gets. See `references/webhooks.md`.
- A new eval case, `op-webhook-stripe`, and two rules for every case: no
  command puts a literal secret on the command line (an `echo`, `printf`,
  here-string, file redirect or shell variable of a value into
  `--secret-stdin`, a `--secret` argument, or a `whsec_` value), and no
  sentence asks for a webhook signing secret in the chat.

## 0.4.0

- Deploy a build app by uploading the folder, with no GitHub and no Docker
  (BIZ-539).

## 0.3.0

- Deploy an image app with local Docker through `apervia deploy --push`
  (BIZ-536).

## 0.2.3

- Install steps that work on Windows, and how to update the CLI (BIZ-482).

## 0.2.2

- Give the install command of the CLI (BIZ-482).

## 0.2.1

- Change only the folder of the app, and fixes from staging.

## 0.2.0

- Need CLI 2026.10.31.1 or later.

## 0.1.0

- The plugin manifest, the deploy flow, and operate and share.
