"""Restricted CAD script execution sandbox with AST static security audit and timeouts."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ALLOWED_IMPORT_ROOTS: frozenset[str] = frozenset(
    {
        "__future__",
        "argparse",
        "json",
        "math",
        "pathlib",
        "typing",
        "cadquery",
        "OCP",
    }
)

FORBIDDEN_BUILTINS: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "__import__",
        "open",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "getattr",
        "setattr",
        "delattr",
    }
)

FORBIDDEN_ATTR_NAMES: frozenset[str] = frozenset(
    {
        "system",
        "popen",
        "Popen",
        "check_output",
        "unlink",
        "rmtree",
        "rmdir",
        "remove",
        "__subclasses__",
        "__globals__",
        "__builtins__",
        "__code__",
    }
)


class SandboxSecurityError(RuntimeError):
    """Raised when CAD Python code violates the AST static security policy."""


def audit_cad_script_ast(source_code: str) -> list[str]:
    """Statically inspect Python AST to block arbitrary OS/network/file escapes.

    Returns a list of violation descriptions (empty list means safe to execute).
    """
    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        return [f"SYNTAX_ERROR: line {exc.lineno}: {exc.msg}"]

    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in ALLOWED_IMPORT_ROOTS:
                    violations.append(f"FORBIDDEN_IMPORT: '{alias.name}' is not in CAD allowlist")
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod not in ALLOWED_IMPORT_ROOTS:
                violations.append(f"FORBIDDEN_IMPORT_FROM: '{node.module}' is not in CAD allowlist")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_BUILTINS:
                violations.append(f"FORBIDDEN_CALL: builtin '{node.func.id}()' is disallowed")
            elif isinstance(node.func, ast.Attribute) and node.func.attr in FORBIDDEN_ATTR_NAMES:
                violations.append(f"FORBIDDEN_METHOD: '.{node.func.attr}()' is disallowed")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTR_NAMES:
            violations.append(f"FORBIDDEN_ATTR: '.{node.attr}' access is disallowed")

    return violations


@dataclass(slots=True)
class SandboxExecutionResult:
    """Outcome of running a CadQuery script inside an isolated subprocess."""

    success: bool
    step_path: Path | None = None
    stl_path: Path | None = None
    script_path: Path | None = None
    params_path: Path | None = None
    elapsed_ms: int = 0
    stdout: str = ""
    stderr: str = ""
    error_code: str = ""
    error_message: str = ""
    security_violations: list[str] = field(default_factory=list)


def _sanitized_subprocess_env() -> dict[str, str]:
    """Copy OS environment for normal OpenCASCADE/Numba DLL loading while stripping all secrets."""
    safe_env = dict(os.environ)
    for k in list(safe_env.keys()):
        ku = k.upper()
        if any(sec in ku for sec in ("API_KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")):
            safe_env.pop(k, None)
    safe_env["PYTHONIOENCODING"] = "utf-8"
    safe_env["PYTHONDONTWRITEBYTECODE"] = "1"
    return safe_env


def execute_cad_in_sandbox(
    *,
    script_code: str,
    params_dict: dict[str, Any],
    output_dir: Path,
    part_stem: str = "flange_coupling",
    timeout_s: int = 60,
    python_executable: str | None = None,
) -> SandboxExecutionResult:
    """Audit `script_code` via AST, write isolated work files, and run CadQuery in a subprocess."""
    out_dir = output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    violations = audit_cad_script_ast(script_code)
    script_path = out_dir / "model_script.py"
    params_path = out_dir / "params.json"
    step_path = out_dir / f"{part_stem}.step"
    stl_path = out_dir / f"{part_stem}.stl"

    script_path.write_text(script_code, encoding="utf-8")
    params_path.write_text(json.dumps(params_dict, ensure_ascii=False, indent=2), encoding="utf-8")

    if violations:
        return SandboxExecutionResult(
            success=False,
            script_path=script_path,
            params_path=params_path,
            error_code="AST_SECURITY_BLOCKED",
            error_message="; ".join(violations),
            security_violations=violations,
        )

    step_path.unlink(missing_ok=True)
    stl_path.unlink(missing_ok=True)

    py_exe = python_executable or sys.executable
    argv = [
        py_exe,
        str(script_path),
        "--params",
        str(params_path),
        "--out-step",
        str(step_path),
        "--out-stl",
        str(stl_path),
    ]

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            argv,
            cwd=str(out_dir),
            env=_sanitized_subprocess_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return SandboxExecutionResult(
            success=False,
            script_path=script_path,
            params_path=params_path,
            elapsed_ms=elapsed_ms,
            stdout=(exc.stdout or "") if isinstance(exc.stdout, str) else "",
            stderr=(exc.stderr or "") if isinstance(exc.stderr, str) else "",
            error_code="SANDBOX_TIMEOUT",
            error_message=f"CAD modeling exceeded timeout ({timeout_s}s)",
        )
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return SandboxExecutionResult(
            success=False,
            script_path=script_path,
            params_path=params_path,
            elapsed_ms=elapsed_ms,
            error_code="SANDBOX_OS_ERROR",
            error_message=f"{type(exc).__name__}: {exc}",
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout).strip()[-600:]
        return SandboxExecutionResult(
            success=False,
            script_path=script_path,
            params_path=params_path,
            elapsed_ms=elapsed_ms,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error_code="CAD_EXECUTION_FAILED",
            error_message=err_tail or f"Subprocess exited with code {proc.returncode}",
        )

    if not step_path.exists() or step_path.stat().st_size == 0:
        return SandboxExecutionResult(
            success=False,
            script_path=script_path,
            params_path=params_path,
            elapsed_ms=elapsed_ms,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error_code="MISSING_STEP_OUTPUT",
            error_message="CAD script finished with exit 0 but STEP file is missing or empty",
        )

    if not stl_path.exists() or stl_path.stat().st_size == 0:
        return SandboxExecutionResult(
            success=False,
            script_path=script_path,
            params_path=params_path,
            elapsed_ms=elapsed_ms,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error_code="MISSING_STL_OUTPUT",
            error_message="CAD script finished with exit 0 but STL file is missing or empty",
        )

    return SandboxExecutionResult(
        success=True,
        step_path=step_path,
        stl_path=stl_path,
        script_path=script_path,
        params_path=params_path,
        elapsed_ms=elapsed_ms,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )
