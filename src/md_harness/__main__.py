"""Allow `python -m md_harness ...` invocation."""
from md_harness.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
