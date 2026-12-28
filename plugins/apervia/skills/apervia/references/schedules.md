# Schedules

Use a schedule for work that must happen at a time, again and again: "a
daily report", "a nightly clean-up", "send reminders every hour". A schedule
belongs to one environment. At each due time, Apervia starts a private run of
the current release of the app, does the work once, and stops it. The
environment can sleep between the runs (AC-SCHED-1).

**Never add a timer library or a loop for recurring work.** No `node-cron`,
`node-schedule`, `cron`, `croner`, `agenda`, `bree`, `@nestjs/schedule`,
APScheduler, `schedule`, Celery beat, `robfig/cron`, `gocron`, no
`setInterval` and no `while True: sleep(...)` in the web process or in a
worker. A timer keeps the environment awake all the time, and its runtime
counts all the time (AC-LIFE-5). It also runs once more in each copy of the
app.

| The person wants | Command |
| --- | --- |
| To add a schedule | `apervia schedules add <name> ...` |
| To see the schedules, and the next run of each | `apervia schedules list` |
| To test a schedule now | `apervia schedules run <name> --wait --follow` |
| To see what the runs did | `apervia schedules runs [<name>]`, then `apervia schedules logs <run id>` |
| To change the time, the path or the command | `apervia schedules update <name> ...` |
| To stop the runs for a while | `apervia schedules pause <name>`, and `resume` |
| To remove a schedule | `apervia schedules remove <name>` (ask first) |

Put `APERVIA_CLIENT=claude-skill` in front of each command, and add `--json`
when you read the output. The commands use the environment of the link of
the folder. For another one, add `--app <app> --env <env>`.

## When schedules are not available

- If the CLI does not know the command `schedules`, ask the person to run
  `! apervia cli update`, and try again.
- If a command ends with the code `schedules_off` ("Schedules are not on for
  this workspace."), the workspace does not have schedules yet. Tell the
  person in plain words: "Apervia can run this on a schedule, but scheduled
  jobs are not turned on for your company yet. An administrator of your
  Apervia account can ask for them." Then stop, and wait for the person.

Do not fall back to a timer library, a loop or an outside cron service on
your own. A timer keeps the app awake and costs runtime all day. Only when
the person asks for a fallback, in their own words, say that cost in plain
words, and do what they choose. You can still write the handler or the
script now (see below), so that it is ready when schedules are on.

## Choose the target

A schedule does one of two things at each due time:

| Target | What the run does | Use it when |
| --- | --- | --- |
| `app` (`--path`) | Starts the app, and sends one `GET` or `POST`, with no body, to an exact path of the app. A `2xx` answer is a success | The work is short, and is already a route or fits in one: for example a Next.js route under `/api/cron/` |
| `command` (`--command -- <program> <arg>...`) | Runs a command in the image of the app. Exit `0` is a success | The work is long (more than a few minutes), or is a script: a clean-up, an import, a Django or Rails task |

- For a build app (Next.js, TanStack Start), use the `app` target. Its image
  holds what the build gives, and a script of the folder may not be in it.
- For an image app, either works. The script must be in the image: check the
  `COPY` lines of the `Dockerfile`.
- No shell reads the command. Give the program and its arguments, for
  example `--command -- python cleanup.py`, not `sh -c "..."` and not a line
  with `&&` or `>`.

## The rules of a run

- **Times.** Five cron fields, read in an IANA time zone (`--tz`), or the
  short form `--every`: `15m`, `30m`, `1h`, `6h`, `day@09:00`,
  `weekday@09:00`. Two runs are at least 15 minutes apart.
- **Duration.** A run stops after its maximum duration: 20 minutes by
  default, at most 6 hours (`--max-duration 1h`). The time includes the
  start of the app. The platform stops a run with `SIGTERM`, then `SIGKILL`
  30 seconds later (AC-SCHED-4).
- **No overlap, no retry, no catch-up.** A run that is due while the last
  one is still active is skipped. A failed run is not started again. A run
  that cannot start in time is skipped, and never started later. So each run
  does the work that is open, not only the work of its own period, and is
  safe to repeat (AC-SCHED-6).
- **Finish, then answer.** The run ends when the handler answers or the
  command exits. Work that the app starts after the answer is lost
  (AC-SCHED-3).
- **A second copy.** For the `app` target, the run starts the app once more,
  next to the web process. Start-up work, such as a seed, runs again, so it
  must be safe to run twice and at the same time. A migration goes in the
  release command instead ([addons.md](addons.md#database-migrations)). Keep
  state in an add-on, not in memory or in a file (AC-SCHED-5).
- **The run knows itself.** Both targets get the variables
  `APERVIA_SCHEDULE` (the name), `APERVIA_SCHEDULE_RUN` (the run) and
  `APERVIA_SCHEDULE_DUE` (the due time, RFC 3339 in UTC). A request of the
  `app` target also has the headers `X-Apervia-Schedule`,
  `X-Apervia-Schedule-Run` and `X-Apervia-Schedule-Due`, with the same
  values. Never set a name that starts with `APERVIA_` yourself (AC-CFG-4).

## The handler of an app schedule

A handler of a schedule must refuse a request without the header
`X-Apervia-Schedule`, with `404` (AC-SCHED-2). Apervia also refuses the path
of the schedule to people, but a rewrite or a catch-all route can reach the
same handler by another path: the check in the handler is the one that
holds. The request has no person: do not ask for `X-Apervia-User-ID` on it,
and put the route before a middleware that requires a person.

Each example below:

1. refuses a request without `X-Apervia-Schedule`;
2. takes the day of the due time from `X-Apervia-Schedule-Due`, and does
   nothing when the work of that day is already done, so that a second run
   (a **Run now**, a test) sends no second email;
3. does the work, and answers only when it is done: `2xx` for a success,
   `500` for a failure.

`alreadyDone` and `markDone` stand for a small table in the database add-on,
with the name of the job and the day as its key (see
[addons.md](addons.md)). Write them with the database code that the app
already has. A job that only deletes or updates rows needs no such table:
compute the cut-off from the due time, as the commands below do.

The day of the due time is in UTC. For a job near midnight, take the day in
the time zone of the schedule instead.

Use `POST` for a new handler (`--method POST`), because the work changes
something. Keep `GET` for a handler that already answers `GET`, such as a
Vercel cron.

### Next.js (App Router)

`app/api/cron/daily-summary/route.ts`:

```ts
import { alreadyDone, markDone } from "@/lib/jobs";
import { sendDailySummary } from "@/lib/summary";

export async function POST(request: Request) {
  // AC-SCHED-2: only a scheduled run has this header.
  if (!request.headers.get("x-apervia-schedule")) {
    return new Response(null, { status: 404 });
  }
  const day = request.headers.get("x-apervia-schedule-due")!.slice(0, 10);
  try {
    if (!(await alreadyDone("daily-summary", day))) {
      await sendDailySummary(day);
      await markDone("daily-summary", day);
    }
    return new Response(null, { status: 204 });
  } catch (err) {
    console.error("daily-summary", day, err);
    return new Response(null, { status: 500 });
  }
}
```

For a Pages Router route (`pages/api/...`), the check is
`if (!req.headers["x-apervia-schedule"]) return res.status(404).end();`.

### Express

```js
app.post("/jobs/daily-summary", async (req, res) => {
  if (!req.get("X-Apervia-Schedule")) return res.sendStatus(404);
  const day = req.get("X-Apervia-Schedule-Due").slice(0, 10);
  try {
    if (!(await alreadyDone("daily-summary", day))) {
      await sendDailySummary(day);
      await markDone("daily-summary", day);
    }
    res.sendStatus(204);
  } catch (err) {
    console.error("daily-summary", day, err);
    res.sendStatus(500);
  }
});
```

### FastAPI

```python
from fastapi import FastAPI, Header, HTTPException, Response

@app.post("/jobs/daily-summary", status_code=204)
def daily_summary(
    x_apervia_schedule: str | None = Header(default=None),
    x_apervia_schedule_due: str | None = Header(default=None),
):
    if not x_apervia_schedule:
        raise HTTPException(status_code=404)
    day = x_apervia_schedule_due[:10]
    if not already_done("daily-summary", day):
        send_daily_summary(day)
        mark_done("daily-summary", day)
    return Response(status_code=204)
```

A plain `def` runs to its end before FastAPI answers. Do not hand the work to
`BackgroundTasks`: that work runs after the answer, and is lost.

### Flask

```python
from flask import abort, request

@app.post("/jobs/daily-summary")
def daily_summary():
    if not request.headers.get("X-Apervia-Schedule"):
        abort(404)
    day = request.headers["X-Apervia-Schedule-Due"][:10]
    if not already_done("daily-summary", day):
        send_daily_summary(day)
        mark_done("daily-summary", day)
    return "", 204
```

### Go (`net/http`)

```go
mux.HandleFunc("POST /jobs/daily-summary", func(w http.ResponseWriter, r *http.Request) {
	if r.Header.Get("X-Apervia-Schedule") == "" {
		http.NotFound(w, r)
		return
	}
	due, err := time.Parse(time.RFC3339, r.Header.Get("X-Apervia-Schedule-Due"))
	if err != nil {
		http.Error(w, "no due time", http.StatusBadRequest)
		return
	}
	day := due.Format(time.DateOnly)
	ctx := r.Context()
	done, err := alreadyDone(ctx, "daily-summary", day)
	if err == nil && !done {
		if err = sendDailySummary(ctx, day); err == nil {
			err = markDone(ctx, "daily-summary", day)
		}
	}
	if err != nil {
		log.Printf("daily-summary %s: %v", day, err)
		http.Error(w, "failed", http.StatusInternalServerError)
		return
	}
	w.WriteHeader(http.StatusNoContent)
})
```

## The script of a command schedule

A command reads `APERVIA_SCHEDULE_DUE`, exits `0` when the work is done, and
exits with another code when it fails. An error that nothing catches does
that already. These two delete old rows: the cut-off comes from the due
time, so a second run deletes nothing more.

Node.js, `scripts/purge-drafts.mjs`, with the schedule
`apervia schedules add purge-drafts --every day@02:30 --tz Europe/London --command -- node scripts/purge-drafts.mjs`:

```js
import pg from "pg";

const due = new Date(process.env.APERVIA_SCHEDULE_DUE ?? Date.now());
const cutoff = new Date(due.getTime() - 30 * 24 * 60 * 60 * 1000);

const client = new pg.Client({ connectionString: process.env.DATABASE_URL });
await client.connect();
try {
  const { rowCount } = await client.query("delete from drafts where updated_at < $1", [cutoff]);
  console.log(`deleted ${rowCount} drafts older than ${cutoff.toISOString()}`);
} finally {
  await client.end();
}
```

Python, `cleanup.py`, with the schedule
`apervia schedules add cleanup --every day@02:30 --tz Europe/London --max-duration 1h --command -- python cleanup.py`:

```python
import os
from datetime import datetime, timedelta, timezone

import psycopg

due = os.environ.get("APERVIA_SCHEDULE_DUE")
due = datetime.fromisoformat(due.replace("Z", "+00:00")) if due else datetime.now(timezone.utc)
cutoff = due - timedelta(days=90)

with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    deleted = conn.execute("delete from events where created_at < %s", (cutoff,)).rowcount
print(f"deleted {deleted} events older than {cutoff.isoformat()}")
```

For a job that runs longer than a few seconds, stop cleanly on `SIGTERM`:
commit what is done, and exit. Delete in batches, so that a stopped run
leaves less work for the next one.

## Add a schedule, and test it

1. **Write the work.** Make the handler or the script, as above. Show the
   diff. Remove a timer library or a loop that did the same work, and say
   why.
2. **Deploy.** A schedule runs the current release, so the handler or the
   script must be in it. Deploy as in the deploy flow of
   [SKILL.md](../SKILL.md#7-deploy).
3. **Know the time and the zone.** Take both from what the person said.
   "9am London time" is `--tz Europe/London`; "9am in New York" is
   `--tz America/New_York`. When the person names no zone, ask which one in
   plain words ("9am in which city's time?"). Do not leave the default: it
   is the zone of this computer, which can differ from the zone that the
   person means. The zone keeps the wall time across summer time.
4. **Add it.** Give the schedule a short name in lowercase with hyphens, for
   example:

   ```sh
   APERVIA_CLIENT=claude-skill apervia schedules add daily-summary --path /api/cron/daily-summary --method POST --every weekday@09:00 --tz Europe/London --json
   APERVIA_CLIENT=claude-skill apervia schedules add cleanup --every day@02:30 --tz Europe/London --max-duration 1h --command -- python cleanup.py
   ```

   Put `--json` before `--command`: each word after `--` is part of the
   command. Use `--cron "0 9 * * 1-5"` for a time that `--every` cannot say.
   The CLI checks the name, the cron, the zone and the 15-minute gap before
   it calls the platform. Act on its message.
5. **Test it now.** Ask the person first: the run does the real work, for
   example it sends the real email. Then run:

   ```sh
   APERVIA_CLIENT=claude-skill apervia schedules run daily-summary --wait --follow
   ```

   The command waits for the end of the run, shows its logs, and exits with
   `0` when the run succeeded and `1` when it failed, timed out, was stopped
   or was skipped. A schedule accepts 6 of these runs in one hour.
6. **Read the result.** Run
   `APERVIA_CLIENT=claude-skill apervia schedules runs daily-summary --json`.
   For the `app` target, the result is the HTTP status of the handler. For
   the `command` target, it is the exit code. The notes say why a run was
   skipped or stopped. For the lines of an older run, run
   `apervia schedules logs <run id>`.
7. **Tell the person** in plain words what runs when, in their time zone,
   and that the last test worked. `apervia schedules list` gives the next
   run.

When a run fails:

| Result | Look at |
| --- | --- |
| `404` from the app | The release has no handler at that path, or the handler refused the run. Deploy the handler, and check that it reads `X-Apervia-Schedule` |
| `401` or `403` from the app | The handler, or a middleware before it, asks for a person or for a secret such as `CRON_SECRET`. Admit the run by `X-Apervia-Schedule` instead |
| Another status, or an exit code that is not `0` | The logs of the run: `apervia schedules logs <run id>` |
| Timed out | The work takes longer than `--max-duration`. Raise it with `apervia schedules update <name> --max-duration 1h`, or move the work to a command |
| Skipped | The notes of the run say why, for example that the last run was still active |

## Crons and timers that the app has already

`apervia check` finds them (AC-SCHED-1):

- A timer library in `package.json`, `requirements.txt`, `pyproject.toml`,
  `go.mod` or a `Gemfile`: a warning that names the library and its line.
  Move each job to a handler or a script, add a schedule for it, and remove
  the library. Ask the person when you cannot tell from the code when a job
  runs.
- Crons in `vercel.json`: Apervia does not read `vercel.json`. The report
  under `--json` has `proposedSchedules`, one for each cron, with the
  `command` that adds it:

  ```json
  {
    "name": "cron-digest",
    "source": "vercel.json",
    "path": "/api/cron/digest",
    "method": "GET",
    "cron": "0 7 * * 1-5",
    "timeZone": "Etc/UTC",
    "command": "apervia schedules add cron-digest --path /api/cron/digest --method GET --cron \"0 7 * * 1-5\" --tz Etc/UTC"
  }
  ```

  The check adds nothing. To turn the proposals into schedules:

  1. Show the person each proposal in plain words: what runs, and when, in
     their time. Vercel ran the crons in UTC, so the proposals keep
     `--tz Etc/UTC` and the same times. Change the zone only when the person
     asks.
  2. Fix each handler first. The check warns (AC-SCHED-2) about a handler
     that checks only `CRON_SECRET`, which Apervia does not send, or that
     does not check `X-Apervia-Schedule`. Admit the run by
     `X-Apervia-Schedule`, as in the `fix` of the finding, and remove the
     `CRON_SECRET` check. Show the diff, and deploy.
  3. A proposal with a `problem` is refused as it is, for example two runs
     less than 15 minutes apart. Tell the person, and propose a cron that
     the platform takes.
  4. Run each `command`, with `APERVIA_CLIENT=claude-skill` in front, and
     test each schedule as in steps 5 and 6 above.
  5. Leave `vercel.json` in place: it does no harm on Apervia. Remove its
     `crons` only when the person asks.
