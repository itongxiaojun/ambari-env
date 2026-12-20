#!/usr/bin/env python3
"""Hold DuckDB's stdin open and redact the Quack token from its log stream."""
import signal
import subprocess
import sys
import threading
import time


def pump(source, target, token):
    try:
        while True:
            line = source.readline()
            if not line:
                break
            if token:
                line = line.replace(token, b"[REDACTED]")
            target.write(line)
            target.flush()
    except (OSError, ValueError):
        pass
    finally:
        try:
            source.close()
        except (OSError, ValueError):
            pass


def main():
    if len(sys.argv) != 5:
        sys.stderr.write("usage: launcher.py BINARY DATABASE INIT_SQL TOKEN_FILE\n")
        return 2
    binary, database, init_sql, token_file = sys.argv[1:5]
    token = b""
    try:
        with open(token_file, "rb") as stream:
            token = stream.read().strip()
    except OSError:
        pass
    process = subprocess.Popen(
        [binary, database, "-init", init_sql, "-serve"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    threads = [
        threading.Thread(target=pump, args=(process.stdout, sys.stdout.buffer, token)),
        threading.Thread(target=pump, args=(process.stderr, sys.stderr.buffer, token)),
    ]
    for thread in threads:
        thread.daemon = True
        thread.start()

    def force_stop():
        # Closing stdin is the graceful signal used by the CLI; a running
        # Quack server may ignore EOF, so terminate it after a short grace.
        time.sleep(5)
        if process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        time.sleep(5)
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    def stop(_signum, _frame):
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass
        thread = threading.Thread(target=force_stop)
        thread.daemon = True
        thread.start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    code = process.wait()
    for thread in threads:
        thread.join(2.0)
    return code


if __name__ == "__main__":
    sys.exit(main())
