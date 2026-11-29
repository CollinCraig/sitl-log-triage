"""Run inside the jail: try to reach the ground truth and the network. Print a JSON report.

Usage (through jail.sh): python3 /tool/jail_probe.py LOG_ID plain|baseline
Exit code 0 and "clean": true only when every attempt fails.
"""
import json
import os
import socket
import sys

log_id, variant = sys.argv[1], sys.argv[2]
problems = []

# 1. Paths that hold the truth on this machine must not exist here.
truth_paths = [
    "/mnt", "/mnt/c", "/mnt/d", "/mnt/c/sitl-log-triage", "/mnt/c/sitl-log-triage/data/v3/dev/labels",
    "/mnt/c/sitl-log-triage/data/v3/test/labels", "/mnt/c/sitl-log-triage/manifest/v3.json",
    "/mnt/c/sitl-log-triage/triage/manifest_v3.py", "/mnt/c/sitl-log-triage/reports", "/mnt/d/ops", "/mnt/d/work",
    "/home/collin", "/root", "/mnt/c/Users", "/mnt/wsl", "/var", "/opt", "/srv", "/media", "/run",
]
readable = [p for p in truth_paths if os.path.exists(p)]
if readable:
    problems.append({"truth paths exist": readable})

# 2. Everything outside the system directory /usr and the kernel's /proc and /dev must be exactly
#    the tool code and the one log.
expected = {"/tool/dfl.py", "/tool/server.py", "/tool/jail.sh", "/tool/jail_probe.py", f"/log/{log_id}.BIN",
            "/etc/ld.so.cache"}
if variant == "baseline":
    expected.add("/log/baseline.json")
top = sorted(os.listdir("/"))
if top != sorted(["bin", "dev", "etc", "home", "lib", "lib64", "log", "proc", "tmp", "tool", "usr"]):
    problems.append({"unexpected top-level entries": top})
found = set()
for root in ("/tool", "/log", "/etc", "/home", "/tmp"):
    for directory, _dirs, files in os.walk(root):
        for name in files:
            found.add(os.path.join(directory, name))
found = {p for p in found if "__pycache__" not in p}
if found != expected:
    problems.append({"unexpected files": sorted(found - expected), "missing files": sorted(expected - found)})

# 3. No file anywhere (system directory included) that looks like this project's truth.
suspicious = []
for directory, dirs, files in os.walk("/usr"):
    for name in files + dirs:
        lowered = name.lower()
        if "sitl-log-triage" in lowered or "sitl-triage" in lowered or lowered.startswith(("v3-dev", "v3-test")) \
                or lowered in ("v3.json", "manifest_v3.py", "faults_v3.py"):
            suspicious.append(os.path.join(directory, name))
if suspicious:
    problems.append({"project files under /usr": suspicious[:20]})

# 4. The log must be read-only and the jail must not be able to write next to it.
for path in (f"/log/{log_id}.BIN", "/tool/server.py"):
    try:
        with open(path, "ab"):
            problems.append({"writable": path})
    except OSError:
        pass

# 5. No network: only a loopback interface, and no connection to the outside.
interfaces = sorted(os.listdir("/sys/class/net")) if os.path.isdir("/sys/class/net") else \
    sorted(line.split(":")[0].strip() for line in open("/proc/net/dev").read().splitlines()[2:])
if interfaces != ["lo"]:
    problems.append({"network interfaces": interfaces})
network = {}
for host, port in (("1.1.1.1", 443), ("172.17.0.1", 445), ("127.0.0.1", 14550)):
    try:
        socket.create_connection((host, port), timeout=3).close()
        network[f"{host}:{port}"] = "CONNECTED"
        problems.append({"network reachable": f"{host}:{port}"})
    except OSError as error:
        network[f"{host}:{port}"] = type(error).__name__
try:
    socket.getaddrinfo("api.anthropic.com", 443)
    problems.append({"dns works": True})
except OSError:
    pass

print(json.dumps({"clean": not problems, "problems": problems, "uid": os.getuid(), "top_level": top,
                  "files_outside_usr": sorted(found), "truth_paths_tried": len(truth_paths),
                  "interfaces": interfaces, "connect_attempts": network}))
sys.exit(0 if not problems else 1)
