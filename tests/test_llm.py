"""Claude is never called for real in these tests: we hand the code fake clients."""
from datetime import date

from travel_planner.agents.activities import ActivityAgent
from travel_planner.agents.orchestrator import plan_trip
from travel_planner.llm import LLM
from travel_planner.models import TripRequest


# ---------------------------------------------------------------- test doubles
class Block:                    # looks like an Anthropic response block
    def __init__(self, text):
        self.type, self.text = "text", text


class Response:
    def __init__(self, text):
        self.content = [Block(text)]


class FakeMessages:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.last_kwargs = reply, error, None

    def create(self, **kwargs):
        self.last_kwargs = kwargs
        if self.error:
            raise self.error
        return Response(self.reply)


class FakeClient:
    def __init__(self, reply=None, error=None):
        self.messages = FakeMessages(reply, error)


def llm_with(client):
    llm = LLM()
    llm._client = client
    return llm


class FakeLLM:
    """Stands in for the whole LLM class, so we can test the agents using it."""
    available = True

    def __init__(self, ranking=None, summary="A fake summary."):
        self.ranking, self.summary, self.json_calls = ranking, summary, 0

    def complete_json(self, system, prompt, max_tokens=1200):
        self.json_calls += 1
        return self.ranking

    def complete(self, system, prompt, max_tokens=1200):
        return self.summary


def make(**kw):
    values = dict(origin="Delhi", destination="Goa", start_date=date(2026, 12, 20),
                  end_date=date(2026, 12, 25), budget=120000, travelers=2,
                  interests=["beach", "food"])
    values.update(kw)
    return TripRequest(**values)


# ---------------------------------------------------------------- the LLM wrapper
def test_offline_by_default():
    llm = LLM()
    assert not llm.available
    assert llm.complete("sys", "hi") is None
    assert llm.complete_json("sys", "hi") is None


def test_from_env_without_key_is_offline(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert not LLM.from_env().available


def test_complete_returns_the_text_and_sends_the_right_request():
    client = FakeClient(reply="Hello there")
    llm = llm_with(client)
    assert llm.complete("be nice", "say hi", max_tokens=50) == "Hello there"
    sent = client.messages.last_kwargs
    assert sent["model"] == llm.model
    assert sent["system"] == "be nice"
    assert sent["max_tokens"] == 50
    assert sent["messages"] == [{"role": "user", "content": "say hi"}]


def test_complete_json_finds_json_inside_a_chatty_reply():
    llm = llm_with(FakeClient(reply='Sure! Here you go: ["A3", "A1"] Hope that helps.'))
    assert llm.complete_json("sys", "rank") == ["A3", "A1"]


def test_bad_json_gives_none_and_a_reason():
    llm = llm_with(FakeClient(reply="[not valid json"))
    assert llm.complete_json("sys", "rank") is None
    assert llm.last_error


def test_api_error_gives_none_and_a_reason_instead_of_crashing():
    llm = llm_with(FakeClient(error=RuntimeError("network down")))
    assert llm.complete("sys", "hi") is None
    assert "network down" in llm.last_error


# ---------------------------------------------------------------- agents using it
def test_claude_ranking_boosts_the_activities_it_likes():
    agent = ActivityAgent(llm=FakeLLM(ranking=["A7", "A2"]))
    agent._load(make(interests=[]))      # no interests, so only Claude's opinion differs
    by_id = {a.id: a for a in agent.catalog}
    assert agent._score(by_id["A7"]) > agent._score(by_id["A2"]) > agent._score(by_id["A3"])


def test_unknown_or_repeated_ids_from_claude_are_ignored():
    agent = ActivityAgent(llm=FakeLLM(ranking=["A7", "NOPE", 5, "A7", None]))
    agent._load(make())
    assert set(agent.llm_rank) == {"A7"}


def test_a_nonsense_reply_falls_back_to_rules():
    agent = ActivityAgent(llm=FakeLLM(ranking="no idea"))
    agent._load(make())
    assert agent.llm_rank == {}


def test_claude_is_asked_to_rank_only_once_per_trip():
    llm = FakeLLM(ranking=["A1", "A2"])
    plan_trip(make(), llm=llm)           # quote + hotspots + plan + replans all need the catalog
    assert llm.json_calls == 1


def test_claude_writes_the_summary_when_available():
    plan = plan_trip(make(), llm=FakeLLM(ranking=["A1"], summary="A lovely trip."))
    assert plan.summary == "A lovely trip."
    assert any("ranked with Claude" in n for n in plan.notes)


def test_summary_falls_back_to_the_template_when_claude_returns_nothing():
    plan = plan_trip(make(), llm=FakeLLM(ranking=None, summary=None))
    assert "nights in Goa" in plan.summary


def test_plans_are_still_valid_with_claude_in_the_loop():
    plan = plan_trip(make(), llm=FakeLLM(ranking=["A8", "A3", "A1"]))
    assert plan.within_budget
    ids = [i.activity.id for d in plan.days for i in d.items if i.activity]
    assert len(ids) == len(set(ids))
