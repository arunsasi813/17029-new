"""Run a command in CI and, if it fails, repeat the end of its output as error annotations.

Annotations show on the workflow run page and through the checks API, so the reason for a
failure can be read without opening the full job log.
Usage: python .github/ci_run.py TITLE -- COMMAND [ARGS...]
"""
import subprocess
import sys

CHUNK = 3500
MAX_CHUNKS = 8


def escape(text):
    return text.replace('%', '%25').replace('\r', '').replace('\n', '%0A')


def main():
    if '--' not in sys.argv[1:]:
        raise SystemExit('Usage: ci_run.py TITLE -- COMMAND [ARGS...]')
    split = sys.argv.index('--')
    title = ' '.join(sys.argv[1:split]) or 'Command failed'
    command = sys.argv[split + 1:]
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding='utf-8', errors='replace', bufsize=1)
    lines = []
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        lines.append(line)
    code = proc.wait()
    if code:
        output = ''.join(lines)
        tail = output[-CHUNK * MAX_CHUNKS:]
        chunks = [tail[i:i + CHUNK] for i in range(0, len(tail), CHUNK)] or ['(no output)']
        for number, chunk in enumerate(chunks, 1):
            print(f'::error title={escape(title)} ({number}/{len(chunks)}, exit {code})::{escape(chunk)}')
    return code


if __name__ == '__main__':
    sys.exit(main())
