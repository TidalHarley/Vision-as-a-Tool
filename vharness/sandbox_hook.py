# -*- coding: utf-8 -*-
"""PreToolUse sandbox hook for the image2html harness.

Claude Code invokes this before every Bash / Write / Edit / MultiEdit tool call, passing
the tool JSON on stdin. We CONFINE the agent to its own case workspace: any path that
escapes the workspace (a sibling case, the DB backup, another port's folder, a system
dir, or `..`) is BLOCKED with exit code 2 (a hard deny — the reason on stderr is fed back
to the model). Paths INSIDE the workspace — relative OR absolute — are allowed, so the
agent's normal `code.html` / `assets/…` access is untouched.

The workspace root = the tool call's `cwd` (Claude runs Bash with cwd = the case dir),
falling back to $WORKSPACE.
"""
import sys, os, re, json


def _norm(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def _to_native(p: str) -> str:
    """Translate a git-bash style absolute path (/c/Users/…) to native (C:\\Users\\…)."""
    m = re.match(r"^/([A-Za-z])/(.*)$", p)
    if m:
        return f"{m.group(1)}:/{m.group(2)}"
    return p


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0                                   # can't parse → don't break the run
    tool = data.get("tool_name", "")
    inp = data.get("tool_input", {}) or {}
    ws = data.get("cwd") or os.environ.get("WORKSPACE") or ""
    if not ws:
        return 0                                   # unknown workspace → fail open
    ws_norm = _norm(ws)

    def under_ws(path: str) -> bool:
        try:
            p = _to_native(path.strip().strip('"').strip("'"))
            if not os.path.isabs(p):
                p = os.path.join(ws, p)          # resolve relative to the WORKSPACE, not hook cwd
            ap = _norm(p)
        except Exception:
            return False
        return ap == ws_norm or ap.startswith(ws_norm + os.sep)

    def deny(msg: str) -> int:
        sys.stderr.write("SANDBOX BLOCKED: " + msg +
                         " Your cwd IS your case workspace — use RELATIVE paths only "
                         "(code.html, render.py, assets/…), never '..' or paths outside it.")
        return 2

    def content_escape(text: str):
        """A deny-reason if file CONTENT references a path OUTSIDE the workspace. A render /
        assemble script whose BODY opens '../case2/code.html' (or an absolute sibling path) would
        read another case's ANSWER while the shell command ('python x.py') itself looks clean —
        the command scan alone can't see that. CONSERVATIVE: only clear filesystem-escape tokens,
        and NOT a bare root, so a `file://<this-workspace>/code.html` in render.py (under ws) stays
        allowed. Not adversary-proof (a determined script could build a path from pieces), but it
        stops the realistic naive cross-case read."""
        if not text:
            return None
        if re.search(r"(^|[\s\"'=(:/\\])\.\.(/|\\|$)", text):
            return "'..' (parent directory) in file content is not allowed."
        if re.search(r"(^|[\s\"'=(:/\\])~(/|\\|$)", text):
            return "'~' (home directory) in file content is not allowed."
        if re.search(r"\$\{?(HOME|USERPROFILE|HOMEPATH|HOMEDRIVE)\}?"
                     r"|%(USERPROFILE|HOMEPATH|HOMEDRIVE)%", text, re.IGNORECASE):
            return "a home-directory environment variable in file content is not allowed."
        for m in re.finditer(r"(?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'|;&>)]*"  # C:\… / C:/… (NOT the 'e:' in file:)
                             r"|/[A-Za-z]/[^\s\"'|;&>)]*", text):            # /c/Users/…
            tok = m.group(0)
            if not under_ws(tok):
                return f"file content references a path outside the workspace: {tok}."
        return None

    # ── GATE-TRUTH LOCK ── grounding_text.json / grounding_assets.json are the harness's
    # whole-image grounding (grep-all), which the gate uses as its INDEPENDENT truth. The agent
    # may READ them but must never WRITE/overwrite them (else it could plant a truth that matches
    # its own bad render). Block agent writes to those files via Write/Edit OR a Bash redirect.
    LOCKED = ("grounding_text.json", "grounding_assets.json", "grounding_tree.json")

    # ── GROUND-TRUTH VAULT ── absolute deny-list: the reference factory / material scripts and
    # the reference meshes. Even if some path trick slips past the workspace check, no tool call
    # may touch these. (Belt-and-braces on top of the workspace confinement below.)
    GT_MARKERS = ("3dcodedata", "devset_3d_demo", "matscripts", "_gt_vault",
                  "image23dcoding/reference", "image23d-new")

    def gt_hit(text: str):
        t = (text or "").replace("\\", "/").lower()
        for mk in GT_MARKERS:
            if mk in t:
                return mk
        return None

    _all_text = " ".join(str(v) for v in inp.values() if isinstance(v, (str, int, float)))
    _hit = gt_hit(_all_text)
    if _hit:
        return deny(f"'{_hit}' is the ground-truth vault (reference scripts/meshes) — "
                    "reading or referencing it is forbidden. Build the object yourself from "
                    "the 4 target_*.png views in your workspace.")

    # ── READ-side confinement ── Read/Glob/Grep can exfiltrate the ground-truth factory script
    # just as effectively as `cat`. Confine them to the workspace too.
    if tool in ("Read", "NotebookRead"):
        fp = inp.get("file_path", "") or inp.get("notebook_path", "")
        if fp and not under_ws(fp):
            return deny(f"reading outside the workspace is not allowed: {fp}.")
        return 0

    if tool in ("Glob", "Grep"):
        pth = inp.get("path", "") or ""
        if pth and not under_ws(pth):
            return deny(f"searching outside the workspace is not allowed: {pth}.")
        pat = str(inp.get("pattern", "") or "")
        if re.search(r"(^|[\s\"'=(:])\.\.(/|\\|$)", pat) or pat.strip().startswith(("/", "~")):
            return deny("a search pattern that escapes the workspace is not allowed.")
        return 0

    if tool in ("Write", "Edit", "MultiEdit"):
        fp = inp.get("file_path", "")
        if fp and any(os.path.basename(fp.strip().strip('"').strip("'")) == n for n in LOCKED):
            return deny(f"{os.path.basename(fp)} is the gate's grounding truth — it is READ-ONLY.")
        if fp and not under_ws(fp):
            return deny(f"writing outside the workspace is not allowed: {fp}.")
        # scan the CONTENT being written for out-of-workspace path references (jailbreak via a
        # script that reads a sibling case's answer). Covers Write.content / Edit.new_string /
        # MultiEdit.edits[].new_string.
        parts = [inp.get("content", ""), inp.get("new_string", "")]
        for e in inp.get("edits", []) or []:
            if isinstance(e, dict):
                parts.append(e.get("new_string", ""))
        for text in parts:
            reason = content_escape(text or "")
            if reason:
                return deny(reason)
        return 0

    if tool == "Bash":
        cmd = inp.get("command", "") or ""
        # gate-truth lock: block a Bash write (redirect / cp / mv / tee) to the grounding files.
        if re.search(r"(>>?|(?:^|[\s;&|])(?:cp|mv|tee)\s)[^|;&]*grounding_(?:text|assets|tree)\.json", cmd):
            return deny("grounding_text/assets/tree.json is the gate's truth — READ-ONLY.")
        # 1) any parent-directory escape
        if re.search(r"(^|[\s\"'=(:])\.\.(/|\\|$)", cmd):
            return deny("'..' (parent directory) is not allowed.")
        # 1b) HOME shortcuts — `~`, `$HOME`, `$USERPROFILE`, `%USERPROFILE%`, `%HOMEPATH%`.
        #     These expand OUTSIDE the workspace, so a `cat ~/.claude/...` / `ls $HOME` would
        #     let the agent read other cases or the DB to plagiarise an HTML. Hard-deny them.
        if re.search(r"(^|[\s\"'=(:])~(/|\\|$)", cmd):
            return deny("'~' (home directory) is not allowed.")
        if re.search(r"\$\{?(HOME|USERPROFILE|HOMEPATH|HOMEDRIVE)\}?"
                     r"|%(USERPROFILE|HOMEPATH|HOMEDRIVE)%", cmd, re.IGNORECASE):
            return deny("a home-directory environment variable is not allowed.")
        # 1c) filesystem-ROOT traversal — `find /`, `ls /`, `grep -r /`, `cp /x .` etc. The
        #     absolute-path rule below misses a BARE root arg (`/` followed by space/end), so
        #     a whole-disk scan for a stray .html could slip through. Deny a lone-root argument.
        #     NOTE: a BARE "/" also appears in ordinary Python arithmetic ("w = im.width / 2",
        #     "sum(v)/len(v)") that the agent passes to `python3 -c`. Matching any lone slash
        #     denied ~10 legitimate crop/measure scripts per batch, so the root check now only
        #     fires when the slash is an ARGUMENT of a filesystem command sitting in COMMAND
        #     POSITION (start of line, or after ; && || |) and not being assigned to.
        if re.search(r"(?:^|[;&|]\s*|\n\s*)(?:sudo\s+|time\s+|xargs\s+)*"
                     r"(?:ls|dir|find|grep|egrep|fgrep|rg|ag|cat|head|tail|cp|mv|rsync|scp|"
                     r"tar|zip|du|df|tree|stat|file|wc|chmod|chown|ln|rm)"
                     r"\b(?!\s*[=.(\[])[^;&|\n]*?(?<![\w)\]}])/(?=[\s'\"]|$)", cmd):
            return deny("scanning the filesystem root '/' is not allowed.")
        # 2) any absolute path token that is NOT under the workspace
        #    (windows drive C:\…, git-bash /c/…, or a rooted /usr //server path)
        for m in re.finditer(r"(?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'|;&>)]*"  # C:\... or C:/... (not 'e:' in file:)
                             r"|/[A-Za-z]/[^\s\"'|;&>)]*"             # /c/Users/...
                             # the lookbehind also excludes ) ] } so that Python DIVISION
                             # ("sum(v)/len(v)", "(a+b)/2") and f-string interpolation
                             # ("f'{d}/{name}.png'") are not mistaken for absolute paths —
                             # they were the single biggest source of false denials.
                             # second lookbehind: INTEGER DIVISION ("w//2", "(a+b)//2") — the
                             # 2nd slash is preceded by an operand + "/", which no real path is.
                             # A bare "//etc/passwd" (space before) still matches and is denied.
                             r"|(?<![\w.)\]}])(?<![\w)\]}]/)/[A-Za-z0-9_.][^\s\"'|;&>)]*",  # /usr /etc ...
                             cmd):
            tok = m.group(0)
            # skip obvious non-filesystem uses: URLs, and the standard I/O sinks (`2>/dev/null`,
            # `>/dev/null` etc. are harmless redirects, NOT a read of another case's answer).
            if tok.startswith(("http:", "https:", "/dev/null", "/dev/stdout", "/dev/stderr")):
                continue
            if not under_ws(tok):
                return deny(f"path outside the workspace is not allowed: {tok}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
