"""Refusals go to the web instead of becoming the answer; answers cut off at the token limit are finished."""
from wesla.llm import Generation, LLMChain
from wesla.router import _ABSTAIN


def test_refusals_count_as_not_knowing():
    for text in ["I can't answer this question.", "I can’t help with that.", "I cannot provide that.",
                 "I'm unable to answer this.", "I'm not able to give you that"]:
        assert _ABSTAIN.search(text), text
    for text in ["Here are 10 questions on DBMS:", "A subnet mask cannot overlap the host bits."]:
        assert not _ABSTAIN.search(text), text


class Scripted:
    """Ollama-like provider that writes an answer in pieces and reports when it hit the limit."""
    name = "ollama"

    def __init__(self, pieces):
        self.pieces, self.seen = list(pieces), []

    def chat(self, messages, model=None, **kw):
        self.seen.append(messages)
        text = self.pieces.pop(0)
        return Generation(text, "ollama", "m", truncated=bool(self.pieces))


def test_cut_off_answer_is_continued_from_where_it_stopped():
    provider = Scripted(["1. What is a subnet?\n2. What is a", " broadcast address?\n3. Why subnet?"])
    chain = LLMChain([provider])
    msgs = [{"role": "user", "content": "questions on subnets"}]
    first = chain.chat(msgs)
    done = chain.finish(msgs, first)
    assert done.text == "1. What is a subnet?\n2. What is a broadcast address?\n3. Why subnet?"
    assert not done.truncated
    # Ollama continues its own unfinished reply: the last message is that reply, no extra instruction
    assert provider.seen[1][-1] == {"role": "assistant", "content": first.text}


def test_continuing_stops_after_a_few_rounds():
    provider = Scripted(["a"] * 10)
    chain = LLMChain([provider])
    done = chain.finish([], chain.chat([]), rounds=3)
    assert done.text == "aaaa" and done.truncated


def test_complete_answer_is_left_alone():
    provider = Scripted(["Done."])
    chain = LLMChain([provider])
    gen = chain.chat([])
    assert chain.finish([], gen).text == "Done." and len(provider.seen) == 1
