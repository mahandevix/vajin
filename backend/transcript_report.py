import hashlib
import re

import numpy as np

from .alignment import normalize, tokens, comparison_units
from .version import APP_VERSION


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def repeats(ref, heard, lang):
    """Report unplanned repeated ASR runs, with a preferred take only when the ending differs."""
    target = [normalize(t,lang) for t in ref]
    spoken = [normalize(w["text"],lang) for w in heard]
    found = []
    skip = 0
    for i in range(len(spoken)-7):
        if i < skip or not spoken[i]:
            continue
        for j in range(i+4,min(i+41,len(spoken)-3)):
            if spoken[i:i+4] != spoken[j:j+4]:
                continue
            n = 4
            while i+n < j and j+n < len(spoken) and spoken[i+n] == spoken[j+n]:
                n += 1
            if len(set(spoken[i:i+n])) < 3:
                continue
            matches = [k for k in range(len(target)-n+1) if target[k]==spoken[i] and
                       sum(a==b for a,b in zip(target[k:k+n],spoken[i:i+n])) >= .8*n]
            if len(matches) != 1:
                continue
            k = matches[0]
            a,b,end = heard[i]["start"],heard[j]["start"],heard[j+n-1]["end"]
            if None in (a,b,end) or not a < b < end:
                continue
            tail = target[k+n:k+n+3]
            score = lambda at: sum(x==y for x,y in zip(tail,spoken[at+n:at+n+3]))
            preferred = 2 if score(j)>score(i) else 1 if score(i)>score(j) else None
            found.append(dict(index=k,start=a,second=b,end=end,preferred=preferred,
                              text=" ".join(ref[k:k+n])))
            skip = j+n
            break
    return found


def differences(ref, heard, lang, flexible=False):
    """Exact Levenshtein path over normalized units, mapped back to source indices."""
    def units(words):
        if flexible:
            return list(comparison_units(words,lang))
        return [(part, i) for i, word in enumerate(words) for part in normalize(word, lang).split()]
    a, b = units(ref), units(heard)
    n, m = len(a), len(b)
    if n*m > 100_000_000:
        raise ValueError("Transcript too long for exact WER")
    trace = np.zeros((n+1, m+1), dtype=np.uint8)
    trace[0, :] = 2
    trace[:, 0] = 1
    prev = np.arange(m+1)
    target = np.array([v for v, _ in b], dtype=str)
    for i, (word, _) in enumerate(a, 1):
        diagonal = prev[:-1] + (target != word)
        remove = prev[1:]+1
        best = np.minimum(diagonal, remove)
        prev = np.r_[i, best]
        prev = np.minimum.accumulate(prev-np.arange(m+1))+np.arange(m+1)
        trace[i, 1:] = np.where(prev[1:] < best, 2, remove < diagonal)
    edits = []
    i, j = n, m
    while i or j:
        step = trace[i, j]
        if step or a[i-1][0] != b[j-1][0]:
            x = a[i-1][1] if step != 2 else None
            y = b[j-1][1] if step != 1 else None
            edits.append(dict(kind=["substitution", "deletion", "insertion"][step],
                              reference_index=x, heard_index=y, reference=ref[x] if x is not None else "",
                              heard=heard[y] if y is not None else ""))
        i -= int(step != 2)
        j -= int(step != 1)
    return list(reversed(edits)), len(edits)/n if n else None


def segments(words):
    result, group = [], []
    for w in words:
        if group and (len(group) >= 10 or w["end"]-group[0]["start"] > 5 or
                      w["start"]-group[-1]["end"] > .65 or re.search(r"[.!?؟]$", group[-1]["text"])):
            result.append(group)
            group = []
        group.append(w)
    if group:
        result.append(group)
    return [dict(text=" ".join(w["text"] for w in g), start=g[0]["start"], end=g[-1]["end"]) for g in result]


def review_items(p, edits, takes, invalid, overlaps):
    """Playback windows are review context only. Never copy them into word times."""
    words = p["words"]
    reasons = {}
    events = []
    def flag(i, reason, severity="check"):
        if i is None or not 0 <= i < len(words):
            return
        old = reasons.get(i)
        if old is None or (severity=="error" and old[1]!="error"):
            reasons[i] = reason, severity
    def add(i, reason, level, a, b, text, preferred=None):
        events.append(dict(index=i,reason=reason,level=level,text=text,preferred=preferred,
                           start=round(max(0,a-.45),4),end=round(min(p["duration"],b+.45),4)))
    for i in invalid:
        flag(i, words[i].get("issue","invalid"), "error")
    for i in overlaps:
        flag(i,"overlap","error")
    for i,w in enumerate(words):
        a,b = w["start"],w["end"]
        if a is None or b is None:
            continue
        quiet = sum(max(0,min(b,y)-max(a,x)) for x,y in p["silences"] if x<b and y>a)
        if quiet > .5*(b-a):
            flag(i,"silence","error")
        elif w.get("issue"):
            flag(i,w["issue"])
        elif w.get("confidence",1)<.35:
            flag(i,"weak")
        elif round(b-a,5)<.04 or b-a>2:
            flag(i,"duration")
    auto = p.get("mode")=="automatic"
    for take in takes:
        idx = None if auto else take["index"]
        add(idx,"repeat","error",take["start"],take["end"],take["text"],take["preferred"])
    for edit in edits:
        ri,hi = edit["reference_index"],edit["heard_index"]
        if hi is not None:
            heard = p["asr"][hi]
            a,b = heard["start"],heard["end"]
            if a is not None and any(t["start"]<=a<t["second"] for t in takes):
                continue
        if ri is None:
            if a is None or b is None:
                continue
            add(hi if auto else None,"extra","check",a,b,heard["text"])
        elif hi is None:
            if not auto:
                flag(ri,"omission")
        else:
            i = hi if auto else ri
            if i>=len(words):
                continue
            w = words[i]
            # High CTC support can explain a spelling mismatch. Retain all ASR
            # edits in the separate transcript comparison even when corroborated.
            if auto or w.get("confidence",0)<.8 or w.get("support",0)<.8:
                flag(i,"difference")
    for i,(reason,level) in reasons.items():
        w = words[i]
        a,b = w["start"],w["end"]
        if a is None or b is None or not 0<=a<b<=p["duration"]:
            a = next((x["end"] for x in reversed(words[:i]) if x["end"] is not None),0)
            b = next((x["start"] for x in words[i+1:] if x["start"] is not None),p["duration"])
            a,b = min(a,b),max(a,b)
        add(i,reason,level,a,b,w["text"])
    if p.get("mode")=="reference":
        for left,right in zip(words,words[1:]):
            a,b = left["end"],right["start"]
            if a is None or b is None or b-a<.6 or any(t["start"]<b and t["end"]>a for t in takes):
                continue
            quiet = sum(max(0,min(b,y)-max(a,x)) for x,y in p["silences"] if x<b and y>a)
            if b-a-quiet>=.45:
                add(None,"gap","check",a,b,left["text"]+" … "+right["text"])
    return sorted(events,key=lambda e:e["start"])


def audit(p):
    ref = tokens(p["reference"])
    heard = [w["text"] for w in p["asr"]]
    edits, wer = differences(ref, heard, p["language"]) if ref else ([], None)
    flexible, adjusted = differences(ref, heard, p["language"], True) if ref else ([], None)
    takes = repeats(ref, p["asr"], p["language"]) if ref else []
    invalid, overlaps = [], []
    end = covered = 0
    words = p["words"]
    silence = p["silences"]
    for i, w in enumerate(words):
        a, b = w["start"], w["end"]
        if a is None or b is None or not 0 <= a < b <= p["duration"] or round(1000*a) >= round(1000*b):
            invalid.append(i)
            continue
        if a < end:
            overlaps.append(i)
        end = max(end, b)
        quiet = sum(max(0, min(b, y)-max(a, x)) for x, y in silence if x < b and y > a)
        covered += b-a-quiet
    active = p["duration"]-sum(b-a for a, b in silence)
    text = [w["text"] for w in words]
    events = review_items(p, flexible, takes, invalid, overlaps)
    suspicious = {e["index"] for e in events if e["index"] is not None}
    valid = bool(words) and not invalid and not overlaps
    p["text"] = " ".join(text)
    p["method"] = ("manual_audio_alignment" if valid and all(w["source"] in ("manual","ctc") for w in words) and any(w["source"] == "manual" for w in words)
                   else "forced_alignment" if p.get("mode") == "reference" and valid and all(w["source"] == "ctc" for w in words)
                   else "whisper_timestamps" if p.get("mode") == "automatic" else "incomplete")
    p["segments"] = segments(words) if valid else []
    p["quality"] = dict(reference_words=len(ref), extracted_words=len(heard), edits=edits, wer=wer,
                        review=events, adjusted_wer=adjusted, normalized_edits=flexible, repeats=takes,
                        suspicious=sorted(suspicious), invalid=invalid, overlaps=overlaps,
                        tokens_match=bool(ref) and ref == text, timing_valid=valid,
                        active_audio_coverage=min(1., covered/active) if active > 0 and not overlaps and words else None,
                        uncovered_activity=uncovered(p))
    p["status"] = "approved" if valid and p.get("approved") else "draft"


def uncovered(p):
    intervals = p["silences"] + [[w["start"], w["end"]] for w in p["words"]
                                  if w["start"] is not None and w["end"] is not None]
    gaps, last = [], 0
    for a, b in sorted(intervals)+[[p["duration"]]*2]:
        if a-last >= .35:
            gaps.append([last, a])
        last = max(last, b)
    return gaps


def whiteboard(p):
    if p["status"] != "approved" or not p["quality"]["tokens_match"] or not p["quality"]["timing_valid"]:
        raise ValueError("Exact reference tokens and reviewed timings required")
    sources = {w["source"] for w in p["words"]}
    if sources - {"ctc", "manual"}:
        raise ValueError("Whisper timestamps cannot be exported as forced alignment")
    manual = "manual" in sources
    return dict(language=p["language"], audio_sha256=p["audio_sha256"],
                method="manual_audio_alignment" if manual else "forced_alignment",
                provider=(f"Vajin {APP_VERSION} manual review / " if manual else "") + p["provider"],
                words=[{k: w[k] for k in ("text", "start", "end")} for w in p["words"]])


def srt(p):
    if p["status"] != "approved":
        raise ValueError("Review and approve first")
    def stamp(t):
        s, ms = divmod(round(t*1000), 1000)
        h, s = divmod(s, 3600)
        return f"{h:02}:{s//60:02}:{s%60:02},{ms:03}"
    return "".join(f"{i}\n{stamp(g['start'])} --> {stamp(g['end'])}\n{g['text']}\n\n"
                   for i, g in enumerate(p["segments"], 1))
