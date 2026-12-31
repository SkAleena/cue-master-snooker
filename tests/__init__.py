"""Test package for Cue Master Snooker Academy.

Tests talk to a real MySQL database. Set CMS_TEST_DB=1 only when pointing at a
development/test database so production customer data can never be touched.
"""

import os
import unittest


def require_test_db():
    if os.getenv("CMS_TEST_DB") != "1":
        raise unittest.SkipTest("Set CMS_TEST_DB=1 to run tests against a dedicated test MySQL database.")
