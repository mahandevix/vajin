"""Acoustic frame alignment. Only the optional worker imports torch."""
import json
import re
import sys
import unicodedata
import wave
from pathlib import Path

import numpy as np


def tokens(text):
    return [m.group() for m in re.finditer(r"\S+", text)]


def number(n, fa):
    small = ("صفر یک دو سه چهار پنج شش هفت هشت نه ده یازده دوازده سیزده چهارده پانزده شانزده هفده هجده نوزده"
             if fa else "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen").split()
    if n < 20:
        return small[n]
    glue = " و " if fa else " "
    if n < 100:
        name = ("بیست سی چهل پنجاه شصت هفتاد هشتاد نود" if fa else
                "twenty thirty forty fifty sixty seventy eighty ninety").split()[n//10-2]
        rem = n % 10
    elif n < 1000 and fa:
        name = "صد دویست سیصد چهارصد پانصد ششصد هفتصد هشتصد نهصد".split()[n//100-1]
        rem = n % 100
    else:
        for unit, name in [(10**9, "میلیارد" if fa else "billion"), (10**6, "میلیون" if fa else "million"),
                           (1000, "هزار" if fa else "thousand"), (100, "hundred")]:
            if n >= unit:
                name = number(n//unit, fa) + " " + name
                rem = n % unit
                break
    return name + (glue + number(rem, fa) if rem else "")


def normalize(text, lang):
    text = unicodedata.normalize("NFKC", text.lower()).translate(str.maketrans("يكىةؤ", "یکیهو"))
    text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text
                   if c.isalnum() or (c == "'" and lang == "en"))
    if text.isdecimal() and len(text) <= 12:
        return number(int(text), lang == "fa")
    return text


def viterbi(logp, ids, blank, work):
    """CTC topology: stay, advance one, skip blank only between distinct labels."""
    length = 2 * len(ids) + 1
    labels = np.full(length, blank, dtype=int)
    labels[1::2] = ids
    skip = np.zeros(length, bool)
    skip[3::2] = labels[3::2] != labels[1:-2:2]
    frames = len(logp)
    if not ids or frames < len(ids) or frames * length > 2_000_000_000:
        raise ValueError("Invalid CTC target or too long for a single alignment. Split the narration.")
    path = np.memmap(work, dtype=np.uint8, mode="w+", shape=(frames, length))
    score = np.full(length + 2, -np.inf, dtype=np.float32)
    score[2] = 0
    for i, row in enumerate(logp):
        choices = np.stack((score[2:], score[1:-1], np.where(skip, score[:-2], -np.inf)))
        path[i] = choices.argmax(0)
        score[2:] = choices.max(0) + row[labels]
    state = length - 2 + int(score[-1] > score[-2])
    if not np.isfinite(score[state+2]):
        raise ValueError("No complete acoustic path")
    spans = [[] for _ in ids]
    for i in reversed(range(frames)):
        if state % 2:
            spans[state//2].append((i, float(np.exp(logp[i, labels[state]]))))
        state -= int(path[i, state])
    return spans


# Comparison aliases never replace the displayed or exported token.
ALIASES = {"ملیون":"میلیون", "تومن":"تومان", "میشود":"میشه", "میگردد":"میگرده",
           "نمیشود":"نمیشه", "میکند":"میکنه", "میکنند":"میکنن", "میگوید":"میگه",
           "میتواند":"میتونه", "میخواهم":"میخوام", "درامد":"درآمد"}
TENS = set("بیست سی چهل پنجاه شصت هفتاد هشتاد نود".split())
ONES = set("یک دو سه چهار پنج شش هفت هشت نه".split())


def comparison_units(words, lang):
    for i, raw in enumerate(words):
        key = normalize(raw, lang)
        if lang == "fa":
            key = ALIASES.get(key, key)
            # Normalize joined number words without splitting arbitrary compounds.
            for tens in TENS:
                if key.startswith(tens+"و") and key[len(tens)+1:] in ONES:
                    key = tens+" و "+key[len(tens)+1:]
                    break
            for suffix in ("هایی", "های", "ها"):
                if key.endswith(suffix) and len(key) >= len(suffix)+3:
                    key = key[:-len(suffix)]+" "+suffix
                    break
        for unit in key.split():
            yield unit, i


def anchor_cuts(logp, targets, blank, separator, step, pauses):
    """Match unique character contexts in the unconstrained CTC decode.
    Only cut at confirmed word boundaries, preferring a nearby acoustic pause.
    """
    from bisect import bisect_left
    greedy = logp.argmax(1)
    events = [(i, int(c)) for i,c in enumerate(greedy)
              if c not in (blank, separator) and (not i or greedy[i-1] != c)]
    chars, offsets = [], []
    for ids in targets:
        offsets.append(len(chars))
        chars.extend(x for x in ids if x != separator)
    def contexts(seq):
        found = {}
        for j in range(5, len(seq)-4):
            k = tuple(seq[j-5:j+5])
            found[k] = None if k in found else j
        return found
    heard = contexts([c for _,c in events])
    reference = contexts(chars)
    candidates = []
    for index, j in enumerate(offsets):
        if j < 5 or not targets[index] or not targets[index-1]:
            continue
        key = tuple(chars[j-5:j+5])
        k = heard.get(key)
        if reference.get(key) != j or k is None:
            continue
        left,right = events[k-1][0],events[k][0]
        if min(logp[left, greedy[left]],logp[right, greedy[right]]) < -1:
            continue
        cut = (left+right+1)//2
        pause = any(a <= cut*step <= b for a,b in pauses)
        candidates.append((index,cut,pause))
    # Longest monotone subsequence prevents an out-of-order match shifting later text.
    tails, links, ends = [], [], []
    for i, (_,frame,_) in enumerate(candidates):
        j = bisect_left(tails, frame)
        links.append(ends[j-1] if j else -1)
        tails[j:j+1] = [frame]
        ends[j:j+1] = [i]
    ordered = []
    i = ends[-1] if ends else -1
    while i >= 0:
        ordered.append(candidates[i])
        i = links[i]
    cuts = [(0,0)]
    for index,frame,pause in reversed(ordered):
        if (frame-cuts[-1][1])*step >= (4 if pause else 12) and (len(logp)-frame)*step >= 2:
            cuts.append((index,frame))
    return cuts+[(len(targets),len(logp))]


def take_sections(cuts, logp, targets, blank, sep, step, pauses, takes):
    """Split around an extra first take only when ASR, CTC and a pause agree."""
    from difflib import SequenceMatcher
    skipped = {}
    greedy = logp.argmax(1)
    for take in takes:
        k = take["index"]
        if take["preferred"] != 2 or not (0 < k < len(targets)) or sep is None:
            continue
        gap = min(pauses, key=lambda ab: abs(ab[0]-take["second"]), default=None)
        if not gap or abs(gap[0]-take["second"]) > .35:
            continue
        separators = np.flatnonzero(greedy==sep)
        first = min(separators, key=lambda f: abs(f*step-take["start"]), default=None)
        if first is None or abs(first*step-take["start"]) > .16:
            continue
        second = round(gap[1]/step)
        last = min(len(logp), round(take["end"]/step))
        def decode(a,b):
            return [int(greedy[i]) for i in range(a,b)
                    if greedy[i] not in (blank,sep) and (not i or greedy[i-1]!=greedy[i])]
        original, repeated = decode(first,second), decode(second,last)
        if min(len(original),len(repeated)) < 7 or SequenceMatcher(None,original,repeated).ratio()<.62:
            continue
        # The ASR candidate must also agree with the surrounding anchor order.
        before = [(i,f) for i,f in cuts if i<k and f<first]
        after = [(i,f) for i,f in cuts if i>k and f>second]
        if not before or not after or any((i<k and f>second) or (i>k and f<first) for i,f in cuts):
            continue
        cuts = before+[(k,second)]+after
        skipped[k] = int(first)
    return [(lo,hi,first,skipped.get(hi,last)) for (lo,first),(hi,last) in zip(cuts,cuts[1:])]


def solve(logp, words, vocab, blank, lang, step, scratch, pauses, retry=None, takes=()):
    sep = vocab.get("|")
    targets = []
    for word in words:
        chars = normalize(word, lang).replace(" ", "|")
        ids = [vocab.get(c, vocab.get(c.upper())) for c in chars]
        targets.append(ids if None not in ids and blank not in ids else [])
    cuts = anchor_cuts(logp,targets,blank,sep,step,pauses)
    result = []
    retried = improved = 0

    def segment(lo, hi, first, matrix):
        labels, groups = [], []
        for ids in targets[lo:hi]:
            if labels and ids and sep is not None:
                labels.append(sep)
            groups.append((len(labels), len(labels)+len(ids)))
            labels.extend(ids)
        spans = []
        if labels and len(matrix) >= len(labels)+sum(a==b for a,b in zip(labels,labels[1:])):
            spans = viterbi(matrix, labels, blank, scratch/"ctc.path")
        items = []
        for text,(i,j) in zip(words[lo:hi],groups):
            item = dict(text=text,start=None,end=None,source="unresolved")
            items.append(item)
            if not spans or i==j:
                item["issue"] = "unsupported" if i==j else "no_path"
                continue
            run = spans[i:j]
            peaks = [max(p for _,p in char) for char in run]
            start = round((first+run[0][-1][0])*step,7)
            end = round((first+run[-1][0][0]+1)*step,7)
            quiet = sum(max(0,min(end,b)-max(start,a)) for a,b in pauses)
            item["confidence"] = float(np.mean(peaks))
            item["support"] = sum(p >= .1 for p in peaks)/len(peaks)
            if quiet >= (end-start)*.5 or item["confidence"] < .05 or not item["support"]:
                item["issue"] = "silence" if quiet >= (end-start)*.5 else "weak"
                continue
            item.update(start=start, end=end, source="ctc")
            if item["confidence"] < .45 or item["support"] < .5:
                item["issue"] = "weak"
            elif quiet > .15 or end-start > 1.4:
                item["issue"] = "pause"
        return items

    sections = take_sections(cuts, logp, targets, blank, sep, step, pauses, takes)
    for lo,hi,first,last in sections:
        items = segment(lo,hi,first,logp[first:last])
        if retry and any(w.get("issue") in ("weak","pause","silence") for w in items):
            retried += 1
            alt = segment(lo,hi,first,retry(first,last))
            for idx,(old,new) in enumerate(zip(items,alt)):
                if not old.get("issue") or new.get("issue") or new.get("confidence",0)<.6:
                    continue
                if old["issue"] == "silence" or new["confidence"] < old.get("confidence",0)+.1:
                    continue
                left = next((w["end"] for w in reversed(items[:idx]) if w["end"] is not None),0)
                right = next((w["start"] for w in items[idx+1:] if w["start"] is not None),last*step)
                if left <= new["start"] < new["end"] <= right:
                    items[idx] = dict(new, retried=True)
                    improved += 1
        result.extend(items)
    return dict(words=result, alignment_stats=dict(sections=len(sections),take_splits=sum(a[3]<b[2] for a,b in zip(sections,sections[1:])),retried_sections=retried,
                                                   recovered_words=improved))


def activity_mask(power):
    """Energy VAD on 20 ms frames. Keep internal gaps only if very short."""
    if not len(power):
        return np.zeros(0, bool)
    db = 10*np.log10(np.maximum(power, 1e-12))
    floor, voice = np.percentile(db, [10, 95])
    threshold = max(-70., min(floor+10., voice-24.))
    active = db > threshold
    active[1:-1] |= active[:-2] & active[2:]
    return active


def readings(text, lang):
    key = normalize(text, lang)
    forms = {key}
    if lang == "fa":
        forms.add(ALIASES.get(key, key))
        forms.update(k for k,v in ALIASES.items() if v == key)
        if "‌" in text:
            forms.add(" ".join(normalize(s, lang) for s in text.split("‌")))
        if key == "و" and "وَ" in text:
            forms.add("وا")
        if key in ("یه", "یک"):
            forms.update(("یه","یک"))
    return {f.replace(" ", "|") for f in forms if f}


def candidates(matrix, offset, forms, blank, symbols, prefixes=()):
    # Decode freely so a missing word cannot be forced onto another sound.
    from itertools import groupby
    runs = []
    pos = offset
    for label, group in groupby(matrix.argmax(1)):
        size = sum(1 for _ in group)
        if label != blank:
            peak = float(np.exp(matrix[pos-offset:pos-offset+size,label].max()))
            runs.append((symbols.get(label,"?").lower(),pos,pos+size,peak))
        pos += size
    for j,run in enumerate(runs):
        if j and runs[j-1][0] != "|":
            # A Persian proclitic can be joined to the following word.
            k = j
            while k and runs[k-1][0] != "|":
                k -= 1
            if "".join(r[0] for r in runs[k:j]) not in prefixes:
                continue
        for form in sorted(forms):
            part = runs[j:j+len(form)]
            if "".join(x[0] for x in part) != form:
                continue
            if j+len(part)<len(runs) and runs[j+len(part)][0] != "|":
                continue
            peaks = [x[3] for x in part]
            if min(peaks) >= .35:
                yield run[1], part[-1][2], sum(peaks)/len(peaks), form


def repair(words, indices, infer, frames, active, vocab, blank, lang, step):
    symbols = {i:s for s,i in vocab.items()}
    changed = []
    checked = 0
    for i in sorted(set(indices)):
        w = words[i]
        if w["source"] not in ("ctc","unresolved"):
            continue
        left = words[i-1]["end"] if i else 0
        right = words[i+1]["start"] if i+1<len(words) else frames*step
        if left is None or right is None or not 0 < right-left <= 3:
            continue
        a,b = round(left/step), min(frames,round(right/step))
        if b<=a or not active[a:b].any():
            continue
        forms = readings(w["text"],lang)
        prefixes = ()
        if i and lang == "fa" and normalize(words[i-1]["text"],lang) == "به":
            prefixes = ("به","ب")
        checked += 1
        votes = []
        for context in (35,75,130):
            start,end = max(0,a-15), min(frames,b+15)
            matrix = infer(start,end,context,500)
            hits = [(x,y,c,s) for x,y,c,s in candidates(matrix,start,forms,blank,symbols,prefixes)
                    if left<=round(x*step,7)<round(y*step,7)<=right and c>=.80
                    and active[x:y].mean()>=2/3 and y-x<=70]
            if len(hits)==1:
                votes.append(hits[0])
        agreed = [v for v in votes if sum(v[3]==u[3] and abs(v[0]-u[0])<=1
                  and abs(v[1]-u[1])<=1 and max(v[0],u[0])<min(v[1],u[1]) for u in votes)>=2]
        if not agreed:
            continue
        x,y,c,s = max(agreed,key=lambda v:v[2])
        start,end = round(x*step,7),round(y*step,7)
        if w["start"] is not None:
            if max(start,w["start"])>=min(end,w["end"]):
                continue
            if not w.get("issue") and (end-start<=w["end"]-w["start"]+.001 or w["end"]-w["start"]>=.04):
                continue
            if w.get("issue") and c<w.get("confidence",0)+.05:
                continue
        words[i] = dict(text=w["text"],source="ctc",start=start,end=end,confidence=c,
                        support=1.,reading=s,agreement=len(agreed),repaired=True)
        changed.append(i)
    return dict(checked=checked,changed=changed)


def align(folder, audio, request, device):
    import torch
    import transformers
    from transformers import Wav2Vec2ForCTC, Wav2Vec2FeatureExtractor

    torch.set_num_threads(request["threads"])
    if device == "auto":
        device = "mps" if torch.backends.mps.is_available() else "cpu"
    vocab = json.loads((folder/"vocab.json").read_text("utf8"))
    model = Wav2Vec2ForCTC.from_pretrained(folder, local_files_only=True).eval().to(device)
    extractor = Wav2Vec2FeatureExtractor.from_pretrained(folder, local_files_only=True)
    stride, width = 1, 1
    for k, s in zip(model.config.conv_kernel, model.config.conv_stride):
        width += (k-1)*stride
        stride *= s
    pauses = []
    with wave.open(str(audio)) as src, torch.inference_mode():
        total = src.getnframes()
        power = []
        for pos in range(0,total,320000):
            samples = np.frombuffer(src.readframes(320000), "<i2").astype("float32")/32768
            frames = samples[:len(samples)//320*320].reshape(-1,320)
            power.extend(np.mean(frames**2,axis=1))
        active = activity_mask(power)
        quiet = ~active
        bounds = np.where(np.diff(np.r_[False,quiet,False].astype(int)))[0].reshape(-1,2)
        pauses = [(a/50,b/50) for a,b in bounds if b-a>=15]
        frame_count = (total-width)//stride+1
        if frame_count <= 0:
            raise ValueError("Audio too short for alignment")
        def infer(first,last,context,block):
            parts = []
            for core in range(first,last,block):
                left = max(0,core-context)
                count = min(last-core,block)
                src.setpos(left*stride)
                x = np.frombuffer(src.readframes((core-left+count+context)*stride+width), "<i2").astype("float32")/32768
                inputs = extractor(x, sampling_rate=16000, return_tensors="pt").input_values
                logits = model(inputs.to(device)).logits[0].float().cpu()
                parts.append(logits[core-left:core-left+count].log_softmax(-1).numpy())
                if context==50:
                    print(.75*(core+count)/frame_count,flush=True)
            return np.concatenate(parts)
        if "repair" in request:
            targets = request["repair"]
            def local(first,last,context,block):
                print(.99*first/frame_count,flush=True)
                return infer(first,last,context,block)
            words = request["words"]
            stats = repair(words,targets,local,frame_count,active,vocab,model.config.pad_token_id,
                           request["language"],stride/16000)
            out = dict(words=words,repair_stats=stats)
        else:
            matrix = infer(0,frame_count,50,750)
            def retry(first,last):
                print(.75+.24*first/frame_count,flush=True)
                return infer(first,last,100,400)
            out = solve(matrix,tokens(request["reference"]),vocab,model.config.pad_token_id,
                        request["language"],stride/16000,Path(request["scratch"]),pauses,retry,request.get("takes",[]))
            out["alignment_stats"]["version"] = 3
        print(1,flush=True)
    return dict(**out,device=device,provider=f"Vajin CTC Viterbi 3 / transformers {transformers.__version__} / torch {torch.__version__}")


if __name__ == "__main__":
    folder, audio, config = map(Path, sys.argv[1:])
    request = json.loads(config.read_text("utf8"))
    result = align(folder, audio, request, request["device"])
    config.with_suffix(".out").write_text(json.dumps(result, ensure_ascii=False), "utf8")
