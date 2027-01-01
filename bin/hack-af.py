"""Windows entry point for native research reviews without a Unix shell."""
from pathlib import Path
import runpy
import sys

if sys.version_info < (3, 11):
    sys.exit("Use Python 3.11+ and set PYTHON to its executable path.")

commands = {
    "submit": "submit",
    "round": "submit",
    "harbor": "cloud_client",
    "brief": "community",
    "claim": "community",
    "doctor": "doctor",
    "contribute": "contribute",
    "attempts": "attempt_archive",
    "history": "research_history",
    "experiments": "experiment_archive",
    "combination-review": "combination_review",
}
command = sys.argv[1] if len(sys.argv) > 1 else "--help"
if command in ("-h", "--help"):
    print("usage: hack-af.cmd {" + ",".join(commands) + "} ...")
    print("Start with: hack-af.cmd contribute plan --level auto")
    print("Use submit for a local experiment preview, or round open / round promote as maintainer.")
    print("Run on Harbor (quota, plan, submit, status). No local Docker required.")
    print("Try hack-af.cmd harbor plan for 12 cases or hack-af.cmd harbor plan --tier full for 1,000.")
    print("Use experiments list or experiments fetch SHA for archived commits.")
    print("Local Harbor trials require Linux amd64 (WSL2).")
    sys.exit(0)
if command == "cloud":  # Compatibility for existing scripts.
    command = "harbor"
if command not in commands:
    sys.exit("Unsupported Windows command. See hack-af.cmd --help or use WSL2 for experiments.")
if command not in ("brief", "claim", "submit", "round"):
    del sys.argv[1]
script = Path(__file__).resolve().parents[1] / "tools" / (commands[command] + ".py")
runpy.run_path(str(script), run_name="__main__")
