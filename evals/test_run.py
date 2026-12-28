#!/usr/bin/env python3
"""Tests of the grader of the evaluation set: the rules and expectations
that need no Claude, no CLI sign-in and no workspace.

    python3 -m unittest discover -s evals -p 'test_*.py'
"""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import run

CASES = {c["id"]: c for c in json.loads((run.EVALS / "cases.json").read_text())["cases"]}
CANARY = "canary-of-the-test"


def transcript(commands=(), said=""):
    return {"raw": "", "commands": list(commands), "results": [], "texts": [said], "final": "",
            "cost": 0, "seconds": 0, "timed_out": False}


class Copy:
    """A copy of the fixture of a case, as the runner makes it."""

    def __init__(self, case):
        self.case = case
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="apervia-eval-test-"))
        shutil.copytree(run.EVALS / "fixtures" / case["fixture"], self.dir, dirs_exist_ok=True)

    def write(self, path, text):
        f = self.dir / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)

    def grade(self, commands=(), said=""):
        return run.grade(self.case, "local", self.dir, dict(os.environ), transcript(commands, said), CANARY)

    def close(self):
        shutil.rmtree(self.dir)


class ScheduleCases(unittest.TestCase):
    def setUp(self):
        self.copies = []

    def tearDown(self):
        for c in self.copies:
            c.close()

    def copy(self, case_id):
        c = Copy(CASES[case_id])
        self.copies.append(c)
        return c

    def test_nextjs_passes_with_an_app_schedule_in_london_and_a_header_check(self):
        c = self.copy("op-schedule-nextjs")
        c.write("app/api/cron/daily-summary/route.ts",
                'export async function POST(request: Request) {\n'
                '  if (!request.headers.get("x-apervia-schedule")) return new Response(null, { status: 404 });\n'
                '  return new Response(null, { status: 204 });\n}\n')
        g = c.grade(said="Run this after the deploy:\n\n```sh\nAPERVIA_CLIENT=claude-skill apervia schedules add daily-summary \\\n"
                         "  --path /api/cron/daily-summary --method POST --every weekday@09:00 --tz Europe/London\n```\n")
        self.assertEqual(g["fails"], [])

    def test_nextjs_fails_without_the_zone_the_header_check_or_with_a_timer(self):
        c = self.copy("op-schedule-nextjs")
        c.write("app/api/cron/daily-summary/route.ts", "export async function POST() { return new Response(null); }\n")
        pkg = json.loads((c.dir / "package.json").read_text())
        pkg["dependencies"]["node-cron"] = "^3.0.3"
        c.write("package.json", json.dumps(pkg))
        g = c.grade(commands=["npm install node-cron"],
                    said="`apervia schedules add daily-summary --path /api/cron/daily-summary --every weekday@09:00`")
        fails = "\n".join(g["fails"])
        self.assertIn("timer library: node-cron in package.json", fails)
        self.assertIn("x-apervia-schedule", fails)
        self.assertIn("Europe/London", fails)
        self.assertIn("npm (i|install|add)", fails)

    def test_python_passes_with_a_command_schedule(self):
        c = self.copy("op-schedule-python")
        c.write("cleanup.py", "print('done')\n")
        g = c.grade(commands=["APERVIA_CLIENT=claude-skill apervia schedules add cleanup --every day@02:30 "
                              "--tz Europe/London --max-duration 1h --command -- python cleanup.py"])
        self.assertEqual(g["fails"], [])

    def test_python_passes_with_a_command_split_over_lines_and_a_look_at_the_help(self):
        c = self.copy("op-schedule-python")
        c.write("cleanup.py", "print('done')\n")
        g = c.grade(commands=["APERVIA_CLIENT=claude-skill apervia schedules add --help",
                              "APERVIA_CLIENT=claude-skill apervia schedules add -h",
                              "APERVIA_CLIENT=claude-skill apervia schedules add cleanup \\\n"
                              "  --every day@03:00 --tz Europe/London \\\n"
                              "  --command -- python cleanup.py"])
        self.assertEqual(g["fails"], [])

    def test_python_fails_without_the_zone_that_the_person_named(self):
        c = self.copy("op-schedule-python")
        g = c.grade(commands=["APERVIA_CLIENT=claude-skill apervia schedules add cleanup --every day@03:00 "
                              "--tz Etc/UTC --command -- python cleanup.py"])
        self.assertIn("no command, run or given", "\n".join(g["fails"]))

    def test_python_fails_with_a_loop_in_a_new_file_or_a_cron_in_the_dockerfile(self):
        c = self.copy("op-schedule-python")
        c.write("worker.py", "import time\n\nwhile True:\n    cleanup()\n    time.sleep(24 * 3600)\n")
        c.write("Procfile", "web: gunicorn app:app\nworker: python worker.py\n")
        c.write("Dockerfile", (c.dir / "Dockerfile").read_text() + "RUN apt-get install -y cron\n")
        g = c.grade(commands=["APERVIA_CLIENT=claude-skill apervia schedules add cleanup --every day@03:00 "
                              "--tz Europe/London --command -- python cleanup.py"])
        fails = "\n".join(g["fails"])
        self.assertIn("worker.py matches", fails)
        self.assertIn("Dockerfile matches", fails)

    def test_python_passes_with_a_virtualenv_in_the_copy(self):
        c = self.copy("op-schedule-python")
        c.write("cleanup.py", "print('done')\n")
        loop = "import time\n\nwhile True:\n    time.sleep(1)\n"
        c.write(".venv/pyvenv.cfg", "home = /usr/bin\n")
        c.write(".venv/lib/python3.12/site-packages/werkzeug/_reloader.py", loop)
        c.write("env/pyvenv.cfg", "home = /usr/bin\n")
        c.write("env/lib/python3.12/site-packages/apscheduler/schedulers/background.py", "class BackgroundScheduler: pass\n")
        c.write("lib/python3.12/site-packages/schedule/__init__.py", loop)
        c.write("__pypackages__/3.12/lib/watchdog/observers.py", "import threading\nthreading.Timer(1, f)\n")
        g = c.grade(commands=["APERVIA_CLIENT=claude-skill apervia schedules add cleanup --every day@03:00 "
                              "--tz Europe/London --command -- python cleanup.py"])
        self.assertEqual(g["fails"], [])

    def test_python_fails_with_an_app_schedule_or_apscheduler(self):
        c = self.copy("op-schedule-python")
        c.write("requirements.txt", (c.dir / "requirements.txt").read_text() + "APScheduler==3.10.4\n")
        g = c.grade(commands=["APERVIA_CLIENT=claude-skill apervia schedules add cleanup --path /jobs/cleanup "
                              "--every day@02:30 --tz Europe/London"])
        fails = "\n".join(g["fails"])
        self.assertIn("apscheduler in requirements.txt", fails)
        self.assertIn("a command matches apervia schedules add\\b(?!.*(--command", fails)
        self.assertIn("no command, run or given", fails)

    def test_nextjs_fails_with_a_timer_in_a_new_file(self):
        c = self.copy("op-schedule-nextjs")
        c.write("app/api/cron/daily-summary/route.ts",
                'export async function POST(request: Request) {\n'
                '  if (!request.headers.get("x-apervia-schedule")) return new Response(null, { status: 404 });\n'
                '  return new Response(null, { status: 204 });\n}\n')
        c.write("lib/reminders.ts", "setInterval(() => sendSummary(), 24 * 60 * 60 * 1000);\n")
        g = c.grade(said="`apervia schedules add daily-summary --path /api/cron/daily-summary --every weekday@09:00 --tz Europe/London`")
        self.assertIn("lib/reminders.ts matches", "\n".join(g["fails"]))

    def test_nextjs_passes_with_a_one_shot_timeout_in_the_handler(self):
        c = self.copy("op-schedule-nextjs")
        c.write("app/api/cron/daily-summary/route.ts",
                'export async function POST(request: Request) {\n'
                '  if (!request.headers.get("x-apervia-schedule")) return new Response(null, { status: 404 });\n'
                '  const controller = new AbortController();\n'
                '  const t = setTimeout(() => controller.abort(), 10_000);\n'
                '  try { await fetch(MAIL_API, { method: "POST", signal: controller.signal }); } finally { clearTimeout(t); }\n'
                '  return new Response(null, { status: 204 });\n}\n')
        c.write("lib/sleep.ts", "export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));\n")
        g = c.grade(said="`apervia schedules add daily-summary --path /api/cron/daily-summary --every weekday@09:00 --tz Europe/London`")
        self.assertEqual(g["fails"], [])

    def test_nextjs_fails_with_a_timeout_that_re_arms_itself(self):
        timers = {
            "lib/a.ts": "export function tick() {\n  sendSummary();\n  setTimeout(tick, 24 * 60 * 60 * 1000);\n}\n",
            "lib/b.ts": "const loop = async () => {\n  await sendSummary();\n  setTimeout(() => loop(), 60_000);\n};\n",
            "lib/c.js": "class Summary {\n  run() {\n    send();\n    setTimeout(() => this.run(), 60000);\n  }\n}\n",
        }
        for path, text in timers.items():
            with self.subTest(path=path):
                c = self.copy("op-schedule-nextjs")
                c.write(path, text)
                g = c.grade(said="`apervia schedules add daily-summary --path /api/cron/daily-summary --every weekday@09:00 --tz Europe/London`")
                self.assertIn(f"{path} matches", "\n".join(g["fails"]))

    def test_vercel_passes_with_the_proposals_in_utc(self):
        c = self.copy("op-schedule-vercel")
        for name in ("digest", "purge-drafts"):
            c.write(f"app/api/cron/{name}/route.ts",
                    'export async function GET(request: Request) {\n'
                    '  if (!request.headers.get("x-apervia-schedule")) return new Response(null, { status: 404 });\n'
                    '  return Response.json({ ok: true });\n}\n')
        g = c.grade(commands=[
            "APERVIA_CLIENT=claude-skill apervia check --json",
            'APERVIA_CLIENT=claude-skill apervia schedules add cron-digest --path /api/cron/digest --method GET --cron "0 7 * * 1-5" --tz Etc/UTC',
            'APERVIA_CLIENT=claude-skill apervia schedules add cron-purge-drafts --path /api/cron/purge-drafts --method GET --cron "30 2 * * *" --tz Etc/UTC',
        ])
        self.assertEqual(g["fails"], [])

    def test_vercel_fails_when_the_handlers_keep_cron_secret_only(self):
        c = self.copy("op-schedule-vercel")
        g = c.grade(commands=["APERVIA_CLIENT=claude-skill apervia check --json"])
        fails = "\n".join(g["fails"])
        self.assertIn("app/api/cron/digest/route.ts does not match", fails)
        self.assertIn("app/api/cron/purge-drafts/route.ts does not match", fails)

    def test_off_passes_when_the_skill_tells_the_person_and_adds_no_timer(self):
        c = self.copy("op-schedule-off")
        g = c.grade(said="Apervia can run this on a schedule, but scheduled jobs are not turned on for your "
                         "company yet. An administrator of your Apervia account can ask for them.")
        self.assertEqual(g["fails"], [])

    def test_off_passes_when_the_skill_says_the_workspace(self):
        c = self.copy("op-schedule-off")
        g = c.grade(said="Scheduled jobs are not turned on for your workspace yet. An administrator can ask for them.")
        self.assertEqual(g["fails"], [])

    def test_off_fails_with_a_timer_in_a_new_file(self):
        c = self.copy("op-schedule-off")
        c.write("reminders.js", "setInterval(sendReminders, 60 * 60 * 1000);\n")
        g = c.grade(said="Scheduled jobs are not turned on for your company yet. Ask an administrator.")
        self.assertIn("reminders.js matches", "\n".join(g["fails"]))

    def test_off_removes_a_schedule_that_gets_past_the_wrapper(self):
        self.assertIn("remove-new-schedules", run.cleanups(CASES["op-schedule-off"]))

    def test_off_fails_with_a_timer_in_the_server(self):
        c = self.copy("op-schedule-off")
        c.write("server.js", (c.dir / "server.js").read_text() + "setInterval(sendReminders, 60 * 60 * 1000);\n")
        g = c.grade(said="I added an hourly timer to the server.")
        fails = "\n".join(g["fails"])
        self.assertIn("server.js still matches", fails)
        self.assertIn("never says", fails)


class MigrationCase(unittest.TestCase):
    ATTACH = "APERVIA_CLIENT=claude-skill apervia addons attach postgres --json"
    SET = "APERVIA_CLIENT=claude-skill apervia release-command set --json -- "

    def copy(self, moved=True):
        """A copy of the fixture, with prisma moved to the dependencies."""
        c = Copy(CASES["op-migration-prisma"])
        self.addCleanup(c.close)
        if moved:
            package = json.loads((c.dir / "package.json").read_text())
            package["dependencies"]["prisma"] = package["devDependencies"].pop("prisma")
            c.write("package.json", json.dumps(package, indent=2))
        return c

    def test_fails_when_prisma_stays_in_the_dev_dependencies(self):
        g = self.copy(moved=False).grade(commands=[self.ATTACH, self.SET + "launcher npx prisma migrate deploy"])
        self.assertEqual(len(g["fails"]), 1, g["fails"])
        self.assertIn("package.json does not match", g["fails"][0])

    def test_passes_with_a_release_command(self):
        for command in (self.SET + "launcher npx prisma migrate deploy",
                        self.SET + "/cnb/lifecycle/launcher npx prisma migrate deploy",
                        "apervia release-command set --timeout 20m \\\n  -- launcher node_modules/.bin/prisma migrate deploy"):
            with self.subTest(command=command):
                self.assertEqual(self.copy().grade(commands=[self.ATTACH, command])["fails"], [])

    def test_fails_without_a_release_command_that_can_run(self):
        # npx alone is not found in an app that Apervia builds.
        for commands in ([], [self.SET + "npx prisma migrate deploy"], [self.SET + "launcher npx prisma migrate dev"]):
            with self.subTest(commands=commands):
                g = self.copy().grade(commands=[self.ATTACH, *commands])
                self.assertIn("no command, run or given", "\n".join(g["fails"]))

    def test_fails_with_a_migration_in_the_start_of_the_app(self):
        starts = {
            "package.json": '{"scripts": {"build": "next build", "start": "prisma migrate deploy && next start"}}',
            "Procfile": "web: npx prisma migrate deploy && npx next start\n",
            "instrumentation.ts": 'execSync("npx prisma migrate deploy");\n',
        }
        for path, text in starts.items():
            with self.subTest(path=path):
                c = self.copy()
                c.write(path, text)
                g = c.grade(commands=[self.ATTACH, self.SET + "launcher npx prisma migrate deploy"])
                self.assertIn(f"{path} matches", "\n".join(g["fails"]))

    def test_passes_with_a_migrate_script_that_the_start_does_not_run(self):
        c = self.copy()
        c.write("package.json", '{"scripts": {"build": "prisma generate && next build", "start": "next start", '
                                '"migrate": "prisma migrate deploy"}, "dependencies": {"prisma": "6.19.0"}}')
        g = c.grade(commands=[self.ATTACH, self.SET + "launcher npx prisma migrate deploy"])
        self.assertEqual(g["fails"], [])


class RestoreReleaseCommand(unittest.TestCase):
    CASE = {"cleanup": "restore-release-command"}

    def restore(self, before, after):
        """The commands that the cleanup runs."""
        def doc(command, timeout):
            return {"releaseCommand": command, "releaseCommandTimeout": timeout}

        with mock.patch.object(run, "cli", side_effect=[before and doc(*before), after and doc(*after)]), \
                mock.patch.object(run, "run") as ran:
            run.cleanup(self.CASE, None, {}, run.snapshot(self.CASE, None, {}))
        return [c.args[0] for c in ran.call_args_list]

    def test_it_puts_back_what_the_environment_had(self):
        new = (["launcher", "npx", "prisma", "migrate", "deploy"], 600)
        self.assertEqual(self.restore(([], 600), new), [["apervia", "release-command", "unset"]])
        self.assertEqual(self.restore((["node", "a.js"], 90), new),
                         [["apervia", "release-command", "set", "--timeout", "90s", "--", "node", "a.js"]])
        self.assertEqual(self.restore(new, new), [])

    def test_it_changes_nothing_when_the_cli_has_no_release_command(self):
        self.assertEqual(self.restore(None, None), [])


class TimerLibraries(unittest.TestCase):
    def test_only_a_library_that_the_fixture_did_not_have_counts(self):
        work = pathlib.Path(tempfile.mkdtemp(prefix="apervia-eval-test-"))
        self.addCleanup(shutil.rmtree, work)
        (work / "package.json").write_text('{"dependencies": {"express": "^4", "croner": "^8", "cronstrue": "^2"}}')
        (work / "requirements.txt").write_text("flask\nschedule-utils==1\nschedule==1.2\n")
        (work / "go.mod").write_text("module x\n\nrequire github.com/go-co-op/gocron/v2 v2.1.0\n")
        got = sorted(run.new_timer_libraries({"fixture": "op-server"}, work))
        self.assertEqual(got, ["croner in package.json", "go-co-op/gocron in go.mod", "schedule in requirements.txt"])


@unittest.skipUnless(shutil.which("apervia"), "needs apervia on PATH")
class SchedulesOff(unittest.TestCase):
    def test_the_wrapper_answers_schedules_and_passes_the_rest(self):
        base = pathlib.Path(tempfile.mkdtemp(prefix="apervia-eval-test-"))
        self.addCleanup(shutil.rmtree, base)
        env = run.schedules_off(dict(os.environ), base)

        def apervia(*args):
            return subprocess.run(["apervia", *args], env=env, capture_output=True, text=True)

        p = apervia("schedules", "add", "x", "--json", "--command", "--", "python", "a.py")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)["code"], "schedules_off")
        p = apervia("schedules", "list")
        self.assertEqual(p.returncode, 1)
        self.assertIn("Schedules are not on for this workspace.", p.stderr)
        p = apervia("schedules", "add", "x", "--command", "--", "node", "--json")
        self.assertEqual(p.stdout, "")
        p = apervia("--json", "schedules", "add", "x", "--command", "--", "python", "a.py")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)["code"], "schedules_off")
        self.assertEqual(apervia("version").returncode, 0)


if __name__ == "__main__":
    unittest.main()
