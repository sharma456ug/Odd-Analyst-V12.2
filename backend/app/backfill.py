from __future__ import annotations

import argparse
import json

from app.worker import backfill_completed_history


def main() -> None:
    parser = argparse.ArgumentParser(description="Bounded historical results backfill")
    parser.add_argument("--start-date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--max-windows", type=int, default=3)
    args = parser.parse_args()
    result = backfill_completed_history(
        args.start_date,
        max_windows=args.max_windows,
        window_days=7,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
