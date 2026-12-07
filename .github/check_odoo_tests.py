# -*- coding: utf-8 -*-
"""Fail the job unless the Odoo log reports zero test failures."""

import re
import sys

SUMMARY = re.compile(r"(\d+) failed, (\d+) error\(s\)")


def main():
    log_path, exit_path = sys.argv[1], sys.argv[2]
    log = open(log_path, encoding="utf-8", errors="replace").read()
    try:
        exit_code = int(open(exit_path, encoding="utf-8").read().strip() or "1")
    except ValueError:
        exit_code = 1

    matches = SUMMARY.findall(log)
    if not matches:
        print("No Odoo test summary found.")
        print("\n".join(log.splitlines()[-150:]))
        return 1

    failed, errors = (int(value) for value in matches[-1])
    print("Odoo summary: %s failed, %s error(s). Process exit: %s" % (failed, errors, exit_code))
    if failed or errors or exit_code:
        print("\n".join(log.splitlines()[-200:]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
