"""
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import os
import pty
import re
import select
import subprocess
import tempfile
import time

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
ERROR = re.compile(r"\[ERROR \((\d+)\)\]")


class ConsoleError(Exception):
    def __init__(self, kind, exit_code=None, error_code=None):
        self.kind = kind
        self.exit_code = exit_code
        self.error_code = error_code
        super(ConsoleError, self).__init__(kind)


def clean(value):
    return ANSI.sub("", value).replace("\r", "")


def query_error(value):
    match = ERROR.search(clean(value))
    return int(match.group(1)) if match else None


def run(host, port, statements, password, timeout=60, executable=None, redact=()):
    """Run a console script while entering the password through a private pty.

    The password is never placed in argv or the environment.  Statements that
    must contain a new password are written to a temporary root-only script.
    The returned text is stripped of terminal control sequences and redacted.
    """
    if not isinstance(statements, str) or not statements.strip():
        raise ValueError("An nGQL script is required")
    if not isinstance(password, str) or not password:
        raise ValueError("An explicit NebulaGraph password is required")
    executable = executable or "/opt/ambari-mpacks/nebula/3.8.0/bin/nebula-console"
    with tempfile.TemporaryDirectory(prefix="ambari-nebula-console-") as directory:
        os.chmod(directory, 0o700)
        script = os.path.join(directory, "query.ngql")
        descriptor = os.open(script, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(statements)
            if not statements.endswith("\n"):
                output.write("\n")
        environment = {
            "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
            "HOME": directory,
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }
        master, slave = pty.openpty()
        process = None
        try:
            process = subprocess.Popen(
                [executable, "-addr", host, "-port", str(port), "-u", "root",
                 "-f", script, "-t", str(max(10000, timeout * 1000))],
                stdin=slave, stdout=slave, stderr=slave, close_fds=True,
                env=environment, start_new_session=True)
            os.close(slave)
            slave = None
            captured = b""
            sent = False
            deadline = time.monotonic() + timeout
            while True:
                if time.monotonic() >= deadline:
                    raise ConsoleError("timeout")
                ready, _, _ = select.select([master], [], [], 0.2)
                if ready:
                    try:
                        data = os.read(master, 65536)
                    except OSError:
                        data = b""
                    if data:
                        captured += data
                        if len(captured) > 4 * 1024 * 1024:
                            raise ConsoleError("oversized-output")
                        if not sent and b"Password" in captured:
                            os.write(master, password.encode("utf-8") + b"\n")
                            sent = True
                if process.poll() is not None:
                    while True:
                        ready, _, _ = select.select([master], [], [], 0.05)
                        if not ready:
                            break
                        try:
                            data = os.read(master, 65536)
                        except OSError:
                            break
                        if not data:
                            break
                        captured += data
                    break
            exit_code = process.wait()
            text = clean(captured.decode("utf-8", "replace"))
            secrets = [password]
            secrets.extend(item for item in redact if item)
            for secret in secrets:
                text = text.replace(secret, "***")
            code = query_error(text)
            if code is not None:
                raise ConsoleError("query", exit_code, code)
            if exit_code != 0:
                if ("Fail to create a new session" in text or
                        "E_BAD_USERNAME_PASSWD" in text or
                        "Authentication" in text or "authentication" in text):
                    raise ConsoleError("authentication", exit_code)
                if ("Failed to initialize the connection pool" in text or
                        "failed to open transport" in text or
                        "connection refused" in text):
                    raise ConsoleError("connection", exit_code)
                raise ConsoleError("console", exit_code)
            return text
        finally:
            if process is not None and process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
                try:
                    process.wait()
                except Exception:
                    pass
            if slave is not None:
                try:
                    os.close(slave)
                except OSError:
                    pass
            try:
                os.close(master)
            except OSError:
                pass


def rows(text, minimum=6):
    result = []
    for line in clean(text).splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < minimum:
            continue
        if cells[0].strip('"').lower() in {"host", "meta leader"}:
            continue
        if not cells[0].strip('"'):
            continue
        if all(set(cell) <= set("-: ") for cell in cells):
            continue
        result.append(cells)
    return result


def hosts(text):
    result = []
    for cells in rows(text):
        result.append({
            "host": cells[0].strip('"'),
            "port": cells[1].strip('"'),
            "status": cells[2].strip('"'),
            "role": cells[3].strip('"'),
            "git": cells[4].strip('"'),
            "version": cells[5].strip('"'),
        })
    return result


def contains(text, value):
    for cells in rows(text, minimum=1):
        for cell in cells:
            if cell.strip('"') == value:
                return True
    return False


def meta_leader(text):
    for cells in rows(text, minimum=2):
        value = cells[0].strip('"')
        if ":" in value and cells[0].strip('"').lower() != "meta leader":
            return value
    return None
