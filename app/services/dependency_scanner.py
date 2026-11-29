"""Software Composition Analysis (SCA) Dependency Scanner for ChangeRadar.

Parses dependency manifests and lockfiles across Python, JavaScript/TypeScript,
Java, Go, and Rust ecosystems. Evaluates dependencies against known vulnerability
advisories using semantic version bounds.
"""

import json
import logging
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.vulnerability_database_service import (
    clean_version_string,
    match_vulnerabilities_for_package,
)

logger = logging.getLogger(__name__)


@dataclass
class DiscoveredDependency:
    package_name: str
    version: str
    ecosystem: str
    manifest_path: str
    line_number: int


def parse_requirements_txt(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse Python requirements.txt file."""
    deps: List[DiscoveredDependency] = []
    # Match lines like requests==2.28.0 or flask>=2.0.1
    pattern = re.compile(r'^\s*([a-zA-Z0-9_\-\.]+)\s*(?:==|>=|<=|~=)\s*([0-9a-zA-Z\.\-_]+)')
    for idx, line in enumerate(content.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        m = pattern.match(line)
        if m:
            pkg, ver = m.group(1), m.group(2)
            deps.append(DiscoveredDependency(
                package_name=pkg,
                version=clean_version_string(ver),
                ecosystem="PyPI",
                manifest_path=file_path,
                line_number=idx,
            ))
    return deps


def parse_poetry_lock(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse poetry.lock TOML file."""
    deps: List[DiscoveredDependency] = []
    current_name = None
    current_ver = None
    line_num = 1

    lines = content.splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped == "[[package]]":
            if current_name and current_ver:
                deps.append(DiscoveredDependency(
                    package_name=current_name,
                    version=clean_version_string(current_ver),
                    ecosystem="PyPI",
                    manifest_path=file_path,
                    line_number=line_num,
                ))
            current_name = None
            current_ver = None
            line_num = idx
        elif stripped.startswith("name = "):
            m = re.search(r'name\s*=\s*["\']([^"\']+)["\']', stripped)
            if m:
                current_name = m.group(1)
        elif stripped.startswith("version = "):
            m = re.search(r'version\s*=\s*["\']([^"\']+)["\']', stripped)
            if m:
                current_ver = m.group(1)

    if current_name and current_ver:
        deps.append(DiscoveredDependency(
            package_name=current_name,
            version=clean_version_string(current_ver),
            ecosystem="PyPI",
            manifest_path=file_path,
            line_number=line_num,
        ))
    return deps


def parse_package_json(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse Node.js package.json file."""
    deps: List[DiscoveredDependency] = []
    try:
        data = json.loads(content)
        lines = content.splitlines()
        for section in ("dependencies", "devDependencies"):
            sec_dict = data.get(section, {})
            if isinstance(sec_dict, dict):
                for pkg, ver_spec in sec_dict.items():
                    if isinstance(ver_spec, str):
                        # Approximate line number
                        line_idx = 1
                        for l_idx, l_str in enumerate(lines, start=1):
                            if f'"{pkg}"' in l_str:
                                line_idx = l_idx
                                break
                        deps.append(DiscoveredDependency(
                            package_name=pkg,
                            version=clean_version_string(ver_spec),
                            ecosystem="npm",
                            manifest_path=file_path,
                            line_number=line_idx,
                        ))
    except Exception as e:
        logger.debug(f"Error parsing {file_path}: {e}")
    return deps


def parse_package_lock_json(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse Node.js package-lock.json file."""
    deps: List[DiscoveredDependency] = []
    try:
        data = json.loads(content)
        lines = content.splitlines()

        # npm v7+ "packages" format
        packages = data.get("packages", {})
        if packages and isinstance(packages, dict):
            for path_key, meta in packages.items():
                if not path_key or not isinstance(meta, dict):
                    continue
                pkg_name = meta.get("name") or path_key.replace("node_modules/", "")
                ver = meta.get("version")
                if pkg_name and ver:
                    deps.append(DiscoveredDependency(
                        package_name=pkg_name,
                        version=clean_version_string(ver),
                        ecosystem="npm",
                        manifest_path=file_path,
                        line_number=1,
                    ))

        # npm v6 "dependencies" fallback
        if not deps and "dependencies" in data:
            for pkg, meta in data.get("dependencies", {}).items():
                if isinstance(meta, dict) and "version" in meta:
                    deps.append(DiscoveredDependency(
                        package_name=pkg,
                        version=clean_version_string(meta["version"]),
                        ecosystem="npm",
                        manifest_path=file_path,
                        line_number=1,
                    ))
    except Exception as e:
        logger.debug(f"Error parsing {file_path}: {e}")
    return deps


def parse_yarn_lock(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse yarn.lock file."""
    deps: List[DiscoveredDependency] = []
    current_pkg = None
    line_num = 1

    lines = content.splitlines()
    for idx, line in enumerate(lines, start=1):
        # Package header line e.g. "lodash@^4.17.20":
        if line and not line.startswith(" ") and "@" in line and not line.startswith("#"):
            pkg_part = line.split("@")[0].strip('"').strip()
            current_pkg = pkg_part
            line_num = idx
        elif line.strip().startswith("version "):
            m = re.search(r'version\s+["\']?([^"\']+)["\']?', line.strip())
            if m and current_pkg:
                deps.append(DiscoveredDependency(
                    package_name=current_pkg,
                    version=clean_version_string(m.group(1)),
                    ecosystem="npm",
                    manifest_path=file_path,
                    line_number=line_num,
                ))
                current_pkg = None
    return deps


def parse_pom_xml(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse Maven pom.xml file."""
    deps: List[DiscoveredDependency] = []
    try:
        # Strip XML namespaces for simplified element matching
        xml_no_ns = re.sub(r'\sxmlns="[^"]+"', '', content, count=1)
        root = ET.fromstring(xml_no_ns)
        lines = content.splitlines()

        for dep in root.findall(".//dependency"):
            group_el = dep.find("groupId")
            art_el = dep.find("artifactId")
            ver_el = dep.find("version")

            if group_el is not None and art_el is not None and ver_el is not None:
                group = group_el.text.strip() if group_el.text else ""
                art = art_el.text.strip() if art_el.text else ""
                ver = ver_el.text.strip() if ver_el.text else ""

                if group and art and ver and not ver.startswith("${"):
                    pkg_id = f"{group}:{art}"
                    # Find approximate line
                    line_idx = 1
                    for l_idx, l_str in enumerate(lines, start=1):
                        if art in l_str:
                            line_idx = l_idx
                            break
                    deps.append(DiscoveredDependency(
                        package_name=pkg_id,
                        version=clean_version_string(ver),
                        ecosystem="Maven",
                        manifest_path=file_path,
                        line_number=line_idx,
                    ))
    except Exception as e:
        logger.debug(f"Error parsing pom.xml {file_path}: {e}")
    return deps


def parse_gradle_file(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse build.gradle or build.gradle.kts file."""
    deps: List[DiscoveredDependency] = []
    # Match patterns like: implementation 'org.springframework:spring-beans:5.3.17'
    # or: implementation("org.springframework:spring-beans:5.3.17")
    pattern = re.compile(r'["\']([a-zA-Z0-9_\-\.]+):([a-zA-Z0-9_\-\.]+):([a-zA-Z0-9_\-\.]+)["\']')
    for idx, line in enumerate(content.splitlines(), start=1):
        m = pattern.search(line)
        if m:
            group, art, ver = m.group(1), m.group(2), m.group(3)
            deps.append(DiscoveredDependency(
                package_name=f"{group}:{art}",
                version=clean_version_string(ver),
                ecosystem="Maven",
                manifest_path=file_path,
                line_number=idx,
            ))
    return deps


def parse_go_mod(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse Go go.mod file."""
    deps: List[DiscoveredDependency] = []
    lines = content.splitlines()
    in_require = False

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped == "require (":
            in_require = True
            continue
        elif stripped == ")" and in_require:
            in_require = False
            continue

        if in_require or stripped.startswith("require "):
            # Line format: module/name v1.2.3 // indirect or module/name v1.2.3
            parts = stripped.replace("require ", "").split()
            if len(parts) >= 2:
                mod_name = parts[0]
                mod_ver = parts[1]
                deps.append(DiscoveredDependency(
                    package_name=mod_name,
                    version=clean_version_string(mod_ver),
                    ecosystem="Go",
                    manifest_path=file_path,
                    line_number=idx,
                ))
    return deps


def parse_cargo_lock(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Parse Rust Cargo.lock file."""
    deps: List[DiscoveredDependency] = []
    current_name = None
    current_ver = None
    line_num = 1

    lines = content.splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped == "[[package]]":
            if current_name and current_ver:
                deps.append(DiscoveredDependency(
                    package_name=current_name,
                    version=clean_version_string(current_ver),
                    ecosystem="crates.io",
                    manifest_path=file_path,
                    line_number=line_num,
                ))
            current_name = None
            current_ver = None
            line_num = idx
        elif stripped.startswith("name = "):
            m = re.search(r'name\s*=\s*["\']([^"\']+)["\']', stripped)
            if m:
                current_name = m.group(1)
        elif stripped.startswith("version = "):
            m = re.search(r'version\s*=\s*["\']([^"\']+)["\']', stripped)
            if m:
                current_ver = m.group(1)

    if current_name and current_ver:
        deps.append(DiscoveredDependency(
            package_name=current_name,
            version=clean_version_string(current_ver),
            ecosystem="crates.io",
            manifest_path=file_path,
            line_number=line_num,
        ))
    return deps


def scan_manifest_file(file_path: str, content: str) -> List[DiscoveredDependency]:
    """Dispatch manifest content parsing based on filename."""
    fname = os.path.basename(file_path).lower()
    if fname == "requirements.txt" or fname.endswith(".requirements.txt"):
        return parse_requirements_txt(file_path, content)
    elif fname == "poetry.lock":
        return parse_poetry_lock(file_path, content)
    elif fname == "package-lock.json":
        return parse_package_lock_json(file_path, content)
    elif fname == "package.json":
        return parse_package_json(file_path, content)
    elif fname == "yarn.lock":
        return parse_yarn_lock(file_path, content)
    elif fname == "pom.xml":
        return parse_pom_xml(file_path, content)
    elif fname in ("build.gradle", "build.gradle.kts"):
        return parse_gradle_file(file_path, content)
    elif fname == "go.mod":
        return parse_go_mod(file_path, content)
    elif fname == "cargo.lock":
        return parse_cargo_lock(file_path, content)
    return []


def run_sca_scan(
    repo_root: str,
    repository_files: Optional[List[Any]] = None,
    allow_network: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Execute Software Composition Analysis across repository manifest files.

    Returns:
        (findings, sca_summary)
    """
    all_deps: List[DiscoveredDependency] = []
    manifests_found: List[str] = []

    # Manifest files to search for
    target_manifest_names = {
        "requirements.txt", "poetry.lock", "package.json", "package-lock.json",
        "yarn.lock", "pom.xml", "build.gradle", "build.gradle.kts", "go.mod", "cargo.lock",
    }

    if repository_files:
        for rf in repository_files:
            rel_path = getattr(rf, "file_path", None)
            if not rel_path:
                continue
            fname = os.path.basename(rel_path).lower()
            if fname in target_manifest_names:
                abs_path = os.path.join(repo_root, rel_path)
                if os.path.isfile(abs_path):
                    try:
                        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        manifests_found.append(rel_path)
                        deps = scan_manifest_file(rel_path, content)
                        all_deps.extend(deps)
                    except Exception as e:
                        logger.debug(f"Error reading manifest {abs_path}: {e}")
    else:
        for root, dirs, files in os.walk(repo_root):
            # Ignore standard build/vendor dirs
            dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "vendor", "dist", "build", ".venv"}]
            for file in files:
                if file.lower() in target_manifest_names:
                    abs_path = os.path.join(root, file)
                    rel_path = os.path.relpath(abs_path, repo_root).replace("\\", "/")
                    try:
                        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        manifests_found.append(rel_path)
                        deps = scan_manifest_file(rel_path, content)
                        all_deps.extend(deps)
                    except Exception as e:
                        logger.debug(f"Error reading manifest {abs_path}: {e}")

    # Deduplicate dependencies by (package, version, manifest)
    unique_deps: Dict[Tuple[str, str, str], DiscoveredDependency] = {}
    for d in all_deps:
        k = (d.package_name.lower(), d.version, d.manifest_path)
        if k not in unique_deps:
            unique_deps[k] = d

    findings: List[Dict[str, Any]] = []
    used_sources: Set[str] = set()

    for dep in unique_deps.values():
        advisories, source = match_vulnerabilities_for_package(
            package_name=dep.package_name,
            installed_version=dep.version,
            ecosystem=dep.ecosystem,
            allow_network=allow_network,
        )
        used_sources.add(source)

        for adv in advisories:
            remediation = (
                f"Upgrade `{dep.package_name}` to version `{adv.fixed_version}` or higher."
                if adv.fixed_version
                else f"Review security advisory {adv.id} for remediation guidance."
            )

            findings.append({
                "rule_id": f"CR-DEP-{adv.id}",
                "finding_type": "sca",
                "category": "vulnerable_dependency",
                "severity": adv.severity,
                "confidence": "confirmed",
                "title": f"Vulnerable Dependency: {dep.package_name}@{dep.version} ({adv.id})",
                "description": adv.description,
                "file_path": dep.manifest_path,
                "start_line": dep.line_number,
                "end_line": dep.line_number,
                "symbol_name": None,
                "matched_pattern": f"{dep.package_name}=={dep.version}",
                "evidence": {
                    "package": dep.package_name,
                    "installed_version": dep.version,
                    "affected_specifier": adv.affected_specifier,
                    "fixed_version": adv.fixed_version,
                    "ecosystem": dep.ecosystem,
                    "lookup_source": source,
                },
                "suggested_remediation": remediation,
                "cve_id": adv.cve_id,
                "ghsa_id": adv.id if adv.id.startswith("GHSA-") else None,
                "package_name": dep.package_name,
                "installed_version": dep.version,
                "fixed_version": adv.fixed_version,
                "advisory_url": adv.advisory_url,
            })

    summary = {
        "manifests_analyzed": manifests_found,
        "total_dependencies_parsed": len(unique_deps),
        "vulnerabilities_detected": len(findings),
        "advisory_sources": list(used_sources),
    }

    return findings, summary
