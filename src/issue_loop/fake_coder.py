import re


def flawed_slug(text: str) -> bool:
    return text == "" or bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", text))


def valid_slug(text: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", text))


CANDIDATES = {"first_solution": flawed_slug, "second_solution": valid_slug}


def make_fake_coder():
    candidates = iter(CANDIDATES)

    def coder(issue):
        return next(candidates)

    return coder
