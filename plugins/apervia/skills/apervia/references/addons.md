# Add-ons

An add-on is a service that the platform runs for one environment: a
database, a cache, file storage, email or AI. The platform gives its address
and its password to the app as environment variables. The app never holds a
copy (AC-ADDON-1).

## Choose and attach

1. Run `APERVIA_CLIENT=claude-skill apervia addons catalog --json`. It lists
   the types that this installation offers, their plans and their variables.
   Offer only what it lists.
2. Ask the person, then attach:

   ```sh
   APERVIA_CLIENT=claude-skill apervia addons attach valkey --alias CACHE --json
   ```

   The alias is the prefix of the variables. Choose one that gives the names
   that the app or its framework already reads (AC-ADDON-2). The default is
   the alias of the type.
3. Change the app to read the variables (below), and deploy. The platform
   sets the variables in the next release.
4. Run `APERVIA_CLIENT=claude-skill apervia addons list --json` to see the
   add-ons of the environment.

An app cannot set a name that an add-on gives (AC-CFG-5). Remove such a
setting first.

| Type | Default alias | Variables |
| --- | --- | --- |
| `valkey` (a cache, Redis compatible) | `CACHE` | `CACHE_URL`, `CACHE_HOST`, `CACHE_PORT`, `CACHE_PASSWORD` |
| `postgres` | `DATABASE` | `DATABASE_URL`, `DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_USER`, `DATABASE_PASSWORD`, `DATABASE_DATABASE` |
| `supabase` | `SUPABASE` | `SUPABASE_URL`, `SUPABASE_INTERNAL_URL`, `SUPABASE_PUBLIC_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_ANON_KEY`, `SUPABASE_PROJECT_ID`, `SUPABASE_SERVICE_ROLE_KEY` |
| `storage` (S3) | `STORAGE` | `STORAGE_ENDPOINT`, `STORAGE_S3_ENDPOINT`, `STORAGE_BUCKET`, `STORAGE_REGION`, `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY`, `STORAGE_FORCE_PATH_STYLE` |
| `email` | `SMTP` | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_URL`, `SMTP_FROM` |
| `ai` | none | `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_API_KEY` |

The catalog of the installation decides; the table is the usual set.

## Use the variables

These variables reach the server of the app only. The browser code cannot
read them. A static bundle with no server cannot use a cache, a database or
email directly.

- **Cache.** Pass `CACHE_URL` to the client: `new Redis(process.env.CACHE_URL)`
  (ioredis), `createClient({ url: process.env.CACHE_URL })` (node-redis),
  `redis.from_url(os.environ["CACHE_URL"])` (Python).
- **Database.** Pass `DATABASE_URL` to the driver or the ORM (Prisma, Drizzle,
  Django, Rails). Run the migrations with a release command, never in the
  start command (see [Database migrations](#database-migrations)).
- **File storage.** The server signs and uploads with `STORAGE_S3_ENDPOINT`,
  the key pair, `STORAGE_REGION` and path-style requests. A URL for the
  browser uses `STORAGE_ENDPOINT` (AC-ADDON-5). The secret key is never a
  build variable.
- **Email.** Send over SMTP with `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME` and
  `SMTP_PASSWORD`. Do not require TLS or STARTTLS. Send from `SMTP_FROM`
  (AC-ADDON-4). A direct call to an email provider's API is refused
  (AC-NET-4).
- **Supabase.** For the browser, the platform sets the build variables
  `VITE_<ALIAS>_URL`, `VITE_<ALIAS>_PUBLISHABLE_KEY`, `VITE_<ALIAS>_ANON_KEY`
  and `VITE_<ALIAS>_PROJECT_ID` at each build. With the alias `SUPABASE`,
  these are the names that a Lovable app already reads, so the app needs no
  change. Do not set these names yourself. Vite uses them before the values
  of a `.env` file. A server uses `SUPABASE_URL` and the service role key,
  which is never a build variable.

## Database migrations

Run a migration with a **release command** (AC-LIFE-6): one command that
Apervia runs before a new release takes traffic, with the new code, the
settings, the secrets and the add-on variables. When it fails, the release
fails and the release before continues to serve.

**Never put a migration in the start of the web process**: not in the `start`
script, a `Procfile`, the `CMD` of a `Dockerfile` or the start-up code. Two
copies of the app can start at the same time, and both then run it. If the
app does that now, move the migration to a release command, and say why.

The command depends on the class of the app. A `static-bundle`, a
`static-site` and a `tanstack-start-spa` have no server, so they have no
database add-on and no migration.

| Class | The migration tool | The command after `--` |
| --- | --- | --- |
| `nextjs`, `tanstack-start-nitro` | Prisma | `launcher npx prisma migrate deploy` |
| | Drizzle | `launcher npx drizzle-kit migrate` |
| | A script | `launcher node scripts/migrate.mjs` |
| `node-server`, or a `dockerfile` with Node.js | Prisma | `npx prisma migrate deploy` |
| | Drizzle | `npx drizzle-kit migrate` |
| `other-server`, or a `dockerfile` with another language | Django | `python manage.py migrate --noinput` |
| | Rails | `bin/rails db:migrate` |
| | Alembic (Flask, FastAPI) | `alembic upgrade head` |

- **`launcher` comes first in an app that Apervia builds.** It puts Node.js
  and the packages of the app in reach. Without it, the command fails,
  because `npx` and `node` are not found. An image from a `Dockerfile` has no
  `launcher`: leave it out there.
- **The tool and the migrations must be in the app that runs.** Put `prisma`
  or `drizzle-kit` in `dependencies`, not in `devDependencies`, and install
  again so that the lockfile matches. For an image app, the `Dockerfile` must
  copy the migration files, and `.dockerignore` must not leave them out.
- **No shell reads the command.** `&&`, a pipe and `$DATABASE_URL` do not
  work. Put more than one step in a script, and run the script. Never put a
  password in the command: the tool reads `DATABASE_URL` itself.
- Use the command that applies the migrations that exist. Never use one that
  makes or resets them, such as `prisma migrate dev`, `prisma db push` or
  `drizzle-kit push`.

Set it after the database is attached and before the deploy:

```sh
APERVIA_CLIENT=claude-skill apervia release-command set --json -- launcher npx prisma migrate deploy
```

Put each flag before `--`: each word after it is part of the command. The
command runs with the next deploy, build or promotion, and not at once. Each
environment has its own. `apervia release-command` shows it, and
`apervia release-command unset` removes it (ask first).

- **Time.** The command stops after 10 minutes. For a longer migration, add
  `--timeout 20m`; the most is `30m`. `apervia deploy --wait --timeout` is
  another limit: it says only how long the CLI waits.
- **Safe to run again.** After a failure, the next deploy runs the whole
  command again. Prisma, Drizzle, Django, Rails and Alembic record each
  migration that is done. A script of your own must do the same, or change
  nothing the second time.
- **Safe for the release before.** It serves people while the command runs,
  and after a failure, so it must work with the changed database.
- **A rollback does not undo a migration**, and does not run the command.
  Before you deploy a migration that drops or renames a column or a table,
  tell the person that a rollback to the old code will not bring the data
  back and can break the app, and ask. The safe way takes two releases: first
  the code stops using the column, then a later release drops it.

If the CLI does not know `release-command`, ask the person to run
`! apervia cli update`. If it is still not there, or the code is
`release_command_unsupported`, Apervia must be updated first: tell the
person, and stop. Do not fall back to the start command.

A build app with `supabase/migrations` and the `supabase` add-on needs no
release command for them: Apervia applies them at each release, before the
release command.

When the command fails, see
[failures.md](failures.md#when-the-release-command-fails).

## AI

The AI add-on lets the app call OpenAI and Anthropic models with no key of
its own (AC-ADDON-3, AC-NET-3).

1. Run `APERVIA_CLIENT=claude-skill apervia addons ai --json`. It shows the
   models of the workspace, and the budget. If the workspace has no provider
   key or no budget, an administrator sets them in the console, in AI
   settings: tell the person, and stop.
2. Ask the person which models the app may use, and a monthly budget. Then:
   `APERVIA_CLIENT=claude-skill apervia addons attach ai --models <model>,<model> --budget <dollars> --json`.
   The list and the budget can only narrow what the workspace allows.
3. Remove every provider key, base URL and key setting from the code and the
   settings. The official SDKs read `OPENAI_API_KEY` and `OPENAI_BASE_URL`, or
   the Anthropic pair, with no change.
4. A model that is not on the list is refused, and so is a request after the
   budget is spent. Tell the person that, in plain words.

## Detach and backups

- `apervia addons detach <ALIAS> --confirm <ALIAS>` removes an add-on from the
  environment. Ask first, and say that the app loses the data until an
  administrator restores it.
- `apervia addons backups list|create|restore` manages the backups of a
  database or storage add-on. Ask before a restore: it replaces the data.
