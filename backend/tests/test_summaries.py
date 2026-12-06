import asyncio

from summaries import first_sentences, suggest_summary


def test_first_sentences_drops_heading_and_stops_at_limit():
    text = "Abstract— We study X. We find Y works better than Z. " + "More detail follows here. " * 30
    out = first_sentences(text, limit=60)
    assert out == "We study X. We find Y works better than Z."


class _Broken:
    async def ainvoke(self, _messages):
        raise RuntimeError("model down")


def test_falls_back_to_the_abstract_when_no_model_answers():
    out = asyncio.run(suggest_summary([("m", _Broken())], "T", "Abstract: We built a thing. It works."))
    assert out == "We built a thing. It works."


def test_no_text_no_summary():
    assert asyncio.run(suggest_summary([], "T", "   ")) == ""
