#!/usr/bin/env python3
"""
Migrate tests from requests_mock to respx/httpx_mock.
Usage:
  python migrate_requests_mock_to_respx.py [--dry-run] [tests_directory]
"""
import argparse
import re
import sys
from pathlib import Path

def migrate_content(content: str) -> str:
    # Remove requests_mock import lines
    content = re.sub(r'^[ \t]*from\s+requests_mock\s+import\s+Mocker\s*$(?:\r?\n)?', '', content, flags=re.MULTILINE)

    # Replace fixture parameter name in test definitions
    content = re.sub(r'\bdef\s+(test_[^(]*\()\s*reqmock\b', r'def \1httpx_mock', content)

    # Replace any other occurrences of reqmock parameter in function signatures
    content = re.sub(r'\(\s*([^)]*?),\s*reqmock\b', r'(\1, httpx_mock', content)

    # Replace reqmock.* calls with httpx_mock.*.respond(...)
    def repl(match):
        method = match.group('method')
        url = match.group('url')
        rest = match.group('rest') or ''
        # Extract the /v2... portion
        m2 = re.search("(/v2[^\"']*)", url)
        if m2:
            url_literal = f'"{m2.group(1)}"'
        else:
            url_literal = url
        return f'httpx_mock.{method}({url_literal}).respond{rest}'

    content = re.sub(
        r'reqmock\.(?P<method>get|post|patch|delete)\(\s*(?P<url>f?["\'][^,\)]+["\'])(?P<rest>\s*,\s*(?:text|json)\s*=.*?\))',
        repl,
        content,
        flags=re.DOTALL
    )

    return content


def migrate_file(path: Path, dry_run: bool = False):
    content = path.read_text()
    new_content = migrate_content(content)
    if content != new_content:
        if dry_run:
            print(f'[Dry-run] Would migrate {path}')
        else:
            path.write_text(new_content)
            print(f'Migrated {path}')


def main():
    parser = argparse.ArgumentParser(description='Migrate tests from requests_mock to httpx/respx')
    parser.add_argument('--dry-run', action='store_true', help='Show changes without writing')
    parser.add_argument('directory', nargs='?', default=Path(__file__).parent.parent / 'tests',
                        help='Root tests directory (default: project/tests)')
    args = parser.parse_args()

    root = Path(args.directory)
    if not root.exists():
        print(f'Error: directory {root} does not exist', file=sys.stderr)
        sys.exit(1)

    for path in root.rglob('test_*.py'):
        migrate_file(path, dry_run=args.dry_run)

    print('Migration complete.')

if __name__ == '__main__':
    main()
