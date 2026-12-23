"""Runs each local model over passages.ts's output and saves scores by passage number, never text.

    HF_HOME=... python score.py IN.json OUT.json

Each fact is scored against the 8 passages closest by words and the 8 closest by meaning (bge-small), and
the two MiniCheck classifiers also read the draft in 300-word parts, as they were trained to. Full precision,
fixed revisions, no sampling. Throwaway spike code (#206).
"""

from __future__ import annotations

import json
import sys
import time

import torch
from transformers import AutoModel, AutoModelForSeq2SeqLM, AutoModelForSequenceClassification, AutoTokenizer

TOP = 8
CHUNK_WORDS = 300
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
# Exact revisions, so a rerun loads the same weights.
REVISION = {
    "BAAI/bge-small-en-v1.5": "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
    "cross-encoder/nli-deberta-v3-base": "6c749ce3425cd33b46d187e45b92bbf96ee12ec7",
    "MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli": "b3546ea6b0346eb6f8d5d68b13c7dc6d0376b3d7",
    "MoritzLaurer/deberta-v3-large-zeroshot-v2.0-c": "b2730f16019076bb0009481121efbe4705e0e378",
    "lytang/MiniCheck-RoBERTa-Large": "74c8919647e61ed0f71bc177d94f10930f090068",
    "lytang/MiniCheck-DeBERTa-v3-Large": "2f2d01a54fa022a7ffadb76260e1ea8bc88c82bb",
    "lytang/MiniCheck-Flan-T5-Large": "96eafd01cee2d16cf81aaa2fb226b14f422a37b3",
    "BAAI/bge-reranker-v2-m3": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
}
EMBED = "BAAI/bge-small-en-v1.5"
NLI = {
    "nli-base": "cross-encoder/nli-deberta-v3-base",
    "nli-large": "MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli",
    "zeroshot-large": "MoritzLaurer/deberta-v3-large-zeroshot-v2.0-c",
}


def batches(pairs: list[tuple[str, str]], size: int):
    order = sorted(range(len(pairs)), key=lambda i: len(pairs[i][0]) + len(pairs[i][1]))
    for i in range(0, len(order), size):
        yield order[i : i + size]


@torch.inference_mode()
def classify(name: str, pairs: list[tuple[str, str]], pick, size: int = 32, joined: bool = False) -> list[list[float]]:
    tok = AutoTokenizer.from_pretrained(name, revision=REVISION[name])
    model = AutoModelForSequenceClassification.from_pretrained(name, revision=REVISION[name], dtype=torch.float32).to(DEVICE).eval()
    out: list[list[float]] = [[]] * len(pairs)
    for ids in batches(pairs, size):
        # MiniCheck reads one text, "document</s>claim"; the others a pair.
        text = [[tok.eos_token.join(pairs[i]) for i in ids]] if joined else [[pairs[i][n] for i in ids] for n in (0, 1)]
        cut = True if joined else "only_first"
        x = tok(*text, padding=True, truncation=cut, max_length=512, return_tensors="pt").to(DEVICE)
        for i, row in zip(ids, pick(model(**x).logits.float(), model.config.id2label), strict=True):
            out[i] = [round(v, 5) for v in row]
    del model
    torch.cuda.empty_cache()
    return out


def nli_scores(logits, labels):
    p = logits.softmax(-1)
    at = {str(v).lower(): int(k) for k, v in labels.items()}
    e = p[:, at["entailment"]]
    c = p[:, at["contradiction"]] if "contradiction" in at else torch.zeros_like(e)
    return torch.stack([e, c], 1).tolist()


@torch.inference_mode()
def flan(name: str, pairs: list[tuple[str, str]], prompt: str, size: int = 16) -> list[list[float]]:
    """MiniCheck's Flan-T5: "1" or "0" for whether the document supports the claim."""
    tok = AutoTokenizer.from_pretrained(name, revision=REVISION[name])
    model = AutoModelForSeq2SeqLM.from_pretrained(name, revision=REVISION[name], dtype=torch.float32).to(DEVICE).eval()
    out: list[list[float]] = [[]] * len(pairs)
    for ids in batches(pairs, size):
        x = tok([prompt.format(document=pairs[i][0], claim=pairs[i][1], eos=tok.eos_token) for i in ids],
                padding=True, truncation=True, max_length=2048, return_tensors="pt").to(DEVICE)  # fmt: skip
        start = torch.zeros((len(ids), 1), dtype=torch.long, device=DEVICE)
        logits = model(**x, decoder_input_ids=start).logits[:, 0, [3, 209]].float()  # "" (no) and "1" (yes)
        for i, v in zip(ids, logits.softmax(-1)[:, 1].tolist(), strict=True):
            out[i] = [round(v, 5)]
    del model
    torch.cuda.empty_cache()
    return out


@torch.inference_mode()
def embed(texts: list[str]) -> torch.Tensor:
    tok = AutoTokenizer.from_pretrained(EMBED, revision=REVISION[EMBED])
    model = AutoModel.from_pretrained(EMBED, revision=REVISION[EMBED], dtype=torch.float32).to(DEVICE).eval()
    out = []
    for i in range(0, len(texts), 64):
        x = tok(texts[i : i + 64], padding=True, truncation=True, max_length=512, return_tensors="pt").to(DEVICE)
        out.append(torch.nn.functional.normalize(model(**x).last_hidden_state[:, 0], dim=-1).cpu())
    return torch.cat(out)


def parts(sentences: list[str]) -> list[str]:
    out, now, n = [], [], 0
    for s in sentences:
        k = len(s.split())
        if now and n + k > CHUNK_WORDS:
            out.append(" ".join(now))
            now, n = [], 0
        now.append(s)
        n += k
    return out + [" ".join(now)] if now else out


def main(source: str, target: str) -> None:
    drafts = json.load(open(source))
    cases, pairs, part_pairs = [], [], []
    for d in drafts:
        w = embed([x["text"] for x in d["windows"]])
        f = embed(["Represent this sentence for searching relevant passages: " + x["text"] for x in d["facts"]])
        sims = f @ w.T
        chunks = parts(d["sentences"])
        for k, fact in enumerate(d["facts"]):
            n = range(len(d["windows"]))
            by_words = sorted(n, key=lambda i: (-fact["features"][i][0], i))[:TOP]
            by_meaning = sorted(n, key=lambda i: (-sims[k, i].item(), i))[:TOP]
            near = list(dict.fromkeys(by_words + by_meaning))
            cases.append({
                "draft": d["draft"], "fact": fact["id"], "hasUnits": fact["hasUnits"], "hasAmounts": fact["hasAmounts"],
                "parts": len(chunks),
                "candidates": [{"at": d["windows"][i]["at"], "sim": round(sims[k, i].item(), 5), "f": fact["features"][i], "s": {}} for i in near],
                "whole": {},
            })  # fmt: skip
            pairs += [(d["windows"][i]["text"], fact["text"]) for i in near]
            part_pairs += [(c, fact["text"]) for c in chunks]
    flat = [c for case in cases for c in case["candidates"]]
    timing = {}

    def save(key: str, scores: list[list[float]], t0: float) -> None:
        for c, s in zip(flat, scores, strict=True):
            c["s"][key] = s if len(s) > 1 else s[0]
        timing[key] = {"pairs": len(pairs), "seconds": round(time.time() - t0, 1)}
        print(key, timing[key], flush=True)

    def save_whole(key: str, scores: list[list[float]]) -> None:
        at = 0
        for case in cases:
            case["whole"][key] = max(s[0] for s in scores[at : at + case["parts"]])
            at += case["parts"]

    for key, name in NLI.items():
        t0 = time.time()
        save(key, classify(name, pairs, nli_scores), t0)
    one = lambda logits, _: logits.softmax(-1)[:, 1:2].tolist()  # noqa: E731
    for key, name in (("minicheck-roberta", "lytang/MiniCheck-RoBERTa-Large"), ("minicheck-deberta", "lytang/MiniCheck-DeBERTa-v3-Large")):  # fmt: skip
        t0 = time.time()
        save(key, classify(name, pairs, one, joined=True), t0)
        save_whole(key, classify(name, part_pairs, one, 8, True))
    t0 = time.time()
    save("reranker", classify("BAAI/bge-reranker-v2-m3", [(b, a) for a, b in pairs], lambda x, _: x.sigmoid().tolist()), t0)
    ask = "predict: {document}{eos}{claim}"
    t0 = time.time()
    save("minicheck-t5", flan("lytang/MiniCheck-Flan-T5-Large", pairs, ask), t0)
    save_whole("minicheck-t5", flan("lytang/MiniCheck-Flan-T5-Large", part_pairs, ask, 4))
    json.dump({"timing": timing, "cases": cases}, open(target, "w"))


if __name__ == "__main__":
    main(*sys.argv[1:3])
