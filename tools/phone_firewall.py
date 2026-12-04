"""Prints the one command that lets your phone reach the Whatnot Analytics phone page through Windows Firewall.

    python tools\\phone_firewall.py           print the command to add the rule (and one to remove it)
    python tools\\phone_firewall.py --check   say whether the rule is there (changes nothing)

This script changes nothing and never asks for administrator rights. You run the printed command yourself in
a PowerShell window opened with "Run as administrator".

The rule: inbound TCP port 5591, only from Tailscale addresses (100.64.0.0/10) and only on the Tailscale network
adapter. Nothing on your Wi-Fi or the internet can reach the phone page; the page also needs the PIN.
"""
import json
import os
import subprocess
import sys

NAME = "Whatnot Analytics phone page"
PORT = 5591
RANGE = "100.64.0.0/10"

ADD = ("New-NetFirewallRule -DisplayName '%s' -Description 'Phone page of Whatnot Analytics. Tailscale only.' "
       "-Direction Inbound -Action Allow -Protocol TCP -LocalPort %d -RemoteAddress %s -InterfaceAlias 'Tailscale'"
       % (NAME, PORT, RANGE))
REMOVE = "Remove-NetFirewallRule -DisplayName '%s'" % NAME


def powershell() -> str:
    """Windows' own PowerShell by its full path (as tools/install.py does), so a file named powershell.exe in
    the folder this script is run from is never started instead."""
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                        "powershell.exe")


def rules():
    """The rules with our name (reading them needs no administrator rights), or None if that could not be read."""
    cmd = ("Get-NetFirewallRule -DisplayName '%s' -ErrorAction SilentlyContinue | ForEach-Object { "
           "$p = $_ | Get-NetFirewallPortFilter; $r = $_ | Get-NetFirewallAddressFilter; "
           "$i = $_ | Get-NetFirewallInterfaceFilter; [pscustomobject]@{port=[string]$p.LocalPort; "
           "remote=[string]$r.RemoteAddress; iface=[string]$i.InterfaceAlias; enabled=[string]$_.Enabled; "
           "action=[string]$_.Action; direction=[string]$_.Direction} } | ConvertTo-Json -Compress" % NAME)
    try:
        out = subprocess.run([powershell(), "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                             timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return []
    try:
        data = json.loads(out)
    except ValueError:
        return None
    return data if isinstance(data, list) else [data]


def good(rule):
    return (rule.get("port") == str(PORT) and rule.get("enabled") == "True" and rule.get("action") == "Allow"
            and rule.get("direction") == "Inbound" and rule.get("iface") == "Tailscale"
            and str(rule.get("remote", "")).startswith("100.64.0.0"))


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if "--check" in args:
        found = rules()
        if found is None:
            print("Could not read the firewall rules.")
            return 2
        for r in found:
            print("  rule: port %s  from %s  on %s  %s" % (r.get("port"), r.get("remote"), r.get("iface"), r.get("action")))
        if any(good(r) for r in found):
            print("Firewall OK: your phone can reach Whatnot Analytics over Tailscale (port %d)." % PORT)
            return 0
        print("The firewall rule is missing. Run  python tools\\phone_firewall.py  to see the command to add it.")
        return 1
    print("To let your phone in (Tailscale only, port %d):" % PORT)
    print()
    print("  1. Open the Start menu, type PowerShell, right-click it and pick \"Run as administrator\".")
    print("  2. Paste this one line and press Enter:")
    print()
    print(ADD)
    print()
    print("To take it away again later, the same way:")
    print()
    print(REMOVE)
    print()
    print("Check it any time (no administrator needed):  python tools\\phone_firewall.py --check")
    print("This script itself changed nothing.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
