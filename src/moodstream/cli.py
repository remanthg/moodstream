"""Emit a reviewable JSON experiment record to standard output."""

import argparse
import json
from dataclasses import asdict

from moodstream.catalog import load_catalog
from moodstream.recommend import recommend


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--category")
    parser.add_argument("--topic")
    parser.add_argument("--surprise", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        results = recommend(load_catalog(args.catalog), seed=args.seed,
                            category_id=args.category, topic=args.topic,
                            surprise=args.surprise)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps({"algorithm": "random-v0", "seed": args.seed,
                      "selection": {"category": args.category, "topic": args.topic,
                                    "surprise": args.surprise},
                      "recommendations": [asdict(r) for r in results]}, indent=2))


if __name__ == "__main__":
    main()
