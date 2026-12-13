import errno
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import chdir
from pathlib import Path
from unittest import mock

from typer.testing import CliRunner

from cli_tool import main as cli_main
from convert import pdf_converter

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"


class HrefExtractionTests(unittest.TestCase):
    def test_both_entry_points(self):
        for standalone in (False, True):
            with self.subTest(standalone=standalone), tempfile.TemporaryDirectory() as tmp, chdir(tmp):
                def run(source, dest=None):
                    if standalone:
                        args = [sys.executable, str(SRC_DIR / "extract/href_parser.py"), source]
                        if dest:
                            args.extend(["-o", dest, "-p", "http://"])
                        result = subprocess.run(args, text=True, capture_output=True)
                        return result.returncode, result.stderr
                    args = ["parse-href", source]
                    if dest:
                        args.extend([dest, "--prefix", "http://"])
                    result = CliRunner().invoke(cli_main.app, args)
                    return result.exit_code, result.stderr

                Path("in.html").write_text('<a href="https://a"></a><a href="http://b"></a>')
                self.assertEqual(run("in.html"), (0, ""))
                self.assertEqual(Path("hrefs.txt").read_text().strip(), "https://a")
                self.assertEqual(run("in.html", "out.txt"), (0, ""))
                self.assertEqual(Path("out.txt").read_text().strip(), "http://b")
                code, error = run("missing.html")
                self.assertEqual(code, 1)
                self.assertIn("not found", error)
                code, error = run("in.html", "missing/out.txt")
                self.assertEqual(code, 1)
                self.assertIn("out.txt", error)
                self.assertNotIn("Input file", error)

                original = '<a href="https://a">source</a>'
                Path("hrefs.txt").write_text(original)
                Path("alias.html").hardlink_to("hrefs.txt")
                for source in ("hrefs.txt", "alias.html"):
                    code, error = run(source)
                    self.assertEqual(code, 1)
                    self.assertIn("different files", error)
                    self.assertEqual(Path("hrefs.txt").read_text(), original)

                Path("bad.html").write_text("&#" + "9" * 5000 + ";")
                code, error = run("bad.html")
                self.assertEqual(code, 1)
                self.assertIn("Cannot parse HTML", error)
                self.assertNotIn("Traceback", error)
                self.assertEqual(Path("hrefs.txt").read_text(), original)


class OfficeDependencyAndPackagingTests(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()

    def test_missing_dependency_prevents_all_conversions(self):
        with (
            mock.patch.object(pdf_converter.sys, "platform", "win32"),
            mock.patch.object(pdf_converter, "_load_com_dependencies"),
            mock.patch.dict(sys.modules, {"docx2pdf": None}),
            mock.patch.object(pdf_converter, "convert_and_move") as convert,
        ):
            with self.assertRaises(pdf_converter.UnsupportedPlatformError):
                pdf_converter.process_files(["a.doc", "b.DOCX"], "PPT", "DOC")
            convert.assert_not_called()

    def test_docx_only_preflight_requires_win32com(self):
        with (
            mock.patch.object(pdf_converter.sys, "platform", "win32"),
            mock.patch.dict(sys.modules, {"win32com.client": None, "docx2pdf": mock.Mock()}),
            mock.patch.object(pdf_converter, "convert_and_move") as convert,
        ):
            with self.assertRaisesRegex(pdf_converter.UnsupportedPlatformError, "pywin32"):
                pdf_converter.process_files(["a.docx"], "PPT", "DOC")
            convert.assert_not_called()

    def test_conversion_failure_does_not_move_or_report_success(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(pdf_converter, "ensure_pdf_conversion_supported"),
            mock.patch.object(pdf_converter, "_load_docx_converter"),
            mock.patch.object(pdf_converter, "convert_docx_to_pdf", return_value=False),
            mock.patch.object(pdf_converter, "move_file") as move,
        ):
            (Path(tmp) / "test.docx").touch()
            result = self.runner.invoke(cli_main.app, ["convert-pdfs", tmp])
            self.assertEqual(result.exit_code, 1)
            self.assertNotIn("Done converting", result.output)
            move.assert_not_called()

    def test_pyproject_platform_markers_and_readme(self):
        pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        pyproject = tomllib.loads(pyproject_text)
        readme = pyproject["project"]["readme"]
        self.assertTrue((REPO_ROOT / readme).exists(), f"Missing readme file: {readme}")

        deps = pyproject["project"]["dependencies"]
        for pkg in ("comtypes", "docx2pdf", "pywin32"):
            matched = [d for d in deps if d.lower().startswith(pkg)]
            self.assertEqual(len(matched), 1, f"Expected one entry for {pkg}")
            self.assertIn("sys_platform == 'win32'", matched[0])

    def test_convert_pdfs_reports_unsupported_on_non_windows(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(pdf_converter.sys, "platform", "linux"),
        ):
            result = self.runner.invoke(cli_main.app, ["convert-pdfs", tmp])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("only supported on Windows", result.output)
        self.assertNotIn("Done converting files to PDF", result.output)

    def test_standalone_pdf_converter_help_and_unsupported_error(self):
        script = SRC_DIR / "convert" / "pdf_converter.py"
        proc_help = subprocess.run(
            [sys.executable, str(script), "--help"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc_help.returncode, 0, msg=proc_help.stderr)

        if sys.platform != "win32":
            with tempfile.TemporaryDirectory() as tmp:
                proc_run = subprocess.run(
                    [sys.executable, str(script), tmp],
                    check=False,
                    capture_output=True,
                    text=True,
                )
            self.assertNotEqual(proc_run.returncode, 0)
            self.assertIn("only supported on Windows", proc_run.stderr)

    def test_pdf_converter_functions_raise_unsupported_without_windows_or_deps(self):
        with mock.patch.object(pdf_converter.sys, "platform", "linux"):
            with self.assertRaises(pdf_converter.UnsupportedPlatformError):
                pdf_converter.process_files([], "PPT", "DOC")
            with self.assertRaises(pdf_converter.UnsupportedPlatformError):
                pdf_converter.convert_ppt_to_pdf("a.ppt", "a.pdf")
            with self.assertRaises(pdf_converter.UnsupportedPlatformError):
                pdf_converter.convert_doc_to_pdf("a.doc", "a.pdf")
            with self.assertRaises(pdf_converter.UnsupportedPlatformError):
                pdf_converter.convert_docx_to_pdf("a.docx", "a.pdf")

        blocked_modules = {
            "comtypes": None,
            "comtypes.client": None,
            "pythoncom": None,
            "docx2pdf": None,
        }
        with (
            mock.patch.object(pdf_converter.sys, "platform", "win32"),
            mock.patch.dict(sys.modules, blocked_modules),
        ):
            with self.assertRaises(pdf_converter.UnsupportedPlatformError):
                pdf_converter.convert_ppt_to_pdf("a.ppt", "a.pdf")
            with self.assertRaises(pdf_converter.UnsupportedPlatformError):
                pdf_converter.convert_docx_to_pdf("a.docx", "a.pdf")


class PdfConverterCollisionProtectionTests(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()

    @staticmethod
    def _fake_convert(src, pdf_path):
        Path(pdf_path).write_text(f"pdf-from:{Path(src).read_text()}", encoding="utf-8")
        return True

    def test_preflight_blocks_recursive_and_case_insensitive_archive_collisions(self):
        cases = [
            ("duplicate_docx", ("a/report.docx", "b/report.docx")),
            ("case_insensitive_pptx", ("a/Deck.PPTX", "b/deck.pptx")),
        ]
        for label, pair in cases:
            with (
                self.subTest(case=label),
                tempfile.TemporaryDirectory() as tmp,
                mock.patch.object(pdf_converter, "ensure_pdf_conversion_supported"),
                mock.patch.object(pdf_converter, "_load_com_dependencies"),
                mock.patch.object(pdf_converter, "_load_docx_converter"),
                mock.patch.object(pdf_converter, "convert_and_move") as convert,
            ):
                root = Path(tmp)
                (root / "ok.docx").write_text("ok", encoding="utf-8")
                for idx, rel in enumerate(pair):
                    path = root / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(f"v{idx}", encoding="utf-8")

                result = self.runner.invoke(cli_main.app, ["convert-pdfs", str(root)])
                self.assertEqual(result.exit_code, 1)
                self.assertIn("collision", result.output.lower())
                self.assertNotIn("Done converting", result.output)
                convert.assert_not_called()
                self.assertEqual((root / "ok.docx").read_text(encoding="utf-8"), "ok")
                for idx, rel in enumerate(pair):
                    self.assertEqual((root / rel).read_text(encoding="utf-8"), f"v{idx}")
                self.assertFalse((root / "DOC").exists())
                self.assertFalse((root / "PPT").exists())

    def test_preflight_blocks_same_stem_and_existing_targets_before_work(self):
        cases = [
            ("same_stem_doc_docx", {"report.doc": "d1", "report.docx": "d2"}),
            ("same_stem_case_ppt_pptx", {"Slide.PPT": "p1", "slide.pptx": "p2"}),
            ("existing_pdf", {"report.docx": "new", "report.pdf": "keep-pdf"}),
            ("existing_pdf_case_insensitive", {"report.docx": "new", "REPORT.PDF": "keep-pdf"}),
            ("existing_archive_exact", {"sub/report.docx": "new", "DOC/report.docx": "keep-doc"}),
            ("existing_archive_case", {"sub/report.docx": "new", "DOC/REPORT.DOCX": "keep-doc"}),
            ("archive_dir_is_file", {"report.docx": "new", "DOC": "not-a-dir"}),
        ]
        for label, files in cases:
            with (
                self.subTest(case=label),
                tempfile.TemporaryDirectory() as tmp,
                mock.patch.object(pdf_converter, "ensure_pdf_conversion_supported"),
                mock.patch.object(pdf_converter, "_load_com_dependencies"),
                mock.patch.object(pdf_converter, "_load_docx_converter"),
                mock.patch.object(pdf_converter, "convert_and_move") as convert,
            ):
                root = Path(tmp)
                (root / "other.docx").write_text("untouched", encoding="utf-8")
                for rel, content in files.items():
                    path = root / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(content, encoding="utf-8")

                with self.assertRaisesRegex(RuntimeError, "collision|not a directory|already exists"):
                    pdf_converter.convert_directory(root)

                convert.assert_not_called()
                self.assertEqual((root / "other.docx").read_text(encoding="utf-8"), "untouched")
                for rel, content in files.items():
                    self.assertEqual((root / rel).read_text(encoding="utf-8"), content)

    def test_rerun_excludes_default_and_custom_archive_directories(self):
        for custom in (False, True):
            with (
                self.subTest(custom=custom),
                tempfile.TemporaryDirectory() as tmp,
                mock.patch.object(pdf_converter, "ensure_pdf_conversion_supported"),
                mock.patch.object(pdf_converter, "_load_com_dependencies"),
                mock.patch.object(pdf_converter, "_load_docx_converter"),
                mock.patch.object(
                    pdf_converter, "convert_docx_to_pdf", side_effect=self._fake_convert
                ) as doc_conv,
                mock.patch.object(
                    pdf_converter, "convert_ppt_to_pdf", side_effect=self._fake_convert
                ) as ppt_conv,
            ):
                root = Path(tmp)
                ppt_dir = root / "custom_ppt" if custom else root / "PPT"
                doc_dir = root / "custom_doc" if custom else root / "DOC"
                kwargs = {"ppt_dir": ppt_dir, "doc_dir": doc_dir} if custom else {}

                (root / "a.docx").write_text("orig-doc", encoding="utf-8")
                (root / "s.pptx").write_text("orig-ppt", encoding="utf-8")
                pdf_converter.convert_directory(root, **kwargs)
                self.assertEqual((root / "a.pdf").read_text(encoding="utf-8"), "pdf-from:orig-doc")
                self.assertEqual((root / "s.pdf").read_text(encoding="utf-8"), "pdf-from:orig-ppt")
                self.assertEqual((doc_dir / "a.docx").read_text(encoding="utf-8"), "orig-doc")
                self.assertEqual((ppt_dir / "s.pptx").read_text(encoding="utf-8"), "orig-ppt")

                # Re-run with no new files ignores archived originals.
                doc_conv.reset_mock()
                ppt_conv.reset_mock()
                pdf_converter.convert_directory(root, **kwargs)
                doc_conv.assert_not_called()
                ppt_conv.assert_not_called()

                # Re-run with a new non-colliding file converts only the new file.
                (root / "sub").mkdir()
                (root / "sub" / "b.docx").write_text("second-doc", encoding="utf-8")
                pdf_converter.convert_directory(root, **kwargs)
                self.assertEqual(doc_conv.call_count, 1)
                self.assertEqual((doc_dir / "b.docx").read_text(encoding="utf-8"), "second-doc")
                self.assertEqual((doc_dir / "a.docx").read_text(encoding="utf-8"), "orig-doc")

                # Re-run with a new file matching an archived basename fails before conversion.
                doc_conv.reset_mock()
                (root / "sub" / "a.docx").write_text("newer-dup", encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "Archive destination already exists"):
                    pdf_converter.convert_directory(root, **kwargs)
                doc_conv.assert_not_called()
                self.assertEqual((doc_dir / "a.docx").read_text(encoding="utf-8"), "orig-doc")
                self.assertEqual((root / "sub" / "a.docx").read_text(encoding="utf-8"), "newer-dup")
                self.assertFalse((root / "sub" / "a.pdf").exists())

    def test_move_file_refuses_overwrites_and_supports_safe_cross_device_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest_dir = root / "DOC"
            dest_dir.mkdir()
            (dest_dir / "Report.docx").write_text("existing", encoding="utf-8")

            src_exact = root / "Report.docx"
            src_exact.write_text("incoming-exact", encoding="utf-8")
            self.assertFalse(pdf_converter.move_file(src_exact, dest_dir))
            self.assertEqual((dest_dir / "Report.docx").read_text(encoding="utf-8"), "existing")
            self.assertEqual(src_exact.read_text(encoding="utf-8"), "incoming-exact")

            src_case = root / "report.docx"
            src_case.write_text("incoming-case", encoding="utf-8")
            self.assertFalse(pdf_converter.move_file(src_case, dest_dir))
            self.assertEqual((dest_dir / "Report.docx").read_text(encoding="utf-8"), "existing")
            self.assertEqual(src_case.read_text(encoding="utf-8"), "incoming-case")

            if os.name != "nt":
                src_xdev = root / "moved.docx"
                src_xdev.write_text("xdev-data", encoding="utf-8")
                with mock.patch.object(
                    pdf_converter.os, "link", side_effect=OSError(errno.EXDEV, "cross-device")
                ):
                    self.assertTrue(pdf_converter.move_file(src_xdev, dest_dir))
                self.assertFalse(src_xdev.exists())
                self.assertEqual((dest_dir / "moved.docx").read_text(encoding="utf-8"), "xdev-data")

                # Even if a destination appears after the pre-check, os.link and open('xb') refuse overwrite.
                src_race = root / "race.docx"
                src_race.write_text("race-new", encoding="utf-8")
                (dest_dir / "race.docx").write_text("race-old", encoding="utf-8")
                with mock.patch.object(pdf_converter, "_find_existing_path", return_value=None):
                    self.assertFalse(pdf_converter.move_file(src_race, dest_dir))
                    with mock.patch.object(
                        pdf_converter.os, "link", side_effect=OSError(errno.EXDEV, "cross-device")
                    ):
                        self.assertFalse(pdf_converter.move_file(src_race, dest_dir))
                self.assertEqual((dest_dir / "race.docx").read_text(encoding="utf-8"), "race-old")
                self.assertEqual(src_race.read_text(encoding="utf-8"), "race-new")

    def test_standalone_main_exits_with_collision_error(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(pdf_converter, "ensure_pdf_conversion_supported"),
            mock.patch.object(pdf_converter, "_load_docx_converter"),
            mock.patch.object(pdf_converter, "convert_and_move") as convert,
            mock.patch.object(sys, "argv", ["pdf_converter.py", tmp]),
        ):
            root = Path(tmp)
            (root / "a").mkdir()
            (root / "b").mkdir()
            (root / "a" / "dup.docx").write_text("1", encoding="utf-8")
            (root / "b" / "dup.docx").write_text("2", encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                pdf_converter.main()
            self.assertIn("Error:", str(ctx.exception))
            self.assertIn("collision", str(ctx.exception).lower())
            convert.assert_not_called()


class OverlappingCommandConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()

    def test_sort_by_extension_uses_runtime_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "sample.txt").write_text("data", encoding="utf-8")

            with chdir(tmp_path):
                result = self.runner.invoke(cli_main.app, ["sort-by-extension", "txt"])

            self.assertEqual(result.exit_code, 0, msg=result.output)
            self.assertTrue((tmp_path / "Sorted-Files" / "sample.txt").exists())
            self.assertFalse((tmp_path / "sample.txt").exists())

    def test_extract_pdf_links_stdout_message_does_not_say_to_none(self):
        with mock.patch.object(
            cli_main.pdf_link_extractor,
            "extract_links_from_pdf",
            return_value=["https://example.com"],
        ):
            result = self.runner.invoke(
                cli_main.app, ["extract-pdf-links", "dummy.pdf"]
            )

        self.assertEqual(result.exit_code, 0, msg=result.output)
        self.assertIn("https://example.com", result.output)
        self.assertNotIn("to None", result.output)


if __name__ == "__main__":
    unittest.main()
