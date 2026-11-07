import unittest

from app.core.distro import (detect_os, family_from_binaries, family_from_tokens,
                             parse_os_release)
from app.core.models import UnsupportedOS
from tests.helpers import ScriptedExecutor

UBUNTU = '''NAME="Ubuntu"
VERSION_ID="24.04"
ID=ubuntu
ID_LIKE=debian
PRETTY_NAME="Ubuntu 24.04 LTS"
'''


class FamilyDetection(unittest.TestCase):
    def test_id_like_is_used(self):
        cases = [
            ("ubuntu", ["debian"], "debian"),
            ("linuxmint", ["ubuntu", "debian"], "debian"),
            ("rocky", ["rhel", "centos", "fedora"], "rhel"),
            ("amzn", ["fedora"], "rhel"),
            ("manjaro", ["arch"], "arch"),
            ("opensuse-leap", ["suse", "opensuse"], "suse"),
            ("sles", ["suse"], "suse"),
        ]
        for os_id, id_like, family in cases:
            with self.subTest(os_id=os_id):
                self.assertEqual(family_from_tokens(os_id, id_like), family)

    def test_plain_id_without_id_like(self):
        for os_id, family in [("debian", "debian"), ("fedora", "rhel"), ("arch", "arch"),
                              ("alpine", "alpine"), ("opensuse-tumbleweed", "suse")]:
            with self.subTest(os_id=os_id):
                self.assertEqual(family_from_tokens(os_id, []), family)

    def test_unknown(self):
        self.assertIsNone(family_from_tokens("templeos", []))

    def test_binary_fallback(self):
        self.assertEqual(family_from_binaries({"apk"}), "alpine")
        self.assertEqual(family_from_binaries({"dnf", "yum"}), "rhel")
        self.assertIsNone(family_from_binaries(set()))


class OsReleaseParsing(unittest.TestCase):
    def test_quotes_and_comments(self):
        data = parse_os_release('# comment\nID="alpine"\nVERSION_ID=3.20.1\nPRETTY_NAME="Alpine Linux v3.20"\n')
        self.assertEqual(data["ID"], "alpine")
        self.assertEqual(data["PRETTY_NAME"], "Alpine Linux v3.20")

    def test_detect_os_from_remote_output(self):
        ex = ScriptedExecutor([("os-release", 0, UBUNTU + "--LAS-BIN--\napt-get\n")])
        info = detect_os(ex)
        self.assertEqual((info.family, info.os_id, info.version), ("debian", "ubuntu", "24.04"))
        self.assertEqual(info.id_like, ("debian",))

    def test_detect_os_falls_back_to_binaries(self):
        ex = ScriptedExecutor([("os-release", 0, "--LAS-BIN--\npacman\n")])
        self.assertEqual(detect_os(ex).family, "arch")

    def test_detect_os_unsupported(self):
        ex = ScriptedExecutor([("os-release", 0, "ID=weird\n--LAS-BIN--\n")])
        with self.assertRaises(UnsupportedOS):
            detect_os(ex)


if __name__ == "__main__":
    unittest.main()
