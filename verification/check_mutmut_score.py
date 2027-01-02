"""Enforces a non-regressing mutmut mutation score gate from CI/CD stats JSON."""

import argparse
import json
import pathlib
import sys


def main() -> int:
    """Checks ``killed / (killed + survived) >= min_score``."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stats",
        type=pathlib.Path,
        default=pathlib.Path("mutants/mutmut-cicd-stats.json"),
        help="Path to mutmut-cicd-stats.json",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=0.985,
        help="Minimum required mutation score in [0.0, 1.0]",
    )
    args = parser.parse_args()

    stats = json.loads(args.stats.read_text(encoding="utf-8"))
    killed = int(stats["killed"])
    survived = int(stats["survived"])
    timeout = int(stats.get("timeout", 0))
    total = int(stats["total"])
    denom = killed + survived
    if denom == 0:
        raise ValueError("No killed or survived mutants recorded in stats JSON")

    score = killed / denom
    print(
        f"Mutation score: {score:.4%} ({killed} killed, {survived} survived, "
        f"{timeout} timeout, {total} total; threshold {args.min_score:.2%})"
    )
    if score < args.min_score:
        print(
            f"FAIL: mutation score {score:.4%} is below threshold {args.min_score:.2%}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
