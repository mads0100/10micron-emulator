import hashlib
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile


class CandidatePackagingTests(unittest.TestCase):
    def test_canonical_zip_platform_metadata_and_text_endings(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "canonical.zip"
            subprocess.run([sys.executable, "-B", str(root / "tools/build_candidate.py"), str(output)],
                           check=True, capture_output=True)
            with zipfile.ZipFile(output) as archive:
                for info in archive.infolist():
                    with self.subTest(member=info.filename, field="creator"):
                        self.assertEqual(info.create_system, 3, "host-dependent ZIP creator metadata")
                    with self.subTest(member=info.filename, field="line_endings"):
                        self.assertNotIn(b"\r\n", archive.read(info), "checkout-dependent text bytes")

    def test_pointing_validation_rejects_plausible_wrong_fields(self):
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("pointing_check", root / "compat/pointing_check.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        site = SimpleNamespace(status=0, statusSlew=False, statusSat="E", pierside="E",
                               raJNow=SimpleNamespace(hours=8.5), decJNow=SimpleNamespace(degrees=-20),
                               angularPosRA=SimpleNamespace(degrees=127.5),
                               angularPosDEC=SimpleNamespace(degrees=-20))
        self.assertTrue(module.pointing_matches(site, 8.5, -20, "E"))
        self.assertFalse(module.pointing_matches(site, 8.6, -20, "E"))
        self.assertFalse(module.pointing_matches(site, 8.5, -19, "E"))
        self.assertFalse(module.pointing_matches(site, 8.5, -20, "W"))
        site.statusSlew = True
        self.assertFalse(module.pointing_matches(site, 8.5, -20, "E"))
        site.statusSlew = False
        site.angularPosRA.degrees = 126
        self.assertFalse(module.pointing_matches(site, 8.5, -20, "E"))

    def test_probe_result_requires_success_and_expected_values(self):
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("native_probe_smoke", root / "compat/native_probe_smoke.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        good = "\n".join(("Product: 10micron GM1000HPS", "Firmware: 3.4", "Controller: Q-TYPE2016",
                          "RA hours: 3", "Dec degrees: 42", "Native pier: W", "Native status: 0 (tracking)",
                          "Slew or settling: 0", "Leap second: 0"))
        self.assertTrue(module.valid_probe_result(SimpleNamespace(returncode=0, stdout=good)))
        self.assertFalse(module.valid_probe_result(SimpleNamespace(returncode=1, stdout=good)))
        self.assertFalse(module.valid_probe_result(SimpleNamespace(returncode=0, stdout=good.replace("RA hours: 3", "RA hours: 4"))))

    def test_readme_local_links_and_documented_builder_exist(self):
        root = Path(__file__).resolve().parent.parent
        for document in root.glob("*.md"):
            for target in re.findall(r"\]\(([^)]+)\)", document.read_text(encoding="utf-8")):
                if target.startswith(("https://", "http://")):
                    continue
                self.assertTrue((root / target).is_file(), f"{document.name}: {target}")
        self.assertTrue((root / "tools/build_candidate.py").is_file())

    def test_exact_contents_and_reproducibility(self):
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("candidate_builder", root / "tools/build_candidate.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as directory:
            one, two = (Path(directory) / n for n in ("one.zip", "two.zip"))
            command = [sys.executable, "-B", str(root / "tools/build_candidate.py")]
            for output in (one, two):
                subprocess.run([*command, str(output)], check=True, capture_output=True)
            self.assertEqual(hashlib.sha256(one.read_bytes()).digest(), hashlib.sha256(two.read_bytes()).digest())
            with zipfile.ZipFile(one) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(set(archive.namelist()), {"10micron-candidate/" + n for n in builder.FILES})
                for name in builder.FILES:
                    self.assertEqual(archive.read("10micron-candidate/" + name), (root / name).read_bytes())
            self.assertNotEqual(subprocess.run([*command, str(one)], capture_output=True).returncode, 0)

    @unittest.skipUnless(os.name == "posix", "creating symlinks may require Windows privileges")
    def test_symlinked_parent_rejected(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory) / "source"
            shutil.copytree(root, copied)
            outside = Path(directory) / "outside"
            (copied / "examples").rename(outside)
            (copied / "examples").symlink_to(outside, target_is_directory=True)
            output = Path(directory) / "bad.zip"
            result = subprocess.run([sys.executable, "-B", str(copied / "tools/build_candidate.py"), str(output)],
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())

    @unittest.skipUnless(os.name == "nt", "native Windows directory junction regression")
    def test_windows_junction_within_root_rejected(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory) / "source"
            shutil.copytree(root, copied)
            private = copied / "unlisted-private-examples"
            (copied / "examples").rename(private)
            # Directory junctions normally require no symlink privilege. Keep the
            # target inside ROOT so resolved-containment alone cannot reject it.
            link = copied / "examples"
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(private)],
                                  capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr.decode(errors="replace"))
            try:
                output = Path(directory) / "bad.zip"
                result = subprocess.run([sys.executable, "-B", str(copied / "tools/build_candidate.py"),
                                         str(output)], capture_output=True)
                self.assertNotEqual(result.returncode, 0, "builder followed a junction into unlisted input")
                self.assertFalse(output.exists())
            finally:
                # Remove only the link; do not recurse into its target.
                os.rmdir(link)
