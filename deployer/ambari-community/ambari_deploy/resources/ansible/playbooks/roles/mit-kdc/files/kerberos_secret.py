"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import errno
import os
import pty
import select
import signal
import sys
import time

KDC_MASTER_KEY_ENV = "AMBARI_DEPLOY_KDC_MASTER_KEY"
ADMIN_PASSWORD_ENV = "AMBARI_DEPLOY_KDC_ADMIN_PASSWORD"
DEFAULT_TIMEOUT_SECONDS = 120
MAX_CAPTURE_BYTES = 32 * 1024


class SecretCommandError(RuntimeError):
    pass


def _require_secret(environment_variable):
    secret = os.environ.pop(environment_variable, "")
    if not secret:
        raise SecretCommandError(f"{environment_variable} is not set")
    if any(character in secret for character in ("\x00", "\n", "\r")):
        raise SecretCommandError("The secret contains an unsupported control character")
    return secret


def run_with_prompts(command, prompts, secret, timeout=DEFAULT_TIMEOUT_SECONDS):
    secret_bytes = secret.encode()
    pending_prompts = [prompt.encode() for prompt in prompts]
    prompt_buffer = b""
    captured_output = bytearray()
    child_pid, terminal_fd = pty.fork()

    if child_pid == 0:
        try:
            os.execvp(command[0], command)
        except OSError:
            os._exit(127)

    deadline = time.monotonic() + timeout
    timed_out = False
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break

            readable, _, _ = select.select([terminal_fd], [], [], remaining)
            if not readable:
                timed_out = True
                break

            try:
                output = os.read(terminal_fd, 4096)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    break
                raise
            if not output:
                break

            captured_output.extend(output)
            if len(captured_output) > MAX_CAPTURE_BYTES:
                del captured_output[:-MAX_CAPTURE_BYTES]

            prompt_buffer = (prompt_buffer + output)[-4096:]
            if pending_prompts and pending_prompts[0] in prompt_buffer:
                os.write(terminal_fd, secret_bytes + b"\n")
                pending_prompts.pop(0)
                prompt_buffer = b""
    except BaseException:
        os.kill(child_pid, signal.SIGKILL)
        os.waitpid(child_pid, 0)
        raise
    finally:
        os.close(terminal_fd)

    if timed_out:
        os.kill(child_pid, signal.SIGKILL)
    _, wait_status = os.waitpid(child_pid, 0)
    exit_code = os.waitstatus_to_exitcode(wait_status)

    if timed_out:
        raise SecretCommandError(f"Command '{command[0]}' timed out")
    if pending_prompts:
        raise SecretCommandError(
            f"Command '{command[0]}' exited before all password prompts appeared"
        )
    if exit_code != 0:
        detail = (
            bytes(captured_output)
            .replace(secret_bytes, b"[REDACTED]")
            .decode(errors="replace")
            .strip()
        )
        raise SecretCommandError(
            f"Command '{command[0]}' failed with exit code {exit_code}: "
            f"{detail or 'no error output'}"
        )


def main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    if len(arguments) != 3:
        raise SecretCommandError(
            "Usage: kerberos_secret.py ACTION EXECUTABLE PRINCIPAL_OR_REALM"
        )

    action, executable, value = arguments
    if action == "kdc-create":
        secret = _require_secret(KDC_MASTER_KEY_ENV)
        command = [executable, "-r", value, "create", "-s"]
        prompts = [
            "Enter KDC database master key:",
            "Re-enter KDC database master key to verify:",
        ]
    elif action == "principal-create":
        secret = _require_secret(ADMIN_PASSWORD_ENV)
        command = [executable, "-q", f"add_principal {value}"]
        prompts = [
            "Enter password for principal",
            "Re-enter password for principal",
        ]
    else:
        raise SecretCommandError(f"Unsupported action '{action}'")

    run_with_prompts(command, prompts, secret)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SecretCommandError as error:
        print(f"Kerberos setup failed: {error}", file=sys.stderr)
        sys.exit(2)
