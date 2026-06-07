#!/usr/bin/env python3
"""Install atlas-selective-memory-sync into one or more OpenClaw state dirs."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE = REPO_ROOT / "plugins" / "atlas-selective-memory-sync"
DEFAULT_LEDGER = "/home/ubuntu/.openclaw-shared/atlas-selective-memory/ledger.sqlite3"
DEFAULT_NAMESPACE = "user:demo/project:atlas-selective-memory"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--target",
        action="append",
        required=True,
        help="STATE_DIR:AGENT_ID, e.g. /home/ubuntu/.openclaw-v6:atlas-v6",
    )
    parser.add_argument("--ledger", default=DEFAULT_LEDGER)
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--token-limit", type=int, default=100)
    return parser.parse_args()


def copy_plugin(state_dir: Path) -> Path:
    target = state_dir / "workspace" / "plugins" / "atlas-selective-memory-sync"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(PLUGIN_SOURCE, target)
    return target


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def ensure_config(
    state_dir: Path,
    *,
    agent_id: str,
    plugin_path: Path,
    ledger: str,
    namespace: str,
    top_k: int,
    token_limit: int,
) -> None:
    config_path = state_dir / "openclaw.json"
    config = load_json(config_path)
    plugins = config.setdefault("plugins", {})
    entries = plugins.setdefault("entries", {})
    entries.pop("atlas-collective-context", None)
    entries["atlas-selective-memory-sync"] = {
        "enabled": True,
        "hooks": {
            "allowPromptInjection": True,
            "allowConversationAccess": False,
            "timeouts": {
                "message_received": 1200,
                "before_prompt_build": 1500,
            },
        },
        "config": {
            "enabled": True,
            "currentAgent": agent_id,
            "ledgerPath": ledger,
            "namespace": namespace,
            "topK": top_k,
            "tokenLimit": token_limit,
            "captureEnabled": True,
        },
    }
    load = plugins.setdefault("load", {})
    paths = load.setdefault("paths", [])
    paths[:] = [path for path in paths if "atlas-collective-context" not in path]
    plugin_path_str = str(plugin_path)
    if plugin_path_str not in paths:
        paths.append(plugin_path_str)
    save_json(config_path, config)


def main() -> int:
    args = parse_args()
    installed = []
    for target in args.target:
        try:
            state_raw, agent_id = target.split(":", 1)
        except ValueError:
            raise SystemExit(f"Invalid --target {target!r}; expected STATE_DIR:AGENT_ID")
        state_dir = Path(state_raw).expanduser()
        if not (state_dir / "openclaw.json").exists():
            raise SystemExit(f"Missing openclaw.json in {state_dir}")
        plugin_path = copy_plugin(state_dir)
        ensure_config(
            state_dir,
            agent_id=agent_id,
            plugin_path=plugin_path,
            ledger=args.ledger,
            namespace=args.namespace,
            top_k=args.top_k,
            token_limit=args.token_limit,
        )
        installed.append({"state_dir": str(state_dir), "agent_id": agent_id, "plugin": str(plugin_path)})
    print(json.dumps({"status": "installed", "ledger": args.ledger, "targets": installed}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
