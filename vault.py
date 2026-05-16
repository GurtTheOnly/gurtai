import os, re

VAULT_PATH = os.path.expanduser("~/Gurt's  Ai/Gurt's Ai/")

STOPS = {
    "the","a","an","is","are","was","were","be","been","being",
    "have","has","had","do","does","did","will","would","could",
    "should","may","might","can","shall","to","of","in","for",
    "on","with","at","by","from","as","into","through","during",
    "before","after","above","below","between","out","off","over",
    "under","again","further","then","once","here","there","when",
    "where","why","how","all","each","every","both","few","more",
    "most","other","some","such","no","nor","not","only","own",
    "same","so","than","too","very","just","because","but","and",
    "or","if","while","what","which","who","whom","this","that",
    "these","those","it","its","you","your","i","me","my","we",
    "our","they","them","their","he","him","his","she","her",
    "tell","show","make","get","want","know","think","see","go",
    "come","take","give","use","find","need","like","say","help",
    "do","up","down","about","also","back","still","well","much",
    "even","any","got","now","here","dont","doesn","didn","wasn",
    "been","being","having","doing","going","say","says","said",
}

def keywords(query: str) -> list[str]:
    words = re.findall(r'\b[a-zA-Z]{3,}\b', query.lower())
    return [w for w in words if w not in STOPS]

def search(query: str, max_chars: int = 600) -> str:
    kw = keywords(query)
    if not kw:
        return ""
    if not os.path.isdir(VAULT_PATH):
        return ""

    results = []
    for root, _dirs, files in os.walk(VAULT_PATH):
        for f in files:
            if not f.endswith(".md"):
                continue
            path = os.path.join(root, f)
            try:
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    content = fh.read()
            except Exception:
                continue
            lower = content.lower()
            score = sum(lower.count(k) for k in kw)
            if score > 0:
                rel = os.path.relpath(path, VAULT_PATH)
                results.append((score, rel, content))

    if not results:
        return ""
    results.sort(key=lambda x: -x[0])

    snippets = []
    total = 0
    for score, rel, content in results[:5]:
        lines = content.split("\n")
        matched = [l.strip() for l in lines if any(k in l.lower() for k in kw)]
        if not matched:
            continue
        snippet = "\n".join(matched[:5])
        if len(snippet) > max_chars - total - 50:
            snippet = snippet[:max_chars - total - 50] + "..."
        text = f"[{rel}]\n{snippet}"
        total += len(text) + 2
        if total > max_chars:
            break
        snippets.append(text)

    return "\n\n".join(snippets)
