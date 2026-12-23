from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="VidFlow sidecar CLI")
    parser.add_argument("url")
    parser.add_argument("--format", default="bestvideo+bestaudio/best", dest="format_id")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--mode", choices=("video", "audio"), default="video")
    parser.add_argument("--sidecar", default="http://127.0.0.1:8765")
    args = parser.parse_args()
    with httpx.Client(timeout=120) as client:
        analysis = client.post(f"{args.sidecar}/api/v1/analyze", json={"url": args.url})
        analysis.raise_for_status()
        data = analysis.json()
        print(json.dumps({"title": data["title"], "formats": data["formats"]}, indent=2))
        selected = args.format_id
        if selected == "bestvideo+bestaudio/best" and data["formats"]:
            selected = data["formats"][-1]["id"]
        response = client.post(f"{args.sidecar}/api/v1/downloads", json={"url": args.url, "format_id": selected, "output_dir": args.output_dir, "mode": args.mode})
        response.raise_for_status()
        print(json.dumps(response.json()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
