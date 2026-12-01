"""Docker protocol boundary. Use only with a separately reviewed worker image.

Output is untrusted: a boolean is a candidate response, not proof of correctness.
"""
import json
import logging
import math
import os
import re
from pathlib import Path
import subprocess
import threading
import time
import uuid

from .isolated_evaluator import RunnerError, RunnerTimeout


class DockerRunner:
    def __init__(self, image: str, *, reviewed_image_id: str, journal_dir: str | Path,
                 timeout: float = 5, cleanup_timeout: float = 5,
                 output_limit: int = 4096):
        if not isinstance(reviewed_image_id, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', reviewed_image_id):
            raise ValueError('reviewed_image_id must be a full immutable image ID')
        if image != reviewed_image_id:
            raise ValueError('image must exactly match the independently reviewed image ID')
        self.journal_dir = Path(journal_dir)
        for value in (timeout, cleanup_timeout):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError('timeouts must be positive and finite')
        if type(output_limit) is not int or output_limit < 1:
            raise ValueError('output_limit must be a positive integer')
        self.image, self.timeout, self.cleanup_timeout, self.output_limit = image, timeout, cleanup_timeout, output_limit

    def _command(self, name):
        return ['docker', 'create', '--name', name, '--label', 'issue-agent.run=' + name,
                '--interactive', '--network', 'none',
                '--read-only', '--user', '65534:65534', '--cap-drop', 'ALL',
                '--security-opt', 'no-new-privileges=true', '--memory', '128m',
                '--memory-swap', '128m', '--cpus', '0.5', '--pids-limit', '32',
                '--pull', 'never', self.image]

    def _record(self, name):
        self.journal_dir.mkdir(parents=True, exist_ok=True)
        path = self.journal_dir / (name + '.json')
        with path.open('x', encoding='utf-8') as output:
            json.dump({'name': name, 'image': self.image}, output)
            output.flush()
            os.fsync(output.fileno())
        return path

    def recover(self, name):
        """Remove one journaled container after the original create client is quiescent.

        An absent container remains pending: a timed-out create may still arrive.
        Call only after ensuring no creation for this run is in flight.
        """
        if not isinstance(name, str) or not re.fullmatch(r'issue-agent-[0-9a-f]{32}', name):
            raise ValueError('invalid run identifier')
        record = self.journal_dir / (name + '.json')
        try:
            data = json.loads(record.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise RunnerError('missing or invalid recovery record') from exc
        if data != {'name': name, 'image': self.image}:
            raise RunnerError('recovery record does not match reviewed image')
        try:
            inspected = subprocess.run(['docker', 'inspect', name], capture_output=True,
                                       timeout=self.cleanup_timeout, check=False)
            if inspected.returncode != 0:
                raise RunnerError('container not found or Docker unavailable; recovery remains pending')
            info = json.loads(inspected.stdout)[0]
            labels = info['Config'].get('Labels') or {}
            if info['Name'] != '/' + name or info['Image'] != self.image or labels.get('issue-agent.run') != name:
                raise RunnerError('container identity does not match recovery record')
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, IndexError, TypeError) as exc:
            raise RunnerError('container identity could not be verified') from exc
        self._cleanup(name)
        record.unlink()

    def _cleanup(self, name):
        try:
            result = subprocess.run(['docker', 'rm', '--force', name], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=self.cleanup_timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RunnerError('container cleanup could not be confirmed: ' + name) from exc
        if result.returncode != 0:
            raise RunnerError('container cleanup could not be confirmed: ' + name)

    def evaluate(self, code_text: str, input_text: str) -> bool:
        if not isinstance(code_text, str) or not isinstance(input_text, str):
            raise ValueError('code and input must be strings')
        payload = json.dumps({'code': code_text, 'input': input_text}, ensure_ascii=True).encode('utf-8')
        if len(payload) > 65536:
            raise RunnerError('request exceeds size limit')
        name = 'issue-agent-' + uuid.uuid4().hex
        try:
            record = self._record(name)
        except OSError as exc:
            raise RunnerError('could not persist run recovery record') from exc
        # Keep the create client alive after a timeout. The worker owns a
        # late successful creation and removes it once the daemon responds.
        state = {'abandoned': False, 'result': None, 'error': None}
        lock = threading.Lock()
        done = threading.Event()

        def create_container():
            try:
                result = subprocess.run(self._command(name), stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        check=False)
                with lock:
                    state['result'] = result
                    abandoned = state['abandoned']
                if abandoned and result.returncode == 0:
                    try:
                        self._cleanup(name)
                        record.unlink()
                    except RunnerError:
                        logging.exception('Delayed container cleanup failed for %s', name)
            except OSError as exc:
                with lock:
                    state['error'] = exc
            finally:
                done.set()

        threading.Thread(target=create_container, daemon=True).start()
        if not done.wait(self.cleanup_timeout):
            with lock:
                if state['result'] is None and state['error'] is None:
                    state['abandoned'] = True
                    raise RunnerError('container creation timed out; delayed cleanup pending: ' + name)
                created = state['result']
            if created is not None and created.returncode == 0:
                self._cleanup(name)
                record.unlink()
            raise RunnerError('container creation timed out: ' + name)
        if state['error'] is not None:
            record.unlink()
            raise RunnerError('Docker unavailable') from state['error']
        created = state['result']
        if created.returncode != 0:
            raise RunnerError('container creation failed')

        process = None
        failure = None
        value = None
        try:
            process = subprocess.Popen(['docker', 'start', '--attach', '--interactive', name],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            buffers = [bytearray(), bytearray()]
            overflow = threading.Event()

            def read_stream(stream, buffer):
                try:
                    while True:
                        chunk = stream.read1(1024)
                        if not chunk:
                            break
                        remaining = self.output_limit - len(buffer)
                        buffer.extend(chunk[:max(0, remaining)])
                        if len(chunk) > remaining:
                            overflow.set()
                except (OSError, ValueError):
                    overflow.set()

            def write_input():
                try:
                    process.stdin.write(payload)
                    process.stdin.close()
                except (OSError, ValueError):
                    pass

            threads = [threading.Thread(target=read_stream, args=(process.stdout, buffers[0]), daemon=True),
                       threading.Thread(target=read_stream, args=(process.stderr, buffers[1]), daemon=True),
                       threading.Thread(target=write_input, daemon=True)]
            for thread in threads:
                thread.start()
            end = time.monotonic() + self.timeout
            while process.poll() is None:
                if overflow.is_set():
                    raise RunnerError('container output exceeded limit')
                if time.monotonic() >= end:
                    raise RunnerTimeout('container execution timed out')
                time.sleep(0.01)
            for thread in threads:
                thread.join(timeout=0.25)
            if any(thread.is_alive() for thread in threads):
                raise RunnerError('container streams did not close')
            if overflow.is_set():
                raise RunnerError('container output exceeded limit')
            if process.returncode != 0:
                raise RunnerError('container execution failed')
            try:
                value = json.loads(bytes(buffers[0]).decode('utf-8'))
            except (ValueError, UnicodeDecodeError) as exc:
                raise RunnerError('container returned invalid JSON') from exc
            if type(value) is not bool:
                raise RunnerError('container returned a non-boolean result')
        except (RunnerError, OSError) as exc:
            failure = exc if isinstance(exc, RunnerError) else RunnerError('Docker start failed')
        finally:
            try:
                self._cleanup(name)
                record.unlink()
            except RunnerError as exc:
                failure = exc
            if process is not None and process.poll() is None:
                process.kill()
                try:
                    process.wait(timeout=self.cleanup_timeout)
                except subprocess.TimeoutExpired:
                    failure = RunnerError('Docker client cleanup could not be confirmed')
            if process is not None:
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None and not stream.closed:
                        stream.close()
        if failure is not None:
            raise failure
        return value
