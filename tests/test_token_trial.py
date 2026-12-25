"""The arms of the token trial: ordinary Polish, ordinary Polish that names the reading, PK."""

import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)

from scripts.field_note import trial_summary  # noqa: E402
from scripts.probe import load_items  # noqa: E402
from scripts.token_trial import prompts  # noqa: E402


def test_plain_text_is_the_ordinary_sentence_plus_the_reading():
    texts = dict(prompts(load_items()))
    assert len(texts) == 44 * 5
    assert texts["A2:plain2"].startswith("Tekst: „Wymień filtr. (Chodzi o to: każdy filtr.)”\n")
    assert texts["A2:nat"].startswith("Tekst: „Wymień filtr.”\n")


def test_run_of_november_has_no_plain_arm_and_run_of_december_has_all():
    for model in ("haiku", "sonnet"):
        assert set(trial_summary(model)) == {"ordinary", "pk"}
        december = trial_summary(f"{model}_20261225")
        assert {arm: v["n"] for arm, v in december.items()} == {"ordinary": 176, "plain": 176, "pk": 176}
