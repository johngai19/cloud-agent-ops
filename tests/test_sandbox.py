"""沙箱执行测试：超时终止、输出截断、退出码透传与环境隔离。"""

import sys

from agent.sandbox import SandboxPolicy, run_sandboxed

PY = sys.executable


def test_runs_command_and_captures_output():
    result = run_sandboxed([PY, "-c", "print('hello')"], SandboxPolicy(timeout_seconds=10))
    assert result.exit_code == 0
    assert result.stdout.strip() == "hello"
    assert result.timed_out is False
    assert result.truncated is False


def test_timeout_kills_long_running_process():
    result = run_sandboxed(
        [PY, "-c", "import time; time.sleep(30)"],
        SandboxPolicy(timeout_seconds=1),
    )
    assert result.timed_out is True
    assert result.exit_code is None
    assert result.duration_seconds < 10


def test_output_truncated_at_policy_limit():
    result = run_sandboxed(
        [PY, "-c", "print('x' * 100000)"],
        SandboxPolicy(timeout_seconds=10, max_output_bytes=1024),
    )
    assert result.exit_code == 0
    assert result.truncated is True
    assert len(result.stdout.encode()) <= 1024


def test_nonzero_exit_code_passes_through():
    result = run_sandboxed(
        [PY, "-c", "import sys; sys.stderr.write('bad input'); sys.exit(3)"],
        SandboxPolicy(timeout_seconds=10),
    )
    assert result.exit_code == 3
    assert "bad input" in result.stderr


def test_stdin_input_is_delivered():
    result = run_sandboxed(
        [PY, "-c", "import sys; print(sys.stdin.read().upper())"],
        SandboxPolicy(timeout_seconds=10),
        input_text="abc",
    )
    assert result.stdout.strip() == "ABC"


def test_environment_is_minimal_by_default():
    result = run_sandboxed(
        [PY, "-c", "import os; print(sorted(os.environ))"],
        SandboxPolicy(timeout_seconds=10, env={"SANDBOX_MARKER": "1"}),
    )
    assert "SANDBOX_MARKER" in result.stdout
    # 策略默认不透传父进程的任意变量：父环境里常见的 HOME 不应出现
    assert "HOME" not in result.stdout
