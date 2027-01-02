"""Checks that the figures in an answer came from the tools, not from the model's memory."""

import re

NUMBER = r"\d[\d,]*(?:\.\d+)?"
# Amounts, percentages and dollar figures. Bare numbers, such as years, are not checked.
CLAIM = re.compile(
    rf"\$\s?{NUMBER}|{NUMBER}\s?(?:%|percent|thousand|million|billion|trillion)", re.I
)


def _parse(text: str) -> tuple[float, int]:
    """The number in `text` and how many decimal places it is given to."""
    digits = re.search(NUMBER, text)[0].replace(",", "")
    return float(digits), len(digits.partition(".")[2])


def unsupported(answer: str, evidence: str) -> list[str]:
    """Figures in `answer` that match nothing in `evidence`.

    Rounding is allowed, and so is a change of scale, because a filing may give a table in
    thousands or millions that the answer quotes in billions.
    """
    known = {_parse(number)[0] for number in re.findall(NUMBER, evidence)}
    missing = []
    for claim in CLAIM.findall(answer):
        value, places = _parse(claim)
        tolerance = 0.5001 * 10**-places
        if not any(
            abs(number * scale - value) <= tolerance
            for number in known
            for scale in (1, 1e3, 1e-3, 1e-6)
        ):
            missing.append(claim.strip())
    return list(dict.fromkeys(missing))
