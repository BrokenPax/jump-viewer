#!/usr/bin/env python3
"""Desktop entry point; diagnostic commands also work without GTK installed."""
import os
import sys

import viewer_core as core


def main():
    os.umask(0o077)
    if len(sys.argv) > 1:
        return core.cli()
    try:
        from viewer_app import Viewer
    except (ImportError, ValueError) as error:
        print("Jump Viewer needs Python GObject, GTK 4 and libadwaita: " + str(error), file=sys.stderr)
        return 1
    core.DATA_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (core.DATA_ROOT / "desktop-panel.log").open("a") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
        return Viewer().run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
