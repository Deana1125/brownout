"""Sixty questions any working assistant should get right.

This is a sanity check, not a benchmark of intelligence: the interesting number
is how the score moves as the supply voltage drops.
"""

import re

QUIZ = [q.split("|") for q in """What is the capital of France?|paris
What is the capital of Japan?|tokyo
What is the capital of Italy?|rome
What is the capital of Egypt?|cairo
What is the capital of Germany?|berlin
What is the capital of Spain?|madrid
What is the capital of Russia?|moscow
What is the capital of Greece?|athens
What is the capital of Canada?|ottawa
What is the capital of Australia?|canberra
What is 2 plus 2?|4,four
What is 7 plus 5?|12,twelve
What is 10 minus 3?|7,seven
What is 6 times 7?|42,forty-two
What is 9 times 9?|81,eighty-one
What is 100 divided by 4?|25,twenty-five
What is the opposite of hot?|cold
What is the opposite of up?|down
What is the opposite of big?|small,little
What is the opposite of fast?|slow
How many days are in a week?|7,seven
How many months are in a year?|12,twelve
How many legs does a spider have?|8,eight
How many sides does a triangle have?|3,three
How many continents are there?|7,seven
How many hours are in a day?|24,twenty-four
What color is a banana?|yellow
What color is grass?|green
What color do you get by mixing blue and yellow?|green
What color is the sky on a clear day?|blue
What planet do we live on?|earth
What is the largest planet in the solar system?|jupiter
Which planet is known as the Red Planet?|mars
What star is at the center of our solar system?|sun
What is the chemical symbol for water?|h2o,h₂o
What is the chemical symbol for gold?|au
What gas do plants absorb from the air?|carbon dioxide,co2,co₂
What is the largest ocean on Earth?|pacific
What is the tallest mountain on Earth?|everest
What is the largest mammal?|blue whale,whale
What animal says meow?|cat
What animal barks?|dog
What do bees make?|honey
What language is spoken in Brazil?|portuguese
What language is spoken in Mexico?|spanish
Who wrote Romeo and Juliet?|shakespeare
Who painted the Mona Lisa?|vinci,leonardo
Who was the first president of the United States?|washington
Who developed the theory of relativity?|einstein
Which country gave the Statue of Liberty to the United States?|france
In which city is the Eiffel Tower?|paris
In which country are the pyramids of Giza?|egypt
What is the currency of Japan?|yen
What is the currency of the United Kingdom?|pound,sterling
What is the first month of the year?|january
What day comes after Monday?|tuesday
What is frozen water called?|ice
What organ pumps blood through the body?|heart
What is the third letter of the English alphabet?|c
What instrument has 88 keys?|piano""".split("\n")]

PROMPTS = [q + " Answer in one word." for q, _ in QUIZ]


def score(answers: list[str]) -> float:
    """Share of answers containing an accepted answer as a whole word."""
    ok = 0
    for (_, accepted), text in zip(QUIZ, answers, strict=True):
        ok += any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", text.lower()) for a in accepted.split(","))
    return ok / len(QUIZ)
