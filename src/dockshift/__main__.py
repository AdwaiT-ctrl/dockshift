"""Train, evaluate or refresh a Dublin bike-share forecast."""

import argparse
import json
import logging
import os
from pathlib import Path

os.environ.setdefault("MLFLOW_ENABLE_TELEMETRY", "false")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state", type=Path, default=Path(os.environ.get("DOCKSHIFT_STATE", "state")))
    commands = p.add_subparsers(dest="command", required=True)
    build = commands.add_parser("train", help="Build and publish an evaluated model")
    group = build.add_mutually_exclusive_group()
    group.add_argument("--end", help="Last archive month, YYYY-MM")
    group.add_argument("--manifest", type=Path, help="Offline Bronze snapshot to replay")
    build.add_argument("--force", action="store_true", help="Recompute even for unchanged input")
    commands.add_parser("live", help="Score one operator snapshot")
    commands.add_parser("schedule", help="Run the periodic worker")
    args = p.parse_args()
    from .pipeline import live, schedule, train

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if args.command == "schedule":
        schedule(args.state)
    elif args.command == "train":
        r = train(args.state, end=args.end, manifest=args.manifest, force=args.force)
        print(
            json.dumps(
                {k: v for k, v in r.items() if k != "replay"}
                | {"replay": {k: v for k, v in r["replay"].items() if k != "results"}},
                indent=2,
            )
        )
    else:
        print(json.dumps(live(args.state), indent=2))


if __name__ == "__main__":
    main()
