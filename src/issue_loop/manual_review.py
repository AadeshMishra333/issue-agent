"""Manual, experimental evaluation of an existing proposal report."""
import argparse
import json
import re
from dataclasses import asdict
from pathlib import Path

from .docker_runner import DockerRunner
from .evaluator import CASES
from .isolated_evaluator import evaluate_proposal
from .proposal import validate_proposal
from .recovery import list_pending

TARGET = 'solution/slug.py'
CASES_WITH_NEWLINE = (*CASES, ('hello\n', False))


def load_proposal_report(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('status') != 'PROPOSED':
        raise ValueError('report must contain a PROPOSED result')
    attempts = data.get('attempts')
    if not isinstance(attempts, list) or not attempts or not isinstance(attempts[-1], dict):
        raise ValueError('report must contain a proposal attempt')
    attempt = attempts[-1]
    if attempt.get('outcome') != 'PROPOSED':
        raise ValueError('final attempt must be PROPOSED')
    proposal = validate_proposal(attempt.get('proposal'), allowed_target=TARGET)
    return proposal, data


def review_report(source, runner_factory, journal, image_id, confirm=input, show=print):
    proposal, source_report = load_proposal_report(source)
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', image_id):
        raise ValueError('provide the independently reviewed full image ID')
    journal_path = Path(journal).resolve()
    if not journal_path.is_dir():
        raise ValueError('journal directory must already exist')
    repository = Path(__file__).resolve().parents[2]
    if journal_path == repository or repository in journal_path.parents:
        raise ValueError('journal must be outside the repository')
    show('EXPERIMENTAL: proposal is untested; container output is untrusted.')
    show('Target: ' + proposal.target_path)
    show('Explanation: ' + proposal.explanation)
    show('--- Begin proposed code ---\n' + proposal.code + '\n--- End proposed code ---')
    show('Worker image ID: ' + image_id)
    pending = list_pending(journal)
    if pending:
        raise ValueError('journal contains unresolved entries; investigate before evaluation')
    report = {'experimental': True, 'proposal_status': 'PROPOSED',
              'proposal': asdict(proposal), 'source_attempts': source_report['attempts'],
              'worker_image_id': image_id, 'evaluation': None,
              'notice': 'A pass means reported outputs matched fixed cases, not proof of safety or correctness.'}
    if confirm('Type EVALUATE to run the displayed code: ').strip() != 'EVALUATE':
        report['evaluation_status'] = 'NOT_EVALUATED'
        return report
    runner = runner_factory(image_id, reviewed_image_id=image_id, journal_dir=journal)
    result = evaluate_proposal(proposal, CASES_WITH_NEWLINE, runner)
    report['evaluation_status'] = result.status
    report['evaluation'] = asdict(result)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--proposal-report', required=True)
    parser.add_argument('--image-id', required=True, help='independently reviewed full worker image ID')
    parser.add_argument('--journal', required=True, help='persistent private journal outside the repository')
    parser.add_argument('--output', required=True, help='output JSON report path')
    args = parser.parse_args(argv)
    source = Path(args.proposal_report).resolve()
    output = Path(args.output).resolve()
    if source == output:
        parser.error('output must differ from the input proposal report')
    if output.exists():
        parser.error('output already exists; choose a new report path')
    try:
        report = review_report(source, DockerRunner, args.journal, args.image_id)
        with output.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
        print(f"{report['evaluation_status']}: wrote {output}")
    except (OSError, ValueError, EOFError, KeyboardInterrupt) as exc:
        parser.exit(1, f'Manual evaluation stopped: {exc}\n')


if __name__ == '__main__':
    main()
