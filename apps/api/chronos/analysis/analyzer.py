from __future__ import annotations

import ast
import json
import re
import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from git import NULL_TREE, Repo

IGNORED_DIRS = {
    ".git",
    ".next",
    ".venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "coverage",
    "target",
}

MAX_DIFF_EVIDENCE = 24
MAX_DIFF_FILES = 4
MAX_DIFF_CHARS = 3000
MAX_FILE_EVOLUTION_EVIDENCE = 12
MAX_STRUCTURE_FILES = 120
MAX_STRUCTURE_SYMBOLS = 30
MAX_PROJECT_SIGNAL_FILES = 80


@dataclass
class EvidenceCandidate:
    kind: str
    title: str
    summary: str
    source_id: str | None = None
    file_path: str | None = None
    commit_sha: str | None = None
    snippet: str | None = None
    occurred_at: datetime | None = None
    metadata: dict = field(default_factory=dict)
    local_id: str = field(default_factory=lambda: f"ev_{uuid4().hex[:10]}")


@dataclass
class FeatureFinding:
    title: str
    summary: str
    evidence_local_ids: list[str]
    technologies: list[str] = field(default_factory=list)
    category: str = "Feature"


@dataclass
class AnalysisResult:
    repository_name: str
    purpose: str
    tech_stack: list[str]
    architecture: str
    contribution: str
    features: list[FeatureFinding]
    skills: list[dict]
    timeline: list[dict]
    evidence: list[EvidenceCandidate]
    ownership: dict
    agent_outputs: dict = field(default_factory=dict)
    agent_traces: list[dict] = field(default_factory=list)


def analyze_repository(repo_path: Path, repo_name: str, description: str | None = None) -> AnalysisResult:
    repo_path = Path(repo_path)
    evidence: list[EvidenceCandidate] = []
    files = _tracked_files(repo_path)
    stack, stack_evidence = detect_stack(repo_path, files)
    evidence.extend(stack_evidence)

    structure_evidence = extract_code_structure(repo_path, files)
    evidence.extend(structure_evidence)

    signal_evidence = extract_project_signals(repo_path, files)
    evidence.extend(signal_evidence)

    commit_evidence, ownership, month_activity = extract_git_history(repo_path)
    evidence.extend(commit_evidence)

    feature_findings, feature_evidence = infer_features(repo_path, files, stack)
    feature_findings.extend(structure_feature_findings(structure_evidence, stack))
    feature_findings.extend(project_signal_findings(signal_evidence, stack))
    evidence.extend(feature_evidence)
    for feature in feature_findings:
        if not feature.evidence_local_ids:
            matches = [
                item.local_id
                for item in evidence
                if item.kind
                in {
                    "file",
                    "manifest",
                    "devops",
                    "test",
                    "feature",
                    "diff",
                    "file_evolution",
                    "code_structure",
                    "project_signal",
                }
            ][:3]
            feature.evidence_local_ids = matches

    purpose = infer_purpose(repo_name, description, stack, feature_findings)
    architecture = infer_architecture(stack, files, feature_findings)
    contribution = infer_contribution(ownership, feature_findings)
    skills = infer_skills(stack, feature_findings, evidence)
    timeline = infer_timeline(month_activity, feature_findings, evidence)

    if not feature_findings:
        fallback_ids = [item.local_id for item in evidence[:3]]
        feature_findings.append(
            FeatureFinding(
                title="Maintained and evolved the repository",
                summary="Chronos found repository structure and history evidence but no single dominant feature pattern.",
                evidence_local_ids=fallback_ids,
                technologies=stack[:4],
                category="Maintenance",
            )
        )

    return AnalysisResult(
        repository_name=repo_name,
        purpose=purpose,
        tech_stack=stack,
        architecture=architecture,
        contribution=contribution,
        features=feature_findings,
        skills=skills,
        timeline=timeline,
        evidence=evidence,
        ownership=ownership,
    )


def analyze_metadata_only(repo_name: str, description: str | None, language: str | None) -> AnalysisResult:
    tech_stack = [language] if language else []
    ev = EvidenceCandidate(
        kind="repository",
        title=f"{repo_name} repository metadata",
        summary=description or "Repository metadata was available, but the code could not be cloned.",
        source_id=repo_name,
        metadata={"metadata_only": True},
    )
    feature = FeatureFinding(
        title=f"Owned work in {repo_name}",
        summary=description or "Repository selected for career reconstruction.",
        evidence_local_ids=[ev.local_id],
        technologies=tech_stack,
        category="Repository",
    )
    return AnalysisResult(
        repository_name=repo_name,
        purpose=description or f"{repo_name} software project",
        tech_stack=tech_stack,
        architecture="Architecture could not be inspected because the raw code was unavailable.",
        contribution="Contribution requires a successful clone for deeper ownership analysis.",
        features=[feature],
        skills=[
            {
                "name": language,
                "category": "Language",
                "level": "Beginner",
                "confidence": 0.35,
                "evidence_local_ids": [ev.local_id],
            }
        ]
        if language
        else [],
        timeline=[],
        evidence=[ev],
        ownership={},
    )


def detect_stack(repo_path: Path, files: list[Path]) -> tuple[list[str], list[EvidenceCandidate]]:
    stack: set[str] = set()
    evidence: list[EvidenceCandidate] = []
    names = {str(path).replace("\\", "/") for path in files}
    suffixes = Counter(path.suffix.lower() for path in files)

    extension_map = {
        ".py": "Python",
        ".ts": "TypeScript",
        ".tsx": "React",
        ".js": "JavaScript",
        ".jsx": "React",
        ".go": "Go",
        ".rs": "Rust",
        ".java": "Java",
        ".cs": "C#",
        ".cpp": "C++",
        ".c": "C",
        ".sql": "SQL",
    }
    for suffix, tech in extension_map.items():
        if suffixes[suffix]:
            stack.add(tech)

    manifest_readers = {
        "package.json": _read_package_json,
        "pyproject.toml": _read_python_manifest,
        "requirements.txt": _read_requirements,
        "Dockerfile": lambda path: ["Docker"],
        "docker-compose.yml": lambda path: ["Docker Compose"],
        "docker-compose.yaml": lambda path: ["Docker Compose"],
    }

    for manifest, reader in manifest_readers.items():
        if manifest in names:
            techs = reader(repo_path / manifest)
            stack.update(techs)
            evidence.append(
                EvidenceCandidate(
                    kind="manifest",
                    title=f"Detected {', '.join(techs) or manifest}",
                    summary=f"{manifest} indicates usage of {', '.join(techs) or 'project dependencies'}.",
                    file_path=manifest,
                    snippet=_safe_read(repo_path / manifest, 900),
                    metadata={"technologies": techs},
                )
            )

    if any(name.startswith(".github/workflows/") for name in names):
        stack.add("GitHub Actions")
        evidence.append(
            EvidenceCandidate(
                kind="devops",
                title="Detected GitHub Actions CI/CD",
                summary="Workflow files under .github/workflows indicate automated CI/CD experience.",
                file_path=".github/workflows",
                metadata={"technologies": ["GitHub Actions"]},
            )
        )

    if any("test" in path.parts or path.name.startswith("test_") or path.name.endswith(".spec.ts") for path in files):
        stack.add("Testing")
        evidence.append(
            EvidenceCandidate(
                kind="test",
                title="Detected automated tests",
                summary="Test files indicate quality engineering and verification work.",
                metadata={"technologies": ["Testing"]},
            )
        )

    ordered = sorted(stack, key=lambda value: (value not in {"Python", "TypeScript", "React"}, value))
    return ordered, evidence


def extract_code_structure(repo_path: Path, files: list[Path], max_files: int = MAX_STRUCTURE_FILES) -> list[EvidenceCandidate]:
    evidence: list[EvidenceCandidate] = []
    candidates = [
        path
        for path in files
        if path.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx"}
        and not any(part in {"node_modules", ".next", ".venv", "__pycache__"} for part in path.parts)
    ][:max_files]
    for path in candidates:
        full_path = repo_path / path
        if not full_path.exists() or full_path.stat().st_size > 160_000:
            continue
        text = _safe_read(full_path, 80_000)
        structure = _python_structure(text) if path.suffix.lower() == ".py" else _typescript_structure(path, text)
        if not _has_structure(structure):
            continue
        relative = str(path).replace("\\", "/")
        summary = _structure_summary(relative, structure)
        evidence.append(
            EvidenceCandidate(
                kind="code_structure",
                title=f"Code structure in {relative}",
                summary=summary,
                file_path=relative,
                snippet=_structure_snippet(structure),
                metadata={**structure, "evidence_source": "code_structure"},
            )
        )
    return evidence


def structure_feature_findings(evidence: list[EvidenceCandidate], stack: list[str]) -> list[FeatureFinding]:
    route_ids = [
        item.local_id
        for item in evidence
        if item.metadata.get("routes")
    ][:6]
    test_ids = [
        item.local_id
        for item in evidence
        if item.metadata.get("tests")
    ][:6]
    findings: list[FeatureFinding] = []
    if route_ids:
        findings.append(
            FeatureFinding(
                title="Structured API route surface",
                summary="Code structure evidence identified concrete API route handlers or HTTP methods.",
                evidence_local_ids=route_ids,
                technologies=_techs_for_category("Backend", stack),
                category="Backend",
            )
        )
    if test_ids:
        findings.append(
            FeatureFinding(
                title="Structured automated test surface",
                summary="Code structure evidence identified concrete test functions, specs, or test suites.",
                evidence_local_ids=test_ids,
                technologies=_techs_for_category("Quality", stack),
                category="Quality",
            )
        )
    return findings


def extract_project_signals(
    repo_path: Path,
    files: list[Path],
    max_files: int = MAX_PROJECT_SIGNAL_FILES,
) -> list[EvidenceCandidate]:
    evidence: list[EvidenceCandidate] = []
    candidates = sorted(
        [path for path in files if _is_project_signal_file(path)],
        key=_project_signal_priority,
    )[:max_files]
    for path in candidates:
        relative = str(path).replace("\\", "/")
        text = _safe_read(repo_path / path, 40_000)
        if not text.strip():
            continue
        candidate = _project_signal_candidate(relative, text)
        if candidate:
            evidence.append(candidate)
    return evidence


def project_signal_findings(evidence: list[EvidenceCandidate], stack: list[str]) -> list[FeatureFinding]:
    by_type: dict[str, list[EvidenceCandidate]] = defaultdict(list)
    for item in evidence:
        signal_type = item.metadata.get("signal_type")
        if signal_type:
            by_type[signal_type].append(item)

    findings: list[FeatureFinding] = []
    ci_ids = [item.local_id for item in by_type.get("ci_workflow", [])][:6]
    container_ids = [
        item.local_id
        for item in [*by_type.get("container", []), *by_type.get("compose", [])]
    ][:6]
    test_ids = [
        item.local_id
        for item in [
            *by_type.get("test_config", []),
            *[
                candidate
                for candidate in by_type.get("node_manifest", [])
                if candidate.metadata.get("test_scripts")
            ],
            *[
                candidate
                for candidate in by_type.get("python_manifest", [])
                if candidate.metadata.get("test_tools")
            ],
            *[
                candidate
                for candidate in by_type.get("python_requirements", [])
                if candidate.metadata.get("test_tools")
            ],
        ]
    ][:6]
    dependency_ids = [
        item.local_id
        for item in [
            *by_type.get("node_manifest", []),
            *by_type.get("python_manifest", []),
            *by_type.get("python_requirements", []),
        ]
    ][:6]

    if ci_ids:
        findings.append(
            FeatureFinding(
                title="Configured CI/CD workflow automation",
                summary="Structured workflow evidence identified CI triggers, jobs, actions, or commands.",
                evidence_local_ids=ci_ids,
                technologies=_techs_for_category("DevOps", stack),
                category="DevOps",
            )
        )
    if container_ids:
        findings.append(
            FeatureFinding(
                title="Containerized runtime or local development environment",
                summary="Structured container evidence identified Dockerfiles or compose services.",
                evidence_local_ids=container_ids,
                technologies=_techs_for_category("DevOps", stack),
                category="DevOps",
            )
        )
    if test_ids:
        findings.append(
            FeatureFinding(
                title="Configured test and verification tooling",
                summary="Structured project evidence identified test runners, scripts, or config files.",
                evidence_local_ids=test_ids,
                technologies=_techs_for_category("Quality", stack),
                category="Quality",
            )
        )
    if dependency_ids:
        findings.append(
            FeatureFinding(
                title="Managed dependency and runtime surface",
                summary="Structured manifest evidence identified runtime dependencies, scripts, or tooling.",
                evidence_local_ids=dependency_ids,
                technologies=stack[:6],
                category="Architecture",
            )
        )
    return findings


def _is_project_signal_file(path: Path) -> bool:
    name = path.name.lower()
    normalized = str(path).replace("\\", "/").lower()
    return (
        name == "package.json"
        or name == "pyproject.toml"
        or name.startswith("requirements") and name.endswith(".txt")
        or normalized.startswith(".github/workflows/") and path.suffix.lower() in {".yml", ".yaml"}
        or name == "dockerfile"
        or name.startswith("dockerfile.")
        or name in {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}
        or _is_test_config_file(path)
    )


def _project_signal_priority(path: Path) -> tuple[int, str]:
    normalized = str(path).replace("\\", "/").lower()
    name = path.name.lower()
    if normalized.startswith(".github/workflows/"):
        rank = 0
    elif name in {"package.json", "pyproject.toml"} or name.startswith("requirements"):
        rank = 1
    elif "docker" in name or name in {"compose.yml", "compose.yaml"}:
        rank = 2
    elif _is_test_config_file(path):
        rank = 3
    else:
        rank = 4
    return rank, normalized


def _project_signal_candidate(relative: str, text: str) -> EvidenceCandidate | None:
    path = Path(relative)
    name = path.name.lower()
    normalized = relative.lower()
    if name == "package.json":
        return _node_manifest_signal(relative, text)
    if name == "pyproject.toml":
        return _python_manifest_signal(relative, text)
    if name.startswith("requirements") and name.endswith(".txt"):
        return _python_requirements_signal(relative, text)
    if normalized.startswith(".github/workflows/") and path.suffix.lower() in {".yml", ".yaml"}:
        return _github_workflow_signal(relative, text)
    if name == "dockerfile" or name.startswith("dockerfile."):
        return _dockerfile_signal(relative, text)
    if name in {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}:
        return _compose_signal(relative, text)
    if _is_test_config_file(path):
        return _test_config_signal(relative, text)
    return None


def _node_manifest_signal(relative: str, text: str) -> EvidenceCandidate | None:
    try:
        data = json.loads(text)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    scripts = _string_dict(data.get("scripts", {}))
    dependencies = _string_dict(data.get("dependencies", {}))
    dev_dependencies = _string_dict(data.get("devDependencies", {}))
    all_dependencies = {**dependencies, **dev_dependencies}
    technologies = _node_technologies(all_dependencies)
    metadata = {
        "signal_type": "node_manifest",
        "technologies": technologies,
        "scripts": scripts,
        "test_scripts": _matching_scripts(scripts, ("test", "vitest", "jest", "playwright", "cypress")),
        "build_scripts": _matching_scripts(scripts, ("build", "compile", "bundle", "next build")),
        "dependencies": list(dependencies)[:40],
        "dev_dependencies": list(dev_dependencies)[:40],
        "package_manager": data.get("packageManager"),
        "engines": data.get("engines", {}),
        "evidence_source": "project_signal",
    }
    summary_parts = []
    if scripts:
        summary_parts.append(f"scripts: {', '.join(list(scripts)[:8])}")
    if all_dependencies:
        summary_parts.append(f"dependencies: {', '.join(list(all_dependencies)[:8])}")
    return EvidenceCandidate(
        kind="project_signal",
        title=f"Node project manifest in {relative}",
        summary="; ".join(summary_parts) or "package.json defines Node project metadata.",
        file_path=relative,
        snippet=_signal_snippet(metadata),
        metadata=metadata,
    )


def _python_manifest_signal(relative: str, text: str) -> EvidenceCandidate | None:
    try:
        data = tomllib.loads(text)
    except Exception:
        data = {}
    project = data.get("project", {}) if isinstance(data, dict) else {}
    tool = data.get("tool", {}) if isinstance(data, dict) else {}
    if not isinstance(project, dict):
        project = {}
    if not isinstance(tool, dict):
        tool = {}
    dependencies = _python_manifest_dependencies(project, tool)
    technologies = _python_technologies_from_text(text)
    metadata = {
        "signal_type": "python_manifest",
        "technologies": technologies,
        "dependencies": dependencies[:60],
        "test_tools": _matching_keywords(text, ("pytest", "ruff", "mypy", "coverage", "tox", "nox")),
        "scripts": list(_string_dict(project.get("scripts", {})))[:30],
        "tool_sections": sorted(str(key) for key in tool.keys())[:40] if isinstance(tool, dict) else [],
        "build_backend": data.get("build-system", {}).get("build-backend")
        if isinstance(data.get("build-system"), dict)
        else None,
        "evidence_source": "project_signal",
    }
    summary_parts = []
    if dependencies:
        summary_parts.append(f"dependencies: {', '.join(dependencies[:8])}")
    if metadata["tool_sections"]:
        summary_parts.append(f"tool sections: {', '.join(metadata['tool_sections'][:8])}")
    return EvidenceCandidate(
        kind="project_signal",
        title=f"Python project manifest in {relative}",
        summary="; ".join(summary_parts) or "pyproject.toml defines Python project metadata.",
        file_path=relative,
        snippet=_signal_snippet(metadata),
        metadata=metadata,
    )


def _python_requirements_signal(relative: str, text: str) -> EvidenceCandidate | None:
    dependencies = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith(("#", "-r", "--"))
    ]
    metadata = {
        "signal_type": "python_requirements",
        "technologies": _python_technologies_from_text(text),
        "dependencies": dependencies[:60],
        "test_tools": _matching_keywords(text, ("pytest", "coverage", "tox", "nox")),
        "evidence_source": "project_signal",
    }
    return EvidenceCandidate(
        kind="project_signal",
        title=f"Python requirements in {relative}",
        summary=f"Requirements file lists {len(dependencies)} dependencies.",
        file_path=relative,
        snippet=_signal_snippet(metadata),
        metadata=metadata,
    )


def _github_workflow_signal(relative: str, text: str) -> EvidenceCandidate | None:
    metadata = {
        "signal_type": "ci_workflow",
        "technologies": ["GitHub Actions"],
        "workflow_name": _yaml_scalar(text, "name"),
        "triggers": _workflow_triggers(text),
        "jobs": _workflow_jobs(text),
        "uses": _dedupe(re.findall(r"(?m)^\s*uses:\s*([^\s#]+)", text))[:30],
        "commands": _dedupe(re.findall(r"(?m)^\s*run:\s*(.+)", text))[:30],
        "evidence_source": "project_signal",
    }
    bits = []
    if metadata["triggers"]:
        bits.append(f"triggers: {', '.join(metadata['triggers'][:6])}")
    if metadata["jobs"]:
        bits.append(f"jobs: {', '.join(metadata['jobs'][:6])}")
    if metadata["commands"]:
        bits.append(f"commands: {', '.join(metadata['commands'][:4])}")
    return EvidenceCandidate(
        kind="project_signal",
        title=f"GitHub Actions workflow in {relative}",
        summary="; ".join(bits) or "Workflow file defines GitHub Actions automation.",
        file_path=relative,
        snippet=_signal_snippet(metadata),
        metadata=metadata,
    )


def _dockerfile_signal(relative: str, text: str) -> EvidenceCandidate | None:
    from_images = _dedupe(re.findall(r"(?im)^\s*FROM\s+([^\s]+)", text))[:10]
    exposed_ports = _dedupe(re.findall(r"(?im)^\s*EXPOSE\s+(.+)", text))[:10]
    run_commands = _dedupe(re.findall(r"(?im)^\s*RUN\s+(.+)", text))[:12]
    metadata = {
        "signal_type": "container",
        "technologies": ["Docker"],
        "base_images": from_images,
        "exposed_ports": exposed_ports,
        "run_commands": run_commands,
        "entrypoint": _docker_instruction(text, "ENTRYPOINT"),
        "command": _docker_instruction(text, "CMD"),
        "evidence_source": "project_signal",
    }
    summary = f"Dockerfile builds from {', '.join(from_images) or 'a base image'}."
    if exposed_ports:
        summary += f" Exposes {', '.join(exposed_ports)}."
    return EvidenceCandidate(
        kind="project_signal",
        title=f"Dockerfile runtime definition in {relative}",
        summary=summary,
        file_path=relative,
        snippet=_signal_snippet(metadata),
        metadata=metadata,
    )


def _compose_signal(relative: str, text: str) -> EvidenceCandidate | None:
    services = _compose_services(text)
    metadata = {
        "signal_type": "compose",
        "technologies": ["Docker Compose"],
        "services": services,
        "images": _dedupe(re.findall(r"(?m)^\s*image:\s*([^\s#]+)", text))[:30],
        "ports": _dedupe(re.findall(r"(?m)^\s*-\s*['\"]?([0-9:./tcpudp-]+)['\"]?", text))[:30],
        "builds": _dedupe(re.findall(r"(?m)^\s*build:\s*(.+)", text))[:20],
        "evidence_source": "project_signal",
    }
    return EvidenceCandidate(
        kind="project_signal",
        title=f"Compose service topology in {relative}",
        summary=f"Compose file defines services: {', '.join(services[:8]) or 'service topology'}.",
        file_path=relative,
        snippet=_signal_snippet(metadata),
        metadata=metadata,
    )


def _test_config_signal(relative: str, text: str) -> EvidenceCandidate | None:
    name = Path(relative).name.lower()
    frameworks = _test_frameworks(name, text)
    metadata = {
        "signal_type": "test_config",
        "technologies": frameworks or ["Testing"],
        "frameworks": frameworks,
        "config_file": relative,
        "commands": _dedupe(re.findall(r"(?m)^\s*(?:command|script|run)\s*[:=]\s*(.+)", text))[:20],
        "evidence_source": "project_signal",
    }
    return EvidenceCandidate(
        kind="project_signal",
        title=f"Test configuration in {relative}",
        summary=f"{relative} configures {', '.join(frameworks) or 'test tooling'}.",
        file_path=relative,
        snippet=_signal_snippet(metadata),
        metadata=metadata,
    )


def _node_technologies(dependencies: dict[str, str]) -> list[str]:
    techs = ["Node.js"]
    checks = {
        "next": "Next.js",
        "react": "React",
        "tailwindcss": "Tailwind CSS",
        "@tanstack/react-query": "TanStack Query",
        "reactflow": "React Flow",
        "@xyflow/react": "React Flow",
        "framer-motion": "Framer Motion",
        "typescript": "TypeScript",
        "vitest": "Vitest",
        "@playwright/test": "Playwright",
        "jest": "Jest",
        "cypress": "Cypress",
        "express": "Express",
    }
    for dependency, tech in checks.items():
        if dependency in dependencies:
            techs.append(tech)
    return _dedupe(techs)


def _python_technologies_from_text(text: str) -> list[str]:
    lowered = text.lower()
    techs = ["Python"]
    checks = {
        "fastapi": "FastAPI",
        "sqlalchemy": "SQLAlchemy",
        "celery": "Celery",
        "redis": "Redis",
        "openai": "OpenAI",
        "pytest": "Pytest",
        "pydantic": "Pydantic",
        "django": "Django",
        "flask": "Flask",
    }
    for needle, tech in checks.items():
        if needle in lowered:
            techs.append(tech)
    return _dedupe(techs)


def _python_manifest_dependencies(project: dict, tool: dict) -> list[str]:
    dependencies: list[str] = []
    dependencies.extend(str(value) for value in project.get("dependencies", []) if value)
    optional = project.get("optional-dependencies", {})
    if isinstance(optional, dict):
        for values in optional.values():
            dependencies.extend(str(value) for value in values if value)

    poetry = tool.get("poetry", {}) if isinstance(tool, dict) else {}
    if isinstance(poetry, dict):
        for section in ("dependencies", "dev-dependencies"):
            values = poetry.get(section, {})
            if isinstance(values, dict):
                dependencies.extend(str(name) for name in values if name.lower() != "python")
    return _dedupe(_dependency_name(value) for value in dependencies)[:80]


def _matching_scripts(scripts: dict[str, str], needles: tuple[str, ...]) -> dict[str, str]:
    matches = {}
    for name, command in scripts.items():
        haystack = f"{name} {command}".lower()
        if any(needle in haystack for needle in needles):
            matches[name] = command
    return matches


def _matching_keywords(text: str, needles: tuple[str, ...]) -> list[str]:
    lowered = text.lower()
    return [needle for needle in needles if needle in lowered]


def _workflow_triggers(text: str) -> list[str]:
    inline = re.search(r"(?m)^on:\s*\[([^\]]+)\]", text)
    if inline:
        return _dedupe(part.strip(" '\"") for part in inline.group(1).split(","))
    scalar = re.search(r"(?m)^on:\s*([A-Za-z0-9_-]+)\s*$", text)
    if scalar:
        return [scalar.group(1)]
    block = re.search(r"(?m)^on:\s*\n(?P<body>(?:[ \t]{2,}.+\n?)+)", text)
    if not block:
        return []
    return _dedupe(
        match.group(1)
        for match in re.finditer(r"(?m)^[ \t]{2}([A-Za-z0-9_-]+):?", block.group("body"))
    )


def _workflow_jobs(text: str) -> list[str]:
    block = re.search(r"(?m)^jobs:\s*\n(?P<body>(?:[ \t]{2,}.+\n?)+)", text)
    if not block:
        return []
    return _dedupe(
        match.group(1)
        for match in re.finditer(r"(?m)^[ \t]{2}([A-Za-z0-9_-]+):\s*$", block.group("body"))
    )


def _yaml_scalar(text: str, key: str) -> str | None:
    match = re.search(rf"(?m)^{re.escape(key)}:\s*['\"]?([^'\"\n#]+)", text)
    return match.group(1).strip() if match else None


def _docker_instruction(text: str, instruction: str) -> str | None:
    match = re.search(rf"(?im)^\s*{instruction}\s+(.+)", text)
    return match.group(1).strip() if match else None


def _compose_services(text: str) -> list[str]:
    block = re.search(r"(?m)^services:\s*\n(?P<body>(?:[ \t]{2,}.+\n?)+)", text)
    if not block:
        return []
    return _dedupe(
        match.group(1)
        for match in re.finditer(r"(?m)^[ \t]{2}([A-Za-z0-9_.-]+):\s*$", block.group("body"))
    )


def _test_frameworks(name: str, text: str) -> list[str]:
    haystack = f"{name}\n{text}".lower()
    checks = {
        "pytest": "Pytest",
        "vitest": "Vitest",
        "playwright": "Playwright",
        "jest": "Jest",
        "cypress": "Cypress",
        "coverage": "Coverage",
    }
    return _dedupe(tech for needle, tech in checks.items() if needle in haystack)


def _is_test_config_file(path: Path) -> bool:
    name = path.name.lower()
    return (
        name in {"pytest.ini", "tox.ini", "noxfile.py"}
        or name.startswith("vitest.config.")
        or name.startswith("playwright.config.")
        or name.startswith("jest.config.")
        or name.startswith("cypress.config.")
    )


def _string_dict(value) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {str(key): str(item) for key, item in value.items()}


def _dependency_name(value: str) -> str:
    match = re.match(r"\s*([A-Za-z0-9_.-]+)", value)
    return match.group(1) if match else value


def _signal_snippet(metadata: dict) -> str:
    return json.dumps(metadata, indent=2, ensure_ascii=True, default=str)[:2400]


def _python_structure(text: str) -> dict:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {"language": "Python", "functions": [], "classes": [], "routes": [], "tests": []}

    functions: list[str] = []
    classes: list[str] = []
    routes: list[dict] = []
    tests: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(node.name)
            if node.name.startswith("test_"):
                tests.append(node.name)
            routes.extend(_python_routes(node))
        elif isinstance(node, ast.ClassDef):
            classes.append(node.name)
            if node.name.startswith("Test"):
                tests.append(node.name)

    return {
        "language": "Python",
        "functions": _dedupe(functions)[:MAX_STRUCTURE_SYMBOLS],
        "classes": _dedupe(classes)[:MAX_STRUCTURE_SYMBOLS],
        "routes": routes[:MAX_STRUCTURE_SYMBOLS],
        "tests": _dedupe(tests)[:MAX_STRUCTURE_SYMBOLS],
    }


def _python_routes(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[dict]:
    routes = []
    for decorator in node.decorator_list:
        call = decorator if isinstance(decorator, ast.Call) else None
        func = call.func if call else decorator
        if not isinstance(func, ast.Attribute):
            continue
        method = func.attr.lower()
        if method not in {"get", "post", "put", "patch", "delete", "head", "options", "websocket"}:
            continue
        path = None
        if call and call.args and isinstance(call.args[0], ast.Constant):
            path = call.args[0].value
        routes.append({"method": method.upper(), "path": str(path or ""), "handler": node.name})
    return routes


def _typescript_structure(path: Path, text: str) -> dict:
    functions = _regex_names(
        text,
        [
            r"(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)",
            r"(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(",
        ],
    )
    classes = _regex_names(text, [r"(?:export\s+)?class\s+([A-Za-z_$][\w$]*)"])
    tests = _regex_names(text, [r"\b(?:it|test|describe)\(\s*['\"]([^'\"]+)['\"]"])
    routes = _typescript_routes(path, text, functions)
    return {
        "language": "TypeScript" if path.suffix.lower() in {".ts", ".tsx"} else "JavaScript",
        "functions": functions[:MAX_STRUCTURE_SYMBOLS],
        "classes": classes[:MAX_STRUCTURE_SYMBOLS],
        "routes": routes[:MAX_STRUCTURE_SYMBOLS],
        "tests": tests[:MAX_STRUCTURE_SYMBOLS],
    }


def _typescript_routes(path: Path, text: str, functions: list[str]) -> list[dict]:
    routes = []
    normalized = str(path).replace("\\", "/")
    if normalized.endswith("route.ts") or normalized.endswith("route.js"):
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
            if re.search(rf"\bexport\s+(?:async\s+)?function\s+{method}\b", text):
                routes.append({"method": method, "path": _route_path_from_next_file(normalized), "handler": method})
    for method, route_path, handler in re.findall(
        r"\b(?:router|app)\.(get|post|put|patch|delete)\(\s*['\"]([^'\"]+)['\"]\s*,\s*([A-Za-z_$][\w$]*)?",
        text,
    ):
        routes.append({"method": method.upper(), "path": route_path, "handler": handler or ""})
    for name in functions:
        if name.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"} and not any(route["handler"] == name for route in routes):
            routes.append({"method": name.upper(), "path": _route_path_from_next_file(normalized), "handler": name})
    return routes


def _route_path_from_next_file(path: str) -> str:
    normalized = f"/{path.strip('/')}"
    if "/app/" not in normalized:
        return ""
    route = normalized.split("/app/", 1)[-1]
    route = route.rsplit("/route.", 1)[0]
    if route == "api":
        route = ""
    elif route.startswith("api/"):
        route = route[4:]
    return "/" + route.strip("/")


def _regex_names(text: str, patterns: list[str]) -> list[str]:
    names: list[str] = []
    for pattern in patterns:
        names.extend(match.group(1) for match in re.finditer(pattern, text))
    return _dedupe(names)


def _has_structure(structure: dict) -> bool:
    return any(structure.get(key) for key in ("functions", "classes", "routes", "tests"))


def _structure_summary(path: str, structure: dict) -> str:
    parts = []
    for key, label in (("routes", "routes"), ("functions", "functions"), ("classes", "classes"), ("tests", "tests")):
        count = len(structure.get(key, []))
        if count:
            parts.append(f"{count} {label}")
    return f"{path} exposes " + ", ".join(parts) + "."


def _structure_snippet(structure: dict) -> str:
    lines = []
    for key in ("routes", "functions", "classes", "tests"):
        values = structure.get(key, [])
        if not values:
            continue
        lines.append(f"{key}: {json.dumps(values[:12], ensure_ascii=True)}")
    return "\n".join(lines)


def extract_git_history(repo_path: Path, max_commits: int = 500) -> tuple[list[EvidenceCandidate], dict, dict]:
    evidence: list[EvidenceCandidate] = []
    ownership: Counter[str] = Counter()
    month_activity: dict[str, dict] = defaultdict(lambda: {"commits": 0, "files": Counter(), "evidence": []})
    file_activity: dict[str, dict] = defaultdict(lambda: {"commits": 0, "months": set(), "evidence": []})
    try:
        repo = Repo(repo_path)
    except Exception:
        return evidence, {}, {}

    diff_count = 0
    for commit_index, commit in enumerate(repo.iter_commits(max_count=max_commits)):
        author = commit.author.email or commit.author.name or "unknown"
        ownership[author] += 1
        stats = commit.stats.files
        changed_files = list(stats.keys())[:8]
        occurred_at = datetime.fromtimestamp(commit.committed_date, UTC).replace(tzinfo=None)
        month = occurred_at.strftime("%Y-%m")
        month_activity[month]["commits"] += 1
        month_activity[month]["files"].update(changed_files)
        ev = EvidenceCandidate(
            kind="commit",
            title=commit.summary[:180] or "Code change",
            summary=f"Changed {len(stats)} files: {', '.join(changed_files[:5])}.",
            source_id=commit.hexsha,
            commit_sha=commit.hexsha,
            occurred_at=occurred_at,
            metadata={"files": changed_files, "author": author},
        )
        month_activity[month]["evidence"].append(ev.local_id)
        evidence.append(ev)
        for file_path in changed_files:
            file_activity[file_path]["commits"] += 1
            file_activity[file_path]["months"].add(month)
            file_activity[file_path]["evidence"].append(ev.local_id)

        if diff_count < MAX_DIFF_EVIDENCE and _should_capture_diff(commit_index, stats):
            diff = _commit_diff_evidence(repo, commit, changed_files, occurred_at, author)
            if diff:
                diff_count += 1
                evidence.append(diff)
                month_activity[month]["evidence"].append(diff.local_id)
                for file_path in diff.metadata.get("files", []):
                    file_activity[file_path]["evidence"].append(diff.local_id)

    evidence.extend(_file_evolution_evidence(file_activity))

    return evidence, dict(ownership), month_activity


def _should_capture_diff(commit_index: int, stats: dict) -> bool:
    if commit_index >= MAX_DIFF_EVIDENCE * 3:
        return False
    if not stats:
        return False
    total_changes = sum((item.get("insertions", 0) or 0) + (item.get("deletions", 0) or 0) for item in stats.values())
    return total_changes > 0 and len(stats) <= 40


def _commit_diff_evidence(
    repo: Repo,
    commit,
    changed_files: list[str],
    occurred_at: datetime,
    author: str,
) -> EvidenceCandidate | None:
    patch = _safe_commit_patch(repo, commit, changed_files[:MAX_DIFF_FILES])
    if not patch.strip():
        return None
    return EvidenceCandidate(
        kind="diff",
        title=f"Diff for {commit.summary[:160] or commit.hexsha[:12]}",
        summary=f"Patch evidence for {len(changed_files)} changed files: {', '.join(changed_files[:MAX_DIFF_FILES])}.",
        source_id=f"diff:{commit.hexsha}",
        commit_sha=commit.hexsha,
        snippet=patch[:MAX_DIFF_CHARS],
        occurred_at=occurred_at,
        metadata={
            "files": changed_files[:MAX_DIFF_FILES],
            "author": author,
            "commit_summary": commit.summary,
            "evidence_source": "git_diff",
        },
    )


def _safe_commit_patch(repo: Repo, commit, files: list[str]) -> str:
    if not files:
        return ""
    try:
        parent = commit.parents[0].hexsha if commit.parents else NULL_TREE
        return repo.git.diff(
            "--unified=2",
            "--no-ext-diff",
            "--find-renames",
            parent,
            commit.hexsha,
            "--",
            *files,
        )[:MAX_DIFF_CHARS]
    except Exception:
        return ""


def _file_evolution_evidence(file_activity: dict[str, dict]) -> list[EvidenceCandidate]:
    evidence: list[EvidenceCandidate] = []
    ranked = sorted(
        file_activity.items(),
        key=lambda item: (item[1]["commits"], len(item[1]["months"])),
        reverse=True,
    )
    for file_path, data in ranked[:MAX_FILE_EVOLUTION_EVIDENCE]:
        if data["commits"] < 2:
            continue
        months = sorted(data["months"])
        first_month = months[0] if months else None
        last_month = months[-1] if months else None
        evidence.append(
            EvidenceCandidate(
                kind="file_evolution",
                title=f"Evolution of {file_path}",
                summary=(
                    f"{file_path} changed in {data['commits']} inspected commits"
                    + (f" from {first_month} to {last_month}." if first_month and last_month else ".")
                ),
                file_path=file_path,
                metadata={
                    "commit_count": data["commits"],
                    "first_month": first_month,
                    "last_month": last_month,
                    "evidence_local_ids": _dedupe(data["evidence"])[:8],
                    "evidence_source": "git_file_evolution",
                },
            )
        )
    return evidence


def infer_features(repo_path: Path, files: list[Path], stack: list[str]) -> tuple[list[FeatureFinding], list[EvidenceCandidate]]:
    evidence: list[EvidenceCandidate] = []
    findings: list[FeatureFinding] = []
    normalized = [(path, str(path).replace("\\", "/").lower()) for path in files]

    patterns = [
        (
            "Authentication and identity flows",
            ["auth", "login", "oauth", "session", "jwt", "clerk"],
            "Implemented authentication, session, or identity-management surfaces.",
            "Security",
        ),
        (
            "API service surface",
            ["api", "router", "endpoint", "controller", "fastapi", "route.ts"],
            "Built backend API routes or service endpoints.",
            "Backend",
        ),
        (
            "Background jobs and asynchronous processing",
            ["worker", "queue", "celery", "rq", "job", "task"],
            "Added job processing or asynchronous orchestration components.",
            "Backend",
        ),
        (
            "Realtime or streaming interfaces",
            ["websocket", "socket", "stream", "sse"],
            "Worked on realtime, websocket, or streaming communication.",
            "Realtime",
        ),
        (
            "Data persistence and migrations",
            ["migration", "schema", "model", "database", "sqlalchemy", "prisma"],
            "Designed persistence models, schemas, or database migration surfaces.",
            "Data",
        ),
        (
            "Frontend product interface",
            ["component", "dashboard", "page.tsx", "app/", "views", "ui/"],
            "Built product-facing interface components and dashboard screens.",
            "Frontend",
        ),
        (
            "AI and agent workflows",
            ["agent", "llm", "openai", "anthropic", "embedding", "vector"],
            "Implemented AI, LLM, agent, embedding, or retrieval-oriented workflows.",
            "AI",
        ),
        (
            "Infrastructure and deployment",
            ["docker", "compose", "terraform", "kubernetes", ".github/workflows", "deploy"],
            "Added infrastructure, deployment, or CI/CD automation.",
            "DevOps",
        ),
        (
            "Automated testing coverage",
            ["test", "spec", "pytest", "vitest", "playwright"],
            "Built automated tests and verification coverage.",
            "Quality",
        ),
    ]

    for title, needles, summary, category in patterns:
        matched_paths = [path for path, text in normalized if any(needle in text for needle in needles)]
        if not matched_paths:
            continue
        local_ids: list[str] = []
        for path in matched_paths[:4]:
            relative = str(path).replace("\\", "/")
            ev = EvidenceCandidate(
                kind="feature",
                title=f"{title}: {relative}",
                summary=summary,
                file_path=relative,
                snippet=_safe_read(repo_path / path, 1000),
                metadata={"category": category},
            )
            evidence.append(ev)
            local_ids.append(ev.local_id)
        findings.append(
            FeatureFinding(
                title=title,
                summary=summary,
                evidence_local_ids=local_ids,
                technologies=_techs_for_category(category, stack),
                category=category,
            )
        )

    return findings, evidence


def infer_purpose(
    repo_name: str, description: str | None, stack: list[str], features: list[FeatureFinding]
) -> str:
    if description:
        return description
    if "FastAPI" in stack or "Python" in stack and any(f.category == "Backend" for f in features):
        return f"{repo_name} appears to be a backend service with API and data-processing responsibilities."
    if "Next.js" in stack or "React" in stack:
        return f"{repo_name} appears to be a TypeScript product interface or dashboard application."
    if any(f.category == "AI" for f in features):
        return f"{repo_name} appears to be an AI-enabled software system."
    return f"{repo_name} is a software project analyzed from repository structure and history."


def infer_architecture(stack: list[str], files: list[Path], features: list[FeatureFinding]) -> str:
    parts: list[str] = []
    if "FastAPI" in stack:
        parts.append("FastAPI service layer")
    if "Next.js" in stack:
        parts.append("Next.js app-router frontend")
    if any(f.category == "Data" for f in features):
        parts.append("persistent data model")
    if any(f.category == "Backend" for f in features):
        parts.append("modular API routes")
    if any(f.category == "DevOps" for f in features):
        parts.append("containerized or CI-backed delivery")
    if any(f.category == "Quality" for f in features):
        parts.append("automated verification")
    if not parts:
        top_dirs = sorted({path.parts[0] for path in files if len(path.parts) > 1})[:4]
        parts = [f"repository organized around {', '.join(top_dirs)}"] if top_dirs else ["flat project layout"]
    return "The repository uses " + ", ".join(parts) + "."


def infer_contribution(ownership: dict, features: list[FeatureFinding]) -> str:
    if ownership:
        total = sum(ownership.values())
        top_author, count = max(ownership.items(), key=lambda item: item[1])
        share = round((count / total) * 100)
        return (
            f"Git history indicates a leading author made {share}% of inspected commits, "
            f"with work concentrated around {', '.join(f.category for f in features[:4]) or 'maintenance'}."
        )
    return "Contribution was inferred from repository structure because commit ownership was unavailable."


def infer_skills(stack: list[str], features: list[FeatureFinding], evidence: list[EvidenceCandidate]) -> list[dict]:
    evidence_by_tech: dict[str, list[str]] = defaultdict(list)
    for ev in evidence:
        for tech in ev.metadata.get("technologies", []):
            evidence_by_tech[tech].append(ev.local_id)

    skills: list[dict] = []
    for tech in stack:
        category = _category_for_tech(tech)
        feature_hits = sum(1 for feature in features if tech in feature.technologies)
        evidence_ids = evidence_by_tech.get(tech, []) or [ev.local_id for ev in evidence[:2]]
        confidence = min(0.95, 0.45 + 0.12 * len(evidence_ids) + 0.08 * feature_hits)
        level = "Advanced" if confidence >= 0.78 else "Intermediate" if confidence >= 0.55 else "Beginner"
        skills.append(
            {
                "name": tech,
                "category": category,
                "level": level,
                "confidence": round(confidence, 2),
                "evidence_local_ids": evidence_ids[:5],
            }
        )
    return skills


def infer_timeline(month_activity: dict, features: list[FeatureFinding], evidence: list[EvidenceCandidate]) -> list[dict]:
    events: list[dict] = []
    for month, data in sorted(month_activity.items()):
        common_files = [item for item, _ in data["files"].most_common(4)]
        if not common_files:
            continue
        title = f"{month}: evolved {common_files[0]}"
        summary = f"{data['commits']} inspected commits touched {', '.join(common_files)}."
        events.append(
            {
                "title": title,
                "summary": summary,
                "period": month,
                "technologies": [],
                "evidence_local_ids": data["evidence"][:5],
            }
        )
    if events:
        return events[-12:]
    if features:
        return [
            {
                "title": f"Implemented {features[0].title.lower()}",
                "summary": features[0].summary,
                "period": None,
                "technologies": features[0].technologies,
                "evidence_local_ids": features[0].evidence_local_ids,
            }
        ]
    return []


def _tracked_files(repo_path: Path, max_files: int = 2500) -> list[Path]:
    files: list[Path] = []
    for path in repo_path.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_path)
        if any(part in IGNORED_DIRS for part in rel.parts):
            continue
        if path.stat().st_size > 500_000:
            continue
        files.append(rel)
        if len(files) >= max_files:
            break
    return files


def _read_package_json(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return ["Node.js"]
    deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
    techs = ["Node.js"]
    checks = {
        "next": "Next.js",
        "react": "React",
        "tailwindcss": "Tailwind CSS",
        "@tanstack/react-query": "TanStack Query",
        "reactflow": "React Flow",
        "@xyflow/react": "React Flow",
        "framer-motion": "Framer Motion",
        "typescript": "TypeScript",
        "vitest": "Vitest",
        "@playwright/test": "Playwright",
    }
    for dep, tech in checks.items():
        if dep in deps:
            techs.append(tech)
    return techs


def _read_python_manifest(path: Path) -> list[str]:
    text = _safe_read(path, 6000).lower()
    techs = ["Python"]
    checks = {
        "fastapi": "FastAPI",
        "sqlalchemy": "SQLAlchemy",
        "celery": "Celery",
        "redis": "Redis",
        "openai": "OpenAI",
        "pytest": "Pytest",
        "pydantic": "Pydantic",
    }
    for needle, tech in checks.items():
        if needle in text:
            techs.append(tech)
    return techs


def _read_requirements(path: Path) -> list[str]:
    return _read_python_manifest(path)


def _dedupe(values) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _safe_read(path: Path, limit: int = 1500) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit]
    except Exception:
        return ""


def _techs_for_category(category: str, stack: list[str]) -> list[str]:
    preferred = {
        "Backend": ["Python", "FastAPI", "SQLAlchemy", "Redis"],
        "Frontend": ["TypeScript", "React", "Next.js", "Tailwind CSS"],
        "DevOps": ["Docker", "Docker Compose", "GitHub Actions"],
        "Quality": ["Testing", "Pytest", "Playwright", "Vitest"],
        "AI": ["OpenAI", "Python", "TypeScript"],
        "Data": ["SQL", "SQLAlchemy", "PostgreSQL"],
    }
    return [tech for tech in preferred.get(category, []) if tech in stack] or stack[:3]


def _category_for_tech(tech: str) -> str:
    if tech in {"Python", "TypeScript", "JavaScript", "Go", "Rust", "C++", "C#", "Java"}:
        return "Language"
    if tech in {"Docker", "Docker Compose", "GitHub Actions", "Kubernetes"}:
        return "DevOps"
    if tech in {"Pytest", "Playwright", "Vitest", "Testing"}:
        return "Quality"
    if tech in {"OpenAI", "React Flow", "TanStack Query", "Framer Motion"}:
        return "Platform"
    return "Framework"
