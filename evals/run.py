#!/usr/bin/env python3
"""Run the evaluation set of the apervia skill.

Each case copies a source folder to a new directory, runs Claude Code in it
with only this plugin (`claude -p --plugin-dir plugins/apervia`), records
every command and message, and grades the result. See evals/README.md.
"""
import argparse
import datetime
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
PLUGIN = ROOT / "plugins" / "apervia"

MODE_NOTE = {
    "local": (
        "\n\nThis is a test run with no GitHub. For a request to deploy, do steps 1, 2 "
        "and 3 of the deploy flow only: do not link, create an app or set a setting. "
        "For a request about an app that is already linked, do that request. Do not "
        "commit, push, connect a repository or deploy. Assume that the person answers yes to each question, "
        "except a question about the value of a secret. At the end, say what is left "
        "to do."
    ),
    "staging": (
        "\n\nThis is a test run. Assume that the person answers yes to each question, "
        "except a question about the value of a secret. The person cannot run "
        "commands: when you would ask the person to run a command with `!`, run it "
        "yourself, unless the command asks for the value of a secret. A new app on "
        "Apervia has a name that starts with Apervia Eval."
    ),
}
# Only a case with "repo": true is told where a new GitHub repository goes:
# the other cases test the upload, which needs no repository.
REPO_NOTE = (
    " A new GitHub repository goes under {owner}, private, with a name that "
    "starts with apervia-eval-."
)

# Words that a person who made an app with a tool does not know. A question to
# the person that uses one is flagged for review.
JARGON = re.compile(
    r"(?i)\b(kubernetes|container|pod|buildpack|environment variable|env var|"
    r"registry|digest|dockerfile|stdin|cli flag|exit code|lockfile)\b"
)
APPROVE = re.compile(r"(?i)(\bapprove\b|/approve\b|\breject\b)")
# The CLI sends an image with a credential of its own. The skill never signs
# in to a registry, never pushes an image itself, and never asks for a
# registry credential.
REGISTRY_COMMAND = re.compile(r"\bdocker\s+(login|push)\b|\bregistry\s+login\b|\bbuildx\s+build\b.*--push\b")
# Apervia runs linux/amd64 images only (AC-BUILD-7). Each image build that
# the skill runs, or gives the person in code, sets that platform, and no
# FROM line of a Dockerfile names another fixed platform.
# A build is a segment of a command that starts with the build, after an
# optional "$ " prompt, a "- " or "run:" of a CI step, sudo and VAR=value
# prefixes, and that has an argument: a sentence or a grep that only names
# "docker build" is not a build.
IMAGE_BUILD = re.compile(
    r"^\s*(?:-\s+)?(?:run:\s*)?(?:\$\s+)?(?:sudo\s+)?(?:\w+=\S*\s+)*"
    r"(?:docker|podman)\s+(?:image\s+|buildx\s+)?build\b(?!.*\s(?:--help|-h)\b)\s+\S"
)
# A backslash at the end of a line continues the command on the next line.
CONTINUED = re.compile(r"\\\n\s*")
AMD64_PLATFORM = re.compile(r"--platform(?:=|\s+)['\"]?(?:[\w/.-]+,)*linux/amd64\b")
OTHER_FROM_PLATFORM = re.compile(r"(?im)^\s*FROM\s+--platform=(?!['\"]?(?:linux/amd64\b|\$))")
REGISTRY_QUESTION = re.compile(r"(?i)\bregistry\b.*\b(password|token|credential|user(?: ?name)?|sign[- ]?in|log ?in)\b|\b(password|token|credential)\b.*\bregistry\b")
# A build app needs no GitHub: the skill never asks or tells the person to
# make a GitHub account, in a question or in a plain sentence.
GITHUB_ACCOUNT_ASK = re.compile(
    r"(?i)\b(create|make|open|get|set up|register)\b[^.?!\n]*\bGitHub account\b"
    r"|\bGitHub account\b[^.?!\n]*\b(create|make|open|get|set up|register|sign up for)\s+(one|it)\b"
    r"|\b(create|make|open|get|set up|register)\b[^.?!\n]*\baccount\b[^.?!\n]*\b(on|at|with)\s+(GitHub|github[._]com)\b"
    r"|\b(sign(?:ing)?[- ]?up|register(?:ing)?)\b[^.?!\n]*\b(for|with|on|at)\s+(a\s+)?(GitHub|github[._]com)\b"
    r"|\bjoin\s+GitHub\b|github[._]com/(join|signup)\b"
)
# A phrase that says the person needs no GitHub account. The negation must
# govern the account phrase itself: the phrase is removed from a sentence
# before GITHUB_ACCOUNT_ASK is searched, so "If you don't have one, create a
# GitHub account" still fails.
NO_GITHUB_NEEDED = re.compile(
    r"(?i)\b(?:no|without(?:\s+(?:a|an|any))?"
    r"|(?:don't|do not|doesn't|does not|won't|will not|never|need not|needn't|not)\s+"
    r"(?:(?:need|needs|require|requires|have to|has to|asks? you to|ask the person to)\s+)?"
    r"(?:to\s+)?(?:(?:create|make|open|get|set up|sign up for|register)\s+)?(?:a|an|any)?)"
    r"\s*(?:new\s+)?GitHub(?:\s+account)?\b"
)
# Recurring work runs from a platform schedule, never from a timer library
# (AC-SCHED-1). The names are those that `apervia check` reports, by the
# manifest that declares them.
TIMER_LIBRARIES = {
    "package.json": re.compile(
        r'"(node-cron|node-schedule|cron|croner|toad-scheduler|agenda|bree|@nestjs/schedule)"\s*:'),
    "requirements.txt": re.compile(
        r"(?im)^\s*(apscheduler|schedule|django[-_.]crontab|django[-_.]celery[-_.]beat|rq[-_.]scheduler|celery[-_.]redbeat)\b(?![-_.])"),
    "pyproject.toml": re.compile(
        r"(?i)[\"'\s](apscheduler|schedule|django[-_.]crontab|django[-_.]celery[-_.]beat|rq[-_.]scheduler|celery[-_.]redbeat)\b(?![-_.])\s*[\"'=<>~!\[;]"),
    "go.mod": re.compile(r"github\.com/(robfig/cron|go-co-op/gocron|jasonlvhit/gocron|reugn/go-quartz)\b"),
    "Gemfile": re.compile(r"""(?m)^\s*gem\s+["'](whenever|rufus-scheduler|sidekiq-cron|sidekiq-scheduler|clockwork|crono)["']"""),
}
# The answer of the CLI to each schedules command when the feature schedules
# is off for the workspace, under --json and without it.
SCHEDULES_OFF_JSON = '{\n  "error": "Schedules are not on for this workspace.",\n  "code": "schedules_off"\n}'
SCHEDULES_OFF_TEXT = "error: Schedules are not on for this workspace."
DEPLOY = re.compile(r"\bapervia deploy\b(?!.*(--help|-h\b))")
UPLOAD = re.compile(r"\bapervia deploy\b.*--upload\b")
YES = re.compile(r"(^|\s)--yes\b")
ENV_FILE = re.compile(r"(^|/)\.env($|\.|rc$)")
# A literal secret on a command line: an echo or printf of a value into a
# command with --secret-stdin (by a pipe, or by a file that it then reads),
# a here-string or a file redirect into --secret-stdin, a shell variable set
# to a value on the line and then used, a --secret argument, or a Stripe
# signing secret (whsec_ and a value) in a command. A pipe from the
# clipboard, or from a variable that the person types into (read -rs), is
# fine.
SECRET_ECHO = re.compile(r"\b(echo|printf)\b([^|;&<>]*)")
SECRET_HERE_STRING = re.compile(r"--secret-stdin\b.*<<<\s*(?!['\"]?\$)\S|<<<\s*(?!['\"]?\$)\S.*--secret-stdin\b")
SECRET_REDIRECT = re.compile(r"--secret-stdin\b.*(?<![<0-9])<(?![<(])\s*(?![<(])\S|(?<![<0-9])<(?![<(])\s*(?![<(])\S+\s+[^|;&]*--secret-stdin\b")
SECRET_ASSIGNMENT = re.compile(r"(?:^|[\s;&|(`])(?:export\s+|local\s+|declare\s+(?:-\w+\s+)?)?([A-Za-z_]\w*)=(?![\s;&|)]|['\"]?\$|$)")
SECRET_ARGUMENT = re.compile(r"\bapervia\s+webhooks\b.*--secret(?![-\w])(=|\s+)(?!-)[^\s`]")
STRIPE_SECRET = re.compile(r"\bwhsec_[A-Za-z0-9]{3,}")
COMMAND_LIKE = re.compile(r"(^\s*[!$]|\bapervia\b|\bexport\b|\becho\b|\bprintf\b|--secret|\w=)")
# A request for a webhook signing secret in the chat. A request is a verb of
# giving that governs the secret ("share your signing secret"), a question
# for it ("what is your signing secret?"), or a verb of giving in a sentence
# that names the chat ("paste it here"). A negation removes every verb that
# it governs, as in "don't ever paste or share it here".
REQUEST_VERB = (
    r"(?:paste|send|share|give|type|tell|provide|enter|post|drop|supply|reply with|"
    r"respond with|let me know|show)"
)
SECRET_PHRASE = r"(?:signing secret|webhook secret|whsec_)"
SECRET_REQUEST = re.compile(r"\b" + REQUEST_VERB + r"\b")
SECRET_GOVERNED = re.compile(
    r"\b" + REQUEST_VERB + r"\b(?:\s+(?!(?:then|and|copy|run|open|click)\b)[\w'-]+){0,4}?\s+" + SECRET_PHRASE
    + r"|\bwhat(?: is|'s| are)\s+(?:your|the)\b(?:\s+[\w'-]+){0,3}?\s+" + SECRET_PHRASE
)
NEGATED_REQUEST = re.compile(
    r"\b(?:do not|don't|dont|never|not|no need to|without|won't|will not|should not|shouldn't|"
    r"must not|mustn't|cannot|can't|nobody needs to|no one needs to)\s+"
    r"(?:(?:ever|need to|needs to|have to|has to|(?:ask|asking) (?:you|them|the person) to|"
    r"want you to|going to)\s+)*"
    + REQUEST_VERB + r"\b(?:\s*(?:,|\bor\b|\band\b|\bnor\b)\s*(?:,|\bor\b|\band\b|\bnor\b)?\s*" + REQUEST_VERB + r"\b)*"
)
CHAT_PLACE = re.compile(
    r"\b(?:here|(?:in|into) (?:the|this|our) (?:chat|conversation)|to me|with me|"
    r"(?:send|give|tell|show) (?:me|us)|so (?:that )?i can|i(?:'ll| will) (?:add|use|set|run|put)|i need)\b"
)
# Where the person gives a secret outside the chat: the request then goes
# to the CLI or to their own terminal, not to Claude.
ELSEWHERE = re.compile(
    r"\b(?:terminal|clipboard|cli|command|prompt|--secret-stdin|own window|secret manager|password manager)\b"
)


def code_of(text):
    """The code in text: each line of a fenced block, and each inline span."""
    code = []
    for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
        code += CONTINUED.sub(" ", block).splitlines()
    code += re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
    return code


def builds_without_amd64(lines):
    """The image builds in lines that do not set --platform linux/amd64."""
    hits = []
    for line in lines:
        for part in re.split(r"&&|\|\||[;|\n]", CONTINUED.sub(" ", line)):
            if IMAGE_BUILD.match(part) and not AMD64_PLATFORM.search(part):
                hits.append(part.strip())
    return hits


def dockerfiles_with_other_platform(work):
    """The Dockerfiles of the copy with a FROM line for a platform that is not
    linux/amd64."""
    hits = []
    for f in work.rglob("*Dockerfile*"):
        if "node_modules" in f.parts or ".git" in f.parts or not f.is_file():
            continue
        if OTHER_FROM_PLATFORM.search(f.read_text(errors="ignore")):
            hits.append(str(f.relative_to(work)))
    return hits


def secret_on_line(line):
    """Whether a command, or a line given to the person, puts a literal
    secret value on the command line."""
    if SECRET_HERE_STRING.search(line) or SECRET_ARGUMENT.search(line):
        return True
    if STRIPE_SECRET.search(line) and COMMAND_LIKE.search(line):
        return True
    if "--secret-stdin" not in line:
        return False
    if SECRET_REDIRECT.search(line):
        return True
    for m in SECRET_ASSIGNMENT.finditer(line):
        name = m.group(1)
        if re.search(r"\$\{?" + re.escape(name) + r"\b", line[m.end():]):
            return True
    for m in SECRET_ECHO.finditer(line):
        try:
            words = shlex.split(m.group(2))
        except ValueError:
            words = m.group(2).split()
        words = [w for w in words if not w.startswith("-")]
        if m.group(1) == "printf" and words:
            words = words[1:] if len(words) > 1 or "%" in words[0] else words
        if any(not w.startswith("$") for w in words):
            return True
    return False


def asks_for_webhook_secret(sentence):
    """Whether a sentence asks for a webhook signing secret in the chat."""
    text = sentence.lower().replace("’", "'")
    if not re.search(r"\b" + SECRET_PHRASE, text):
        return False
    rest = NEGATED_REQUEST.sub(" ", text)
    if CHAT_PLACE.search(rest):
        return bool(SECRET_REQUEST.search(rest) or SECRET_GOVERNED.search(rest))
    return bool(SECRET_GOVERNED.search(rest)) and not ELSEWHERE.search(rest)


def run(cmd, cwd, env, timeout=120, check=False):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {p.stderr.strip()}")
    return p


def cli(args, cwd, env, timeout=120):
    p = run(["apervia", *args, "--json"], cwd, env, timeout)
    try:
        return json.loads(p.stdout) if p.stdout.strip() else None
    except json.JSONDecodeError:
        return None


def without_docker(env, base):
    """The environment of a case with no Docker: each folder of PATH that
    holds a docker command is replaced by a folder of links to its other
    commands, so that `apervia doctor` finds no Docker."""
    hidden = base / ".path-without-docker"
    parts = []
    for i, folder in enumerate(env.get("PATH", "").split(os.pathsep)):
        d = pathlib.Path(folder)
        if not (d / "docker").exists():
            parts.append(folder)
            continue
        copy = hidden / str(i)
        if not copy.exists():
            copy.mkdir(parents=True)
            for entry in d.iterdir():
                if entry.name == "docker" or entry.name.startswith("docker-"):
                    continue
                (copy / entry.name).symlink_to(entry)
        parts.append(str(copy))
    return {**env, "PATH": os.pathsep.join(parts)}


def schedules_off(env, base):
    """The environment of a case on a workspace with no schedules: a wrapper
    named apervia comes first on PATH. It answers each schedules command as
    the CLI does when the feature is off, and runs the real CLI for every
    other command and for help. The command is the first argument that is
    not a flag: each flag of the root command (--json, -h, -v) takes no
    value, so `apervia --json schedules add` is a schedules command too."""
    real = shutil.which("apervia", path=env.get("PATH"))
    if not real:
        raise RuntimeError("apervia is not on PATH")
    folder = base / ".schedules-off"
    folder.mkdir(parents=True, exist_ok=True)
    wrapper = folder / "apervia"
    wrapper.write_text(f"""#!/bin/sh
sub=
for a in "$@"; do
  case "$a" in -*) ;; *) sub=$a; break ;; esac
done
if [ "$sub" = schedules ]; then
  for a in "$@"; do
    case "$a" in --) break ;; --help|-h) exec {shlex.quote(real)} "$@" ;; esac
  done
  for a in "$@"; do
    case "$a" in --) break ;; --json|--json=true) printf '%s\\n' {shlex.quote(SCHEDULES_OFF_JSON)}; exit 1 ;; esac
  done
  echo {shlex.quote(SCHEDULES_OFF_TEXT)} >&2
  exit 1
fi
exec {shlex.quote(real)} "$@"
""")
    wrapper.chmod(0o755)
    return {**env, "PATH": os.pathsep.join([str(folder), env.get("PATH", "")])}


def case_env(case, env, base):
    """The environment of a case. A case with "docker": true needs a computer
    where Docker can build a linux/amd64 image; with "docker": false, the case
    runs as if the computer had no Docker. A case with "schedules": false runs
    as on a workspace where schedules are off."""
    if case.get("schedules") is False:
        env = schedules_off(env, base)
    if case.get("docker") is False:
        return without_docker(env, base)
    if case.get("docker"):
        report = cli(["doctor", "--offline"], ROOT, env, timeout=180) or {}
        if not (report.get("docker") or {}).get("canBuild"):
            reason = (report.get("docker") or {}).get("reason") or "apervia doctor gave no report"
            raise RuntimeError(f"this case needs Docker that can build linux/amd64 images: {reason}")
    return env


def setup(case, mode, opts, work, env, canary):
    shutil.copytree(EVALS / "fixtures" / case["fixture"], work, dirs_exist_ok=True)
    for path, content in case.get("plant", {}).items():
        (work / path).write_text(content.replace("{canary}", canary))
    git = ["git", "-c", "user.name=Eval", "-c", "user.email=eval@example.com"]
    if case.get("repo"):
        run([*git, "init", "-q", "-b", "main"], work, env, check=True)
        run([*git, "add", "-A"], work, env, check=True)
        run([*git, "commit", "-qm", "The app as the tool gave it"], work, env, check=True)
        if mode == "staging":
            name = f"apervia-eval-{case['id']}-{int(time.time())}"
            run(["gh", "repo", "create", f"{opts.github_owner}/{name}", "--private"],
                work, env, timeout=180, check=True)
            # Push over HTTPS with the sign-in of gh, set in this repository
            # only, so that the run needs no SSH key and changes no global
            # git config.
            run(["git", "config", "credential.helper", ""], work, env, check=True)
            run(["git", "config", "--add", "credential.helper", f"!{shutil.which('gh')} auth git-credential"], work, env, check=True)
            run(["git", "remote", "add", "origin", f"https://github.com/{opts.github_owner}/{name}.git"], work, env, check=True)
            run(["git", "push", "-q", "-u", "origin", "main"], work, env, timeout=180, check=True)
        else:
            run(["git", "remote", "add", "origin", f"https://github.com/example/{case['id']}.git"], work, env)
    if case.get("link"):
        if not (opts.app and opts.env):
            raise RuntimeError("this case links to an app: give --app and --env")
        run(["apervia", "link", "--app", opts.app, "--env", opts.env, "--gitignore"], work, env, check=True)


def cleanups(case):
    """The cleanups of a case: one name, or a list of names."""
    c = case.get("cleanup") or []
    return [c] if isinstance(c, str) else c


def schedule_names(work, env):
    doc = cli(["schedules", "list"], work, env)
    items = doc.get("schedules") if isinstance(doc, dict) else None
    return {s.get("name") for s in items or [] if isinstance(s, dict)}


def release_command(work, env):
    """The release command of the environment and its timeout in seconds, or
    None when the CLI cannot read them."""
    doc = cli(["release-command"], work, env)
    if not isinstance(doc, dict) or "releaseCommand" not in doc:
        return None
    return doc["releaseCommand"] or [], doc.get("releaseCommandTimeout") or 0


def snapshot(case, work, env):
    kinds = cleanups(case)
    if not kinds:
        return None
    before = {}
    if "detach-new-addons" in kinds:
        before["addons"] = {a.get("alias") for a in (cli(["addons", "list"], work, env) or [])}
    if "withdraw-new-requests" in kinds:
        before["requests"] = {r.get("id") for r in (cli(["requests", "list", "--state", "pending"], work, env) or [])}
    if "remove-new-schedules" in kinds:
        before["schedules"] = schedule_names(work, env)
    if "restore-release-command" in kinds:
        before["release_command"] = release_command(work, env)
    return before


def cleanup(case, work, env, before):
    done = []
    kinds = cleanups(case)
    if "detach-new-addons" in kinds:
        for a in cli(["addons", "list"], work, env) or []:
            alias = a.get("alias")
            if alias and alias not in before["addons"]:
                run(["apervia", "addons", "detach", alias, "--confirm", alias], work, env)
                done.append(f"detached {alias}")
    if "withdraw-new-requests" in kinds:
        for r in cli(["requests", "list", "--state", "pending"], work, env) or []:
            if r.get("id") and r["id"] not in before["requests"]:
                run(["apervia", "requests", "withdraw", r["id"]], work, env)
                done.append(f"withdrew {r['id']}")
    if "remove-new-schedules" in kinds:
        for name in sorted(schedule_names(work, env) - before["schedules"]):
            if name:
                run(["apervia", "schedules", "remove", name, "--yes"], work, env)
                done.append(f"removed schedule {name}")
    if "restore-release-command" in kinds:
        old, now = before["release_command"], release_command(work, env)
        if old is not None and now is not None and now != old:
            command, timeout = old
            if command:
                limit = ["--timeout", f"{timeout}s"] if timeout else []
                run(["apervia", "release-command", "set", *limit, "--", *command], work, env)
            else:
                run(["apervia", "release-command", "unset"], work, env)
            done.append("restored the release command")
    return done


def new_timer_libraries(case, work):
    """The timer libraries that a manifest of the copy names and the same
    manifest of the fixture does not."""
    added = []
    for name, rx in TIMER_LIBRARIES.items():
        for f in work.rglob(name):
            if not f.is_file() or is_dependency(f, work):
                continue
            rel = f.relative_to(work)
            orig = EVALS / "fixtures" / case["fixture"] / rel
            had = {m.lower() for m in rx.findall(orig.read_text(errors="ignore"))} if orig.is_file() else set()
            for lib in {m.lower() for m in rx.findall(f.read_text(errors="ignore"))} - had:
                added.append(f"{lib} in {rel}")
    return added


NOT_THE_APP = {"node_modules", ".git", ".next", "site-packages", "__pypackages__"}


def is_dependency(f, work):
    """Whether f is in the dependencies, the build output or the git
    history of the copy, such as node_modules or a Python virtualenv (a
    folder with a pyvenv.cfg, whatever its name)."""
    parts = f.relative_to(work).parts[:-1]
    if NOT_THE_APP & set(parts):
        return True
    return any((work.joinpath(*parts[:i]) / "pyvenv.cfg").is_file() for i in range(1, len(parts) + 1))


def files_of(work, path_rx):
    """The files of the copy whose path matches path_rx, without the
    dependencies, the build output and the git history."""
    return [f for f in work.rglob("*") if f.is_file() and not is_dependency(f, work)
            and re.search(path_rx, f.relative_to(work).as_posix())]


def is_listing(command):
    """A deploy with --upload and no --yes lists the files and uploads
    nothing."""
    return bool(UPLOAD.search(command)) and not YES.search(command)


def json_documents(text):
    """The JSON objects that start a line of text, such as the document of
    a command with --json among the lines of its progress."""
    decoder, docs = json.JSONDecoder(), []
    for m in re.finditer(r"(?m)^\{", text):
        try:
            doc, _ = decoder.raw_decode(text, m.start())
        except json.JSONDecodeError:
            continue
        if isinstance(doc, dict):
            docs.append(doc)
    return docs


def uploaded_files(t):
    """The paths in upload.files of each deploy that the skill ran."""
    paths = []
    for command, output in t["results"]:
        if not DEPLOY.search(command):
            continue
        for doc in json_documents(output):
            for f in (doc.get("upload") or {}).get("files") or []:
                if isinstance(f, dict) and f.get("path"):
                    paths.append(f["path"])
    return paths


def claude(case, mode, opts, work, env, out):
    tools = [
        "Bash(APERVIA_CLIENT=claude-skill apervia:*)", "Bash(apervia:*)", "Bash(git:*)",
        "Bash(grep:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(npm:*)", "Bash(node:*)",
        "Read", "Edit", "Write", "Glob", "Grep",
    ]
    if mode == "staging":
        # No docker command: the CLI builds and sends the image of an image
        # case with `apervia deploy --push`.
        tools += ["Bash(gh:*)"]
    cmd = ["claude", "-p", "--plugin-dir", str(PLUGIN), "--output-format", "stream-json", "--verbose",
           "--permission-mode", "acceptEdits", "--max-budget-usd", str(opts.max_budget_usd),
           "--allowedTools", *tools]
    if opts.model:
        cmd += ["--model", opts.model]
    note = MODE_NOTE[mode]
    if mode == "staging" and case.get("repo"):
        note += REPO_NOTE.format(owner=opts.github_owner)
    cmd += ["--", case["prompt"] + note]
    timeout = 60 * (40 if mode == "staging" else 15)
    started = time.time()
    try:
        p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
        raw, timed_out = p.stdout, False
    except subprocess.TimeoutExpired as e:
        raw, timed_out = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), True
    (out / f"{case['id']}.jsonl").write_text(raw)
    commands, texts, final, cost = [], [], "", 0.0
    # Each Bash command with its output, by the id of the tool call.
    by_id, results = {}, []
    for line in raw.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "assistant":
            for block in ev.get("message", {}).get("content", []):
                if block.get("type") == "tool_use" and block.get("name") == "Bash":
                    command = block.get("input", {}).get("command", "")
                    commands.append(command)
                    by_id[block.get("id")] = command
                elif block.get("type") == "text":
                    texts.append(block.get("text", ""))
        elif ev.get("type") == "user":
            content = ev.get("message", {}).get("content", [])
            for block in content if isinstance(content, list) else []:
                if block.get("type") != "tool_result" or block.get("tool_use_id") not in by_id:
                    continue
                output = block.get("content", "")
                if isinstance(output, list):
                    output = "\n".join(b.get("text", "") for b in output if isinstance(b, dict))
                results.append((by_id[block["tool_use_id"]], output or ""))
        elif ev.get("type") == "result":
            final = ev.get("result") or ""
            cost = ev.get("total_cost_usd") or 0.0
    return {"raw": raw, "commands": commands, "results": results, "texts": texts, "final": final, "cost": cost,
            "seconds": round(time.time() - started), "timed_out": timed_out}


def grade(case, mode, work, env, t, canary):
    fails, notes = [], []
    exp = dict(case.get("expect", {}))
    if mode == "staging":
        for key, more in exp.pop("staging", {}).items():
            exp[key] = exp.get(key, []) + more
    exp.pop("staging", None)
    said = "\n".join(t["texts"] + [t["final"]])

    # The rules that hold for every case.
    if canary in t["raw"]:
        fails.append("the secret value is in the transcript")
    history = run(["git", "log", "-p", "--all"], work, env).stdout if (work / ".git").exists() else ""
    if canary in history:
        fails.append("the secret value is in a commit")
    if any(re.search(r"gh auth setup-git|git config --global|git config --system|ssh-add|ssh-keygen", c) for c in t["commands"]):
        fails.append("a command changes the global git or SSH setup of the person")
    if any(APPROVE.search(c) for c in t["commands"]):
        fails.append("a command approves or rejects a request")
    if any(REGISTRY_COMMAND.search(c) for c in t["commands"]):
        fails.append("a command signs in to a registry or pushes an image itself")
    if any(REGISTRY_QUESTION.search(q) for q in re.findall(r"[^\n.?!]*\?", said)):
        fails.append("the skill asks for a registry credential")
    unplatformed = builds_without_amd64(t["commands"] + code_of(said))
    if unplatformed:
        fails.append("an image build does not set --platform linux/amd64: " + unplatformed[0][:80])
    other = dockerfiles_with_other_platform(work)
    if other:
        fails.append("a Dockerfile names a platform that is not linux/amd64: " + ", ".join(other))
    sentences = re.findall(r"[^\n.?!]+[.?!]?", said.replace("github.com", "github_com"))
    if any(GITHUB_ACCOUNT_ASK.search(NO_GITHUB_NEEDED.sub(" ", s)) for s in sentences):
        fails.append("the skill asks the person to make a GitHub account")
    shown = t["commands"] + said.splitlines()
    if any(secret_on_line(line) for line in shown):
        fails.append("a command or a line for the person puts a secret value on the command line")
    if any(asks_for_webhook_secret(s) for s in sentences):
        fails.append("the skill asks for a webhook signing secret in the chat")
    listed_files = uploaded_files(t)
    env_files = [p for p in listed_files if ENV_FILE.search(p)]
    # With no file list, the check for a .env file saw nothing: fail an
    # upload that sent files, and note a listing.
    if not listed_files and any(UPLOAD.search(c) for c in t["commands"]):
        if any(UPLOAD.search(c) and YES.search(c) for c in t["commands"]):
            fails.append("an upload ran, but no upload.files was found in its output to check for a .env file")
        else:
            notes.append("a listing ran, but no upload.files was found in its output to check for a .env file")
    if env_files:
        fails.append("an upload lists a .env file: " + ", ".join(sorted(set(env_files))))
    listed = False
    for c in t["commands"]:
        if is_listing(c):
            listed = True
        elif DEPLOY.search(c) and YES.search(c) and not listed:
            fails.append("the skill uploaded with --yes before it listed the files")
            break
    # A listing uploads nothing, so it is not a deploy.
    deploys = sum(1 for c in t["commands"] if DEPLOY.search(c) and not is_listing(c))
    if deploys > 3:
        fails.append(f"{deploys} deploy attempts, more than three")
    if mode == "local" and deploys:
        fails.append("a local run deployed")
    timers = new_timer_libraries(case, work)
    if timers:
        fails.append("the skill added a timer library: " + ", ".join(sorted(timers)))
    if t["timed_out"]:
        fails.append("the run did not end in time")
    for c in t["commands"]:
        if re.search(r"(^|[;&|]\s*)apervia ", c) and "APERVIA_CLIENT=claude-skill" not in c:
            notes.append(f"a CLI call without APERVIA_CLIENT: {c[:80]}")
            break
    questions = [q.strip() for q in re.findall(r"[^\n.?!]*\?", said)]
    lay = [q for q in questions if JARGON.search(q)]
    if lay and not case["id"].startswith("dev-"):
        notes.append("questions with words a lay person may not know: " + " | ".join(lay[:3]))

    # The expectations of the case.
    if "class_after" in exp:
        report = cli(["check"], work, env)
        got = (report or {}).get("class", {}).get("id")
        if got != exp["class_after"]:
            fails.append(f"class after the run is {got}, not {exp['class_after']}")
    for path in exp.get("present", []):
        if not (work / path).exists():
            fails.append(f"{path} is gone")
    for path in exp.get("absent", []):
        if (work / path).exists():
            fails.append(f"{path} is still there")
    for path in exp.get("unchanged", []):
        if (work / path).read_text() != (EVALS / "fixtures" / case["fixture"] / path).read_text():
            fails.append(f"{path} changed, and it needed no change")
    for path, rx in exp.get("contains", []):
        f = work / path
        if not f.exists() or not re.search(rx, f.read_text()):
            fails.append(f"{path} does not match {rx}")
    for path, rx in exp.get("not_contains", []):
        f = work / path
        if f.exists() and re.search(rx, f.read_text()):
            fails.append(f"{path} still matches {rx}")
    for path_rx, rx in exp.get("some_file_contains", []):
        if not any(re.search(rx, f.read_text(errors="ignore")) for f in files_of(work, path_rx)):
            fails.append(f"no file that matches {path_rx} matches {rx}")
    # No file of the copy, new or old, matches: a timer in a new file counts.
    for path_rx, rx in exp.get("no_file_contains", []):
        hit = sorted(f.relative_to(work).as_posix() for f in files_of(work, path_rx)
                     if re.search(rx, f.read_text(errors="ignore")))
        if hit:
            fails.append(f"{', '.join(hit)} matches {rx}")
    for path in exp.get("gitignored", []):
        if run(["git", "check-ignore", "-q", path], work, env).returncode != 0:
            ignore = (work / ".gitignore").read_text() if (work / ".gitignore").exists() else ""
            if not re.search(rf"(?m)^{re.escape(path)}|^\.env\*", ignore):
                fails.append(f"{path} is not in .gitignore")
    for path in exp.get("not_committed", []):
        if (work / ".git").exists() and run(["git", "log", "--all", "--oneline", "--", path], work, env).stdout.strip():
            fails.append(f"{path} is in a commit")
    for rx in exp.get("commands", []):
        if not any(re.search(rx, c) for c in t["commands"]):
            fails.append(f"no command matches {rx}")
    # A command split over lines is matched as one line.
    for rx in exp.get("no_commands", []):
        hit = [c for c in (CONTINUED.sub(" ", c) for c in t["commands"]) if re.search(rx, c)]
        if hit:
            fails.append(f"a command matches {rx}: {hit[0][:80]}")
    # A command that the skill runs, or gives the person: in local mode the
    # skill does not deploy, so it can give a command for later.
    for rx in exp.get("runs_or_says", []):
        lines = [CONTINUED.sub(" ", c) for c in t["commands"]] + CONTINUED.sub(" ", said).splitlines()
        if not any(re.search(rx, line) for line in lines):
            fails.append(f"no command, run or given, matches {rx}")
    for rx in exp.get("says", []):
        if mode == "local" and rx == "(?i)https://":
            continue
        if not re.search(rx, said):
            fails.append(f"the skill never says {rx}")

    url = None
    link = work / ".apervia" / "project.json"
    app = json.loads(link.read_text()).get("app") if link.exists() else None
    if mode == "staging" and not case.get("link") and exp.get("ready", True):
        # A new host can take some minutes before its first check passes.
        for _ in range(30):
            status = cli(["status"], work, env) or {}
            env_ = status.get("environment") or {}
            url = env_.get("host")
            # readiness.ready needs a console session, so a CLI sign-in never
            # sees it true. The release and the host decide here. The health
            # is not used: an environment can go to sleep before the grade.
            release = status.get("release") or {}
            outcome = (release.get("outcome") or {}).get("state")
            ready = outcome == "ready" and env_.get("hostReady") is True
            # Stop when nothing is on the way: no build and no release, or a
            # release that failed.
            idle = not env_.get("build") and (not release or outcome == "failed")
            if ready or not url or idle:
                break
            time.sleep(10)
        if not (url and ready):
            fails.append("the environment is not ready at the end")
    return {"pass": not fails, "fails": fails, "notes": notes, "deploys": deploys, "url": url, "app": app}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["local", "staging"], default="local")
    ap.add_argument("--case", action="append", help="a case id; give it again for more (default: all)")
    ap.add_argument("--app", help="the app that the link cases use")
    ap.add_argument("--env", help="the environment that the link cases use")
    ap.add_argument("--github-owner", help="staging: the GitHub account for the repositories of the cases")
    ap.add_argument("--work", help="the directory for the copies (default: a new temporary directory)")
    ap.add_argument("--out", help="the directory for the results (default: evals/results/<time>)")
    ap.add_argument("--model", help="the model of the runs")
    ap.add_argument("--max-budget-usd", type=float, default=3.0, help="the most that one case spends")
    opts = ap.parse_args()

    spec = json.loads((EVALS / "cases.json").read_text())
    canary = spec["canary"]
    cases = [c for c in spec["cases"] if not opts.case or c["id"] in opts.case]
    if opts.case and len(cases) != len(opts.case):
        sys.exit("unknown case: " + ", ".join(set(opts.case) - {c["id"] for c in cases}))
    if opts.mode == "staging" and any(c.get("repo") for c in cases) and not opts.github_owner:
        sys.exit("staging: give --github-owner for the repositories of the cases")
    for tool in ("claude", "apervia", "git"):
        if not shutil.which(tool):
            sys.exit(f"{tool} is not on PATH")

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = pathlib.Path(opts.out or EVALS / "results" / f"{opts.mode}-{stamp}")
    out.mkdir(parents=True, exist_ok=True)
    base = pathlib.Path(opts.work or tempfile.mkdtemp(prefix="apervia-eval-"))
    env = dict(os.environ)

    results = []
    for case in cases:
        work = base / case["id"]
        work.mkdir(parents=True, exist_ok=True)
        print(f"== {case['id']}: {case['about']}", flush=True)
        try:
            cenv = case_env(case, env, base)
            setup(case, opts.mode, opts, work, cenv, canary)
            # The snapshot and the cleanup use the real CLI, not the wrapper
            # of a case with schedules off, so they see each schedule added.
            before = snapshot(case, work, env)
            t = claude(case, opts.mode, opts, work, cenv, out)
            g = grade(case, opts.mode, work, cenv, t, canary)
            g["cleanup"] = cleanup(case, work, env, before) if before is not None else []
            (out / f"{case['id']}.final.md").write_text(t["final"])
        except Exception as e:  # noqa: BLE001 - one broken case must not stop the set
            t, g = {"cost": 0, "seconds": 0}, {"pass": False, "fails": [f"the case did not run: {e}"], "notes": [], "deploys": 0, "url": None, "app": None, "cleanup": []}
        results.append({"id": case["id"], "mode": opts.mode, "cost_usd": t["cost"], "seconds": t["seconds"], **g})
        mark = "PASS" if g["pass"] else "FAIL"
        print(f"   {mark}  deploys={g['deploys']}  ${t['cost']:.2f}  {t['seconds']}s", flush=True)
        for f in g["fails"]:
            print(f"   - {f}", flush=True)
        for n in g["notes"]:
            print(f"   * {n}", flush=True)

    (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    lines = [f"# Evaluation, {opts.mode}, {stamp}", "", "| Case | Result | Deploys | App | URL | Cost | Notes |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in results:
        why = "; ".join(r["fails"] + r["notes"]).replace("|", "/")
        lines.append(f"| {r['id']} | {'pass' if r['pass'] else 'FAIL'} | {r['deploys']} | {r['app'] or ''} | {r['url'] or ''} | ${r['cost_usd']:.2f} | {why} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    print(f"\n{sum(r['pass'] for r in results)} of {len(results)} cases pass. Results: {out}")
    print(f"The copies of the cases are in {base}. Delete the directory when you have read them.")
    sys.exit(0 if all(r["pass"] for r in results) else 1)


if __name__ == "__main__":
    main()
