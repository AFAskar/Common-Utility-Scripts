import argparse
import sys
from pathlib import Path
from bs4 import BeautifulSoup

DEFAULT_OUTPUT_FILE = 'hrefs.txt'
DEFAULT_PREFIX = 'https://'


def extract_hrefs(file_path, prefix=DEFAULT_PREFIX):
    """Extract hrefs from HTML file that start with the specified prefix."""
    with open(file_path, 'r', encoding='utf-8') as file:
        content = file.read()

    soup = BeautifulSoup(content, 'html.parser')
    hrefs = {a['href'] for a in soup.find_all('a', href=True) if a['href'].startswith(prefix)}

    return hrefs

def save_hrefs_to_file(hrefs, output_file=DEFAULT_OUTPUT_FILE):
    """Save hrefs to a text file, one per line."""
    with open(output_file, 'w', encoding='utf-8') as file:
        for href in hrefs:
            file.write(f"{href}\n")

def extract_to_file(html_file, output, prefix):
    try:
        hrefs = extract_hrefs(html_file, prefix)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Input file '{html_file}' not found.") from exc
    except ValueError as exc:
        raise ValueError(f"Cannot parse HTML in '{html_file}'.") from exc
    destination = Path(output)
    if destination.exists() and destination.samefile(html_file):
        raise ValueError("Input and output must be different files.")
    save_hrefs_to_file(hrefs, output)
    print(f"Successfully extracted {len(hrefs)} hrefs to {output}")
    print(f"Filtered for hrefs starting with: {prefix}")


def main():
    parser = argparse.ArgumentParser(description='Extract href links from HTML files')
    parser.add_argument('input_file', help='Path to the input HTML file')
    parser.add_argument('-o', '--output', default=DEFAULT_OUTPUT_FILE,
                       help=f'Output file for extracted hrefs (default: {DEFAULT_OUTPUT_FILE})')
    parser.add_argument('-p', '--prefix', default=DEFAULT_PREFIX,
                       help=f'URL prefix to filter hrefs (default: {DEFAULT_PREFIX})')

    args = parser.parse_args()

    try:
        extract_to_file(args.input_file, args.output, args.prefix)
    except (OSError, ValueError) as exc:
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
