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
