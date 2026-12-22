"""Лексический поиск в локальных регламентах магазина."""

import json
import re
from math import log
from pathlib import Path


def terms(text):
    return set(re.findall(r"[а-яёa-z_]+", text.lower()))


DOCUMENTS = json.loads(Path(__file__).with_name("regulations.json").read_text(encoding="utf-8"))
INDEX = [terms(doc["keywords"]) for doc in DOCUMENTS]
IDF = {word: log((len(INDEX) + 1) / (1 + sum(word in keys for keys in INDEX))) + 1
       for word in set.union(*INDEX)}


def retrieve(report):
    query = terms(report)
    matches = []
    for doc, keys in zip(DOCUMENTS, INDEX):
        score = sum(IDF[word] for word in sorted(query & keys))
        if score:
            matches.append((score, doc))
    matches.sort(key=lambda item: item[0], reverse=True)
    return [{"id": doc["id"], "text": doc["text"]} for _, doc in matches[:2]]
