"""The agent's only tool: a small MCP server (stdio, JSON-RPC 2.0) that runs inside the jail.

Usage: python3 server.py LOG.BIN [BASELINE.json]

Tools:
  python           Run Python in a session that keeps its variables. `log` is the loaded log.
  baseline_report  Only when BASELINE.json is given: what the frozen rule baseline says about this log.

The server reads the one log it was started with and nothing else. The jail (jail.sh) is what
enforces that; this file does not try to restrict the Python it runs.
"""
import contextlib
import io
import json
import signal
import sys
import traceback

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import dfl  # noqa: E402

MAX_OUTPUT = 12_000
TIMEOUT_S = 60
PROTOCOL = "2024-11-05"

PYTHON_TOOL = {
    "name": "python",
    "description": (
        "Run Python 3.10 code and return what it prints. Variables persist between calls. numpy is imported as "
        "np. `log` is the flight log, already loaded: log.summary() gives the time span and every record type "
        "with its fields and instances; log.get('BARO', I=0) returns {'t': seconds since boot, field: array}; "
        "log.show('GPS', ['Status','NSats','Alt'], t0=None, t1=None, step=1.0, how='mean', I=0) returns a text "
        "table binned by time (how: mean, min, max, last, std, n); log.messages() returns the autopilot's text "
        "messages as (t, text); log.messages('ERR') does the same for any text record type; log.instances(kind) "
        f"lists sensor instances. Output is cut at {MAX_OUTPUT} characters, so print summaries, not raw arrays. "
        f"A call may run for {TIMEOUT_S} s."),
    "inputSchema": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]},
}
BASELINE_TOOL = {
    "name": "baseline_report",
    "description": (
        "Return the output of a fixed rule-based detector for this log: a list of suspected faults with class, "
        "onset time and its evidence text. It uses simple thresholds on the first sensor of each kind. It misses "
        "weak, slow and partial faults and it can raise false alarms. Treat it as one opinion."),
    "inputSchema": {"type": "object", "properties": {}},
}


class Timeout(Exception):
    pass


def _alarm(_signum, _frame):
    raise Timeout()


def run_python(namespace, code):
    out = io.StringIO()
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(TIMEOUT_S)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                # Print the value of a last bare expression, as a notebook does.
                import ast
                tree = ast.parse(code)
                last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
                exec(compile(tree, "<agent>", "exec"), namespace)
                if last is not None:
                    value = eval(compile(ast.Expression(last.value), "<agent>", "eval"), namespace)
                    if value is not None:
                        print(value)
            except Timeout:
                print(f"[stopped after {TIMEOUT_S} s]")
            except BaseException:  # the agent's code may raise anything, SystemExit included
                traceback.print_exc(limit=4)
    finally:
        signal.alarm(0)
    text = out.getvalue()
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT] + f"\n[output cut at {MAX_OUTPUT} of {len(text)} characters]"
    return text or "(no output)"


def main():
    import numpy as np
    log = dfl.load(sys.argv[1])
    baseline = None
    if len(sys.argv) > 2:
        with open(sys.argv[2], encoding="utf-8") as stream:
            baseline = json.load(stream)
    namespace = {"np": np, "log": log, "__name__": "__agent__"}
    tools = [PYTHON_TOOL] + ([BASELINE_TOOL] if baseline is not None else [])
    stdout = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        request = json.loads(line)
        method, ident = request.get("method"), request.get("id")
        if ident is None:
            continue  # a notification
        if method == "initialize":
            result = {"protocolVersion": request.get("params", {}).get("protocolVersion", PROTOCOL),
                      "capabilities": {"tools": {}}, "serverInfo": {"name": "flightlog", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": tools}
        elif method == "tools/call":
            name = request["params"]["name"]
            arguments = request["params"].get("arguments") or {}
            if name == "python":
                text = run_python(namespace, str(arguments.get("code", "")))
            elif name == "baseline_report" and baseline is not None:
                text = json.dumps(baseline, indent=1)
            else:
                text = f"unknown tool {name}"
            result = {"content": [{"type": "text", "text": text}]}
        elif method == "ping":
            result = {}
        else:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": ident,
                                     "error": {"code": -32601, "message": f"unknown method {method}"}}) + "\n")
            stdout.flush()
            continue
        stdout.write(json.dumps({"jsonrpc": "2.0", "id": ident, "result": result}) + "\n")
        stdout.flush()


if __name__ == "__main__":
    main()
