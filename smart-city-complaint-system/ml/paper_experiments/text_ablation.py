"""Ablation of the multilingual root-cause classifier (fallback configuration: TF-IDF + keyword prior,
no sentence encoder). Test sets: the 102-sentence benchmark (test_multilingual.py), 55 unseen
sentences and 13 root-cause cases (test_language_rootcause.py)."""
import os, re, sys, random, json, time
import numpy as np, pandas as pd
ML = sys.argv[1]
sys.path.insert(0, ML)
from text_normalizer import augment_for_model, normalize, split_cause_effect, detect_language
from keywords import keyword_scores
from multilingual_corpus import MULTILINGUAL_CORPUS
from sklearn.pipeline import Pipeline, FeatureUnion
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

src = open(os.path.join(ML, "train.py")).read()
pre = src[:src.index('train_rows, test_rows = [], []')]
pre = pre.replace("from text_normalizer import augment_for_model", "")
ns = {}
exec(pre, ns)
CORPUS, build, build_multi = ns["CORPUS"], ns["build"], ns["build_multi"]
SPC = ns["SAMPLES_PER_CATEGORY"]

bench_src = open(os.path.join(ML, "test_multilingual.py")).read()
b = {}; exec(bench_src[bench_src.index("BENCHMARK_DATASET"):bench_src.index("def run_benchmark")], b)
BENCH = b["BENCHMARK_DATASET"]
u_src = open(os.path.join(ML, "test_language_rootcause.py")).read()
u = {}; exec(u_src[u_src.index("UNSEEN = ["):u_src.index("def run")], u)
UNSEEN, ROOT = u["UNSEEN"], u["ROOT_CAUSE"]

def train(use_gloss=True, use_multi=True, seed=42):
    random.seed(seed); np.random.seed(seed)
    rows = []
    for cat, phrases in CORPUS.items():
        multi = MULTILINGUAL_CORPUS.get(cat, []) if use_multi else []
        n_multi = int(SPC * 0.30) if multi else 0
        rows += [(t, cat) for t in build(cat, phrases, SPC - n_multi)]
        rows += [(t, cat) for t in build_multi(multi, n_multi)]
    df = pd.DataFrame(rows, columns=["text", "category"])
    prep = augment_for_model if use_gloss else (lambda s: normalize(s))
    pipe = Pipeline([("features", FeatureUnion([
        ("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True))])),
        ("clf", LogisticRegression(C=3.0, class_weight="balanced", max_iter=2000))])
    pipe.fit(df["text"].map(prep), df["category"])
    return pipe, prep

def make_classifier(pipe, prep, use_kw=True, use_cause=True):
    classes = list(pipe.classes_)
    def dist(text):
        aug = prep(text)
        ml = pipe.predict_proba([aug])[0]
        kw = keyword_scores(aug, classes) if use_kw else np.zeros(len(classes))
        p = 0.75 * ml + 0.25 * kw if kw.sum() > 0 else ml
        return p / p.sum()
    def classify(text):
        full = dist(text)
        final = full
        if use_cause:
            cause, effect, marker = split_cause_effect(text)
            if cause:
                pc = dist(cause)
                if pc.max() >= 0.30:
                    final = 0.65 * pc + 0.35 * full
        return classes[int(np.argmax(final))]
    return classify

def evaluate(clf):
    out = {}
    out["benchmark_102"] = np.mean([clf(t) == c for t, c, _ in BENCH])
    out["unseen_55"] = np.mean([clf(t) == c for t, c, _ in UNSEEN])
    out["root_cause_13"] = np.mean([clf(t) == c for t, c, _, _ in ROOT])
    for lang in ["en", "hi", "mr", "hinglish", "mr-latn"]:
        items = [(t, c) for t, c, l in UNSEEN + [(x[0], x[1], x[2]) for x in BENCH] if l == lang]
        if items:
            out[f"acc_{lang}"] = np.mean([clf(t) == c for t, c in items])
    return out

configs = {
    "Full (gloss + multilingual corpus + keywords + cause split)": dict(g=True, m=True, k=True, c=True),
    "w/o English gloss": dict(g=False, m=True, k=True, c=True),
    "w/o multilingual training phrases": dict(g=True, m=False, k=True, c=True),
    "w/o keyword prior": dict(g=True, m=True, k=False, c=True),
    "w/o cause/effect splitting": dict(g=True, m=True, k=True, c=False),
}
res = []
cache = {}
for name, cf in configs.items():
    key = (cf["g"], cf["m"])
    if key not in cache:
        cache[key] = train(cf["g"], cf["m"])
    pipe, prep = cache[key]
    clf = make_classifier(pipe, prep, cf["k"], cf["c"])
    t = time.time()
    r = evaluate(clf)
    r["ms_per_complaint"] = (time.time() - t) / (len(BENCH) + len(UNSEEN) + len(ROOT)) * 1000
    r["config"] = name
    res.append(r)
    print(name, {k: round(v, 3) for k, v in r.items() if k != "config"}, flush=True)
pd.DataFrame(res).to_csv(sys.argv[2], index=False)
