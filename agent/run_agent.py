"""Run the LLM triage agent on a directory of blinded logs, one model session for each log.

Usage (Windows Python on StarkPC, standard library only):
  python agent/run_agent.py --blind data/v3-cal2/pilot/blind --name pilot --variant plain \
      --out reports/v3-cal2/pilot/agent-plain.jsonl [--baseline reports/.../baseline.jsonl]
      [--workers 3] [--limit N] [--require-frozen]

What it does:
  1. Builds a fresh sandbox directory under SANDBOX_ROOT (outside the repository): a copy of the
     blinded logs, a copy of the tool code, a file of SHA-256 hashes, and for the "baseline"
     variant the baseline's output for each log. Nothing else.
  2. Checks the sandbox (sandbox.check) and runs the jail probe. Aborts when either fails.
  3. For each log, starts the subscription CLI `claude -p` in an empty working directory with no
     built-in tools. The model's only tool is the MCP server agent/server.py, which runs in WSL
     inside a bubblewrap jail that holds that one log (agent/jail.sh).
  4. Writes one prediction line for each log (triage/schema.py format) with tokens and wall time.

Money: the CLI is logged in with a claude.ai subscription. This script refuses to run when an API
key is set in the environment, and stops when the CLI reports any key source but "none".
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sandbox  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
AGENT = REPO / "agent"
SCHEMA = "sitl-triage/prediction/v1"
CLASSES = ("gps_loss", "gps_glitch", "baro", "compass", "vibration", "battery_sag", "rc_loss")
TOOL_NAME = {"plain": "llm-agent", "baseline": "llm-agent+baseline-tool"}

# Everything below is part of the frozen agent.
MODEL = "claude-opus-5-5"
EFFORT = "medium"
SESSION_TIMEOUT_S = 1500
MAX_ATTEMPTS = 2  # a second attempt only after an infrastructure failure (see run_log)
CLI = Path(os.environ.get("APPDATA", "")) / "npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe"
WSL_DISTRO = "Ubuntu-22.04"
FROZEN_FILES = ("prompt.md", "prompt-baseline-addendum.md", "dfl.py", "server.py", "jail.sh", "jail_probe.py",
                "run_agent.py", "sandbox.py")
USER_MESSAGE = "Triage this flight log. The log id is {log_id}."


def cli_args(variant, mcp_config, system_prompt):
    tools = ["mcp__flightlog__python"] + (["mcp__flightlog__baseline_report"] if variant == "baseline" else [])
    return [str(CLI), "-p", "--model", MODEL, "--effort", EFFORT, "--tools", "", "--strict-mcp-config",
            "--mcp-config", str(mcp_config), "--setting-sources", "", "--disable-slash-commands",
            "--no-session-persistence", "--permission-mode", "dontAsk", "--allowedTools", ",".join(tools),
            "--system-prompt", system_prompt, "--output-format", "stream-json", "--verbose"]


def system_prompt(variant):
    text = (AGENT / "prompt.md").read_text(encoding="utf-8")
    if variant == "baseline":
        text += (AGENT / "prompt-baseline-addendum.md").read_text(encoding="utf-8")
    return text


def agent_hash():
    """SHA-256 over the prompt, the tool code, this driver (which holds the model id, the effort and
    the CLI flags). Line endings are normalised so the hash is the same on Windows and in WSL."""
    digest = hashlib.sha256()
    for name in FROZEN_FILES:
        data = (AGENT / name).read_bytes().replace(b"\r\n", b"\n")
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def cli_version():
    return subprocess.run([str(CLI), "--version"], capture_output=True, text=True, check=True).stdout.strip()


def child_env():
    """The environment of the CLI: no API key, and none of the parent session's Claude variables
    except the configuration directory that holds the subscription login."""
    env = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if upper.startswith(("ANTHROPIC", "OPENAI", "CLAUDE", "MCP_")) and upper != "CLAUDE_CONFIG_DIR":
            continue
        env[key] = value
    return env


def wsl_path(path):
    path = Path(path).resolve()
    return f"/mnt/{path.drive[0].lower()}{path.as_posix()[2:]}"


def parse_answer(text):
    """The last JSON object in the final message that has a "predictions" list. Returns (list, error)."""
    candidates = re.findall(r"```json\s*(\{.*?\})\s*```", text, flags=re.S)
    start = text.rfind('{"predictions"')
    if start >= 0:
        candidates.append(text[start:text.rfind("}") + 1])
    for raw in reversed(candidates):
        try:
            answer = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(answer, dict) or not isinstance(answer.get("predictions"), list):
            continue
        cleaned = []
        for p in answer["predictions"]:
            if not isinstance(p, dict) or p.get("fault_class") not in CLASSES:
                return None, f"bad fault_class in {p!r}"
            if isinstance(p.get("onset_s"), bool) or not isinstance(p.get("onset_s"), (int, float)):
                return None, f"bad onset_s in {p!r}"
            end = p.get("end_s") if isinstance(p.get("end_s"), (int, float)) else None
            confidence = p.get("confidence") if isinstance(p.get("confidence"), (int, float)) else None
            cleaned.append({"fault_class": p["fault_class"], "onset_s": float(p["onset_s"]), "end_s": end,
                            "confidence": confidence, "evidence": str(p.get("evidence", ""))[:600]})
        return sorted(cleaned, key=lambda p: p["onset_s"]), None
    return None, "no JSON answer in the final message"


def read_stream(path):
    init = result = None
    tool_calls = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            init = event
        elif event.get("type") == "assistant":
            tool_calls += sum(1 for c in event["message"].get("content", []) if c.get("type") == "tool_use")
        elif event.get("type") == "result":
            result = event
    return init, result, tool_calls


def run_log(box, log_id, variant, version):
    """One log. Returns the prediction record. A second attempt is made only when the session did not
    finish (CLI error, timeout, rate limit, tool server not connected). An answer that finished but
    cannot be parsed is final: it is recorded as an empty prediction list with an error note."""
    cwd = box / "cwd" / log_id
    cwd.mkdir(parents=True, exist_ok=True)
    if any(cwd.iterdir()):
        raise RuntimeError(f"working directory {cwd} is not empty")
    mcp_config = box / "mcp" / f"{log_id}.json"
    mcp_config.parent.mkdir(exist_ok=True)
    mcp_config.write_text(json.dumps({"mcpServers": {"flightlog": {
        "command": "wsl.exe", "args": ["-d", WSL_DISTRO, "--", "bash", wsl_path(box / "tool" / "jail.sh"),
                                       wsl_path(box), log_id, variant]}}}), encoding="utf-8")
    started = time.monotonic()
    note = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        transcript = box / "out" / f"{log_id}.attempt{attempt}.jsonl"
        transcript.parent.mkdir(exist_ok=True)
        try:
            with open(transcript, "wb") as out, open(transcript.with_suffix(".err"), "wb") as err:
                subprocess.run(cli_args(variant, mcp_config, system_prompt(variant)), cwd=cwd, env=child_env(),
                               input=USER_MESSAGE.format(log_id=log_id).encode(), stdout=out, stderr=err,
                               timeout=SESSION_TIMEOUT_S, check=False)
        except subprocess.TimeoutExpired:
            note = f"attempt {attempt}: timeout after {SESSION_TIMEOUT_S} s"
            continue
        init, result, tool_calls = read_stream(transcript)
        if init is None or result is None:
            note = f"attempt {attempt}: the CLI gave no result"
            continue
        if init.get("apiKeySource") != "none":
            raise RuntimeError(f"the CLI reports key source {init.get('apiKeySource')!r}: stop, this may bill per token")
        servers = {s["name"]: s["status"] for s in init.get("mcp_servers", [])}
        expected = ["mcp__flightlog__python"] + (["mcp__flightlog__baseline_report"] if variant == "baseline" else [])
        if servers != {"flightlog": "connected"} or sorted(init.get("tools", [])) != sorted(expected):
            note = f"attempt {attempt}: tools {init.get('tools')} servers {servers}"
            continue
        if result.get("is_error") or result.get("subtype") != "success":
            note = f"attempt {attempt}: {result.get('subtype')} {str(result.get('result'))[:200]}"
            continue
        predictions, error = parse_answer(result.get("result") or "")
        usage = result.get("usage", {})
        tokens_in = sum(usage.get(k, 0) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                                        "cache_read_input_tokens"))
        return {
            "schema": SCHEMA, "log_id": log_id, "tool": TOOL_NAME[variant], "tool_version": version,
            "predictions": predictions or [],
            "cost": {"wall_s": round(time.monotonic() - started, 1), "llm_input_tokens": tokens_in,
                     "llm_output_tokens": usage.get("output_tokens"), "llm_usd": None,
                     "billing": "claude.ai subscription, no per-token charge",
                     "list_price_equivalent_usd": result.get("total_cost_usd"),
                     "input_tokens_uncached": usage.get("input_tokens"),
                     "input_tokens_cache_write": usage.get("cache_creation_input_tokens"),
                     "input_tokens_cache_read": usage.get("cache_read_input_tokens"),
                     "model_turns": result.get("num_turns"), "tool_calls": tool_calls, "attempts": attempt},
            "agent": {"model": init.get("model"), "error": error, "retry_note": note,
                      "context": {k: init.get(k) for k in ("cwd", "tools", "mcp_servers", "apiKeySource", "skills",
                                                           "slash_commands", "memory_paths", "claude_code_version",
                                                           "permissionMode")}},
        }
    return {"schema": SCHEMA, "log_id": log_id, "tool": TOOL_NAME[variant], "tool_version": version,
            "predictions": [],
            "cost": {"wall_s": round(time.monotonic() - started, 1), "llm_input_tokens": None,
                     "llm_output_tokens": None, "llm_usd": None, "attempts": MAX_ATTEMPTS},
            "agent": {"model": MODEL, "error": f"no finished session: {note}", "retry_note": note}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--blind", type=Path, required=True, help="directory of blinded .BIN files")
    parser.add_argument("--name", required=True, help="a label for the sandbox directory, e.g. pilot")
    parser.add_argument("--variant", choices=["plain", "baseline"], required=True)
    parser.add_argument("--baseline", type=Path, help="baseline predictions (JSON Lines), for --variant baseline")
    parser.add_argument("--out", type=Path, required=True, help="predictions file to write (JSON Lines)")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--only", action="append")
    parser.add_argument("--require-frozen", action="store_true",
                        help="refuse unless agent/FROZEN.json matches the code and agent/ is committed")
    args = parser.parse_args(argv)

    for key in os.environ:
        if key.upper() in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                           "CLAUDE_CODE_USE_VERTEX"):
            print(f"{key} is set: refusing to run, this could bill per token", file=sys.stderr)
            return 2
    if args.out.exists():
        print(f"{args.out} exists: a split is scored once; move the file away first", file=sys.stderr)
        return 2
    version = f"{agent_hash()[:16]}/{MODEL}/{EFFORT}"
    if args.require_frozen:
        frozen = json.loads((AGENT / "FROZEN.json").read_text(encoding="utf-8"))
        dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--", "agent"],
                               capture_output=True, text=True, check=True).stdout.strip()
        if frozen["agent_hash"] != agent_hash() or frozen["model"] != MODEL or dirty:
            print("the agent differs from agent/FROZEN.json or agent/ has uncommitted changes", file=sys.stderr)
            return 2
    if args.variant == "baseline" and not args.baseline:
        print("--variant baseline needs --baseline", file=sys.stderr)
        return 2

    box = sandbox.build(args.blind, f"{args.name}-{args.variant}", AGENT,
                        args.baseline if args.variant == "baseline" else None)
    listing = sandbox.check(box, args.variant)
    ids = sorted(p.stem for p in (box / "logs").glob("*.BIN"))
    probe = sandbox.jail_probe(box, ids[0], args.variant, WSL_DISTRO)
    proof = {"sandbox": str(box), "files": listing, "jail_probe": probe, "agent_version": version,
             "cli_version": cli_version(), "windows_user": os.environ.get("USERNAME"),
             "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    (box / "proof.json").write_text(json.dumps(proof, indent=1), encoding="utf-8")
    print(f"sandbox {box}: {len(ids)} logs, checks passed, jail probe clean; agent {version}", flush=True)
    if args.only:
        ids = [i for i in ids if i in args.only]
    ids = ids[:args.limit]

    lock = threading.Lock()
    partial = box / "predictions.partial.jsonl"
    records = {}

    def work(log_id):
        record = run_log(box, log_id, args.variant, version)
        with lock:
            records[log_id] = record
            with open(partial, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
            cost = record["cost"]
            print(f"{log_id}: {[(p['fault_class'], round(p['onset_s'], 1)) for p in record['predictions']]} "
                  f"wall {cost['wall_s']:.0f} s in {cost['llm_input_tokens']} out {cost['llm_output_tokens']} "
                  f"calls {cost.get('tool_calls')} error {record['agent']['error']}", flush=True)

    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, ids))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as stream:
        for log_id in ids:
            stream.write(json.dumps(records[log_id]) + "\n")
    shutil.copyfile(box / "proof.json", args.out.with_suffix(".sandbox-proof.json"))
    print(f"wrote {len(ids)} predictions to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
