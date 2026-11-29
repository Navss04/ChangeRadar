"""Comprehensive Test Suite for Phase 17: Security & Dependency Vulnerability Detection."""

import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.repository import Repository
from app.models.repository_file import RepositoryFile
from app.models.security_finding import SecurityFinding
from app.models.security_report import SecurityReport
from app.services import (
    dependency_scanner,
    sast_scanner,
    security_analysis_service,
    security_rules,
    vulnerability_database_service,
)


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database session."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


# ── 1. SAST SQL Injection Tests ──────────────────────────────────────────────

def test_sast_sql_injection():
    """Verify detection of SQL injection and avoidance of false positives on parameterized queries."""
    vuln_code = '''
def get_user_by_id(cursor, user_id):
    # Vulnerable f-string
    cursor.execute(f"SELECT * FROM users WHERE id = {user_id}")

def search_products(cursor, query):
    # Vulnerable string concatenation
    cursor.execute("SELECT * FROM products WHERE name = '" + query + "'")
'''
    findings = sast_scanner.scan_file_for_sast("app/queries.py", vuln_code)
    sqli_findings = [f for f in findings if f["category"] == "sql_injection"]
    assert len(sqli_findings) == 2
    assert sqli_findings[0]["severity"] == "critical"
    assert "CR-SEC-SQLI-01" in sqli_findings[0]["rule_id"]

    # Test safe parameterized query
    safe_code = '''
def get_user_safe(cursor, user_id):
    # Safe parameterized query
    cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
'''
    safe_findings = sast_scanner.scan_file_for_sast("app/safe_queries.py", safe_code)
    assert not any(f["category"] == "sql_injection" for f in safe_findings)


# ── 2. SAST Command Injection Tests ──────────────────────────────────────────

def test_sast_command_injection():
    """Verify detection of command execution and shell=True vulnerabilities."""
    vuln_code = '''
import os
import subprocess

def run_backup(target_path):
    os.system("tar -czf backup.tar.gz " + target_path)

def ping_host(host):
    subprocess.run(f"ping -c 1 {host}", shell=True)

def eval_code(user_input):
    eval(user_input)
'''
    findings = sast_scanner.scan_file_for_sast("app/tasks.py", vuln_code)
    cmd_findings = [f for f in findings if f["category"] == "command_injection"]
    assert len(cmd_findings) == 3
    assert any("os.system" in f["description"] for f in cmd_findings)
    assert any("shell=True" in f["description"] for f in cmd_findings)
    assert any("eval" in f["description"] for f in cmd_findings)

    # Safe command execution with argument list
    safe_code = '''
import subprocess

def ping_host_safe(host):
    # Safe array without shell=True
    subprocess.run(["ping", "-c", "1", "127.0.0.1"], check=True)
'''
    safe_findings = sast_scanner.scan_file_for_sast("app/safe_tasks.py", safe_code)
    assert not any(f["category"] == "command_injection" for f in safe_findings)


# ── 3. SAST Unsafe Deserialization Tests ─────────────────────────────────────

def test_sast_unsafe_deserialization():
    """Verify detection of pickle and unsafe yaml deserialization."""
    vuln_code = '''
import pickle
import yaml

def load_session(data):
    return pickle.loads(data)

def parse_config(yaml_str):
    return yaml.unsafe_load(yaml_str)
'''
    findings = sast_scanner.scan_file_for_sast("app/deser.py", vuln_code)
    deser_findings = [f for f in findings if f["category"] == "unsafe_deserialization"]
    assert len(deser_findings) == 2
    assert deser_findings[0]["severity"] == "critical"

    # Safe deserialization
    safe_code = '''
import json
import yaml

def load_safe(data):
    json_data = json.loads(data)
    yaml_data = yaml.safe_load(data)
    return json_data, yaml_data
'''
    safe_findings = sast_scanner.scan_file_for_sast("app/safe_deser.py", safe_code)
    assert not any(f["category"] == "unsafe_deserialization" for f in safe_findings)


# ── 4. SAST Secrets & Entropy Tests ─────────────────────────────────────────

def test_sast_secrets_and_entropy():
    """Verify detection of true secrets and exclusion of dummy placeholders."""
    vuln_code = '''
# Sensitive cloud configuration
AWS_KEY = "AKIA1234567890ABCDEF"
GITHUB_SECRET = "ghp_123456789012345678901234567890123456"
PROD_DB_PASSWORD = "xK9#vL2$mP0!wQ8@zR7"
'''
    findings = sast_scanner.scan_file_for_sast("config/secrets.py", vuln_code)
    secret_findings = [f for f in findings if f["category"] == "hardcoded_secret"]
    assert len(secret_findings) >= 3
    assert any("AWS" in f["title"] for f in secret_findings)
    assert any("GitHub" in f["title"] for f in secret_findings)

    # Obvious test dummy placeholders should be filtered out
    dummy_code = '''
API_KEY = "your_api_key_here"
PASSWORD = "dummy_password"
TEST_SECRET = "placeholder_token"
'''
    dummy_findings = sast_scanner.scan_file_for_sast("config/dummy.py", dummy_code)
    assert len([f for f in dummy_findings if f["category"] == "hardcoded_secret"]) == 0


# ── 5. SAST Cryptography, Randomness & TLS Tests ─────────────────────────────

def test_sast_crypto_random_tls():
    """Verify detection of weak crypto, weak PRNG in security context, and disabled TLS verification."""
    vuln_code = '''
import hashlib
import random
import requests

def hash_password(pwd):
    # Weak MD5
    return hashlib.md5(pwd.encode()).hexdigest()

def generate_session_token():
    # Weak random for security token
    token = random.randint(100000, 999999)
    return token

def call_remote():
    # Insecure TLS verify=False
    return requests.get("https://internal.corp", verify=False)
'''
    findings = sast_scanner.scan_file_for_sast("app/utils.py", vuln_code)
    crypto_f = [f for f in findings if f["category"] == "insecure_cryptography"]
    random_f = [f for f in findings if f["category"] == "weak_randomness"]
    tls_f = [f for f in findings if f["category"] == "insecure_transport"]

    assert len(crypto_f) == 1
    assert "MD5" in crypto_f[0]["title"]
    assert len(random_f) == 1
    assert len(tls_f) == 1

    # Safe usages
    safe_code = '''
import hashlib
import secrets
import requests

def calc_file_etag(data):
    # Explicit non-security MD5
    return hashlib.md5(data, usedforsecurity=False).hexdigest()

def generate_secure_token():
    return secrets.token_hex(32)

def call_remote_safe():
    return requests.get("https://internal.corp")
'''
    safe_findings = sast_scanner.scan_file_for_sast("app/safe_utils.py", safe_code)
    assert not any(f["category"] in ("insecure_cryptography", "weak_randomness", "insecure_transport") for f in safe_findings)


# ── 6. SAST Polyglot Pattern Tests ──────────────────────────────────────────

def test_sast_polyglot_patterns():
    """Verify detection of vulnerabilities in JS/TS, Go, and Java."""
    # React XSS in TSX
    tsx_code = '''
import React from 'react';
export function UserProfile({ bio }: { bio: string }) {
    return <div dangerouslySetInnerHTML={{ __html: bio }} />;
}
'''
    tsx_findings = sast_scanner.scan_file_for_sast("components/Profile.tsx", tsx_code)
    assert any(f["category"] == "cross_site_scripting" for f in tsx_findings)

    # Node.js command injection
    js_code = '''
const { exec } = require('child_process');
function backup(folder) {
    child_process.exec(`tar -czf backup.tar.gz ${folder}`);
}
'''
    js_findings = sast_scanner.scan_file_for_sast("server/task.js", js_code)
    assert any(f["category"] == "command_injection" for f in js_findings)

    # Go Insecure TLS
    go_code = '''
package main
import "crypto/tls"
func initClient() {
    config := &tls.Config{InsecureSkipVerify: true}
}
'''
    go_findings = sast_scanner.scan_file_for_sast("client.go", go_code)
    assert any(f["category"] == "insecure_transport" for f in go_findings)

    # Java ObjectInputStream deserialization
    java_code = '''
import java.io.*;
public class SessionManager {
    public Object loadUser(InputStream is) throws Exception {
        ObjectInputStream ois = new ObjectInputStream(is);
        return ois.readObject();
    }
}
'''
    java_findings = sast_scanner.scan_file_for_sast("SessionManager.java", java_code)
    assert any(f["category"] == "unsafe_deserialization" for f in java_findings)


# ── 7. SCA Dependency Manifest Parsing Tests ─────────────────────────────────

def test_dependency_manifest_parsing():
    """Verify parsing of dependency manifests across Python, JS, Java, Go, Rust."""
    # Python requirements.txt
    py_req = "requests==2.28.0\nflask==2.2.0\nurllib3>=2.0.0,<2.0.7\n"
    deps_py = dependency_scanner.parse_requirements_txt("requirements.txt", py_req)
    assert len(deps_py) == 3
    assert deps_py[0].package_name == "requests"
    assert deps_py[0].version == "2.28.0"

    # JS package.json
    js_pkg = json.dumps({
        "dependencies": {
            "lodash": "4.17.20",
            "express": "4.18.1"
        }
    })
    deps_js = dependency_scanner.parse_package_json("package.json", js_pkg)
    assert len(deps_js) == 2
    assert any(d.package_name == "lodash" and d.version == "4.17.20" for d in deps_js)

    # Maven pom.xml
    pom_xml = '''<project>
        <dependencies>
            <dependency>
                <groupId>org.apache.logging.log4j</groupId>
                <artifactId>log4j-core</artifactId>
                <version>2.14.1</version>
            </dependency>
        </dependencies>
    </project>'''
    deps_mvn = dependency_scanner.parse_pom_xml("pom.xml", pom_xml)
    assert len(deps_mvn) == 1
    assert deps_mvn[0].package_name == "org.apache.logging.log4j:log4j-core"
    assert deps_mvn[0].version == "2.14.1"

    # Go go.mod
    go_mod = '''module example.com/app
go 1.21
require (
    golang.org/x/net v0.10.0
    github.com/stretchr/testify v1.8.4
)
'''
    deps_go = dependency_scanner.parse_go_mod("go.mod", go_mod)
    assert len(deps_go) == 2
    assert any(d.package_name == "golang.org/x/net" and d.version == "0.10.0" for d in deps_go)


# ── 8. SCA Vulnerability Range Matching Tests ────────────────────────────────

def test_vulnerability_range_matching():
    """Verify exact version matching against affected advisory ranges."""
    # Vulnerable requests version
    matches_vuln, src = vulnerability_database_service.match_vulnerabilities_for_package(
        package_name="requests",
        installed_version="2.28.0",
        ecosystem="PyPI",
        allow_network=False,
    )
    assert len(matches_vuln) >= 1
    assert matches_vuln[0].cve_id == "CVE-2023-32681"
    assert matches_vuln[0].fixed_version == "2.31.0"

    # Patched requests version
    matches_safe, _ = vulnerability_database_service.match_vulnerabilities_for_package(
        package_name="requests",
        installed_version="2.31.0",
        ecosystem="PyPI",
        allow_network=False,
    )
    assert len(matches_safe) == 0

    # Vulnerable lodash
    matches_lodash, _ = vulnerability_database_service.match_vulnerabilities_for_package(
        package_name="lodash",
        installed_version="4.17.20",
        ecosystem="npm",
        allow_network=False,
    )
    assert len(matches_lodash) >= 1
    assert matches_lodash[0].cve_id == "CVE-2021-23337"

    # Vulnerable Log4j (Log4Shell)
    matches_log4j, _ = vulnerability_database_service.match_vulnerabilities_for_package(
        package_name="org.apache.logging.log4j:log4j-core",
        installed_version="2.14.1",
        ecosystem="Maven",
        allow_network=False,
    )
    assert len(matches_log4j) >= 1
    assert matches_log4j[0].severity == "critical"
    assert matches_log4j[0].cve_id == "CVE-2021-44228"


# ── 9. End-to-End Security Analysis & Repository Isolation Tests ─────────────

def test_end_to_end_security_analysis_and_isolation(db_session):
    """Verify full orchestration, database persistence, and cross-repo data isolation."""
    temp_dir = tempfile.mkdtemp(prefix="changeradar_sec_test_")
    try:
        repo_a_path = os.path.join(temp_dir, "repo_a")
        repo_b_path = os.path.join(temp_dir, "repo_b")
        os.makedirs(repo_a_path)
        os.makedirs(repo_b_path)

        # Setup Repo A with vulnerable code and vulnerable dependency
        with open(os.path.join(repo_a_path, "server.py"), "w", encoding="utf-8") as f:
            f.write('def query(c, uid): c.execute(f"SELECT * FROM u WHERE id={uid}")\n')
        with open(os.path.join(repo_a_path, "requirements.txt"), "w", encoding="utf-8") as f:
            f.write("requests==2.28.0\n")

        # Setup Repo B with clean code and safe dependency
        with open(os.path.join(repo_b_path, "server.py"), "w", encoding="utf-8") as f:
            f.write('def query_safe(c, uid): c.execute("SELECT * FROM u WHERE id=%s", (uid,))\n')
        with open(os.path.join(repo_b_path, "requirements.txt"), "w", encoding="utf-8") as f:
            f.write("requests==2.31.0\n")

        repo_a = Repository(
            id=str(uuid.uuid4()),
            name="vulnerable-repo-a",
            url="https://github.com/test/repo-a",
            branch="main",
            local_path=repo_a_path,
        )
        repo_b = Repository(
            id=str(uuid.uuid4()),
            name="clean-repo-b",
            url="https://github.com/test/repo-b",
            branch="main",
            local_path=repo_b_path,
        )
        db_session.add(repo_a)
        db_session.add(repo_b)
        db_session.commit()

        file_a1 = RepositoryFile(repository_id=repo_a.id, file_path="server.py", language="python")
        file_a2 = RepositoryFile(repository_id=repo_a.id, file_path="requirements.txt", language="text")
        file_b1 = RepositoryFile(repository_id=repo_b.id, file_path="server.py", language="python")
        file_b2 = RepositoryFile(repository_id=repo_b.id, file_path="requirements.txt", language="text")
        db_session.add_all([file_a1, file_a2, file_b1, file_b2])
        db_session.commit()

        # Run analysis for Repo A
        report_a, findings_a = security_analysis_service.run_repository_security_analysis(
            repository_id=repo_a.id,
            db=db_session,
            allow_network=False,
        )

        assert report_a.total_findings >= 2
        assert report_a.sast_count >= 1
        assert report_a.sca_count >= 1
        assert any(f.category == "sql_injection" for f in findings_a)
        assert any(f.package_name == "requests" for f in findings_a)

        # Run analysis for Repo B
        report_b, findings_b = security_analysis_service.run_repository_security_analysis(
            repository_id=repo_b.id,
            db=db_session,
            allow_network=False,
        )

        assert report_b.total_findings == 0
        assert len(findings_b) == 0

        # Enforce strict repository isolation
        db_findings_a = db_session.query(SecurityFinding).filter_by(repository_id=repo_a.id).all()
        db_findings_b = db_session.query(SecurityFinding).filter_by(repository_id=repo_b.id).all()

        assert len(db_findings_a) == report_a.total_findings
        assert len(db_findings_b) == 0
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_security_rest_endpoints(db_session):
    """Verify security report and filterable findings REST endpoints."""
    temp_dir = tempfile.mkdtemp(prefix="changeradar_sec_api_")
    try:
        repo_path = os.path.join(temp_dir, "api_repo")
        os.makedirs(repo_path)
        with open(os.path.join(repo_path, "api.py"), "w", encoding="utf-8") as f:
            f.write('def query(c, q): c.execute("SELECT * FROM x WHERE id=" + q)\n')
        with open(os.path.join(repo_path, "requirements.txt"), "w", encoding="utf-8") as f:
            f.write("requests==2.28.0\n")

        repo = Repository(
            id=str(uuid.uuid4()),
            name="api-security-repo",
            url="https://github.com/test/api-repo",
            branch="main",
            local_path=repo_path,
        )
        db_session.add(repo)
        db_session.add(RepositoryFile(repository_id=repo.id, file_path="api.py", language="python"))
        db_session.add(RepositoryFile(repository_id=repo.id, file_path="requirements.txt", language="text"))
        db_session.commit()

        from app.api.v1.endpoints.repositories import (
            get_repository_security_report,
            get_repository_security_findings,
            trigger_security_analysis,
        )

        # 1. Trigger analysis endpoint
        analyze_res = trigger_security_analysis(repo_id=repo.id, db=db_session)
        assert analyze_res["repository_id"] == repo.id
        assert analyze_res["total_findings"] >= 2
        assert analyze_res["sast_count"] >= 1
        assert analyze_res["sca_count"] >= 1

        # 2. Get security report summary
        report_res = get_repository_security_report(repo_id=repo.id, db=db_session)
        assert report_res["repository_id"] == repo.id
        assert report_res["total_findings"] == analyze_res["total_findings"]
        assert "category_summary" in report_res
        assert "sca_summary" in report_res

        # 3. Get filterable findings
        all_findings = get_repository_security_findings(repo_id=repo.id, db=db_session)
        assert all_findings["total_matched"] >= 2
        assert len(all_findings["findings"]) >= 2

        # 4. Filter by finding_type='sca'
        sca_only = get_repository_security_findings(repo_id=repo.id, finding_type="sca", db=db_session)
        assert all(f["finding_type"] == "sca" for f in sca_only["findings"])
        assert any(f["package_name"] == "requests" for f in sca_only["findings"])

        # 5. Search query
        search_res = get_repository_security_findings(repo_id=repo.id, search="requests", db=db_session)
        assert len(search_res["findings"]) >= 1

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
