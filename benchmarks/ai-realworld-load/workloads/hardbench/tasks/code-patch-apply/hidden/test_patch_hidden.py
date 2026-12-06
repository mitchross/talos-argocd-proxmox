import unittest

from patchit import PatchError, apply_patch

BASE = "".join(f"line {i}\n" for i in range(1, 21))


def lines(*nums):
    return "".join(f"line {i}\n" for i in nums)


class Hunks(unittest.TestCase):
    def test_two_hunks_shift_line_numbers(self):
        patch = ("--- a/f\n+++ b/f\n"
                 "@@ -2,3 +2,5 @@\n line 2\n+new a\n+new b\n line 3\n line 4\n"
                 "@@ -10,3 +12,2 @@ def section():\n line 10\n-line 11\n line 12\n")
        want = BASE.replace("line 2\n", "line 2\nnew a\nnew b\n").replace("line 11\n", "")
        self.assertEqual(apply_patch(BASE, patch), want)

    def test_offset_is_found_and_carried_forward(self):
        moved = "extra 1\nextra 2\nextra 3\n" + BASE
        patch = ("@@ -5,3 +5,3 @@\n line 5\n-line 6\n+LINE 6\n line 7\n"
                 "@@ -15,3 +15,3 @@\n line 15\n-line 16\n+LINE 16\n line 17\n")
        want = moved.replace("line 6\n", "LINE 6\n").replace("line 16\n", "LINE 16\n")
        self.assertEqual(apply_patch(moved, patch), want)

    def test_nearest_match_wins(self):
        text = "x\na\nb\nc\ny\ny\ny\ny\na\nb\nc\nz\n"
        patch = "@@ -9,3 +9,3 @@\n a\n-b\n+B\n c\n"
        self.assertEqual(apply_patch(text, patch), "x\na\nb\nc\ny\ny\ny\ny\na\nB\nc\nz\n")
        patch2 = "@@ -3,3 +3,3 @@\n a\n-b\n+B\n c\n"
        self.assertEqual(apply_patch(text, patch2), "x\na\nB\nc\ny\ny\ny\ny\na\nb\nc\nz\n")

    def test_hunks_may_not_overlap_or_go_backwards(self):
        patch = ("@@ -5,2 +5,2 @@\n-line 5\n+LINE 5\n line 6\n"
                 "@@ -3,2 +3,2 @@\n-line 3\n+LINE 3\n line 4\n")
        with self.assertRaises(PatchError) as cm:
            apply_patch(BASE, patch)
        self.assertEqual(cm.exception.hunk, 2)

    def test_mismatch_names_the_hunk(self):
        patch = ("@@ -1,2 +1,2 @@\n-line 1\n+LINE 1\n line 2\n"
                 "@@ -8,2 +8,2 @@\n line 8\n-line nine\n+LINE 9\n")
        with self.assertRaises(PatchError) as cm:
            apply_patch(BASE, patch)
        self.assertEqual(cm.exception.hunk, 2)

    def test_omitted_counts_and_zero_context_insert(self):
        self.assertEqual(apply_patch(lines(1, 2, 3), "@@ -2 +2 @@\n-line 2\n+two\n"), "line 1\ntwo\nline 3\n")
        self.assertEqual(apply_patch(lines(1, 2, 3), "@@ -2,0 +3,2 @@\n+in a\n+in b\n"),
                         "line 1\nline 2\nin a\nin b\nline 3\n")
        self.assertEqual(apply_patch(lines(1, 2), "@@ -0,0 +1 @@\n+top\n"), "top\nline 1\nline 2\n")


class Lines(unittest.TestCase):
    def test_removed_lines_that_look_like_headers(self):
        text = "SELECT 1;\n-- old comment\n++counter;\nSELECT 2;\n"
        patch = ("--- a/q.sql\n+++ b/q.sql\n@@ -1,4 +1,4 @@\n SELECT 1;\n--- old comment\n+-- new comment\n"
                 " ++counter;\n SELECT 2;\n")
        self.assertEqual(apply_patch(text, patch), "SELECT 1;\n-- new comment\n++counter;\nSELECT 2;\n")

    def test_blank_context_line_without_space(self):
        text = "a\n\nb\n"
        self.assertEqual(apply_patch(text, "@@ -1,3 +1,3 @@\n a\n\n-b\n+B\n"), "a\n\nB\n")

    def test_crlf_is_content(self):
        text = "one\r\ntwo\r\nthree\r\n"
        self.assertEqual(apply_patch(text, "@@ -1,3 +1,3 @@\n one\r\n-two\r\n+TWO\r\n three\r\n"),
                         "one\r\nTWO\r\nthree\r\n")
        with self.assertRaises(PatchError):
            apply_patch(text, "@@ -1,3 +1,3 @@\n one\n-two\n+TWO\n three\n")

    def test_bad_counts_and_garbage(self):
        for patch in ("@@ -1,3 +1,3 @@\n line 1\n-line 2\n+X\n", "@@ -1,2 +1,2 @@\n line 1\n?line 2\n+x\n", "no hunks\n"):
            with self.subTest(patch=patch):
                with self.assertRaises(PatchError):
                    apply_patch(BASE, patch)

    def test_new_file_and_delete_everything(self):
        self.assertEqual(apply_patch("", "--- /dev/null\n+++ b/n\n@@ -0,0 +1,2 @@\n+a\n+b\n"), "a\nb\n")
        self.assertEqual(apply_patch("a\nb\n", "--- a/n\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-a\n-b\n"), "")


class NoNewline(unittest.TestCase):
    def test_add_final_newline(self):
        patch = "@@ -2,2 +2,2 @@\n line 2\n-line 3\n\\ No newline at end of file\n+line 3\n"
        self.assertEqual(apply_patch("line 1\nline 2\nline 3", patch), "line 1\nline 2\nline 3\n")

    def test_drop_final_newline(self):
        patch = "@@ -2,2 +2,2 @@\n line 2\n-line 3\n+line 3\n\\ No newline at end of file\n"
        self.assertEqual(apply_patch(lines(1, 2, 3), patch), "line 1\nline 2\nline 3")

    def test_change_last_line_keeping_no_newline(self):
        patch = ("@@ -2,2 +2,2 @@\n line 2\n-line 3\n\\ No newline at end of file\n+LINE 3\n"
                 "\\ No newline at end of file\n")
        self.assertEqual(apply_patch("line 1\nline 2\nline 3", patch), "line 1\nline 2\nLINE 3")

    def test_context_marker_keeps_missing_newline(self):
        patch = "@@ -1,3 +1,3 @@\n-line 1\n+LINE 1\n line 2\n line 3\n\\ No newline at end of file\n"
        self.assertEqual(apply_patch("line 1\nline 2\nline 3", patch), "LINE 1\nline 2\nline 3")

    def test_untouched_end_keeps_missing_newline(self):
        self.assertEqual(apply_patch("a\nb\nc\nd\ne\nf", "@@ -1,2 +1,2 @@\n-a\n+A\n b\n"), "A\nb\nc\nd\ne\nf")

    def test_marker_must_match_the_file(self):
        patch = "@@ -2,2 +2,2 @@\n line 2\n-line 3\n\\ No newline at end of file\n+LINE 3\n"
        with self.assertRaises(PatchError) as cm:
            apply_patch(lines(1, 2, 3), patch)
        self.assertEqual(cm.exception.hunk, 1)
        unmarked = "@@ -2,2 +2,2 @@\n line 2\n-line 3\n+LINE 3\n"
        with self.assertRaises(PatchError):
            apply_patch("line 1\nline 2\nline 3", unmarked)

    def test_marker_line_ends_a_complete_hunk(self):
        patch = ("@@ -1,2 +1,2 @@\n-a\n+A\n b\n\\ No newline at end of file\n"
                 "trailing junk that is not part of any hunk\n")
        self.assertEqual(apply_patch("a\nb", patch), "A\nb")
