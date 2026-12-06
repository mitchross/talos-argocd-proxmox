import unittest

from patchit import PatchError, apply_patch


class Visible(unittest.TestCase):
    def test_one_hunk(self):
        patch = "--- a/f\n+++ b/f\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n"
        self.assertEqual(apply_patch("a\nb\nc\n", patch), "a\nB\nc\n")

    def test_mismatch(self):
        with self.assertRaises(PatchError) as cm:
            apply_patch("a\nx\nc\n", "@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n")
        self.assertEqual(cm.exception.hunk, 1)

    def test_two_hunks(self):
        text = "".join(f"{i}\n" for i in range(10))
        patch = "@@ -1,2 +1,2 @@\n-0\n+zero\n 1\n@@ -9,2 +9,2 @@\n 8\n-9\n+nine\n"
        self.assertEqual(apply_patch(text, patch), text.replace("0\n", "zero\n", 1).replace("9\n", "nine\n"))
