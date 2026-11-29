"""Static Application Security Testing (SAST) Scanner for ChangeRadar.

Performs deterministic, language-aware AST and pattern matching to detect
vulnerabilities, exposed secrets, and insecure configurations across Python,
TypeScript/JavaScript, Go, Java, and other supported repository files.
"""

import ast
import logging
import os
import re
from typing import Any, Dict, List, Optional, Set

from app.services.security_rules import SECURITY_RULES, SecurityRule, calculate_shannon_entropy

logger = logging.getLogger(__name__)

# Extensions scanned for code-level security issues
SCANNABLE_EXTENSIONS: Set[str] = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs",
    ".go", ".java", ".rs", ".c", ".cpp", ".h", ".hpp",
    ".yaml", ".yml", ".json", ".env", ".conf", ".ini",
}

# Ignore paths for SAST code patterns (dependency lockfiles are handled by SCA)
IGNORED_DIRECTORIES: Set[str] = {
    ".git", "node_modules", "vendor", "__pycache__", ".venv", "venv",
    "dist", "build", "target", ".next", "out",
}

# Known placeholder strings in tests and documentation to prevent false positive secrets
KNOWN_DUMMY_SECRETS: Set[str] = {
    "your_api_key_here", "dummy_token_value", "my_secret_token", "test_secret_key",
    "password12345678", "placeholder_token", "example_secret_key", "changeme12345678",
    "default_password", "fake_access_key", "admin_password123",
}


def is_dummy_or_test_secret(secret_val: str) -> bool:
    """Check if matched string is an obvious documentation or test dummy placeholder."""
    val_lower = secret_val.lower().strip()
    if val_lower in KNOWN_DUMMY_SECRETS:
        return True
    if any(p in val_lower for p in ["placeholder", "example", "dummy", "your_", "<your", "todo"]):
        return True
    # If string consists of repeated identical characters (e.g. 'xxxxxxxxxxxx')
    if len(set(val_lower)) <= 3:
        return True
    return False


class PythonASTSecurityVisitor(ast.NodeVisitor):
    """AST Visitor detecting deterministic security vulnerabilities in Python code."""

    def __init__(self, file_path: str, source_lines: List[str]):
        self.file_path = file_path
        self.source_lines = source_lines
        self.findings: List[Dict[str, Any]] = []
        self.current_function: Optional[str] = None
        self.current_class: Optional[str] = None

    def visit_ClassDef(self, node: ast.ClassDef):
        prev = self.current_class
        self.current_class = node.name
        self.generic_visit(node)
        self.current_class = prev

    def visit_FunctionDef(self, node: ast.FunctionDef):
        prev = self.current_function
        self.current_function = node.name
        self.generic_visit(node)
        self.current_function = prev

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        prev = self.current_function
        self.current_function = node.name
        self.generic_visit(node)
        self.current_function = prev

    def _get_symbol_name(self) -> Optional[str]:
        if self.current_class and self.current_function:
            return f"{self.current_class}.{self.current_function}"
        return self.current_function or self.current_class

    def _get_line_snippet(self, start_line: int, end_line: Optional[int] = None) -> str:
        if not self.source_lines:
            return ""
        s = max(0, start_line - 1)
        e = min(len(self.source_lines), end_line or start_line)
        return "\n".join(self.source_lines[s:e]).strip()

    def visit_Call(self, node: ast.Call):
        func_name = self._resolve_func_name(node.func)
        line_num = getattr(node, "lineno", 1)

        # 1. SQL Injection: execute(f"...", execute("..." % var), execute("..." + var)
        if func_name and any(func_name.endswith(m) for m in [".execute", ".executemany", "cursor.execute"]):
            if node.args:
                arg0 = node.args[0]
                is_vuln = False
                vuln_type = "string_formatting"
                if isinstance(arg0, ast.JoinedStr):  # f-string
                    is_vuln = True
                    vuln_type = "f_string_interpolation"
                elif isinstance(arg0, ast.BinOp) and isinstance(arg0.op, (ast.Mod, ast.Add)):  # % or +
                    is_vuln = True
                    vuln_type = "concatenation_or_modulo"
                elif isinstance(arg0, ast.Call):
                    sub_func = self._resolve_func_name(arg0.func)
                    if sub_func and sub_func.endswith(".format"):
                        is_vuln = True
                        vuln_type = "str_format_call"

                if is_vuln:
                    rule = SECURITY_RULES["CR-SEC-SQLI-01"]
                    self.findings.append({
                        "rule_id": rule.rule_id,
                        "category": rule.category,
                        "severity": rule.severity,
                        "confidence": "high",
                        "title": rule.title,
                        "description": rule.description,
                        "file_path": self.file_path,
                        "start_line": line_num,
                        "end_line": getattr(node, "end_lineno", line_num),
                        "symbol_name": self._get_symbol_name(),
                        "matched_pattern": self._get_line_snippet(line_num),
                        "evidence": {"method": func_name, "construction_type": vuln_type},
                        "suggested_remediation": rule.suggested_remediation,
                    })

        # 2. Command Injection: os.system, subprocess.*(shell=True), eval, exec
        if func_name in ("os.system", "os.popen"):
            rule = SECURITY_RULES["CR-SEC-CMD-01"]
            self.findings.append({
                "rule_id": rule.rule_id,
                "category": rule.category,
                "severity": rule.severity,
                "confidence": "high",
                "title": rule.title,
                "description": f"Direct shell execution via {func_name}.",
                "file_path": self.file_path,
                "start_line": line_num,
                "end_line": getattr(node, "end_lineno", line_num),
                "symbol_name": self._get_symbol_name(),
                "matched_pattern": self._get_line_snippet(line_num),
                "evidence": {"function": func_name},
                "suggested_remediation": rule.suggested_remediation,
            })
        elif func_name in ("eval", "exec"):
            rule = SECURITY_RULES["CR-SEC-CMD-01"]
            self.findings.append({
                "rule_id": rule.rule_id,
                "category": rule.category,
                "severity": rule.severity,
                "confidence": "high",
                "title": f"Dynamic Code Execution via {func_name}",
                "description": f"Dynamic interpreter call to `{func_name}` allows arbitrary code evaluation.",
                "file_path": self.file_path,
                "start_line": line_num,
                "end_line": getattr(node, "end_lineno", line_num),
                "symbol_name": self._get_symbol_name(),
                "matched_pattern": self._get_line_snippet(line_num),
                "evidence": {"function": func_name},
                "suggested_remediation": "Avoid using eval/exec. Use structured parsers (e.g. ast.literal_eval) if required.",
            })
        elif func_name and func_name.startswith("subprocess."):
            # Check for shell=True keyword
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    rule = SECURITY_RULES["CR-SEC-CMD-01"]
                    self.findings.append({
                        "rule_id": rule.rule_id,
                        "category": rule.category,
                        "severity": rule.severity,
                        "confidence": "high",
                        "title": rule.title,
                        "description": f"`{func_name}` executed with shell=True enabled.",
                        "file_path": self.file_path,
                        "start_line": line_num,
                        "end_line": getattr(node, "end_lineno", line_num),
                        "symbol_name": self._get_symbol_name(),
                        "matched_pattern": self._get_line_snippet(line_num),
                        "evidence": {"function": func_name, "shell": True},
                        "suggested_remediation": rule.suggested_remediation,
                    })

        # 3. Unsafe Deserialization: pickle.loads, pickle.load, yaml.unsafe_load, yaml.load without SafeLoader
        if func_name in ("pickle.loads", "pickle.load", "_pickle.loads", "_pickle.load"):
            rule = SECURITY_RULES["CR-SEC-DESER-01"]
            self.findings.append({
                "rule_id": rule.rule_id,
                "category": rule.category,
                "severity": rule.severity,
                "confidence": "confirmed",
                "title": rule.title,
                "description": f"Insecure deserialization using `{func_name}`.",
                "file_path": self.file_path,
                "start_line": line_num,
                "end_line": getattr(node, "end_lineno", line_num),
                "symbol_name": self._get_symbol_name(),
                "matched_pattern": self._get_line_snippet(line_num),
                "evidence": {"deserializer": func_name},
                "suggested_remediation": rule.suggested_remediation,
            })
        elif func_name in ("yaml.unsafe_load",):
            rule = SECURITY_RULES["CR-SEC-DESER-01"]
            self.findings.append({
                "rule_id": rule.rule_id,
                "category": rule.category,
                "severity": rule.severity,
                "confidence": "confirmed",
                "title": rule.title,
                "description": f"Unsafe YAML parsing via `{func_name}`.",
                "file_path": self.file_path,
                "start_line": line_num,
                "end_line": getattr(node, "end_lineno", line_num),
                "symbol_name": self._get_symbol_name(),
                "matched_pattern": self._get_line_snippet(line_num),
                "evidence": {"deserializer": func_name},
                "suggested_remediation": "Replace with `yaml.safe_load()`.",
            })
        elif func_name == "yaml.load":
            # Check Loader argument
            has_safe_loader = False
            for kw in node.keywords:
                if kw.arg == "Loader":
                    loader_val = self._resolve_func_name(kw.value)
                    if loader_val in ("yaml.SafeLoader", "SafeLoader"):
                        has_safe_loader = True
            if not has_safe_loader:
                rule = SECURITY_RULES["CR-SEC-DESER-01"]
                self.findings.append({
                    "rule_id": rule.rule_id,
                    "category": rule.category,
                    "severity": rule.severity,
                    "confidence": "high",
                    "title": rule.title,
                    "description": "`yaml.load()` called without SafeLoader.",
                    "file_path": self.file_path,
                    "start_line": line_num,
                    "end_line": getattr(node, "end_lineno", line_num),
                    "symbol_name": self._get_symbol_name(),
                    "matched_pattern": self._get_line_snippet(line_num),
                    "evidence": {"function": "yaml.load", "loader": "unspecified or unsafe"},
                    "suggested_remediation": "Use `yaml.safe_load(data)`.",
                })

        # 4. Insecure Cryptography: hashlib.md5, hashlib.sha1
        if func_name in ("hashlib.md5", "hashlib.sha1"):
            # Check if usedforsecurity=False is set
            is_explicit_non_security = False
            for kw in node.keywords:
                if kw.arg == "usedforsecurity" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                    is_explicit_non_security = True
            if not is_explicit_non_security:
                rule = SECURITY_RULES["CR-SEC-CRYPTO-01"]
                algo = func_name.split(".")[-1].upper()
                self.findings.append({
                    "rule_id": rule.rule_id,
                    "category": rule.category,
                    "severity": rule.severity,
                    "confidence": "confirmed",
                    "title": f"Use of Weak Hash Algorithm ({algo})",
                    "description": f"`{func_name}` is vulnerable to collision attacks.",
                    "file_path": self.file_path,
                    "start_line": line_num,
                    "end_line": getattr(node, "end_lineno", line_num),
                    "symbol_name": self._get_symbol_name(),
                    "matched_pattern": self._get_line_snippet(line_num),
                    "evidence": {"algorithm": algo},
                    "suggested_remediation": rule.suggested_remediation,
                })

        # 5. Insecure TLS: verify=False in requests or httpx
        if func_name and any(func_name.startswith(p) for p in ("requests.", "httpx.")):
            for kw in node.keywords:
                if kw.arg == "verify" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                    rule = SECURITY_RULES["CR-SEC-TLS-01"]
                    self.findings.append({
                        "rule_id": rule.rule_id,
                        "category": rule.category,
                        "severity": rule.severity,
                        "confidence": "confirmed",
                        "title": rule.title,
                        "description": f"TLS verification explicitly disabled in `{func_name}(..., verify=False)`.",
                        "file_path": self.file_path,
                        "start_line": line_num,
                        "end_line": getattr(node, "end_lineno", line_num),
                        "symbol_name": self._get_symbol_name(),
                        "matched_pattern": self._get_line_snippet(line_num),
                        "evidence": {"function": func_name, "verify": False},
                        "suggested_remediation": rule.suggested_remediation,
                    })

        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign):
        line_num = getattr(node, "lineno", 1)
        # Check for weak random in security-sensitive assignment
        # e.g. token = random.random(), auth_key = random.randint(...)
        target_names = []
        for target in node.targets:
            if isinstance(target, ast.Name):
                target_names.append(target.id.lower())

        is_security_target = any(
            any(k in name for k in ("token", "password", "secret", "nonce", "auth", "session_id", "salt", "api_key"))
            for name in target_names
        )

        if is_security_target and isinstance(node.value, ast.Call):
            called_name = self._resolve_func_name(node.value.func)
            if called_name and any(called_name.startswith(p) for p in ("random.random", "random.randint", "random.choice", "random.randrange")):
                rule = SECURITY_RULES["CR-SEC-RANDOM-01"]
                self.findings.append({
                    "rule_id": rule.rule_id,
                    "category": rule.category,
                    "severity": rule.severity,
                    "confidence": "medium",
                    "title": rule.title,
                    "description": f"Pseudo-random `{called_name}` assigned to security-sensitive variable `{', '.join(target_names)}`.",
                    "file_path": self.file_path,
                    "start_line": line_num,
                    "end_line": getattr(node, "end_lineno", line_num),
                    "symbol_name": self._get_symbol_name(),
                    "matched_pattern": self._get_line_snippet(line_num),
                    "evidence": {"target": target_names, "generator": called_name},
                    "suggested_remediation": "Use `secrets.token_hex()` or `secrets.token_urlsafe()` for security tokens.",
                })

        self.generic_visit(node)

    def _resolve_func_name(self, func_node: Any) -> Optional[str]:
        if isinstance(func_node, ast.Name):
            return func_node.id
        elif isinstance(func_node, ast.Attribute):
            val = self._resolve_func_name(func_node.value)
            return f"{val}.{func_node.attr}" if val else func_node.attr
        return None


# ── Polyglot Pattern Signatures ──────────────────────────────────────────────

PATTERNS_SECRETS = [
    # AWS Access Key ID
    (re.compile(r'(?:^|[^A-Z0-9])(AKIA[0-9A-Z]{16})(?:[^A-Z0-9]|$)'), "AWS Access Key ID", "critical"),
    # GitHub Personal Access Token
    (re.compile(r'(?:^|[^a-zA-Z0-9_])(ghp_[a-zA-Z0-9]{36}|github_pat_[a-zA-Z0-9_]{82})(?:[^a-zA-Z0-9_]|$)'), "GitHub Personal Access Token", "critical"),
    # Slack Token
    (re.compile(r'(xox[baprs]-[0-9a-zA-Z]{10,48})'), "Slack API Token", "critical"),
    # Private Key Header
    (re.compile(r'-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----'), "Private Cryptographic Key", "critical"),
]

PATTERN_GENERIC_SECRET_ASSIGN = re.compile(
    r'(?i)(?:api[_-]?key|auth[_-]?token|secret[_-]?key|client[_-]?secret|jwt[_-]?secret|password|access[_-]?token)\s*[:=]\s*["\']([^"\'\s]{16,})["\']'
)

PATTERNS_POLYGLOT_CODE = [
    # JS/TS dangerouslySetInnerHTML
    (
        re.compile(r'dangerouslySetInnerHTML\s*=\s*\{\s*\{\s*__html\s*:'),
        "CR-SEC-XSS-01",
        "React dangerouslySetInnerHTML unescaped HTML injection",
        {".jsx", ".tsx", ".js", ".ts"},
    ),
    # JS/TS innerHTML assignment
    (
        re.compile(r'\.innerHTML\s*=\s*[^;\n]+'),
        "CR-SEC-XSS-01",
        "Direct innerHTML DOM modification",
        {".js", ".ts", ".jsx", ".tsx"},
    ),
    # JS/TS child_process.exec
    (
        re.compile(r'child_process\.(?:exec|execSync)\s*\('),
        "CR-SEC-CMD-01",
        "Node.js child_process shell command execution",
        {".js", ".ts", ".mjs", ".cjs"},
    ),
    # Insecure TLS in JS: NODE_TLS_REJECT_UNAUTHORIZED = '0'
    (
        re.compile(r'NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*["\']?0["\']?'),
        "CR-SEC-TLS-01",
        "Node.js TLS certificate rejection disabled (NODE_TLS_REJECT_UNAUTHORIZED='0')",
        {".js", ".ts", ".env", ".json", ".yaml", ".yml"},
    ),
    # Insecure TLS in Go: InsecureSkipVerify: true
    (
        re.compile(r'InsecureSkipVerify\s*:\s*true'),
        "CR-SEC-TLS-01",
        "Go TLS InsecureSkipVerify enabled",
        {".go"},
    ),
    # Go SQL injection via fmt.Sprintf
    (
        re.compile(r'\.(?:Query|QueryRow|Exec)\s*\(\s*fmt\.Sprintf\s*\('),
        "CR-SEC-SQLI-01",
        "Go SQL query constructed via fmt.Sprintf",
        {".go"},
    ),
    # Java raw SQL concatenation
    (
        re.compile(r'(?:executeQuery|executeUpdate)\s*\(\s*["\']\s*SELECT|INSERT|UPDATE|DELETE.*\+\s*[a-zA-Z0-9_]+'),
        "CR-SEC-SQLI-01",
        "Java SQL statement concatenated with variable",
        {".java"},
    ),
    # Java ObjectInputStream.readObject
    (
        re.compile(r'\.readObject\s*\(\s*\)'),
        "CR-SEC-DESER-01",
        "Java ObjectInputStream.readObject() unsafe deserialization",
        {".java"},
    ),
]


def scan_file_for_sast(file_path: str, content: str) -> List[Dict[str, Any]]:
    """Scan a single repository file for static security findings."""
    findings: List[Dict[str, Any]] = []
    lines = content.splitlines()
    _, ext = os.path.splitext(file_path)
    ext = ext.lower()

    # 1. Check for Python AST if python file
    if ext == ".py":
        try:
            tree = ast.parse(content, filename=file_path)
            visitor = PythonASTSecurityVisitor(file_path, lines)
            visitor.visit(tree)
            findings.extend(visitor.findings)
        except SyntaxError:
            # Fall back to regex scanning if file has syntax errors
            pass
        except Exception as e:
            logger.debug(f"AST parse error for {file_path}: {e}")

    # 2. Check for Hardcoded Secrets across all scannable files
    for line_idx, line in enumerate(lines, start=1):
        # Skip commented lines in tests/docs if obvious
        trimmed = line.strip()
        if trimmed.startswith("#") or trimmed.startswith("//"):
            # Check if comment contains a real private key header or real token
            if "-----BEGIN" not in line and "AKIA" not in line and "ghp_" not in line:
                continue

        # Explicit known secret formats
        for pattern, secret_type, severity in PATTERNS_SECRETS:
            match = pattern.search(line)
            if match:
                matched_val = match.group(1) if match.groups() else match.group(0)
                if not is_dummy_or_test_secret(matched_val):
                    rule = SECURITY_RULES["CR-SEC-SECRET-01"]
                    findings.append({
                        "rule_id": rule.rule_id,
                        "category": rule.category,
                        "severity": severity,
                        "confidence": "high",
                        "title": f"Exposed {secret_type}",
                        "description": f"Potential {secret_type} committed in source code.",
                        "file_path": file_path,
                        "start_line": line_idx,
                        "end_line": line_idx,
                        "symbol_name": None,
                        "matched_pattern": line.strip()[:100],
                        "evidence": {"secret_type": secret_type, "length": len(matched_val)},
                        "suggested_remediation": rule.suggested_remediation,
                    })

        # Generic password/token assignment with Shannon entropy check
        generic_match = PATTERN_GENERIC_SECRET_ASSIGN.search(line)
        if generic_match:
            candidate = generic_match.group(1)
            entropy = calculate_shannon_entropy(candidate)
            # True random tokens / passwords typically have entropy > 3.2 and length >= 16
            if entropy >= 3.2 and len(candidate) >= 16 and not is_dummy_or_test_secret(candidate):
                rule = SECURITY_RULES["CR-SEC-SECRET-01"]
                findings.append({
                    "rule_id": rule.rule_id,
                    "category": rule.category,
                    "severity": "critical",
                    "confidence": "high",
                    "title": rule.title,
                    "description": "High-entropy credential or secret token assigned in code.",
                    "file_path": file_path,
                    "start_line": line_idx,
                    "end_line": line_idx,
                    "symbol_name": None,
                    "matched_pattern": line.strip()[:100],
                    "evidence": {"entropy": round(entropy, 2), "length": len(candidate)},
                    "suggested_remediation": rule.suggested_remediation,
                })

    # 3. Check for Polyglot Code Patterns
    for line_idx, line in enumerate(lines, start=1):
        for pattern, rule_id, desc, valid_exts in PATTERNS_POLYGLOT_CODE:
            if ext in valid_exts:
                if pattern.search(line):
                    rule = SECURITY_RULES.get(rule_id)
                    if rule:
                        # Avoid duplicate findings if Python AST already caught it
                        already_found = any(
                            f["rule_id"] == rule_id and f["start_line"] == line_idx
                            for f in findings
                        )
                        if not already_found:
                            findings.append({
                                "rule_id": rule.rule_id,
                                "category": rule.category,
                                "severity": rule.severity,
                                "confidence": rule.default_confidence,
                                "title": rule.title,
                                "description": desc,
                                "file_path": file_path,
                                "start_line": line_idx,
                                "end_line": line_idx,
                                "symbol_name": None,
                                "matched_pattern": line.strip()[:120],
                                "evidence": {"pattern": pattern.pattern},
                                "suggested_remediation": rule.suggested_remediation,
                            })

    for f in findings:
        f.setdefault("finding_type", "sast")

    return findings


def run_sast_scan(
    repo_root: str,
    repository_files: Optional[List[Any]] = None,
) -> List[Dict[str, Any]]:
    """Scan all eligible files in repository for static security vulnerabilities."""
    all_findings: List[Dict[str, Any]] = []

    # If list of RepositoryFile records is provided, scan their paths
    if repository_files:
        for rf in repository_files:
            rel_path = getattr(rf, "file_path", None)
            if not rel_path:
                continue

            parts = rel_path.replace("\\", "/").split("/")
            if any(p in IGNORED_DIRECTORIES for p in parts):
                continue

            _, ext = os.path.splitext(rel_path)
            if ext.lower() not in SCANNABLE_EXTENSIONS:
                continue

            abs_path = os.path.join(repo_root, rel_path)
            if os.path.isfile(abs_path):
                try:
                    with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                    file_findings = scan_file_for_sast(rel_path, content)
                    all_findings.extend(file_findings)
                except Exception as e:
                    logger.debug(f"Error reading {abs_path}: {e}")
    else:
        # Walk directory
        for root, dirs, files in os.walk(repo_root):
            dirs[:] = [d for d in dirs if d not in IGNORED_DIRECTORIES]
            for file in files:
                _, ext = os.path.splitext(file)
                if ext.lower() in SCANNABLE_EXTENSIONS:
                    abs_path = os.path.join(root, file)
                    rel_path = os.path.relpath(abs_path, repo_root).replace("\\", "/")
                    try:
                        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        file_findings = scan_file_for_sast(rel_path, content)
                        all_findings.extend(file_findings)
                    except Exception as e:
                        logger.debug(f"Error reading {abs_path}: {e}")

    return all_findings
