import json
import tempfile
from pathlib import Path

from campusforge.core import Agent


def main():
    base = Path(__file__).resolve().parent
    request = json.loads((base / "examples" / "schedule.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as store:
        for label, seed in [("HIT", True), ("MISS", False)]:
            agent = Agent(Path(store) / "demo.sqlite3", seed_demo=seed)
            result = agent.submit(request)
            print(json.dumps({"branch": label, **result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
