from chronos.career_memory import answer_career_question, build_memory_payload, generate_career_output
from chronos.config import Settings
from chronos.models import EvidenceItem, ProjectSummary, Skill, User


class FakeMemoryProvider:
    def __init__(self, response: dict):
        self.response = response
        self.payloads: list[dict] = []

    def generate_json(self, system_prompt: str, payload: dict, tier: str) -> dict:
        self.payloads.append(payload)
        return self.response


def test_memory_payload_ranks_relevant_evidence(db_session) -> None:
    user = User(name="Memory Dev")
    db_session.add(user)
    db_session.flush()
    redis = EvidenceItem(
        user_id=user.id,
        kind="feature",
        title="Redis queue worker",
        summary="Implemented Redis-backed queue processing.",
    )
    react = EvidenceItem(
        user_id=user.id,
        kind="feature",
        title="React settings screen",
        summary="Implemented frontend preferences.",
    )
    db_session.add_all([react, redis])
    db_session.commit()

    payload = build_memory_payload(db_session, user, "queue redis worker")

    assert payload["evidence"][0]["id"] == redis.id
    db_session.refresh(redis)
    assert redis.memory_terms
    assert redis.memory_vector


def test_memory_payload_uses_semantic_terms_when_exact_words_differ(db_session) -> None:
    user = User(name="Memory Dev")
    db_session.add(user)
    db_session.flush()
    auth = EvidenceItem(
        user_id=user.id,
        kind="code_structure",
        title="JWT session middleware",
        summary="Implemented identity flow with token validation and protected route handling.",
    )
    react = EvidenceItem(
        user_id=user.id,
        kind="feature",
        title="React theme panel",
        summary="Implemented frontend color preferences.",
    )
    db_session.add_all([react, auth])
    db_session.commit()

    payload = build_memory_payload(db_session, user, "login security work")

    assert payload["evidence"][0]["id"] == auth.id
    assert "authentication" in payload["evidence"][0]["memory_terms"]


def test_career_chat_validates_model_citations(db_session) -> None:
    user = User(name="Memory Dev")
    db_session.add(user)
    db_session.flush()
    evidence = EvidenceItem(
        user_id=user.id,
        kind="feature",
        title="FastAPI auth",
        summary="Built FastAPI authentication endpoints.",
    )
    db_session.add(evidence)
    db_session.commit()
    provider = FakeMemoryProvider(
        {
            "answer": "You built authentication APIs backed by FastAPI evidence.",
            "evidence_ids": [evidence.id, "not-real"],
        }
    )

    answer, evidence_ids = answer_career_question(
        db_session,
        user,
        "What backend work did I do?",
        Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True),
        provider=provider,
    )

    assert "authentication" in answer
    assert evidence_ids == [evidence.id]
    assert provider.payloads[0]["agent"]["name"] == "career_chat_agent"


def test_career_chat_rejects_unsupported_answer_with_valid_citation(db_session) -> None:
    user = User(name="Memory Dev")
    db_session.add(user)
    db_session.flush()
    evidence = EvidenceItem(
        user_id=user.id,
        kind="feature",
        title="FastAPI auth",
        summary="Built FastAPI authentication endpoints.",
    )
    db_session.add(evidence)
    db_session.commit()
    provider = FakeMemoryProvider(
        {
            "answer": "You built a TensorFlow recommendation model.",
            "evidence_ids": [evidence.id],
        }
    )

    answer, evidence_ids = answer_career_question(
        db_session,
        user,
        "What AI work did I do?",
        Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True),
        provider=provider,
    )

    assert "did not include valid citations" in answer
    assert evidence_ids == [evidence.id]


def test_career_output_generation_drops_uncited_items(db_session) -> None:
    user = User(name="Memory Dev")
    db_session.add(user)
    db_session.flush()
    evidence = EvidenceItem(
        user_id=user.id,
        kind="feature",
        title="Timeline analysis",
        summary="Built timeline reconstruction from commit activity.",
    )
    db_session.add(evidence)
    db_session.flush()
    project = ProjectSummary(
        user_id=user.id,
        title="demo/chronos",
        description="Career memory system",
        architecture="FastAPI and Next.js",
        contribution="Implemented timeline analysis",
        tech_stack=["FastAPI"],
        achievements=[],
        evidence_ids=[evidence.id],
    )
    skill = Skill(
        user_id=user.id,
        name="FastAPI",
        category="Framework",
        level="Advanced",
        confidence=0.9,
        evidence_ids=[evidence.id],
        project_ids=[],
    )
    db_session.add_all([project, skill])
    db_session.commit()
    provider = FakeMemoryProvider(
        {
            "title": "Resume bullets",
            "content": [
                {"text": "Dropped unsupported bullet.", "evidence_ids": ["not-real"]},
                {"text": "Built timeline analysis in Chronos.", "evidence_ids": [evidence.id]},
            ],
            "evidence_ids": [evidence.id, "not-real"],
        }
    )

    output = generate_career_output(
        db_session,
        user,
        "resume_bullets",
        Settings(CHRONOS_AGENT_ANALYSIS_ENABLED=True),
        provider=provider,
    )

    assert output["type"] == "resume_bullets"
    assert output["evidence_ids"] == [evidence.id]
    assert output["content"] == [{"text": "Built timeline analysis in Chronos.", "evidence_ids": [evidence.id]}]
    assert provider.payloads[0]["agent"]["name"] == "career_output_agent"
