import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.alignment import normalize, tokens, viterbi
from backend.transcript_report import audit, differences, digest, srt, whiteboard
from backend.transcription import Job, parse_asr, routes, save


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_ctc_repeat_needs_blank(self):
        path = self.root/"path"
        with self.assertRaises(ValueError):
            viterbi(np.zeros((2, 2)), [1, 1], 0, path)
        scores = np.log([[.01,.99], [.99,.01], [.01,.99]])
        spans = viterbi(scores, [1, 1], 0, path)
        self.assertEqual([x[0][0] for x in spans], [0,2])

    def test_ctc_skip_blank_between_different_letters(self):
        spans = viterbi(np.log([[.01,.98,.01],[.01,.01,.98]]), [1,2], 0, self.root/"trace")
        self.assertEqual([x[0][0] for x in spans], [0,1])

    def test_normalization_and_wer(self):
        self.assertEqual(normalize("مِي‌كُنَم،", "fa"), "میکنم")
        self.assertEqual(differences(["۴۲","AI"], ["چهل","و","دو","ai"], "fa"), ([],0))
        self.assertEqual(differences(["42"], ["forty","two"], "en"), ([],0))
        for ref, heard, expected in [(["a"], [], "deletion"), ([],["a"],"insertion"), (["a"],["b"],"substitution")]:
            edits, _ = differences(ref, heard, "en")
            self.assertEqual(edits[0]["kind"],expected)

    def test_never_interpolate_multiword_segments(self):
        rows = parse_asr({"transcription":[dict(text="hello there", offsets={"from":0,"to":1000})]}, 4)
        self.assertTrue(all(w["start"] is None and w["end"] is None for w in rows))

    def record(self):
        ref = "مَن\tمی‌رَوَم."
        words = [dict(text=t, source="manual", start=i, end=i+1) for i,t in enumerate(tokens(ref))]
        return dict(id=str(uuid4()), reference=ref, name="test", created=0, language="fa", duration=2,
                    words=words, asr=[], silences=[], provider="unit test", model="turbo",
                    mode="manual", approved=True, audio_sha256="0"*64)

    def test_contract_guards(self):
        p = self.record()
        audit(p)
        out = whiteboard(p)
        self.assertEqual(set(out), {"provider","method","language","audio_sha256","words"})
        self.assertEqual(set(out["words"][0]), {"text","start","end"})
        self.assertEqual(out["words"][1]["text"], "می‌رَوَم.")
        self.assertIn("00:00:00,000 --> 00:00:02,000", srt(p))
        p["words"][0]["source"] = "whisper"
        with self.assertRaises(ValueError):
            whiteboard(p)
        p["words"][0].update(source="manual", text="من")
        audit(p)
        with self.assertRaises(ValueError):
            whiteboard(p)

    def test_invalid_times_are_drafts(self):
        for start in [-1, None, .8, 2, float("nan")]:
            p = self.record()
            p["words"][1]["start"] = start
            audit(p)
            self.assertEqual(p["status"],"draft")
            for export in (whiteboard,srt):
                with self.assertRaises(ValueError):
                    export(p)

    def test_isolated_history_hash_and_revision(self):
        root = self.root/"transcription"
        p = self.record()
        d = root/"projects"/p["id"]
        d.mkdir(parents=True)
        for sibling in ["sfx","output"]:
            (self.root/sibling).mkdir()
        (d/"original").write_bytes(b"hash input")
        p["audio_sha256"] = digest(d/"original")
        save(d,p)
        app = FastAPI()
        app.include_router(routes(root,Job()))
        client = TestClient(app)
        url = "/api/v1/transcription/projects"
        item = url+"/"+p["id"]
        self.assertEqual(client.get(item+"/export/whiteboard").status_code,200)
        body = dict(words=p["words"],approved=False,revision=p["revision"])
        self.assertEqual(client.put(item,json=body).status_code,200)
        self.assertEqual(client.put(item,json=body).status_code,409)
        self.assertEqual(client.get(item+"/export/srt").status_code,409)
        (d/"original").write_bytes(b"changed")
        self.assertEqual(client.get(item+"/export/json").status_code,409)
        self.assertEqual(client.delete(url).status_code,409)
        self.assertTrue(d.exists())
        self.assertEqual(client.delete(url+"?confirmed=true").status_code,200)
        self.assertFalse(d.exists())
        self.assertTrue(all((self.root/n).exists() for n in ("sfx","output")))


class PackageTests(unittest.TestCase):
    def test_device_recommendation(self):
        from backend.transcript_models import recommend_whisper
        gib = 1024**3
        def choose(ram, cpus=10, free=10*gib, pressure="normal"):
            return recommend_whisper(dict(memory_bytes=ram*gib, logical_cpus=cpus),
                                     dict(memory_pressure=pressure), free, [])[0]
        self.assertEqual(choose(16), "turbo")
        self.assertEqual(choose(32), "large")
        self.assertEqual(choose(32, cpus=4), "turbo")
        self.assertEqual(choose(32, free=2*gib), "turbo")
        self.assertIsNone(choose(32, pressure="critical"))
        self.assertIsNone(choose(16, free=0))

    def test_package_resumes_and_preserves_choice(self):
        from backend.transcript_models import Resources
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            package = Resources(Path(tmp)/"models")
            package.select("large")
            self.assertEqual(Resources(package.path).status()["selected"], "large")
            ready = {"runtime", "ctc", "turbo", "fa"}
            order = []
            def install(key, job):
                order.append(key)
                ready.add(key)
            with patch.object(package, "find", lambda k: k in ready), patch.object(package, "install", install):
                package.install_package("large", Job())
                package.install_package("large", Job())
            self.assertEqual(order, ["large", "en"])

    def test_package_selection_does_not_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = FastAPI()
            app.include_router(routes(Path(tmp), Job()))
            c = TestClient(app)
            prefix = "/api/v1/transcription/"
            self.assertEqual(c.put(prefix+"selection/large").status_code,200)
            state = c.get(prefix+"status").json()
            self.assertEqual(state["selected"],"large")
            self.assertFalse(state["job"]["busy"])
            self.assertEqual(c.post(prefix+"package/unknown").status_code,422)


class AlignmentV2Tests(unittest.TestCase):
    def test_persian_comparison_preserves_raw_words(self):
        from backend.alignment import comparison_units
        source = tokens("سُؤالِ میلیون تومان می‌شود بیست‌وپنج هزینه‌های")
        other = tokens("سوال ملیون تومن میشه ۲۵ هزینه های")
        def units(seq):
            return [x for x, _ in comparison_units(seq, "fa")]
        self.assertEqual(units(source), units(other))
        self.assertEqual(source[0], "سُؤالِ")
        self.assertEqual(normalize("سُؤال،", "fa"), "سوال")

    def test_no_forced_word_in_silence(self):
        from backend.alignment import solve
        with tempfile.TemporaryDirectory() as d:
            scores = np.log(np.array([[.999, .001]]*40))
            out = solve(scores, ["a"], {"a":1}, 0, "en", .02, Path(d), [(0,.8)])
            self.assertIsNone(out["words"][0]["start"])
            self.assertEqual(out["words"][0]["source"], "unresolved")

    def test_repeated_take_has_to_be_extra(self):
        from backend.transcript_report import repeats
        phrase = "ولی باهاش کمتر از قبل".split()
        heard = [dict(text=t, start=i/4, end=(i+1)/4)
                 for i,t in enumerate(phrase+["خراب"]+phrase+["خرید"])]
        self.assertTrue(repeats(phrase+["خرید"], heard, "fa"))
        self.assertFalse(repeats([w["text"] for w in heard], heard, "fa"))

    def test_partial_alignment_keeps_unrelated_unresolved_tokens(self):
        from backend.transcription import select_range
        ws = [dict(start=None,end=None),dict(start=1,end=2),dict(start=None,end=None),
              dict(start=3,end=4),dict(start=None,end=None)]
        self.assertEqual(select_range(ws,1,4,5,True),[1,2,3])
        self.assertEqual(select_range(ws,2,3,5,True),[2])
        with self.assertRaises(ValueError):
            select_range(ws,1.1,4,5,True)

    def test_context_is_never_an_exportable_timestamp(self):
        p = dict(reference="this is missing",language="en",mode="reference",duration=3,
                 silences=[[2,3]],asr=[],approved=True,words=[
                     dict(text="this",start=0,end=.4,source="ctc"),
                     dict(text="is",start=.6,end=.8,source="ctc"),
                     dict(text="missing",start=None,end=None,source="unresolved",issue="silence")])
        audit(p)
        event = next(e for e in p["quality"]["review"] if e["index"]==2)
        self.assertEqual(event["level"],"error")
        self.assertGreater(event["end"],event["start"])
        self.assertIsNone(p["words"][2]["start"])
        self.assertEqual(p["status"],"draft")
        with self.assertRaises(ValueError):
            whiteboard(p)

    def test_english_anchor_sections_preserve_global_frames(self):
        from backend.alignment import solve
        text = list("abcdefghijklmnopqrstuvwx")
        vocab = {c:i+1 for i,c in enumerate(text)}
        scores = np.full((len(text)*40,len(text)+1),-20.)
        scores[:,0] = 0
        for i,c in enumerate(text):
            frame = i*40+10
            scores[frame,0] = -20
            scores[frame,vocab[c]] = 0
        with tempfile.TemporaryDirectory() as d:
            out = solve(scores,text,vocab,0,"en",.02,Path(d),[(4.3,4.9),(9.2,9.7)])
            self.assertGreater(out["alignment_stats"]["sections"],1)
            for i,w in enumerate(out["words"]):
                self.assertAlmostEqual(w["start"],(i*40+10)*.02)
                self.assertAlmostEqual(w["end"],(i*40+11)*.02)


class AlignmentV3Tests(unittest.TestCase):
    def test_activity(self):
        from backend.alignment import activity_mask
        power = [0.]*30 + [.01]*20 + [0.]*30
        self.assertEqual(activity_mask(power).sum(),20)
        self.assertFalse(activity_mask([0.]*20).any())

    def test_readings(self):
        from backend.alignment import readings
        self.assertIn("میشه",readings("می‌شود،","fa"))
        self.assertIn("بیست|و|یک",readings("۲۱","fa"))
        self.assertIn("هزینه|ها",readings("هَزینه‌ها","fa"))

    def attempt(self, offsets, source="unresolved", silent=False):
        from backend.alignment import repair
        words = [dict(text="وَ",start=None,end=None,source=source)]
        positions = iter(offsets)
        def infer(a,b,*args):
            x = np.full((b-a,2),-12.)
            x[:,0] = 0
            k = next(positions)
            x[k:k+2] = [-10,0]
            return x
        result = repair(words,[0],infer,40,np.full(40,not silent),{"و":1},0,"fa",.02)
        return words[0],result

    def test_consensus_preserves_actual_span_and_token(self):
        w,r = self.attempt([8,8,19])
        self.assertEqual((w["text"],w["start"],w["end"],w["agreement"]),("وَ",.16,.2,2))
        self.assertEqual(r["changed"],[0])

    def test_reject_conflicts_silence_and_manual(self):
        for w,r in [self.attempt([3,8,19]),self.attempt([],silent=True),self.attempt([],"manual")]:
            self.assertIsNone(w["start"])
            self.assertEqual(r["changed"],[])

    def test_no_substring_match(self):
        from backend.alignment import candidates
        x = np.log(np.array([[.01,.98,.01],[.01,.01,.98]]))
        self.assertFalse(list(candidates(x,0,{"و"},0,{1:"و",2:"ا"})))

    def test_persian_clitic_boundary_and_vowel(self):
        from backend.alignment import candidates, readings
        self.assertIn("وا",readings("وَ","fa"))
        self.assertNotIn("وا",readings("و","fa"))
        matrix = np.log(np.eye(4)[[1,2,3]]*.96+.01)
        symbols = {1:"ب",2:"ی",3:"ه"}
        self.assertFalse(list(candidates(matrix,5,{"یه"},0,symbols)))
        hit, = candidates(matrix,5,{"یه"},0,symbols,("ب","به"))
        self.assertEqual(hit[:2],(6,8))

    def test_repair_rejects_approved_or_stale_projects(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            p = AlignmentTests().record()
            d = root/"projects"/p["id"]
            d.mkdir(parents=True)
            p.update(mode="reference",approved=True)
            save(d,p)
            app = FastAPI()
            app.include_router(routes(root,Job()))
            client = TestClient(app)
            url = "/api/v1/transcription/projects/"+p["id"]+"/repair?revision="
            self.assertEqual(client.post(url+p["revision"]).status_code,409)
            p["approved"] = False
            save(d,p)
            self.assertEqual(client.post(url+"stale").status_code,409)
