"""按同一条记录查词。每次查询只准备一次，结果不跨条拼接。"""
import re
import unicodedata

def norm(text):
    return unicodedata.normalize("NFKC", str(text or "")).casefold().strip()


class Query:
    def __init__(self, text="", expand=None):
        self.raw = norm(text)
        self.groups = []
        for word in dict.fromkeys(re.split(r"[\s,、]+", self.raw)):
            if word:
                variants = [word]
                if expand:
                    variants.extend(norm(v) for v in expand(word) if norm(v) and len(norm(v)) > 1)
                self.groups.append(tuple(dict.fromkeys(variants)))

    def match(self, *fields):
        # 返回可排序的相关度和实际命中词。无关键词保留按人/最近查找。
        if not self.raw:
            return (0, 0, 0), ""
        parts = [norm(v) for v in fields]
        phrase = any(self.raw in s for s in parts)
        found, direct = [], 0
        for words in self.groups:
            w = next((w for w in words if any(w in s for s in parts)), "")
            if w:
                direct += (w == words[0])
                found.append(w)
        if not found and not phrase:
            return None
        n, total = len(found), len(self.groups)
        if phrase:
            kind, label = 4, "原词"
        elif n == total and direct == total:
            kind, label = 3, "全词"
        elif n == total:
            kind, label = 2, "含近义词"
        else:
            kind, label = 1, "部分 %d/%d" % (n, total)
            if n != direct:
                label += "，含近义词"
        shown = "、".join(dict.fromkeys(found))
        if len(shown) > 90:
            shown = shown[:89] + "…"
        return (kind, n, direct), "【%s%s】" % (label, (" " + shown) if shown else "")
