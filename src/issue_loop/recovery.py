"""Inspect pending run records and explicitly recover one quiescent run."""
import argparse
import json
import re
from pathlib import Path

from .docker_runner import DockerRunner
from .isolated_evaluator import RunnerError

NAME = re.compile(r'issue-agent-[0-9a-f]{32}')
IMAGE = re.compile(r'sha256:[0-9a-f]{64}')


def list_pending(journal_dir):
    """List records without changing files or claiming Docker creation finished."""
    directory = Path(journal_dir)
    if not directory.exists():
        return []
    if not directory.is_dir():
        raise RunnerError('journal path is not a directory')
    results = []
    try:
        paths = sorted(directory.glob('*.json'))
        for path in paths:
            item = {'record': path.name, 'status': 'UNRESOLVED', 'name': None,
                    'image': None, 'error': None}
            try:
                if path.is_symlink() or not path.is_file():
                    raise ValueError('record must be a regular file')
                data = json.loads(path.read_text(encoding='utf-8'))
                name = data.get('name') if isinstance(data, dict) else None
                image = data.get('image') if isinstance(data, dict) else None
                if (not isinstance(name, str) or not NAME.fullmatch(name) or
                    path.name != name + '.json' or not isinstance(image, str) or
                    not IMAGE.fullmatch(image) or set(data) != {'name', 'image'}):
                    raise ValueError('invalid record contents')
                item.update(name=name, image=image)
            except (OSError, UnicodeError, ValueError) as exc:
                item['error'] = str(exc)
            results.append(item)
    except OSError as exc:
        raise RunnerError('could not read journal directory') from exc
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    listing = sub.add_parser('list', help='list pending records; does not query Docker')
    listing.add_argument('--journal', required=True)
    recover = sub.add_parser('recover', help='recover a single quiescent, reviewed run')
    recover.add_argument('--journal', required=True)
    recover.add_argument('--image-id', required=True)
    recover.add_argument('--name', required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'list':
            print(json.dumps(list_pending(args.journal), indent=2))
        else:
            runner = DockerRunner(args.image_id, reviewed_image_id=args.image_id, journal_dir=args.journal)
            runner.recover(args.name)
            print('Recovered ' + args.name)
    except (RunnerError, ValueError, OSError) as exc:
        parser.exit(1, f'Recovery error: {exc}\n')


if __name__ == '__main__':
    main()
