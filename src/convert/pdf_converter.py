import argparse
import errno
import os
import shutil
import sys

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


def _path_key(path):
    return os.path.normpath(os.path.abspath(path)).casefold()


def _dir_entries(directory, cache=None):
    key = os.path.normpath(os.path.abspath(directory))
    if cache is not None and key in cache:
        return cache[key]
    try:
        entries = {name.casefold(): name for name in sorted(os.listdir(key))}
    except OSError:
        entries = {}
    if cache is not None:
        cache[key] = entries
    return entries


def _find_existing_path(path, cache=None):
    abs_path = os.path.normpath(os.path.abspath(path))
    if os.path.lexists(abs_path):
        return abs_path
    parent, name = os.path.split(abs_path)
    if not name or not parent or parent == abs_path:
        return None
    if os.path.isdir(parent):
        lookup_dir = parent
    else:
        lookup_dir = _find_existing_path(parent, cache)
        if not lookup_dir or not os.path.isdir(lookup_dir):
            return None
    existing_name = _dir_entries(lookup_dir, cache).get(name.casefold())
    if existing_name is not None:
        return os.path.join(lookup_dir, existing_name)
    return None


def _move_without_overwrite(src, dst):
    if os.name == "nt":
        try:
            os.rename(src, dst)
            return
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
    else:
        link_kwargs = (
            {"follow_symlinks": False}
            if os.link in os.supports_follow_symlinks
            else {}
        )
        try:
            os.link(src, dst, **link_kwargs)
        except OSError as exc:
            if exc.errno not in {
                errno.EXDEV,
                errno.EPERM,
                errno.ENOTSUP,
                errno.EOPNOTSUPP,
            }:
                raise
        else:
            try:
                os.unlink(src)
            except BaseException:
                os.unlink(dst)
                raise
            return

    created = False
    try:
        with open(src, "rb") as src_file, open(dst, "xb") as dst_file:
            created = True
            shutil.copyfileobj(src_file, dst_file)
        shutil.copystat(src, dst)
        os.unlink(src)
    except BaseException:
        if created and os.path.lexists(dst):
            os.unlink(dst)
        raise


def move_file(original_path, new_directory):
    try:
        if not os.path.lexists(original_path):
            raise FileNotFoundError(original_path)
        blocking_dir = _existing_non_dir_ancestor(new_directory)
        if blocking_dir is not None:
            raise FileExistsError(
                f"Destination directory path is not a directory: {blocking_dir}"
            )
        dest_path = os.path.join(new_directory, os.path.basename(original_path))
        existing_dest = _find_existing_path(dest_path)
        if existing_dest is not None:
            raise FileExistsError(f"Destination already exists: {existing_dest}")
        os.makedirs(new_directory, exist_ok=True)
        _move_without_overwrite(original_path, dest_path)
        return True
    except Exception as e:
        print(f"Failed to move file {original_path} to {new_directory}: {e}")
        return False


def _build_plan(file_list, ppt_dir, doc_dir):
    plan = []
    for file_path in file_list:
        stem, ext = os.path.splitext(file_path)
        extension = ext.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            continue
        dest_dir = ppt_dir if extension in {".ppt", ".pptx"} else doc_dir
        pdf_path = stem + ".pdf"
        dest_path = os.path.join(dest_dir, os.path.basename(file_path))
        plan.append((file_path, pdf_path, dest_dir, dest_path, extension))
    return plan


def _existing_non_dir_ancestor(path, cache=None):
    cur = os.path.normpath(os.path.abspath(path))
    while True:
        existing = _find_existing_path(cur, cache)
        if existing is not None:
            return None if os.path.isdir(existing) else existing
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def _preflight_collisions(plan):
    dir_cache = {}
    conflicts = []
    seen_dest_dirs = set()
    planned_pdfs = {}
    planned_dests = {}

    for file_path, pdf_path, dest_dir, dest_path, _ in plan:
        dest_dir_key = _path_key(dest_dir)
        if dest_dir_key not in seen_dest_dirs:
            seen_dest_dirs.add(dest_dir_key)
            blocking_path = _existing_non_dir_ancestor(dest_dir, dir_cache)
            if blocking_path is not None:
                conflicts.append(
                    f"Archive destination path is not a directory: {blocking_path}"
                )

        pdf_key = _path_key(pdf_path)
        if pdf_key in planned_pdfs:
            conflicts.append(
                f"PDF output collision for {pdf_path}: {planned_pdfs[pdf_key]} and {file_path}"
            )
        else:
            planned_pdfs[pdf_key] = file_path
            existing_pdf = _find_existing_path(pdf_path, dir_cache)
            if existing_pdf is not None:
                conflicts.append(
                    f"PDF output already exists for {file_path}: {existing_pdf}"
                )

        dest_key = _path_key(dest_path)
        if dest_key in planned_dests:
            conflicts.append(
                f"Archive destination collision for {dest_path}: {planned_dests[dest_key]} and {file_path}"
            )
        else:
            planned_dests[dest_key] = file_path
            existing_dest = _find_existing_path(dest_path, dir_cache)
            if existing_dest is not None:
                conflicts.append(
                    f"Archive destination already exists for {file_path}: {existing_dest}"
                )

    if conflicts:
        raise RuntimeError(
            "Cannot convert files due to output or archive collisions:\n"
            + "\n".join(f"- {conflict}" for conflict in conflicts)
        )


def process_files(file_list, ppt_dir, doc_dir):
    ensure_pdf_conversion_supported()
    plan = _build_plan(file_list, ppt_dir, doc_dir)
    extensions = {item[4] for item in plan}
    # No conversions or moves until all required packages are available.
    if extensions & {".doc", ".ppt", ".pptx"}:
        _load_com_dependencies()
    if ".docx" in extensions:
        _load_docx_converter()
    _preflight_collisions(plan)
    # Keep Office on the same COM-initialized thread as its imports.
    for file_path, pdf_path, dest_dir, _, extension in plan:
        if not convert_and_move(file_path, pdf_path, dest_dir, extension):
            raise RuntimeError(f"Conversion or move failed for {file_path}")


def convert_and_move(file_path, pdf_path, new_directory, extension):
    convert = {".doc": convert_doc_to_pdf, ".docx": convert_docx_to_pdf}.get(
        extension, convert_ppt_to_pdf
    )
    return convert(file_path, pdf_path) and move_file(file_path, new_directory)


def convert_directory(directory, ppt_dir=None, doc_dir=None):
    ensure_pdf_conversion_supported()
    ppt_dir = ppt_dir or os.path.join(directory, "PPT")
    doc_dir = doc_dir or os.path.join(directory, "DOC")
    excluded = {_path_key(ppt_dir), _path_key(doc_dir)}
    files = []
    for root, dirs, names in os.walk(directory):
        dirs[:] = sorted(
            d for d in dirs if _path_key(os.path.join(root, d)) not in excluded
        )
        files.extend(os.path.join(root, name) for name in sorted(names))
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
