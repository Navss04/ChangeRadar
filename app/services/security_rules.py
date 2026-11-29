"""Security rule definitions and categorization for ChangeRadar SAST.

Provides deterministic detection criteria, severity classifications,
and remediation guidance for common web and system vulnerabilities.
"""

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SecurityRule:
    rule_id: str
    category: str
    severity: str  # critical, high, medium, low, informational
    default_confidence: str  # confirmed, high, medium, low
    title: str
    description: str
    explanation: str
    suggested_remediation: str
    cwe_id: Optional[str] = None
    references: List[str] = field(default_factory=list)


SECURITY_RULES: Dict[str, SecurityRule] = {
    "CR-SEC-SQLI-01": SecurityRule(
        rule_id="CR-SEC-SQLI-01",
        category="sql_injection",
        severity="critical",
        default_confidence="high",
        title="Potential SQL Injection via Unparameterized Query Construction",
        description="SQL statement is constructed dynamically using string concatenation, f-strings, or string formatting.",
        explanation=(
            "Constructing SQL queries using dynamic string formatting allows attacker-controlled input to alter "
            "the query logic, potentially exposing or modifying confidential database records."
        ),
        suggested_remediation=(
            "Use parameterized queries, prepared statements, or an ORM with bound parameters instead of "
            "string interpolation. For example: `cursor.execute('SELECT * FROM users WHERE id = %s', (user_id,))`"
        ),
        cwe_id="CWE-89",
        references=["https://owasp.org/www-community/attacks/SQL_Injection"],
    ),
    "CR-SEC-CMD-01": SecurityRule(
        rule_id="CR-SEC-CMD-01",
        category="command_injection",
        severity="critical",
        default_confidence="high",
        title="Command Injection / Unsafe Process Execution",
        description="Shell execution function invoked with dynamic arguments or shell=True enabled.",
        explanation=(
            "Passing unsanitized input to shell interpreters (such as `os.system`, `subprocess(..., shell=True)`, "
            "or `child_process.exec`) allows arbitrary system command execution with the privileges of the application."
        ),
        suggested_remediation=(
            "Pass command arguments as a validated list/array without a shell interpreter: "
            "`subprocess.run(['command', arg1, arg2], check=True, shell=False)`"
        ),
        cwe_id="CWE-78",
        references=["https://owasp.org/www-community/attacks/Command_Injection"],
    ),
    "CR-SEC-DESER-01": SecurityRule(
        rule_id="CR-SEC-DESER-01",
        category="unsafe_deserialization",
        severity="critical",
        default_confidence="confirmed",
        title="Unsafe Object Deserialization",
        description="Untrusted binary or YAML data deserialized with arbitrary code execution capabilities.",
        explanation=(
            "Deserializing untrusted data with formats like Python's `pickle` or `yaml.load()` (without SafeLoader) "
            "can trigger arbitrary code execution during instantiation."
        ),
        suggested_remediation=(
            "Use safe, structured formats such as JSON (`json.loads`) or safe YAML (`yaml.safe_load`). "
            "Never unpickle untrusted binary payloads."
        ),
        cwe_id="CWE-502",
        references=["https://owasp.org/www-project-top-ten/2017/A8_2017-Insecure_Deserialization"],
    ),
    "CR-SEC-PATH-01": SecurityRule(
        rule_id="CR-SEC-PATH-01",
        category="path_traversal",
        severity="high",
        default_confidence="medium",
        title="Potential Path Traversal / Insecure File Access",
        description="File path constructed from unvalidated variables without canonical path validation.",
        explanation=(
            "Allowing unvalidated input in file path operations can permit attackers to read or overwrite "
            "arbitrary files outside the intended directory via dot-dot-slash (`../`) sequences."
        ),
        suggested_remediation=(
            "Canonicalize paths and verify that the target starts with the allowed base directory: "
            "`os.path.abspath(target).startswith(os.path.abspath(base_dir))`"
        ),
        cwe_id="CWE-22",
        references=["https://owasp.org/www-community/attacks/Path_Traversal"],
    ),
    "CR-SEC-SECRET-01": SecurityRule(
        rule_id="CR-SEC-SECRET-01",
        category="hardcoded_secret",
        severity="critical",
        default_confidence="high",
        title="Hardcoded Credential, Token, or Private Key",
        description="Source code contains plaintext credentials, cloud access tokens, or private cryptographic keys.",
        explanation=(
            "Committing secrets directly into version control exposes credentials to all repository viewers and "
            "persists them in Git history even if subsequently deleted."
        ),
        suggested_remediation=(
            "Move credentials to environment variables or a dedicated secret management vault (e.g. AWS Secrets Manager, "
            "HashiCorp Vault). Revoke and rotate the exposed credential immediately."
        ),
        cwe_id="CWE-798",
        references=["https://owasp.org/www-community/vulnerabilities/Use_of_hard-coded_password"],
    ),
    "CR-SEC-CRYPTO-01": SecurityRule(
        rule_id="CR-SEC-CRYPTO-01",
        category="insecure_cryptography",
        severity="high",
        default_confidence="confirmed",
        title="Broken or Deprecated Cryptographic Algorithm",
        description="Use of collision-vulnerable or weak cryptographic algorithms (MD5, SHA1, DES, RC4, AES-ECB).",
        explanation=(
            "Algorithms like MD5 and SHA-1 suffer from practical collision attacks and are unsuitable for digital signatures "
            "or password hashing. Cipher modes like ECB leak data patterns."
        ),
        suggested_remediation=(
            "Use SHA-256 or SHA-3 for secure hashing, Argon2id/bcrypt for password storage, and AES-GCM for symmetric encryption."
        ),
        cwe_id="CWE-327",
        references=["https://owasp.org/www-project-top-ten/2017/A3_2017-Sensitive_Data_Exposure"],
    ),
    "CR-SEC-RANDOM-01": SecurityRule(
        rule_id="CR-SEC-RANDOM-01",
        category="weak_randomness",
        severity="medium",
        default_confidence="medium",
        title="Cryptographically Weak Pseudo-Random Number Generator in Security Context",
        description="Standard PRNG (e.g. random.random, Math.random) utilized in security-sensitive assignment.",
        explanation=(
            "Standard pseudo-random number generators are predictable and must not be used for cryptographic keys, "
            "session tokens, password reset links, or nonces."
        ),
        suggested_remediation=(
            "Use cryptographically secure random number generators such as Python's `secrets` module, "
            "Node.js `crypto.randomBytes()`, or Go `crypto/rand`."
        ),
        cwe_id="CWE-338",
        references=["https://owasp.org/www-community/vulnerabilities/Insecure_Randomness"],
    ),
    "CR-SEC-XSS-01": SecurityRule(
        rule_id="CR-SEC-XSS-01",
        category="cross_site_scripting",
        severity="high",
        default_confidence="high",
        title="Potential Cross-Site Scripting (XSS) via Unescaped HTML Injection",
        description="Direct injection of unescaped HTML content (dangerouslySetInnerHTML, innerHTML, raw template).",
        explanation=(
            "Rendering unescaped HTML or untrusted user content directly in browser DOM contexts allows execution "
            "of malicious JavaScript in the victim's session."
        ),
        suggested_remediation=(
            "Avoid inserting raw HTML. Use standard text nodes or sanitize HTML using a proven sanitizer such as DOMPurify."
        ),
        cwe_id="CWE-79",
        references=["https://owasp.org/www-community/attacks/xss/"],
    ),
    "CR-SEC-TLS-01": SecurityRule(
        rule_id="CR-SEC-TLS-01",
        category="insecure_transport",
        severity="high",
        default_confidence="confirmed",
        title="Disabled TLS Certificate Verification or Insecure Transport",
        description="TLS verification explicitly disabled (verify=False, NODE_TLS_REJECT_UNAUTHORIZED=0, InsecureSkipVerify).",
        explanation=(
            "Disabling TLS certificate verification renders HTTPS connections vulnerable to man-in-the-middle (MITM) "
            "interception, allowing attackers to read or alter encrypted communications."
        ),
        suggested_remediation=(
            "Always keep certificate verification enabled. Install custom or corporate CA certificates in the system "
            "trust store rather than disabling verification in client configurations."
        ),
        cwe_id="CWE-295",
        references=["https://cwe.mitre.org/data/definitions/295.html"],
    ),
}


def calculate_shannon_entropy(data: str) -> float:
    """Calculate Shannon entropy of a string to distinguish high-entropy secrets from dummy values."""
    if not data:
        return 0.0
    entropy = 0.0
    length = len(data)
    frequencies = {}
    for char in data:
        frequencies[char] = frequencies.get(char, 0) + 1
    for count in frequencies.values():
        p = count / length
        entropy -= p * math.log2(p)
    return entropy
