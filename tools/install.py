"""Install (or update) Whatnot Analytics on this PC, for the current Windows user only (no administrator).

    python tools\\install.py              copy the app, make the shortcuts, register the daily task
    python tools\\install.py --dry-run    only say what would be done; changes nothing
    python tools\\install.py --check      say what is installed and whether it matches this folder
    python tools\\install.py --uninstall  remove the task, the shortcuts and the installed copy (never the data)

Options: --no-task (leave the scheduled task alone), --no-shortcuts, --dest DIR (another install folder).

What it does:
  1. copies wna\\, web\\, launch.pyw and tools\\phone_firewall.py to %LOCALAPPDATA%\\Programs\\WhatnotAnalytics
     (the project folder is writable by every account on the PC, so the scheduled code runs from a normal
     per-user install; run this again after every change) and draws the icons there
  2. makes the shortcuts: Desktop "Whatnot Analytics"; Start menu > Whatnot Analytics > "Whatnot Analytics" and
     "Stop Whatnot Analytics" (both run pythonw launch.pyw from the installed copy)
  3. registers the Windows scheduled task "Whatnot Analytics": every day at 15:30 local time, also when the time
     was missed (PC asleep or off), runs `pythonw -m wna.run --backfill --quiet` from the installed copy, only
     while you are signed in, never two at once, stopped after 2 hours if it hangs

The data (database, downloads, Whatnot token, phone PIN) lives in %LOCALAPPDATA%\\WhatnotAnalytics\\data and is
never touched here: an uninstall keeps it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
NAME = "Whatnot Analytics"
TASK_NAME = "Whatnot Analytics"
TASK_TIME = "15:30"
TASK_ARGS = "-m wna.run --backfill --quiet"
MARKER = ".whatnot_analytics_install.json"
DIRS = ("wna", "web")                                  # copied whole (minus __pycache__)
FILES = ("launch.pyw", "tools/phone_firewall.py", "README.md")
SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")
LIVE_PORT = 5590


def default_dest() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Programs" / "WhatnotAnalytics"


def data_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "WhatnotAnalytics" / "data"


def system32(program: str) -> str:
    """Full path of a Windows tool, so a same-named file in the current folder is never run instead."""
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", program)


def powershell() -> str:
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                        "powershell.exe")


def pythonw() -> Path:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, check=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **kw)


# ---------------------------------------------------------------------------------------------
# the files
# ---------------------------------------------------------------------------------------------
def source_files(root: Path = ROOT) -> list[str]:
    """Relative paths (forward slashes) of every file the install copies."""
    out = []
    for d in DIRS:
        for p in sorted((root / d).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo"):
                out.append(p.relative_to(root).as_posix())
    for f in FILES:
        if (root / f).is_file():
            out.append(f)
    return out


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def copy_code(dest: Path, root: Path = ROOT) -> int:
    """Copy the code into dest (folders replaced whole, so deleted files go too). Returns files copied."""
    if dest.exists() and any(dest.iterdir()) and not (dest / MARKER).exists():
        raise SystemExit("%s exists but was not made by this installer: not touching it." % dest)
    dest.mkdir(parents=True, exist_ok=True)
    for d in DIRS:
        target = dest / d
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(root / d, target, ignore=SKIP)
    files = source_files(root)
    for rel in [f for f in files if f.split("/")[0] not in DIRS]:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, dest / rel)
    (dest / MARKER).write_text(json.dumps({
        "installed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "from": str(root), "files": {f: _sha(root / f) for f in files}}, indent=1), encoding="utf-8")
    return len(files)


def draw_icons(dest: Path):
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import make_icon
        return make_icon.make_icons(dest)
    finally:
        sys.path.pop(0)


def compare(dest: Path, root: Path = ROOT) -> dict:
    """Which files differ between this folder and the installed copy (the icons drawn at install don't count)."""
    if not (dest / MARKER).exists():
        return {"installed": False}
    info = json.loads((dest / MARKER).read_text(encoding="utf-8"))
    changed, missing = [], []
    for f in source_files(root):
        p = dest / f
        if not p.exists():
            missing.append(f)
        elif not f.endswith(".ico") and _sha(p) != _sha(root / f):
            changed.append(f)
    extra = [f for f in info.get("files", {}) if not (root / f).exists()]
    return {"installed": True, "installed_at": info.get("installed_at"), "changed": changed, "missing": missing,
            "removed_here": extra}


# ---------------------------------------------------------------------------------------------
# the scheduled task
# ---------------------------------------------------------------------------------------------
def current_user() -> str:
    dom, user = os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "")
    return "%s\\%s" % (dom, user) if dom else user


def task_xml(python: Path, dest: Path, user: str, today: str | None = None) -> str:
    """Task Scheduler XML: daily at 15:30 local time (a StartBoundary without a UTC offset, so it stays at 15:30
    when the clocks change), run as soon as possible when missed (StartWhenAvailable), signed-in user only,
    least privilege, one at a time, low priority."""
    today = today or datetime.now().strftime("%Y-%m-%d")
    return """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Whatnot Analytics: once a day, collects your Whatnot show numbers and orders, card prices and the calendar. Installed by tools\\install.py.</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>%sT%s:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>%s</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>%s</Command>
      <Arguments>%s</Arguments>
      <WorkingDirectory>%s</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
""" % (today, TASK_TIME, escape(user), escape(str(python)), escape(TASK_ARGS), escape(str(dest)))


def register_task(dest: Path) -> tuple[bool, str]:
    xml = task_xml(pythonw(), dest, current_user())
    fd, tmp = tempfile.mkstemp(suffix=".xml", prefix="wna_task_")
    os.close(fd)
    try:
        Path(tmp).write_text(xml, encoding="utf-16")
        r = _run([system32("schtasks.exe"), "/Create", "/TN", TASK_NAME, "/XML", tmp, "/F"])
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def task_status() -> dict:
    r = _run([system32("schtasks.exe"), "/Query", "/TN", TASK_NAME, "/FO", "LIST", "/V"])
    if r.returncode != 0:
        return {"installed": False}
    info = {"installed": True}
    for line in r.stdout.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            k = k.strip()
            if k in ("Status", "Next Run Time", "Last Run Time", "Last Result", "Task To Run", "Start In"):
                info[k] = v.strip()
    return info


def delete_task() -> tuple[bool, str]:
    r = _run([system32("schtasks.exe"), "/Delete", "/TN", TASK_NAME, "/F"])
    return r.returncode == 0, (r.stdout + r.stderr).strip()


# ---------------------------------------------------------------------------------------------
# shortcuts (Windows Script Host through PowerShell)
# ---------------------------------------------------------------------------------------------
def _q(s) -> str:
    return str(s).replace("'", "''")


def desktop_dir() -> Path | None:
    r = _run([powershell(), "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"])
    return Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def menu_dir() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / NAME


def shortcut_plan(dest: Path, desktop: Path | None) -> list[dict]:
    launch = '"%s"' % (dest / "launch.pyw")
    icon, icon_stop = dest / "web" / "wna.ico", dest / "web" / "wna-stop.ico"
    plan = [
        {"lnk": menu_dir() / (NAME + ".lnk"), "args": launch, "icon": icon, "desc": "Open Whatnot Analytics"},
        {"lnk": menu_dir() / ("Stop " + NAME + ".lnk"), "args": launch + " --stop", "icon": icon_stop,
         "desc": "Stop Whatnot Analytics (the page and the phone page)"},
    ]
    if desktop:
        plan.append({"lnk": desktop / (NAME + ".lnk"), "args": launch, "icon": icon, "desc": "Open Whatnot Analytics"})
    return plan


def make_shortcuts(dest: Path) -> tuple[bool, str]:
    menu_dir().mkdir(parents=True, exist_ok=True)
    problems = []
    for sc in shortcut_plan(dest, desktop_dir()):
        ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}'); $s.TargetPath = '{exe}'; "
              "$s.Arguments = '{args}'; $s.WorkingDirectory = '{wd}'; $s.IconLocation = '{ico},0'; "
              "$s.Description = '{desc}'; $s.WindowStyle = 7; $s.Save()").format(
            lnk=_q(sc["lnk"]), exe=_q(pythonw()), args=_q(sc["args"]), wd=_q(dest), ico=_q(sc["icon"]), desc=_q(sc["desc"]))
        r = _run([powershell(), "-NoProfile", "-Command", ps])
        if r.returncode != 0:
            problems.append("%s: %s" % (sc["lnk"].name, (r.stdout + r.stderr).strip()[:200]))
    return not problems, "; ".join(problems)


def remove_shortcuts() -> tuple[bool, str]:
    shutil.rmtree(menu_dir(), ignore_errors=True)
    desk = desktop_dir()
    if desk and (desk / (NAME + ".lnk")).exists():
        (desk / (NAME + ".lnk")).unlink()
    return True, ""


def shortcuts_present() -> dict:
    desk = desktop_dir()
    return {"start_menu": menu_dir().exists() and any(menu_dir().glob("*.lnk")),
            "desktop": bool(desk and (desk / (NAME + ".lnk")).exists())}


def app_running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", LIVE_PORT), timeout=0.5):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------------------------------------
def check(dest: Path) -> int:
    c = compare(dest)
    if not c["installed"]:
        print("Not installed in %s." % dest)
    else:
        print("Installed in %s (%s)." % (dest, c["installed_at"]))
        diff = c["changed"] + c["missing"] + c["removed_here"]
        if diff:
            print("  %d files differ from this folder: run `python tools\\install.py` to update. %s" % (
                len(diff), ", ".join(diff[:8]) + (" ..." if len(diff) > 8 else "")))
        else:
            print("  The installed copy matches this folder.")
    t = task_status()
    if t["installed"]:
        print('Scheduled task "%s": %s, next run %s, last run %s (result %s).' % (
            TASK_NAME, t.get("Status", "?"), t.get("Next Run Time", "?"), t.get("Last Run Time", "?"),
            t.get("Last Result", "?")))
        print("  runs: %s  (in %s)" % (t.get("Task To Run", "?"), t.get("Start In", "?")))
    else:
        print('Scheduled task "%s": not registered.' % TASK_NAME)
    s = shortcuts_present()
    print("Shortcuts: Desktop %s, Start menu %s." % ("yes" if s["desktop"] else "no", "yes" if s["start_menu"] else "no"))
    print("The app on this PC (port %d): %s." % (LIVE_PORT, "running" if app_running() else "not running"))
    print("Data folder (never touched by the installer): %s" % data_folder())
    return 0 if c["installed"] else 1


def dry_run(dest: Path, task=True, shortcuts=True, removing=False) -> int:
    """Say what would happen. Changes nothing: no copy, no task, no shortcut."""
    print("DRY RUN: nothing is changed.")
    if removing:
        if task:
            print('Would remove the scheduled task "%s" (if it is there).' % TASK_NAME)
        if shortcuts:
            print("Would remove the Start menu folder %s and the Desktop shortcut \"%s\"." % (menu_dir(), NAME))
        if (dest / MARKER).exists():
            print("Would delete the installed copy %s." % dest)
        elif dest.exists():
            print("%s was not made by this installer: it would be left alone." % dest)
        else:
            print("There is no installed copy in %s." % dest)
        print("Would keep your data in %s." % data_folder())
        return 0
    files = source_files()
    if dest.exists() and any(dest.iterdir()) and not (dest / MARKER).exists():
        print("STOP: %s exists but was not made by this installer, so a real install would refuse." % dest)
        return 1
    print("Would copy %d files to %s:" % (len(files), dest))
    tops = {}
    for f in files:
        tops[f.split("/")[0]] = tops.get(f.split("/")[0], 0) + 1
    for top, n in sorted(tops.items()):
        print("  %-22s %d file%s" % (top, n, "" if n == 1 else "s"))
    print("Would draw the icons %s and wna-stop.ico." % (dest / "web" / "wna.ico"))
    if shortcuts:
        print("Would make these shortcuts (each runs %s):" % pythonw())
        for sc in shortcut_plan(dest, desktop_dir()):
            print("  %s  ->  %s" % (sc["lnk"], sc["args"]))
    else:
        print("Shortcuts: left alone (--no-shortcuts).")
    if task:
        print('Would register the scheduled task "%s" for %s:' % (TASK_NAME, current_user()))
        print("  every day at %s local time, and as soon as possible after a missed run (StartWhenAvailable)" % TASK_TIME)
        print("  runs: %s %s" % (pythonw(), TASK_ARGS))
        print("  in:   %s" % dest)
        print("  one at a time, stopped after 2 hours, low priority, only while you are signed in, no administrator")
        xml = task_xml(pythonw(), dest, current_user())
        assert "<StartWhenAvailable>true</StartWhenAvailable>" in xml and "T%s:00" % TASK_TIME in xml
    else:
        print("Scheduled task: left alone (--no-task).")
    print("Would not touch your data in %s." % data_folder())
    if app_running():
        print("The app is running now: after a real install, stop and reopen it to get the new version.")
    return 0


def install(dest: Path, task=True, shortcuts=True) -> int:
    n = copy_code(dest)
    print("Copied %d files to %s" % (n, dest))
    draw_icons(dest)
    print("Icons drawn.")
    problems = 0
    if shortcuts:
        ok, out = make_shortcuts(dest)
        print("Desktop and Start menu shortcuts made." if ok else "Could not make the shortcuts: %s" % out)
        problems += not ok
    if task:
        ok, out = register_task(dest)
        print(('Scheduled task "%s" registered: every day at %s, and when a run was missed.' % (TASK_NAME, TASK_TIME))
              if ok else "Could not register the scheduled task: %s" % out)
        problems += not ok
    if app_running():
        print("The app is running: use \"Stop Whatnot Analytics\" in the Start menu, then open it again, so it "
              "picks up the new version.")
    return 1 if problems else 0


def uninstall(dest: Path, task=True, shortcuts=True) -> int:
    if task:
        ok, out = delete_task()
        print("Scheduled task removed." if ok else "Scheduled task: %s" % (out or "not there"))
    if shortcuts:
        remove_shortcuts()
        print("Shortcuts removed.")
    if (dest / MARKER).exists():
        shutil.rmtree(dest)
        print("Removed %s." % dest)
    elif dest.exists():
        print("%s was not made by this installer: left alone." % dest)
    else:
        print("No installed copy in %s." % dest)
    print("Your data in %s is kept." % data_folder())
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Install, check or remove Whatnot Analytics (current user, no administrator).")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="report what is installed")
    g.add_argument("--uninstall", action="store_true", help="remove the task, shortcuts and installed copy (not the data)")
    ap.add_argument("--dry-run", action="store_true", help="only say what would be done; change nothing")
    ap.add_argument("--dest", help="install folder (default %%LOCALAPPDATA%%\\Programs\\WhatnotAnalytics)")
    ap.add_argument("--no-task", action="store_true", help="don't touch the scheduled task")
    ap.add_argument("--no-shortcuts", action="store_true", help="don't touch the shortcuts")
    a = ap.parse_args(argv)
    dest = Path(a.dest).resolve() if a.dest else default_dest()
    if dest == ROOT.resolve() or ROOT.resolve() in dest.parents:
        raise SystemExit("The install folder can't be inside the project folder.")
    data = data_folder().resolve()
    if dest == data or dest in data.parents or data in dest.parents:
        raise SystemExit("The install folder can't be the data folder, or hold it, or be inside it.")
    if a.check:
        return check(dest)
    if a.dry_run:
        return dry_run(dest, task=not a.no_task, shortcuts=not a.no_shortcuts, removing=a.uninstall)
    if a.uninstall:
        return uninstall(dest, task=not a.no_task, shortcuts=not a.no_shortcuts)
    return install(dest, task=not a.no_task, shortcuts=not a.no_shortcuts)


if __name__ == "__main__":
    sys.exit(main())
