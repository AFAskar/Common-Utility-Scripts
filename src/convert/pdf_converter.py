import argparse
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed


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
        from docx2pdf import convert as docx_convert
    except ImportError as exc:
        raise UnsupportedPlatformError(
            "DOCX-to-PDF conversion requires 'docx2pdf' on Windows."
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


def move_file(original_path, new_directory):
    try:
        if not os.path.exists(new_directory):
            os.makedirs(new_directory)
        shutil.move(
            original_path, os.path.join(new_directory, os.path.basename(original_path))
        )
        return True
    except Exception as e:
        print(f"Failed to move file {original_path} to {new_directory}: {e}")
        return False


def process_files(file_list, ppt_dir, doc_dir):
    ensure_pdf_conversion_supported()
    file_list = list(file_list)
    extensions = {os.path.splitext(path)[1].lower() for path in file_list}
    # No conversions or moves until all required packages are available.
    if extensions & {".doc", ".ppt", ".pptx"}:
        _load_com_dependencies()
    if ".docx" in extensions:
        _load_docx_converter()
    with ThreadPoolExecutor(max_workers=1) as executor:
        futures = []
        for file_path in file_list:
            file_name, file_extension = os.path.splitext(file_path)
            pdf_path = file_name + ".pdf"

            if file_extension.lower() in [".ppt", ".pptx"]:
                futures.append(
                    executor.submit(
                        convert_and_move, file_path, pdf_path, ppt_dir, "ppt"
                    )
                )
            elif file_extension.lower() in [".doc", ".docx"]:
                futures.append(
                    executor.submit(
                        convert_and_move, file_path, pdf_path, doc_dir, "doc"
                    )
                )

        for future in as_completed(futures):
            future.result()  # Handle exceptions if needed


def convert_and_move(file_path, pdf_path, new_directory, file_type):
    if file_type == "ppt":
        if convert_ppt_to_pdf(file_path, pdf_path):
            move_file(file_path, new_directory)
    elif file_type == "doc":
        if file_path.lower().endswith(".doc"):
            if convert_doc_to_pdf(file_path, pdf_path):
                move_file(file_path, new_directory)
        elif file_path.lower().endswith(".docx"):
            if convert_docx_to_pdf(file_path, pdf_path):
                move_file(file_path, new_directory)


def convert_directory(directory, ppt_dir=None, doc_dir=None):
    ensure_pdf_conversion_supported()
    files = [os.path.join(root, name) for root, _, names in os.walk(directory) for name in names]
    process_files(files, ppt_dir or os.path.join(directory, "PPT"), doc_dir or os.path.join(directory, "DOC"))


def main():
    parser = argparse.ArgumentParser(description="Convert PPT/DOC files to PDF.")
    parser.add_argument("directory", help="Directory to search for files")
    args = parser.parse_args()
    try:
        convert_directory(args.directory)
    except UnsupportedPlatformError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
