import re

def is_valid_slug(text):
    return bool(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', text))
