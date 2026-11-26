"""Import manually observed evidence without opening a device connection."""
import json
from pathlib import Path

from backend.storage import store


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="导入已有手工观测")
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    observation = json.loads(args.input.read_text())
    store.save_observation(observation)
    print("已导入手工观测")
