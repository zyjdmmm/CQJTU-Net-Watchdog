# -*- coding: utf-8 -*-
"""Generate the unified tray/application icon assets for the Windows builds."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import icon_render  # noqa: E402


def main():
    icon_render.generate_all()


if __name__ == "__main__":
    main()