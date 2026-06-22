from pathlib import Path

from chronos.analysis.agent_runner import run_repository_agents
from chronos.analysis.analyzer import AnalysisResult, EvidenceCandidate, FeatureFinding
from chronos.config import Settings


class FakeAgentProvider:
    def generate_json(self, system_prompt: str, payload: dict, tier: str) -> dict:
        allowed = payload["rules"]["allowed_evidence_ids"]
        evidence_id = allowed[0]
        agent = payload["agent"]["name"]
        response = {
            "summary": f"{agent} completed",
            "purpose": "FastAPI API project purpose",
            "architecture": "AI reconstructed modular service architecture",
            "contribution": "AI reconstructed developer-owned API and test work",
            "features": [
                {
                    "title": f"{agent} feature",
                    "summary": "AI found a concrete feature from evidence.",
                    "category": "AI Agent",
                    "technologies": ["FastAPI"],
                    "evidence_local_ids": [evidence_id],
                }
            ],
            "skills": [
                {
                    "name": "FastAPI",
                    "category": "Framework",
                    "level": "Advanced",
                    "confidence": 0.9,
                    "evidence_local_ids": [evidence_id],
                }
            ],
            "timeline": [
                {
                    "title": "Built API surface",
                    "summary": "AI reconstructed a timeline event.",
                    "period": "2026-01",
                    "technologies": ["FastAPI"],
                    "evidence_local_ids": [evidence_id],
                }
            ],
            "evidence_local_ids": [evidence_id],
        }
        if agent == "output_writer_agent":
            response["outputs"] = {
                "resume_bullets": [
                    {
                        "text": "Built an evidence-backed API surface with FastAPI.",
                        "evidence_local_ids": [evidence_id],
                    }
                ]
            }
        return response


class InvalidEvidenceProvider:
    def generate_json(self, system_prompt: str, payload: dict, tier: str) -> dict:
        allowed = payload["rules"]["allowed_evidence_ids"]
        agent = payload["agent"]["name"]
        response = {
            "summary": f"{agent} returned mixed evidence",
            "purpose": "This should not replace the project purpose",
            "features": [
                {
                    "title": "Unsupported feature",
                    "summary": "This feature cites missing evidence.",
                    "category": "AI Agent",
                    "technologies": ["FastAPI"],
                    "evidence_local_ids": ["missing-evidence"],
                }
            ],
            "skills": [
                {
                    "name": "Unsupported Skill",
                    "category": "Framework",
                    "level": "Advanced",
                    "confidence": 0.9,
                    "evidence_local_ids": [],
                }
            ],
            "evidence_local_ids": ["missing-evidence"],
        }
        if agent == "output_writer_agent":
            response["outputs"] = {
                "resume_bullets": [
                    {
                        "text": "Dropped bullet without evidence.",
                        "evidence_local_ids": ["missing-evidence"],
                    },
                    {
                        "text": "Kept FastAPI API evidence.",
                        "evidence_local_ids": [allowed[0]],
                    },
                ]
            }
        return response


class UnsupportedClaimProvider:
    def generate_json(self, system_prompt: str, payload: dict, tier: str) -> dict:
        evidence_id = payload["rules"]["allowed_evidence_ids"][0]
        return {
            "summary": "unsupported valid citation",
            "features": [
                {
                    "title": "Machine learning recommendations",
                    "summary": "Designed a TensorFlow recommender system and ranking model.",
                    "category": "AI",
                    "technologies": ["TensorFlow"],
                    "evidence_local_ids": [evidence_id],
                }
            ],
            "outputs": {
                "resume_bullets": [
                    {
                        "text": "Built a TensorFlow recommender model.",
                        "evidence_local_ids": [evidence_id],
                    }
                ]
            },
            "evidence_local_ids": [evidence_id],
        }


def test_prompt_agents_merge_structured_analysis(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    evidence = EvidenceCandidate(
        kind="feature",
        title="API file",
        summary="FastAPI modular service architecture API test work.",
        file_path="app.py",
        snippet="from fastapi import FastAPI",
    )
    result = AnalysisResult(
        repository_name="demo/api",
        purpose="Initial purpose",
        tech_stack=["Python", "FastAPI"],
        architecture="Initial architecture",
        contribution="Initial contribution",
        features=[FeatureFinding("API", "API work", [evidence.local_id], ["FastAPI"], "Backend")],
        skills=[],
        timeline=[],
        evidence=[evidence],
        ownership={},
    )
    settings = Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True)

    updated = run_repository_agents(tmp_path, result, settings, provider=FakeAgentProvider())

    assert updated.purpose == "FastAPI API project purpose"
    assert updated.architecture == "AI reconstructed modular service architecture"
    assert updated.contribution == "AI reconstructed developer-owned API and test work"
    assert any(feature.title.endswith("feature") for feature in updated.features)
    assert any(skill["name"] == "FastAPI" for skill in updated.skills)
    assert "output_writer_agent" in updated.agent_outputs
    assert updated.agent_traces
    assert all(trace["status"] == "completed" for trace in updated.agent_traces)
    assert any(item.kind == "agent_analysis" for item in updated.evidence)


def test_prompt_agents_drop_claims_without_valid_evidence(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    evidence = EvidenceCandidate(
        kind="feature",
        title="API file",
        summary="FastAPI app file",
        file_path="app.py",
        snippet="from fastapi import FastAPI",
    )
    result = AnalysisResult(
        repository_name="demo/api",
        purpose="Initial purpose",
        tech_stack=["Python", "FastAPI"],
        architecture="Initial architecture",
        contribution="Initial contribution",
        features=[],
        skills=[],
        timeline=[],
        evidence=[evidence],
        ownership={},
    )
    settings = Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True)

    updated = run_repository_agents(tmp_path, result, settings, provider=InvalidEvidenceProvider())

    assert updated.purpose == "Initial purpose"
    assert not any(feature.title == "Unsupported feature" for feature in updated.features)
    assert not any(skill["name"] == "Unsupported Skill" for skill in updated.skills)
    bullets = updated.agent_outputs["output_writer_agent"]["resume_bullets"]
    assert [bullet["text"] for bullet in bullets] == ["Kept FastAPI API evidence."]
    assert bullets[0]["evidence_local_ids"] == [evidence.local_id]
    assert any(trace["rejected"]["features"] for trace in updated.agent_traces)


def test_prompt_agents_drop_unsupported_claims_even_with_valid_evidence_id(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    evidence = EvidenceCandidate(
        kind="feature",
        title="FastAPI service file",
        summary="FastAPI API endpoint service work.",
        file_path="app.py",
        snippet="from fastapi import FastAPI",
    )
    result = AnalysisResult(
        repository_name="demo/api",
        purpose="Initial purpose",
        tech_stack=["Python", "FastAPI"],
        architecture="Initial architecture",
        contribution="Initial contribution",
        features=[],
        skills=[],
        timeline=[],
        evidence=[evidence],
        ownership={},
    )
    settings = Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True)

    updated = run_repository_agents(tmp_path, result, settings, provider=UnsupportedClaimProvider())

    assert not any(feature.title == "Machine learning recommendations" for feature in updated.features)
    assert "output_writer_agent" not in updated.agent_outputs
    assert any(trace["rejected"]["features"] for trace in updated.agent_traces)
    assert any(trace["rejected"]["outputs"] for trace in updated.agent_traces)
