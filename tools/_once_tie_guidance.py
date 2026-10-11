"""One-off: strengthen the tie guidance in SKILL.md and commit."""
import io
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "skill" / "specharness" / "SKILL.md"
INSTALLED = Path(os.environ.get("USERPROFILE", "")) / ".dsh" / "skills" / "specharness" / "SKILL.md"

old = """* any tie. A tie means their example did not separate the candidates, so ask for
  one or two more rather than presenting the pick as meaningful."""

new = """* **the tie count, whenever there is one, and never as a passing remark.** The
  command prints how many candidates scored identically. If it is a large
  fraction (say 9 of 12), the selection was arbitrary among them, and any rule
  your examples never exercise is unverified for the candidate that was chosen.
  Say that plainly, then name the rule you suspect is untested -- a tie in a
  sort, a category that must be excluded, a format variant -- and offer a
  concrete example that would exercise it. Do not present a tied pick as a
  meaningful choice."""

s = SKILL.read_text(encoding="utf-8")
if old not in s:
    print("!! tie guidance not found; SKILL.md unchanged")
else:
    SKILL.write_text(s.replace(old, new), encoding="utf-8", newline="\n")
    print("SKILL.md tie guidance strengthened")

if INSTALLED.parent.is_dir():
    INSTALLED.write_text(SKILL.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    print("installed skill synced ->", INSTALLED)


def run(*args):
    return subprocess.run(list(args), cwd=str(REPO), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


print()
print(run(sys.executable, "-m", "pytest", "tests/", "-q").stdout.strip().splitlines()[-1])

msg = """Report tie counts, because a tied pick is not a choice

The synthesis output said only that a tie existed. The real signal is how many
candidates the examples failed to separate: 9 of 12 scoring 1.0 means the pick
was arbitrary in candidate order, and any rule the examples never exercise is
unverified for whichever candidate came out.

- synth.py reports the count in both the progress output and bundle.notes, and
  says what to do about it
- SKILL.md requires the agent to surface the count and name the rule it suspects
  is untested, rather than mentioning a tie in passing
"""
cm = REPO / ".cm.txt"
cm.write_text(msg, encoding="utf-8", newline="\n")
print(run("git", "add", "-A").returncode,
      run("git", "-c", "user.name=Xiangyu Bai", "-c", "user.email=25331055@bjtu.edu.cn",
          "commit", "-q", "-F", str(cm)).returncode)
run("git", "rm", "-q", "--cached", ".cm.txt")
cm.unlink(missing_ok=True)
(REPO / ".gitignore").write_text(
    (REPO / ".gitignore").read_text(encoding="utf-8").rstrip() + "\n.cm.txt\n",
    encoding="utf-8", newline="\n")
run("git", "add", "-A")
run("git", "-c", "user.name=Xiangyu Bai", "-c", "user.email=25331055@bjtu.edu.cn",
    "commit", "-q", "-m", "Untrack commit-message scratch file")
print(run("git", "status", "--short").stdout.strip() or "working tree clean")
