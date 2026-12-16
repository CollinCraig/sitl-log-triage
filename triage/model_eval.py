"""Run subscription CLIs from empty directories, one independent session per packet."""
import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from . import schema

MODELS = {"claude": "claude-opus-5-5", "codex": "gpt-6.2-astra", "gemini": "gemini-4-neon-medium"}


def find_program(name):
    """Return the absolute path of `name` from an absolute PATH entry, or None. Never the current directory.

    shutil.which before Python 3.12 searches the current directory first on Windows, and on any platform it
    follows relative or empty PATH entries, which also mean the current directory.
    """
    if os.path.dirname(name):
        raise ValueError(f"expected a bare program name: {name}")
    suffixes = [""]
    if os.name == "nt" and not os.path.splitext(name)[1]:
        suffixes = [s for s in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if s]
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not os.path.isabs(entry):
            continue
        for suffix in suffixes:
            candidate = os.path.join(entry, name + suffix)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None


def npm_packages():
    """The global npm package directory under %APPDATA%. Refuse rather than build a path relative to the working directory."""
    appdata = os.environ.get("APPDATA", "")
    if not os.path.isabs(appdata):
        raise RuntimeError("APPDATA is unset or not an absolute path: cannot locate the npm-installed CLI")
    return Path(appdata) / "npm/node_modules"


def command(vendor):
    if vendor == "gemini":
        exe = os.environ.get("TRIAGE_GEMINI_CLI") or find_program("agy")
        if not exe:
            raise RuntimeError("set TRIAGE_GEMINI_CLI to the authenticated Antigravity executable")
        if not os.path.isabs(exe):
            raise RuntimeError("TRIAGE_GEMINI_CLI must be an absolute path")
        return [exe, "--model", MODELS[vendor], "--sandbox", "--disable-slash-commands",
                "--input-format", "stream-json", "--output-format", "stream-json", "--print", ""]
    if vendor == "claude":
        exe = find_program("claude.exe") or npm_packages() / "@anthropic-ai/claude-code/bin/claude.exe"
        return [str(exe), "-p", "--safe-mode", "--no-chrome", "--strict-mcp-config", "--tools", "",
                "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
                "--permission-mode", "dontAsk", "--system-prompt", "Interpret the supplied numeric flight telemetry.",
                "--model", MODELS[vendor], "--effort", "medium", "--output-format", "stream-json", "--verbose"]
    exe = find_program("codex.exe")
    if not exe:
        exe = next((npm_packages() / "@openai/codex/node_modules").glob("**/bin/codex.exe"), None)
        if exe is None:
            raise RuntimeError("codex.exe is not on PATH or under the global npm packages")
    args = [str(exe), "exec", "--ignore-user-config", "--ignore-rules", "--ephemeral", "--skip-git-repo-check",
            "-s", "read-only", "-m", MODELS[vendor], "-c", 'model_reasoning_effort="medium"',
            "-c", "project_doc_max_bytes=0", "-c", "suppress_unstable_features_warning=true", "-c", 'web_search="disabled"', "--enable", "skip_host_skill_discovery"]
    for feature in ("shell_tool", "apps", "plugins", "memories", "multi_agent", "multi_agent_v2", "skill_search"):
        args.extend(["--disable", feature])
    return args + ["--json", "-"]


def decode(vendor, events):
    if vendor == "gemini":
        init = next(e["init"] for e in events if e["event"] == "init")
        result = next(e["result"] for e in events if e["event"] == "result")
        if init["model"] != MODELS[vendor] or result["status"] != "SUCCESS":
            raise ValueError("unexpected Gemini model or failed session")
        if any(e["event"] not in ("init", "step_update", "result") or
               ("step_update" in e and e["step_update"]["step_type"] not in ("user_input", "agent_response"))
               for e in events):
            raise ValueError("unexpected Gemini session activity")
        return result["response"], result["usage"], init["model"]
    if vendor == "claude":
        init = next(e for e in events if e.get("subtype") == "init")
        result = next(e for e in events if e["type"] == "result")
        if init.get("apiKeySource", "none") != "none" or init.get("model") != MODELS[vendor]:
            raise ValueError("unexpected Claude model or authentication")
        if init.get("tools") or init.get("mcp_servers") or init.get("memory_paths"):
            raise ValueError("unexpected Claude tools or memory")
        if result.get("is_error"):
            raise RuntimeError("Claude session failed: " + str(result.get("result", ""))[:250])
        if any(block.get("type") == "tool_use" for e in events if e["type"] == "assistant"
               for block in e["message"]["content"]):
            raise ValueError("unexpected Claude tool call")
        return result["result"], result.get("usage", {}), init["model"]
    items = [e["item"] for e in events if e.get("item")]
    if any(i["type"] not in ("reasoning", "agent_message") for i in items):
        raise ValueError("unexpected Codex tool activity")
    completed = next(e for e in events if e["type"] == "turn.completed")
    return next(i["text"] for i in reversed(items) if i["type"] == "agent_message"), completed["usage"], MODELS[vendor]


def child_env():
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("ANTHROPIC", "OPENAI", "CLAUDE", "MCP_", "CODEX_",
                                       "GEMINI_", "GOOGLE_", "ANTIGRAVITY_"))
           or k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME")}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    return env


def predict(vendor, prompt, transcript=None):
    env = child_env()
    digest = hashlib.sha256(prompt.encode()).hexdigest()
    if transcript and transcript.exists():
        saved = json.loads(transcript.read_bytes())
        if saved["prompt_sha256"] != digest:
            raise ValueError("transcript input mismatch")
        events, elapsed, version = saved["events"], saved["elapsed"], saved["version"]
    else:
        args = command(vendor)  # a transcript replay starts no CLI, so it needs none
        with tempfile.TemporaryDirectory(prefix="flight-observation-") as cwd:
            if vendor == "gemini":
                prompt = json.dumps({"event": "user", "message": {"role": "user", "content": prompt}}) + "\n"
                parent = Path(args[0]).parent.parent.name
                version = "Antigravity " + (parent if re.fullmatch(r"\d+[.]\d+[.]\d+", parent) else "(version unknown)")
            else:
                version = subprocess.check_output([args[0], "--version"], cwd=cwd, env=env, text=True).strip()
            started = time.perf_counter()
            result = subprocess.run(args, input=prompt, cwd=cwd, env=env, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=300)
            elapsed = time.perf_counter() - started
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        if result.returncode == 0 and transcript:
            tmp = transcript.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(events=events, elapsed=elapsed, version=version, prompt_sha256=digest)), encoding="utf-8")
            tmp.replace(transcript)
        if result.returncode:
            errors = [e.get("message") or e.get("error") or e.get("result") for e in events
                      if e.get("type") in ("error", "turn.failed", "result")]
            raise RuntimeError(f"{vendor} exit {result.returncode}: {str(errors)[-350:]} {result.stderr[-350:]}")
    answer, usage, model = decode(vendor, events)
    clean = re.sub(r"^\s*`{3}(?:json)?\s*|\s*`{3}\s*$", "", answer.strip())
    pred = json.loads(clean)["predictions"]
    receipt = dict(model=model, cli=version, usage=usage, inference_s=elapsed,
                   answer_sha256=hashlib.sha256(answer.encode()).hexdigest())
    if vendor in ("claude", "codex"):
        receipt["effort"] = "medium"
    return pred, receipt


def run_one(path, out, vendor):
    packet = json.loads(path.read_text(encoding="utf-8"))
    digest = hashlib.sha256(packet["prompt"].encode()).hexdigest()
    if digest != packet["input_sha256"]:
        raise ValueError("packet digest mismatch")
    dest = out / f"{path.stem}.json"
    if dest.exists():
        record = schema.validate(json.loads(dest.read_bytes()))
        if record["input_sha256"] != digest or record["tool_version"] != MODELS[vendor]:
            raise ValueError("existing result differs in input or model")
        return
    timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
    archive = out / "transcripts"
    archive.mkdir(exist_ok=True)
    preds, receipt = predict(vendor, packet["prompt"], archive / path.name)
    record = schema.validate(dict(schema=schema.PREDICTION_SCHEMA, log_id=path.stem, tool=vendor,
                                  tool_version=receipt["model"], predictions=preds, started_utc=timestamp,
                                  input_sha256=digest, bin_sha256=packet["bin_sha256"], receipt=receipt,
                                  cost={"wall_s": packet["preprocess_s"] + receipt["inference_s"]}))
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(record) + "\n", encoding="utf-8")
    tmp.replace(dest)
    print(vendor, path.stem, "complete", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vendor", choices=MODELS)
    parser.add_argument("packets", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(lambda p: run_one(p, args.out, args.vendor), sorted(args.packets.glob("*.json"))))
