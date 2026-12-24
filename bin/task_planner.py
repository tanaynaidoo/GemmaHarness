#!/usr/bin/env python3
import os
import sys

LIB_DIR = os.path.join(os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'lib')
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import harness_group_ui as hgui


def main() -> int:
    args = sys.argv[1:]
    cmd = ' '.join(args).strip() if args else '/plan10 1 v10_g15'
    if not cmd.startswith('/'):
        cmd = '/plan10 ' + cmd
    print(hgui.handle_v10_planner_command(cmd))
    return 0


if __name__ == '__main__':
    sys.exit(main())
