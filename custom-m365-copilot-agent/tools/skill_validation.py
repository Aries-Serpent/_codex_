#!/usr/bin/env python3
"""Shared frontmatter and instruction validation for M365 Copilot skills."""

from __future__ import annotations

import ast
import re

MAX_SKILL_NAME_CHARS = 64
MAX_SKILL_DESCRIPTION_CHARS = 1024
MAX_SKILL_INSTRUCTION_CHARS = 20_000
MAX_SKILL_ZIP_BYTES = 50 * 1024 * 1024
MAX_SKILL_FILE_BYTES = 25 * 1024 * 1024
MAX_SKILL_FILES = 350
MAX_SKILL_DEPTH = 3
MAX_SKILL_TOTAL_BYTES = 128 * 1024 * 1024

SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
FRONTMATTER_PATTERN = re.compile(
    r"\A---[ \t]*\r?\n(?P<yaml>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
)


class SkillValidationError(ValueError):
    """Raised when skill frontmatter or instruction limits are invalid."""


def parse_skill_markdown(text: str) -> tuple[str, str, str]:
    """Parse name, description, and body from an agent-skills SKILL.md."""

    if not isinstance(text, str):
        raise SkillValidationError("SKILL.md must be UTF-8 text")
    if text.startswith("\ufeff"):
        raise SkillValidationError("SKILL.md must not contain a UTF-8 BOM")
    match = FRONTMATTER_PATTERN.match(text)
    if match is None:
        raise SkillValidationError("SKILL.md is missing valid YAML front matter")

    fields: dict[str, str] = {}
    seen_keys: set[str] = set()
    for line in match.group("yaml").splitlines():
        if not line.strip():
            continue
        if ":" not in line:
            raise SkillValidationError("SKILL.md front matter contains a malformed YAML line")
        key, value = line.split(":", 1)
        normalized_key = key.strip()
        if not normalized_key or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", normalized_key):
            raise SkillValidationError("SKILL.md front matter contains an invalid YAML key")
        if normalized_key in seen_keys:
            raise SkillValidationError(
                f"SKILL.md front matter contains duplicate key: {normalized_key}"
            )
        seen_keys.add(normalized_key)
        fields[normalized_key] = value.strip()

    name = fields.get("name")
    description = fields.get("description")
    if name is None or not name:
        raise SkillValidationError("SKILL.md front matter is missing name")
    if description is None or not description:
        raise SkillValidationError("SKILL.md front matter is missing description")
    if name.startswith(("'", '"')) or name.endswith(("'", '"')):
        raise SkillValidationError("SKILL.md name must be unquoted")
    if description.startswith(("'", '"')) or description.endswith(("'", '"')):
        raise SkillValidationError("SKILL.md description must be unquoted")

    body_raw = text[match.end() :]
    body = body_raw.strip()
    validate_skill_metadata(name, description)
    if len(body_raw) >= MAX_SKILL_INSTRUCTION_CHARS:
        raise SkillValidationError(
            "SKILL.md instruction body must be under " f"{MAX_SKILL_INSTRUCTION_CHARS:,} characters"
        )
    return name, description, body


def validate_skill_metadata(name: str, description: str) -> None:
    """Validate skill name and description limits."""

    if not isinstance(name, str) or not name:
        raise SkillValidationError("SKILL.md name must be non-empty")
    if len(name) > MAX_SKILL_NAME_CHARS:
        raise SkillValidationError(f"SKILL.md name exceeds {MAX_SKILL_NAME_CHARS} characters")
    if not SKILL_NAME_PATTERN.fullmatch(name):
        raise SkillValidationError(
            "SKILL.md name must use lowercase ASCII letters, digits, " "and single hyphens"
        )
    if "--" in name:
        raise SkillValidationError("SKILL.md name must not contain consecutive hyphens")
    if not isinstance(description, str) or not description:
        raise SkillValidationError("SKILL.md description must be non-empty")
    if len(description) > MAX_SKILL_DESCRIPTION_CHARS:
        raise SkillValidationError(
            f"SKILL.md description exceeds " f"{MAX_SKILL_DESCRIPTION_CHARS:,} characters"
        )


def validate_python_script_safety(name: str, text: str) -> None:
    """Reject Python APIs that can execute processes or access networks."""

    try:
        tree = ast.parse(text, filename=name)
    except SyntaxError as exc:
        raise SkillValidationError(f"Python skill script is not valid syntax: {name}") from exc

    denied_import_roots = {
        "aiohttp",
        "asyncio",
        "ctypes",
        "ftplib",
        "http",
        "httpx",
        "importlib",
        "marshal",
        "multiprocessing",
        "imaplib",
        "nntplib",
        "poplib",
        "smtpd",
        "socketserver",
        "asyncore",
        "asynchat",
        "os",
        "paramiko",
        "pickle",
        "requests",
        "runpy",
        "shutil",
        "socket",
        "smtplib",
        "ssl",
        "subprocess",
        "telnetlib",
        "urllib",
        "urllib3",
        "websocket",
        "websockets",
        "xmlrpc",
        "yaml",
    }
    denied_roots = {
        "builtins",
        "ctypes",
        "importlib",
        "marshal",
        "os",
        "pickle",
        "runpy",
        "shutil",
        "socketserver",
        "socket",
        "subprocess",
        "xmlrpc",
        "yaml",
    }

    def dotted_name(node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            prefix = dotted_name(node.value)
            return f"{prefix}.{node.attr}" if prefix else node.attr
        return ""

    import_aliases: dict[str, str] = {}
    from_aliases: dict[str, str] = {}
    assignment_aliases: dict[str, str] = {}

    def resolved_name(node: ast.AST) -> str:
        raw = dotted_name(node)
        if not raw:
            return ""
        for _ in range(6):
            parts = raw.split(".")
            first = parts[0]
            replacement = (
                assignment_aliases.get(first)
                or from_aliases.get(first)
                or import_aliases.get(first)
            )
            if not replacement:
                break
            suffix = ".".join(parts[1:])
            raw = replacement + ("." + suffix if suffix else "")
        return raw

    def resolved_call_name(node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return resolved_name(node)
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Call):
                prefix = resolved_call_name(node.value)
            else:
                prefix = resolved_name(node.value)
            return f"{prefix}.{node.attr}" if prefix else node.attr
        if isinstance(node, ast.Call):
            return resolved_call_name(node.func)
        return ""

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".", 1)[0]
                import_aliases[bound] = alias.name
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                bound = alias.asname or alias.name
                from_aliases[bound] = f"{module}.{alias.name}" if module else alias.name
        elif isinstance(node, ast.Assign):
            rhs = dotted_name(node.value)
            if rhs:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        assignment_aliases[target.id] = rhs
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.value is not None:
                rhs = dotted_name(node.value)
                if rhs:
                    assignment_aliases[node.target.id] = rhs

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in denied_import_roots:
                    raise SkillValidationError(
                        f"Python skill script imports prohibited "
                        f"execution/network module {alias.name}: {name}"
                    )
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".", 1)[0]
            if root in denied_import_roots:
                raise SkillValidationError(
                    f"Python skill script imports prohibited "
                    f"execution/network module {node.module}: {name}"
                )
        elif isinstance(node, ast.Call):
            call_name = resolved_call_name(node.func)
            root = call_name.split(".", 1)[0]
            if isinstance(node.func, ast.Subscript):
                raise SkillValidationError(
                    f"Python skill script uses prohibited dynamic subscript " f"execution: {name}"
                )
            if any(
                marker in call_name
                for marker in (
                    "__builtins__",
                    "globals",
                    "locals",
                    "vars",
                    "getattr",
                    "setattr",
                    "delattr",
                    "breakpoint",
                )
            ):
                raise SkillValidationError(
                    f"Python skill script uses prohibited dynamic execution " f"{call_name}: {name}"
                )
            if call_name in {
                "eval",
                "exec",
                "__import__",
                "compile",
                "builtins.eval",
                "builtins.exec",
                "builtins.compile",
            }:
                raise SkillValidationError(
                    f"Python skill script uses prohibited dynamic execution " f"{call_name}: {name}"
                )
            if call_name in {"open", "builtins.open", "io.open"}:
                raise SkillValidationError(
                    f"Python skill script uses prohibited unrestricted filesystem API "
                    f"{call_name}: {name}"
                )
            if call_name in {
                "pathlib.Path.read_bytes",
                "pathlib.Path.read_text",
                "pathlib.Path.write_bytes",
                "pathlib.Path.write_text",
                "pathlib.Path.open",
                "pathlib.Path.unlink",
                "pathlib.Path.rmdir",
                "pathlib.Path.rename",
                "pathlib.Path.replace",
                "pathlib.PosixPath.read_bytes",
                "pathlib.PosixPath.read_text",
                "pathlib.PosixPath.write_bytes",
                "pathlib.PosixPath.write_text",
                "pathlib.WindowsPath.read_bytes",
                "pathlib.WindowsPath.read_text",
                "pathlib.WindowsPath.write_bytes",
                "pathlib.WindowsPath.write_text",
            }:
                literal_constructor = (
                    node.func.value
                    if isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Call)
                    else None
                )
                has_literal_absolute_argument = False
                if literal_constructor is not None:
                    for arg in literal_constructor.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            has_literal_absolute_argument = True
                            break
                if not has_literal_absolute_argument:
                    continue
                raise SkillValidationError(
                    f"Python skill script uses prohibited direct filesystem API "
                    f"{call_name}: {name}"
                )
            if call_name in {
                "shutil.rmtree",
                "shutil.unpack_archive",
                "pickle.loads",
                "pickle.load",
                "marshal.loads",
                "yaml.load",
                "yaml.load_all",
                "pathlib.Path.unlink",
                "pathlib.Path.rmdir",
                "os.remove",
                "os.removedirs",
                "os.rmdir",
                "os.unlink",
                "sys.exit",
                "sys.modules",
                "sys.meta_path",
                "sys.path_hooks",
            }:
                raise SkillValidationError(
                    f"Python skill script uses prohibited destructive or "
                    f"dynamic-dependency API {call_name}: {name}"
                )
            if root in denied_roots:
                raise SkillValidationError(
                    f"Python skill script uses prohibited execution/network "
                    f"API {call_name}: {name}"
                )


RENDERED_SECRET_PATTERNS = (
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bASIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", re.IGNORECASE),
    re.compile(
        r"\b(?:api[_ -]?key|apikey)\b.{0,24}\s*[:=]\s*[\"']?[A-Za-z0-9_./+=-]{12,}",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bbearer[_ -]?token\b.{0,24}\s*[:=]\s*[A-Za-z0-9._~+/=-]{12,}",
        re.IGNORECASE,
    ),
)

FORBIDDEN_TEXT_SCRIPT_PATTERNS = (
    re.compile(r"\b(?:urllib|urllib3|requests|aiohttp|httpx|socket|http\.client)\b", re.I),
    re.compile(r"\b(?:subprocess|os\.system|os\.popen|child_process|Deno\.Command)\b", re.I),
    re.compile(r"\b(?:pip|pypi|poetry|conda)\b.{0,40}\b(?:install|download|fetch|add)\b", re.I),
    re.compile(r"\b(?:npm|pnpm|yarn)\b.{0,40}\b(?:install|add|fetch|ci)\b", re.I),
    re.compile(r"\b(?:curl|wget|Invoke-WebRequest|Invoke-RestMethod)\b", re.I),
    re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource)\b\s*\(", re.I),
    re.compile(r"\b(?:axios|node-fetch|got)\b", re.I),
    re.compile(r"\brequire\s*\(", re.I),
    re.compile(r"\bimport\s*\(\s*[\"']", re.I),
    re.compile(r"\b(?:exec|eval)\s*\(", re.I),
    re.compile(r"\b(?:spawn|spawnSync|execFile|popen)\b\s*\(", re.I),
    re.compile(r"(?:^|[;&|]\s*)(?:/bin/)?(?:ba)?sh\s+(?:-c\b|[^-\n])", re.I | re.M),
    re.compile(r"\b(?:bash|sh|python|python3|powershell|pwsh)\s+-c\b", re.I),
    re.compile(r"\b(?:new\s+Function|Function\s*\()", re.I),
    re.compile(r"\b(?:process\.env|process\.exit|process\.mainModule)\b", re.I),
    re.compile(r"\b(?:Deno\.run|Deno\.Command|Bun\.spawn)\b", re.I),
    re.compile(r"\b(?:sudo|su)\b\s+", re.I),
    re.compile(r"\b(?:rm|rmdir|mkfs|dd)\s+-", re.I),
    re.compile(r"\b(?:nc|ncat|netcat)\b\s+", re.I),
    re.compile(r"(?:`[^`]+`|\$\([^)]*\))", re.I),
)


def validate_rendered_text_safety(name: str, text: str) -> None:
    """Reject credential-shaped values in rendered app-package text."""

    for pattern in RENDERED_SECRET_PATTERNS:
        if pattern.search(text):
            raise SkillValidationError(
                f"Rendered app content contains prohibited credential-shaped value: {name}"
            )


def validate_text_script_safety(name: str, text: str) -> None:
    """Apply bounded textual checks to JavaScript, TypeScript, and shell scripts."""

    for pattern in FORBIDDEN_TEXT_SCRIPT_PATTERNS:
        if pattern.search(text):
            raise SkillValidationError(
                "Skill script contains prohibited network, package, shell, "
                f"or dynamic-execution behavior: {name}"
            )


def parse_frontmatter(text: str) -> tuple[str | None, str | None]:
    """Compatibility wrapper returning strict shared frontmatter values."""

    try:
        name, description, _body = parse_skill_markdown(text)
        return name, description
    except (SkillValidationError, UnicodeDecodeError):
        return None, None
