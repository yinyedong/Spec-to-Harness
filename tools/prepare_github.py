"""Prepare the repository for its first push to GitHub.

Does the local half of the upload: replaces the placeholders, sets the commit
identity, renames the branch to `main`, and adds the remote. The GitHub-side
steps (creating the private repository, authenticating, pushing) are left to the
user, because they need a browser and a credential this script must not touch.
"""

from __future__ import annotations

import io
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
USER = "yinyedong"
NAME = "spec-to-harness"
URL = "https://github.com/%s/%s" % (USER, NAME)
GIT_ID = ("Xiangyu Bai", "25331055@bjtu.edu.cn")


def sh(*args, check: bool = True):
    r = subprocess.run(list(args), cwd=str(REPO), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        print("  !! %s -> %s" % (" ".join(args), (r.stderr or "").strip()[:300]))
    return r


print("=== 1. 替换占位符 ===")

# -- CITATION.cff ----------------------------------------------------------
p = REPO / "CITATION.cff"
s = io.open(p, encoding="utf-8").read()
s = s.replace('repository-code: "https://github.com/PLACEHOLDER/spec-to-harness"',
              'repository-code: "%s"' % URL)
# The paper is not on arXiv yet; a placeholder URL is worse than no URL.
before = s
s = re.sub(r'(?m)^\s*url:\s*"https://arxiv\.org/abs/PLACEHOLDER"\n', "", s)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("  CITATION.cff  repository-code -> %s" % URL)
print("  CITATION.cff  arXiv url 行 %s" % ("已删除" if s != before else "未找到"))

# -- pyproject.toml --------------------------------------------------------
p = REPO / "pyproject.toml"
s = io.open(p, encoding="utf-8").read()
s = s.replace('Paper = "https://arxiv.org/abs/PLACEHOLDER"\n', "")
s = s.replace('Source = "https://github.com/PLACEHOLDER/spec-to-harness"',
              'Source = "%s"' % URL)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("  pyproject.toml  Paper 行已删除, Source -> %s" % URL)

left = []
for f in ("CITATION.cff", "pyproject.toml", "README.md", "install.ps1"):
    t = io.open(REPO / f, encoding="utf-8").read()
    if "PLACEHOLDER" in t:
        left.append(f)
print("  残留 PLACEHOLDER:", left or "无 ✓")

# Sanity: CITATION.cff must still be valid YAML.
try:
    import yaml  # noqa
    d = yaml.safe_load(io.open(REPO / "CITATION.cff", encoding="utf-8").read())
    print("  CITATION.cff YAML 有效, 顶层键:", len(d))
except ImportError:
    print("  (PyYAML 未装，跳过 YAML 校验)")
except Exception as exc:
    print("  !! CITATION.cff YAML 无效:", str(exc)[:200])

print()
print("=== 2. git 配置 ===")
sh("git", "config", "--global", "user.name", GIT_ID[0])
sh("git", "config", "--global", "user.email", GIT_ID[1])
print("  user.name  =", sh("git", "config", "--get", "user.name").stdout.strip())
print("  user.email =", sh("git", "config", "--get", "user.email").stdout.strip())

print()
print("=== 3. 提交占位符修改 ===")
sh("git", "add", "-A")
r = sh("git", "commit", "-q", "-m",
       "Point the repository URLs at the real location\n\n"
       "Replaces the placeholders in CITATION.cff and pyproject.toml with the\n"
       "repository URL, and drops the arXiv URL rather than shipping a link that\n"
       "does not resolve yet.")
print("  commit:", "ok" if r.returncode == 0 else "无需提交")

print()
print("=== 4. 分支改名为 main ===")
cur = sh("git", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
if cur != "main":
    sh("git", "branch", "-M", "main")
print("  当前分支:", sh("git", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip())

print()
print("=== 5. 关联远端 ===")
have = sh("git", "remote").stdout.split()
if "origin" in have:
    sh("git", "remote", "set-url", "origin", URL + ".git")
    print("  origin 已存在，URL 已更新")
else:
    sh("git", "remote", "add", "origin", URL + ".git")
    print("  origin 已添加")
print("  " + sh("git", "remote", "-v").stdout.strip().replace("\n", "\n  "))

print()
print("=== 6. 最终状态 ===")
print("  分支      :", sh("git", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip())
print("  提交数    :", sh("git", "rev-list", "--count", "HEAD").stdout.strip())
print("  跟踪文件  :", len(sh("git", "ls-files").stdout.split()))
print("  未提交    :", len(sh("git", "status", "--short").stdout.split()) or 0)
print()
print("本地准备完成。下一步在 GitHub 网页上建私有仓库，然后：")
print("  git push -u origin main")
