try:
    import pymupdf as fitz  # PyMuPDF
except ImportError:
    import fitz  # PyMuPDF
import argparse
from pathlib import Path

def extract_links_from_pdf(pdf_path):
    # Open the PDF file
    links = []
    with fitz.open(pdf_path) as pdf_document:
        # Iterate through each page
        for page_num in range(len(pdf_document)):
            page = pdf_document.load_page(page_num)
            link_dicts = page.get_links()

            # Extract the URI from each link
            for link in link_dicts:
                if 'uri' in link:
                    links.append(link['uri'])

    return links


def extract_to_file(pdf_path, output):
    destination = Path(output)
    if destination.exists() and destination.samefile(pdf_path):
        raise ValueError("Input and output must be different files.")
    links = extract_links_from_pdf(pdf_path)
    destination.write_text("".join(f"{link}\n" for link in links), encoding="utf-8")
    return len(links)


def main():
    parser = argparse.ArgumentParser(description="Extract links from a PDF file.")
    parser.add_argument('-i', '--input', required=True, help="Input PDF file path")
    parser.add_argument('-o', '--output', required=True, help="Output text file path")

    args = parser.parse_args()

    try:
        extract_to_file(args.input, args.output)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
