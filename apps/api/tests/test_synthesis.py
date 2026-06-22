from chronos.analysis.synthesis import run_career_synthesis
from chronos.config import Settings


class FakeSynthesisProvider:
    def __init__(self, response: dict):
        self.response = response
        self.payloads: list[dict] = []

    def generate_json(self, system_prompt: str, payload: dict, tier: str) -> dict:
        self.payloads.append(payload)
        return self.response


def test_career_synthesis_generates_validated_outputs() -> None:
    provider = FakeSynthesisProvider(
        {
            "summary": "Built backend and frontend systems across selected repos.",
            "positioning": "Full-stack engineer with evidence-backed delivery.",
            "themes": [
                {
                    "title": "Delivery",
                    "summary": "Delivered repo-backed engineering work.",
                    "evidence_ids": ["ev-1"],
                },
                {
                    "title": "Unsupported",
                    "summary": "This should be dropped.",
                    "evidence_ids": ["missing"],
                },
            ],
            "outputs": {
                "resume_bullets": [
                    {"text": "Built repo-backed systems.", "evidence_ids": ["ev-1"]},
                    {"text": "Dropped unsupported metric.", "evidence_ids": ["missing"]},
                ],
                "linkedin_section": {
                    "headline": "Evidence-backed engineer",
                    "summary": "Built systems with traceable proof.",
                    "evidence_ids": ["ev-2"],
                },
            },
            "evidence_ids": ["ev-1", "missing"],
        }
    )

    outputs, trace = run_career_synthesis(
        projects=[
            {
                "title": "demo/api",
                "description": "Backend",
                "achievements": [{"summary": "Built APIs", "evidence_ids": ["ev-1"]}],
                "evidence_ids": ["ev-1"],
            }
        ],
        skills=[{"name": "FastAPI", "evidence_ids": ["ev-2"]}],
        timeline=[],
        evidence=[
            {
                "id": "ev-1",
                "title": "Backend frontend delivery evidence",
                "summary": "Built repo-backed backend and frontend systems with delivery work.",
                "memory_terms": ["backend", "frontend", "delivery", "systems"],
            },
            {
                "id": "ev-2",
                "title": "Skill evidence",
                "summary": "Used FastAPI to build systems with traceable proof.",
                "memory_terms": ["fastapi", "systems", "traceable", "proof"],
            },
        ],
        settings=Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True),
        provider=provider,
    )

    assert [output["type"] for output in outputs] == [
        "agent_career_synthesis",
        "agent_portfolio_resume_bullets",
        "agent_portfolio_linkedin_section",
    ]
    assert outputs[0]["evidence_ids"] == ["ev-1"]
    assert outputs[1]["content"] == [{"text": "Built repo-backed systems.", "evidence_ids": ["ev-1"]}]
    assert outputs[2]["evidence_ids"] == ["ev-2"]
    assert trace["agent"] == "career_synthesis_agent"
    assert trace["accepted"]["outputs"] == 3
    assert trace["rejected"]["outputs"] == 0
    assert provider.payloads[0]["rules"]["allowed_evidence_ids"] == ["ev-1", "ev-2"]


def test_career_synthesis_skips_when_no_evidence() -> None:
    outputs, trace = run_career_synthesis(
        projects=[],
        skills=[],
        timeline=[],
        evidence=[],
        settings=Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True),
        provider=FakeSynthesisProvider({}),
    )

    assert outputs == []
    assert trace is None
