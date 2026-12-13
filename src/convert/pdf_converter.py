import argparse
import errno
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

SUPPORTED_EXTENSIONS = {".ppt", ".pptx", ".doc", ".docx"}


class UnsupportedPlatformError(RuntimeError):
    """Raised when Office-to-PDF conversion is not supported on this platform."""


def ensure_pdf_conversion_supported():
    """Verify Office-to-PDF conversion is supported in the current environment."""
    if sys.platform != "win32":
        raise UnsupportedPlatformError(
            f"Office-to-PDF conversion is only supported on Windows (current platform: {sys.platform}). "
            "It requires Microsoft Office and Windows-only packages (comtypes, docx2pdf, pywin32)."
        )


def _load_com_dependencies():
    ensure_pdf_conversion_supported()
    try:
        import comtypes.client
        import pythoncom
    except ImportError as exc:
        raise UnsupportedPlatformError(
            "Office-to-PDF conversion requires 'comtypes' and 'pywin32' on Windows."
        ) from exc
    return comtypes.client, pythoncom


def _load_docx_converter():
    ensure_pdf_conversion_supported()
    try:
        import win32com.client  # noqa: F401 - docx2pdf otherwise defers this import
        from docx2pdf import convert as docx_convert
    except ImportError as exc:
        raise UnsupportedPlatformError(
            "DOCX-to-PDF conversion requires 'docx2pdf' and 'pywin32' on Windows."
        ) from exc
    return docx_convert


def convert_ppt_to_pdf(ppt_path, pdf_path):
    comtypes_client, pythoncom = _load_com_dependencies()
    powerpoint = None
    com_initialized = False
    try:
        pythoncom.CoInitialize()  # Initialize COM library in this thread
        com_initialized = True
        print(f"Converting {ppt_path} to {pdf_path}")
        ppt_path = os.path.abspath(ppt_path)
        pdf_path = os.path.abspath(pdf_path)
        powerpoint = comtypes_client.CreateObject("Powerpoint.Application")
        powerpoint.Visible = 1  # Make PowerPoint visible
        powerpoint.DisplayAlerts = False  # Disable alerts
        deck = powerpoint.Presentations.Open(ppt_path)
        deck.SaveAs(pdf_path, 32)  # 32 is the formatType for pdf
        deck.Close()
        return True
    except Exception as e:
        print(f"Failed to convert PowerPoint {ppt_path} to PDF: {e}")
        return False
    finally:
        if powerpoint is not None:
            powerpoint.Quit()
        if com_initialized:
            pythoncom.CoUninitialize()  # Uninitialize COM library in this thread


def convert_docx_to_pdf(docx_path, pdf_path):
    docx_convert = _load_docx_converter()
    try:
        print(f"Converting {docx_path} to {pdf_path}")
        docx_path = os.path.abspath(docx_path)
        pdf_path = os.path.abspath(pdf_path)
        docx_convert(docx_path, pdf_path)
        return True
    except Exception as e:
        print(f"Failed to convert DOCX {docx_path} to PDF: {e}")
        return False


def convert_doc_to_pdf(doc_path, pdf_path):
    comtypes_client, pythoncom = _load_com_dependencies()
    word = None
    com_initialized = False
    try:
        pythoncom.CoInitialize()  # Initialize COM library in this thread
        com_initialized = True
        print(f"Converting {doc_path} to {pdf_path}")
        doc_path = os.path.abspath(doc_path)
        pdf_path = os.path.abspath(pdf_path)
        word = comtypes_client.CreateObject("Word.Application")
        word.Visible = 0
        word.DisplayAlerts = 0
        doc = word.Documents.Open(doc_path)
        doc.SaveAs(pdf_path, FileFormat=17)  # 17 is the formatType for pdf
        doc.Close()
        return True
    except Exception as e:
        print(f"Failed to convert DOC {doc_path} to PDF: {e}")
        return False
    finally:
        if word is not None:
            word.Quit()
        if com_initialized:
            pythoncom.CoUninitialize()  # Uninitialize COM library in this thread


def _move_without_overwrite(src, dst):
    # Windows rename refuses existing targets. POSIX rename replaces them.
    try:
        if os.name == "nt":
            os.rename(src, dst)
            return
        os.link(src, dst)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        with open(src, "rb") as source, open(dst, "xb") as target:
            try:
                shutil.copyfileobj(source, target)
                target.flush()
            except OSError:
                target.close()
                os.unlink(dst)
                raise
        shutil.copystat(src, dst)
    os.unlink(src)


def move_file(original_path, new_directory):
    try:
        directory = Path(new_directory)
        directory.mkdir(parents=True, exist_ok=True)
        _move_without_overwrite(original_path, directory / Path(original_path).name)
        return True
    except OSError as exc:
        print(f"Failed to move {original_path} to {new_directory}: {exc}", file=sys.stderr)
        return False


def _check_targets(plan):
    # Check the entire batch before opening Office, including same-stem PDFs.
    planned = {}
    for source, pdf, archive in plan:
        for target in (pdf, archive / source.name):
            key = str(target.absolute()).casefold()
            if key in planned:
                raise RuntimeError(f"Output collision at {target}: {planned[key]} and {source}")
            if os.path.lexists(target):
                raise RuntimeError(f"Output already exists: {target}")
            planned[key] = source
    for archive in {entry[2] for entry in plan}:
        for directory in (archive, *archive.parents):
            if str(directory.absolute()).casefold() in planned:
                raise RuntimeError(f"Archive directory collides with planned file: {directory}")
            if os.path.lexists(directory):
                if not directory.is_dir():
                    raise RuntimeError(f"Archive path is not a directory: {directory}")
                break


def process_files(file_list, ppt_dir, doc_dir):
    ensure_pdf_conversion_supported()
    plan = []
    for source in map(Path, file_list):
        ext = source.suffix.lower()
        if ext in SUPPORTED_EXTENSIONS:
            archive = ppt_dir if ext in {".ppt", ".pptx"} else doc_dir
            plan.append((source, source.with_suffix(".pdf"), Path(archive)))

    _check_targets(plan)
    extensions = {source.suffix.lower() for source, _, _ in plan}
    if extensions & {".doc", ".ppt", ".pptx"}:
        _load_com_dependencies()
    if ".docx" in extensions:
        _load_docx_converter()
    for source, pdf, archive in plan:
        if not convert_and_move(source, pdf, archive, source.suffix.lower()):
            raise RuntimeError(f"Conversion or move failed for {source}")


def convert_and_move(file_path, pdf_path, new_directory, extension):
    convert = {".doc": convert_doc_to_pdf, ".docx": convert_docx_to_pdf}.get(
        extension, convert_ppt_to_pdf
    )
    # Office can replace an existing PDF. Publish without overwriting a file
    # that appeared after preflight, then archive the original.
    try:
        with TemporaryDirectory(dir=Path(pdf_path).parent) as tmp:
            staged = Path(tmp) / Path(pdf_path).name
            if not convert(str(file_path), str(staged)):
                return False
            _move_without_overwrite(staged, pdf_path)
    except OSError as exc:
        raise RuntimeError(f"Cannot publish {pdf_path}: {exc}") from exc
    if not move_file(file_path, new_directory):
        raise RuntimeError(f"PDF saved to {pdf_path}. Original retained at {file_path}. "
                           "Check the archive destination and move the original manually.")
    return True


def convert_directory(directory, ppt_dir=None, doc_dir=None):
    ensure_pdf_conversion_supported()
    ppt_dir = Path(ppt_dir or Path(directory) / "PPT").resolve()
    doc_dir = Path(doc_dir or Path(directory) / "DOC").resolve()
    def traversal_error(exc):
        raise RuntimeError(f"Cannot read input directory: {exc}") from exc

    files = []
    for root, dirs, names in Path(directory).walk(on_error=traversal_error):
        dirs[:] = [d for d in dirs if (root / d).resolve() not in {ppt_dir, doc_dir}]
        files.extend(root / name for name in names)
    process_files(files, ppt_dir, doc_dir)


def main():
    parser = argparse.ArgumentParser(description="Convert PPT/DOC files to PDF.")
    parser.add_argument("directory", help="Directory to search for files")
    args = parser.parse_args()
    try:
        convert_directory(args.directory)
    except RuntimeError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
