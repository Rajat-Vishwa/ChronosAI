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
            "purpose": "AI reconstructed project purpose",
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


def test_prompt_agents_merge_structured_analysis(tmp_path: Path) -> None:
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
        features=[FeatureFinding("API", "API work", [evidence.local_id], ["FastAPI"], "Backend")],
        skills=[],
        timeline=[],
        evidence=[evidence],
        ownership={},
    )
    settings = Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True)

    updated = run_repository_agents(tmp_path, result, settings, provider=FakeAgentProvider())

    assert updated.purpose == "AI reconstructed project purpose"
    assert updated.architecture == "AI reconstructed modular service architecture"
    assert updated.contribution == "AI reconstructed developer-owned API and test work"
    assert any(feature.title.endswith("feature") for feature in updated.features)
    assert any(skill["name"] == "FastAPI" for skill in updated.skills)
    assert "output_writer_agent" in updated.agent_outputs
    assert any(item.kind == "agent_analysis" for item in updated.evidence)
