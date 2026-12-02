import unittest

from app.dumps import should_restore


class RestoreTests(unittest.TestCase):
    def test_restores_only_when_dump_exists_and_schema_is_missing(self):
        self.assertTrue(should_restore(True, False))
        self.assertFalse(should_restore(True, True))
        self.assertFalse(should_restore(False, False))
        self.assertFalse(should_restore(False, True))
