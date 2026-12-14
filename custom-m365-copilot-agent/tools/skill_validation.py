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
        "builtins",
        "cProfile",
        "code",
        "codeop",
        "concurrent",
        "ctypes",
        "distutils",
        "ensurepip",
        "ftplib",
        "functools",
        "http",
        "httpx",
        "importlib",
        "inspect",
        "marshal",
        "multiprocessing",
        "imaplib",
        "nntplib",
        "operator",
        "pdb",
        "pipes",
        "pkgutil",
        "platform",
        "poplib",
        "posix",
        "_posixsubprocess",
        "profile",
        "pty",
        "pydoc",
        "tkinter",
        "timeit",
        "trace",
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
        "types",
        "urllib",
        "urllib3",
        "venv",
        "webbrowser",
        "websocket",
        "websockets",
        "xmlrpc",
        "yaml",
        "antigravity",
    }
    denied_roots = {
        "antigravity",
        "builtins",
        "cProfile",
        "code",
        "codeop",
        "concurrent",
        "ctypes",
        "distutils",
        "ensurepip",
        "functools",
        "importlib",
        "inspect",
        "marshal",
        "os",
        "operator",
        "platform",
        "pickle",
        "pdb",
        "pipes",
        "pkgutil",
        "posix",
        "_posixsubprocess",
        "pty",
        "pydoc",
        "profile",
        "runpy",
        "shutil",
        "socketserver",
        "socket",
        "subprocess",
        "timeit",
        "tkinter",
        "trace",
        "venv",
        "webbrowser",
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
    unsafe_assignment_aliases: set[str] = set()
    parameter_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parameter_names.update(
                arg.arg
                for arg in (
                    *node.args.posonlyargs,
                    *node.args.args,
                    *node.args.kwonlyargs,
                )
            )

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

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if not isinstance(target, ast.Name):
                    continue
                if isinstance(node.value, ast.Call):
                    resolved = resolved_call_name(node.value.func)
                    if resolved:
                        assignment_aliases[target.id] = resolved
                        if (
                            resolved
                            in {
                                "pathlib.Path",
                                "pathlib.PosixPath",
                                "pathlib.WindowsPath",
                                "open",
                                "builtins.open",
                                "io.open",
                            }
                            and node.value.args
                        ):
                            if any(
                                isinstance(arg, ast.Constant)
                                and isinstance(arg.value, (str, bytes))
                                for arg in node.value.args
                            ):
                                unsafe_assignment_aliases.add(target.id)
                            elif any(
                                isinstance(arg, ast.Name) and arg.id not in parameter_names
                                for arg in node.value.args
                            ):
                                unsafe_assignment_aliases.add(target.id)
                            elif any(isinstance(arg, ast.BinOp) for arg in node.value.args):
                                unsafe_assignment_aliases.add(target.id)
                elif isinstance(node.value, (ast.Name, ast.Attribute)):
                    resolved = resolved_name(node.value)
                    if resolved:
                        assignment_aliases[target.id] = resolved
                        if dotted_name(node.value) in {"open", "builtins.open", "io.open"}:
                            unsafe_assignment_aliases.add(target.id)
                elif isinstance(node.value, ast.Constant) and node.value.value is None:
                    assignment_aliases[target.id] = "open"
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.value is not None:
                if isinstance(node.value, ast.Call):
                    resolved = resolved_call_name(node.value.func)
                    if resolved:
                        assignment_aliases[node.target.id] = resolved
                elif isinstance(node.value, (ast.Name, ast.Attribute)):
                    resolved = resolved_name(node.value)
                    if resolved:
                        assignment_aliases[node.target.id] = resolved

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
            for candidate in ast.walk(node):
                candidate_name = ""
                if isinstance(candidate, (ast.Name, ast.Attribute)):
                    candidate_name = resolved_name(candidate)
                if (
                    candidate_name == "sys.modules"
                    or candidate_name.startswith("sys.modules.")
                    or candidate_name == "sys.modules.__dict__"
                    or candidate_name == "sys.__dict__"
                    or candidate_name.startswith("sys.__dict__.")
                ):
                    raise SkillValidationError(
                        f"Python skill script uses prohibited dynamic module lookup "
                        f"{call_name}: {name}"
                    )
            module_dict_markers = (
                "sys.modules",
                "sys.modules.",
                "sys.__dict__",
                ".modules.get.",
                ".modules.pop.",
                ".modules.setdefault.",
                ".modules.__getitem__.",
                ".__dict__.get.",
                ".__dict__.pop.",
                ".__dict__.setdefault.",
            )
            if any(marker in call_name for marker in module_dict_markers):
                raise SkillValidationError(
                    f"Python skill script uses prohibited dynamic module lookup "
                    f"{call_name}: {name}"
                )
            unsafe_archive_temp_calls = {
                "zipfile.ZipFile.extract",
                "zipfile.ZipFile.extractall",
                "tarfile.open.extract",
                "tarfile.open.extractall",
                "tarfile.TarFile.extract",
                "tarfile.TarFile.extractall",
                "tempfile.NamedTemporaryFile",
                "tempfile.TemporaryDirectory",
                "tempfile.mkstemp",
                "tempfile.mkdtemp",
            }
            if call_name in unsafe_archive_temp_calls:
                raise SkillValidationError(
                    f"Python skill script uses prohibited archive/temp "
                    f"API {call_name}: {name}"
                )
            dynamic_subscript = isinstance(node.func, ast.Subscript)
            if not dynamic_subscript:
                for candidate in ast.walk(node.func):
                    if not isinstance(candidate, ast.Subscript):
                        continue
                    subscript_base = dotted_name(candidate.value)
                    subscript_key = (
                        candidate.slice.value
                        if isinstance(candidate.slice, ast.Constant)
                        and isinstance(candidate.slice.value, str)
                        else ""
                    )
                    if (
                        subscript_base.endswith(".modules")
                        or subscript_base.endswith(".__dict__")
                        or subscript_key
                        in {
                            "builtins",
                            "os",
                            "posix",
                            "_posixsubprocess",
                            "pty",
                            "subprocess",
                            "sys",
                            "eval",
                            "exec",
                            "open",
                            "__import__",
                        }
                    ):
                        dynamic_subscript = True
                        break
            if dynamic_subscript:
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
                "builtins.__import__",
                "pty.spawn",
                "pty.fork",
                "pty.openpty",
            }:
                raise SkillValidationError(
                    f"Python skill script uses prohibited dynamic execution " f"{call_name}: {name}"
                )
            if (
                call_name in {"open", "builtins.open", "io.open"}
                or call_name.startswith("open.")
                or call_name.startswith("builtins.open.")
                or call_name.startswith("io.open.")
                or call_name in {"codecs.open", "codecs.open."}
                or call_name.startswith("codecs.open.")
            ):
                raise SkillValidationError(
                    f"Python skill script uses prohibited unrestricted filesystem API "
                    f"{call_name}: {name}"
                )
            if isinstance(node.func, ast.Attribute) and isinstance(
                node.func.value,
                ast.BinOp,
            ):
                suspicious_binop = False
                attribute_value: ast.AST = node.func.value
                for candidate in ast.walk(attribute_value):
                    if isinstance(candidate, ast.Constant) and isinstance(
                        candidate.value,
                        (str, bytes),
                    ):
                        suspicious_binop = True
                        break
                    if isinstance(candidate, ast.Call):
                        constructor_name = resolved_call_name(candidate.func)
                        if constructor_name.startswith(
                            ("pathlib.Path", "pathlib.PosixPath", "pathlib.WindowsPath")
                        ):
                            suspicious_binop = True
                            break
                if suspicious_binop:
                    raise SkillValidationError(
                        f"Python skill script uses prohibited dynamic filesystem API "
                        f"{call_name}: {name}"
                    )
            filesystem_methods = {
                "read_bytes",
                "read_text",
                "write_bytes",
                "write_text",
                "open",
                "unlink",
                "rmdir",
                "rename",
                "replace",
                "mkdir",
                "touch",
                "chmod",
                "stat",
                "iterdir",
                "glob",
                "rglob",
            }
            if (
                call_name.startswith(("pathlib.Path", "pathlib.PosixPath", "pathlib.WindowsPath"))
                and call_name.rsplit(".", 1)[-1] in filesystem_methods
            ):
                base_name = ""
                if isinstance(node.func, ast.Attribute):
                    base_name = dotted_name(node.func.value)
                    if base_name in unsafe_assignment_aliases:
                        raise SkillValidationError(
                            f"Python skill script uses prohibited direct filesystem API "
                            f"{call_name}: {name}"
                        )
                attribute_value = (
                    node.func.value if isinstance(node.func, ast.Attribute) else node.func
                )
                for candidate in ast.walk(attribute_value):
                    if not isinstance(candidate, ast.Call):
                        continue
                    for arg in candidate.args:
                        if (
                            isinstance(arg, ast.Name)
                            and arg.id not in parameter_names
                            and arg.id not in assignment_aliases
                        ):
                            raise SkillValidationError(
                                f"Python skill script uses prohibited dynamic "
                                f"filesystem API {call_name}: {name}"
                            )
                literal_target = False
                for candidate in ast.walk(attribute_value):
                    if isinstance(candidate, ast.Call):
                        constructor_name = resolved_call_name(candidate.func)
                        if constructor_name not in {
                            "pathlib.Path",
                            "pathlib.PosixPath",
                            "pathlib.WindowsPath",
                        }:
                            continue
                        for arg in candidate.args:
                            if isinstance(arg, ast.Constant) and isinstance(
                                arg.value,
                                (str, bytes),
                            ):
                                literal_target = True
                                break
                    if literal_target:
                        break
                if literal_target:
                    raise SkillValidationError(
                        f"Python skill script uses prohibited direct filesystem API "
                        f"{call_name}: {name}"
                    )
                if ".with_suffix." in call_name:
                    continue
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
    re.compile(r"\b(?:pty|pipes|pdb|posix|_posixsubprocess)\b", re.I),
    re.compile(
        r"\b(?:spawnl|spawnle|spawnlp|spawnlpe|spawnv|spawnve|spawnvp|spawnvpe|forkpty)\b", re.I
    ),
    re.compile(r"(?:^|[;&|]\s*)(?:/bin/)?(?:ba)?sh\s+(?:-c\b|[^-\n])", re.I | re.M),
    re.compile(r"\b(?:bash|sh|python|python3|powershell|pwsh)\s+-c\b", re.I),
    re.compile(
        r"(?:^|[;&|]\s*)(?:python(?:w)?|python3|node|ruby|perl|php)\b(?:\.exe)?\s+[^\s]",
        re.I | re.M,
    ),
    re.compile(
        r"(?:^|[;&|]\s*)"
        r"(?:/(?:usr/)?(?:bin|sbin)/|[A-Za-z]:[/\\])"
        r"(?:python(?:w)?(?:3(?:\.\d+)?)?|node(?:\.exe)?|ruby|perl|php|lua)\b"
        r"\s+[^\s]",
        re.I | re.M,
    ),
    re.compile(
        r"(?:^|[;&|]\s*)(?:env|exec)\s+"
        r"(?:python(?:w)?(?:3(?:\.\d+)?)?|node|ruby|perl|php|lua|sh|bash)\b",
        re.I | re.M,
    ),
    re.compile(
        r"\b(?:cmd(?:\.exe)?|cscript(?:\.exe)?|wscript(?:\.exe)?|"
        r"osascript|lua|powershell(?:\.exe)?|pwsh(?:\.exe)?)(?:\s+|$)",
        re.I,
    ),
    re.compile(r"(?:^|[;&|]\s*)(?:source|\.)\s+[^\s]", re.I | re.M),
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
