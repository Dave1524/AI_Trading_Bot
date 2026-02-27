#!/usr/bin/env python3
"""Verify POLYSCALPER_OPENROUTER_API_KEY from .env by making one minimal OpenRouter call."""

import os
import sys
from pathlib import Path

# Ensure project root and src on path
root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "src"))

from dotenv import load_dotenv
load_dotenv(root / ".env")

from config.loader import load_config
from openrouter.wrapper import OpenRouterWrapper


def main() -> None:
    key = os.environ.get("POLYSCALPER_OPENROUTER_API_KEY")
    if not key:
        print("FAIL: POLYSCALPER_OPENROUTER_API_KEY is not set.")
        print("In .env ensure the line is uncommented: POLYSCALPER_OPENROUTER_API_KEY=sk-or-v1-...")
        sys.exit(1)
    print("API key is set (starts with", key[:12] + "...)")
    config = load_config()
    wrapper = OpenRouterWrapper(config)
    try:
        content, cost, from_fallback = wrapper.complete(
            task_type="sentiment",
            messages=[{"role": "user", "content": "Reply with exactly: OK"}],
        )
        if from_fallback:
            print("WARN: OpenRouter call fell back (timeout or error); no content returned.")
            sys.exit(2)
        print("OK: OpenRouter responded. Content:", repr(content)[:80], "Cost:", cost)
    except ValueError as e:
        print("FAIL:", e)
        sys.exit(1)
    except Exception as e:
        print("FAIL: OpenRouter request error:", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
