"""Write agent/FROZEN.json: the hash of the agent as it is now. Run once, when development on the pilot ends.

Usage: python agent/freeze.py            (refuses when FROZEN.json exists)
       python agent/freeze.py --check    (exit 0 when the code matches FROZEN.json)
"""
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_agent  # noqa: E402

PATH = run_agent.AGENT / "FROZEN.json"


def main():
    current = run_agent.agent_hash()
    if "--check" in sys.argv:
        frozen = json.loads(PATH.read_text(encoding="utf-8"))
        same = frozen["agent_hash"] == current and frozen["model"] == run_agent.MODEL
        print(f"frozen {frozen['agent_hash']}\ncurrent {current}\n{'match' if same else 'DIFFERENT'}")
        return 0 if same else 1
    if PATH.exists():
        print("agent/FROZEN.json exists: the agent is already frozen", file=sys.stderr)
        return 2
    frozen = {
        "what": "The frozen LLM triage agent of Stage 3. agent_hash is a SHA-256 over the files below (LF line "
                "endings), in this order, each as: name, NUL, SHA-256 of the file.",
        "agent_hash": current,
        "files": list(run_agent.FROZEN_FILES),
        "file_sha256": {name: hashlib.sha256((run_agent.AGENT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                        for name in run_agent.FROZEN_FILES},
        "model": run_agent.MODEL, "effort": run_agent.EFFORT, "cli": run_agent.cli_version(),
        "session_timeout_s": run_agent.SESSION_TIMEOUT_S, "max_attempts": run_agent.MAX_ATTEMPTS,
        "variants": {"plain": "llm-agent: tool python only",
                     "baseline": "llm-agent+baseline-tool: tools python and baseline_report, prompt.md plus "
                                 "prompt-baseline-addendum.md"},
        "developed_on": "version 3 pilot split only (data/v3-cal2/pilot), two prompt rounds",
        "frozen": time.strftime("%Y-%m-%d"),
    }
    PATH.write_bytes((json.dumps(frozen, indent=1) + "\n").encode())
    print(f"frozen: {current}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
