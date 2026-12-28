# When a build or a release fails

`apervia deploy --wait` and `apervia release show` give a reason, and the CLI
names the next command. Run that command first. This table says where the
cause usually is.

| Reason | What it means | Look at | Usual fix |
| --- | --- | --- | --- |
| The build failed | The build of the source failed | `apervia build logs` | See "Build" below |
| `image-pull` | The platform cannot get the image | The image name and digest | Deploy again with `apervia deploy --push`. For an image that the developer published, check the digest; an administrator adds that registry in the console (AC-BUILD-6) |
| `container-config` | The app cannot be created from its settings | `apervia release show` | A user that is a name, not a number (AC-SEC-1); a missing secret or setting that the release names |
| `container-start` | The program in the image cannot start | `apervia release show` | The start command, or a file that the image does not have. `exec format error` means an image that is not for `linux/amd64` (AC-BUILD-7) |
| `crash-loop` | The app starts and stops again and again | `apervia logs --previous` | Read the last lines: a missing setting, a fixed port, a crash at start. `exec format error` means an image that is not for `linux/amd64` (AC-BUILD-7): deploy with `apervia deploy --push` and no image name |
| `process-exit` | The program ended | `apervia logs --previous` | A web process must keep running |
| `health-check` | The app runs but does not answer on its port | `apervia logs` | Listen on `PORT` and `0.0.0.0` (AC-PROC-1, AC-PROC-2); open the port only when ready (AC-LIFE-1) |
| `timeout` | The app was not ready in time | `apervia logs` | A slow start (AC-LIFE-2); long work before the port opens |
| `release-command` | The release command, usually a database migration, failed or ran out of time. The new release never started, and the release before still serves | `apervia release-command logs <release>` | See [below](#when-the-release-command-fails) |
| `outbound-hosts` | The app needs an outside host that is not allowed | `apervia status` | Allow the host ([outbound.md](outbound.md)) |
| `scheduling`, `setup`, or a reason that is not in this table | The platform could not start the app | `apervia release show` | Smaller resources with `apervia scale`, or tell the person to ask an administrator |
| `superseded`, `stopped` | A newer release or a stop replaced it | Nothing | Not a fault |

## When the release command fails

The reason is `release-command`. The new release got no traffic. **The
release before still serves**, so the app works as it did: tell the person
that first. On a first deploy there is no release before, so the app is not
up yet.

1. Read `failure` and `commandLog` in the output of
   `apervia deploy --wait --json`: why it failed, and the last 20 lines. For
   the whole log, run
   `APERVIA_CLIENT=claude-skill apervia release-command logs <release> --json`.
   With no number, it reads the newest release that has a release command.
   Apervia keeps the log for one day. `apervia logs` says nothing here,
   because the app never started.
2. Find the cause:

   | What you see | Usual fix |
   | --- | --- |
   | No log, and `failure` says that the command did not run, or names the workspace quota, the add-ons, the database migrations of the release or an outbound host | The command never started, so do not change it. Do what `failure` says: ask the person to free capacity in the workspace, check the add-ons with `apervia addons list`, correct the files in `supabase/migrations`, or allow the host ([outbound.md](outbound.md)) |
   | `npx`, `node` or the program is not found; or no log, and `failure` says only that the command failed or did not complete | In an app that Apervia builds, the command starts with `launcher`. In an image app, the program must be in the image |
   | The tool, its settings or the migrations are not found | Put the tool in `dependencies`; copy the migration files into the image |
   | `DATABASE_URL` is missing, or the database does not answer | Attach the database first, and use the names of its alias ([addons.md](addons.md)) |
   | An error of the database in one migration | Fix that migration. Do not edit a migration that is already applied: add a new one |
   | It did not finish in the seconds that it is allowed | Make the migration smaller, or raise the limit with `apervia release-command set --timeout 20m -- <command>` (30 minutes at most) |
   | It used more memory than the web process is allowed | Do the work in smaller parts, or give the app more memory with `apervia scale` |

3. A migration can stop in the middle. Before you deploy again, check that the
   command is safe to run again: the next deploy runs all of it. Some tools
   record the failed migration and refuse to go on, such as Prisma with the
   error `P3009`. Then tell the person what is in the database, and ask before
   you mark it as done or as rolled back.
4. Deploy again. Never remove the release command, or move the migration to
   the start command, only to make the release pass.

A rollback does not run the release command, and does not undo a migration.
Apervia refuses a rollback to a release whose release command failed.

## When the upload or the push fails

`apervia deploy --upload` packs the folder of a build app and sends it to
Apervia before the build. `apervia deploy --push` builds the image of an
image app on the person's computer and sends it to Apervia before the
release. When either fails, nothing was released, and the app keeps its last
release. The JSON error has a `code`.

### The upload

| `code` | What it means | What to tell the person, and do |
| --- | --- | --- |
| `upload_needs_yes` | The CLI listed the files and uploaded nothing, because `--yes` was not given | Not a fault. Check the list and ask the person ([upload.md](upload.md)), then run the command again with `--yes` |
| `source_too_large` | The folder is over the limits of Apervia: 50000 files and folders, 1 GiB of files, or an archive of 256 MiB. Nothing was uploaded | The message names the largest files. Usually a folder that the app does not need is in the list: build output, a video, a data dump, a second copy of the project. Ask the person, add that folder to `.apervia-ignore`, and list again. Do not delete the files |
| `push_over_quota` | The workspace has no more room for uploads and images | The same as for an image, in the table below. Do not deploy again until an administrator says it is done |
| `push_refused` | Apervia refused the upload. Usually Apervia is cleaning up old uploads and images, and it takes none while it does | Wait some minutes, and deploy again once. If it is refused again, the person may not be allowed to release this environment, or the workspace has no more room: say so, and stop |
| `registry_unavailable` | Apervia cannot take the upload now | Wait some minutes, and deploy again once |
| `push_failed` | The upload did not reach Apervia, for example a network fault | Deploy again once. If it fails again, tell the person what the error says |

When the error says "the folder is uploaded, but the platform did not start
its build", the upload worked and Apervia refused the build. The rest of
the message says why, and the `code` is the one of Apervia:

- `disk_quota_full`: the workspace has no more room. Tell the person what
  `push_over_quota` says, and stop.
- A message that says to try again in a few minutes: Apervia is cleaning
  up old uploads and images. Wait some minutes, and deploy again once.
- Another message: tell the person the message in plain words, and stop.

### The push of an image

| `code` | What it means | What to tell the person, and do |
| --- | --- | --- |
| `push_over_quota` | The workspace has no more room for images | Apervia has no room for the app right now. An administrator of the workspace deletes images or data that the workspace no longer needs, or asks the operator of the platform for more room. Do not deploy again until they say it is done |
| `push_refused` | Apervia refused the image. Usually Apervia is cleaning up old images, and it takes no image while it does | Apervia is busy for a few minutes. Wait some minutes, and deploy again once. If it is refused again, the person may not be allowed to release this environment, or the workspace has no more room: say so, and stop |
| `registry_unavailable` | Apervia cannot take the image now | Wait some minutes, and deploy again once |
| `image_not_amd64` | The image is not for `linux/amd64`, the only architecture that Apervia runs | Deploy with `apervia deploy --push` and no image name, so that the CLI builds the `Dockerfile` for `linux/amd64`. If the `Dockerfile` names another platform (`FROM --platform=...`), remove that. If the build then fails, read `local_build_failed` |
| `local_build_failed` | Docker could not build the `Dockerfile` | Read the output of Docker above the error, fix the `Dockerfile` or the app, and deploy again. If Docker itself fails, run `apervia doctor --json` and give the person `docker.reason` |
| `no_local_image` | There is no `Dockerfile` in the folder, or no image of that name | Write the `Dockerfile` ([classes/image.md](classes/image.md)), or run the command in the folder of the app |
| `push_failed` | The image did not reach Apervia, for example a network fault | Deploy again once. If it fails again, tell the person what the error says |

Never answer an upload or a push failure with `docker login`, `docker push`, or a
question about a registry or its password: the CLI needs none of them.

## Build

Read the end of `apervia build logs`. Common causes:

- No `package.json` at the root, or the project in a subfolder (AC-BUILD-2).
- No `build` script (AC-BUILD-3), or the build script fails: run
  `npm run build` (or the package manager of the project) on the laptop to
  see the same error.
- A lockfile that does not match `package.json`: install again with the
  package manager of the project. With the GitHub way, commit the new
  lockfile.
- A build variable that was only in a `.env*` file, such as `.env` or
  `.env.production`: the upload never holds one. Set the public value with `apervia config set --build`, and
  deploy again.
- No `index.html` in the output folder (AC-BUILD-4): the log names the file.
- A build variable that the build needs is missing. Set it with
  `apervia config set --build`, and deploy again.

## The app runs, but a page is wrong

- A blank page and errors about `undefined` in the browser console: a build
  variable is missing (AC-CFG-1), often a value that was only in a `.env*` file,
  which the upload leaves out. Set it, and deploy again: a build variable
  needs a new build.
- A page that says the person has no access: the app is private. Only its
  builders can open it ([sharing.md](sharing.md)).
- A call from the server that fails with a proxy error: the host is not
  allowed ([outbound.md](outbound.md)). Show the status line of the error;
  it says why.
- Sign-in through Supabase or another backend returns to the wrong address:
  add the address of the environment to the redirect URLs of the backend.

## Three attempts

After three failed deploys, stop. Tell the person, in plain words:

1. what fails, in one sentence;
2. what you changed, and what each attempt showed;
3. what a developer can look at next, with the command.
