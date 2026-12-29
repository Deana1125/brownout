from brownout.quiz import PROMPTS, QUIZ, score


def test_perfect_and_garbage_scores():
    assert len(PROMPTS) == len(QUIZ) == 60
    assert score([a.split(",")[0] for _, a in QUIZ]) == 1.0
    assert score(["zzz"] * 60) == 0.0


def test_whole_words_only():
    answers = ["zzz"] * 60
    answers[-2] = "Cat"  # must not count as the letter C
    assert score(answers) == 0.0
