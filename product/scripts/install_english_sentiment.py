"""Explicit public model installation. Runtime never downloads model code or weights."""

import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

REPOSITORY="Xenova/twitter-roberta-base-sentiment-latest"
REVISION="f3ec4d0925f90c3ca7ee7814f52d6ee7cf180445"
FILES={"config.json":("git", "9f80772bb57b9f854b5166d57cc54c56ed64bddc",887),
       "tokenizer.json":("git","a9ab304f6bc9188f26f4935faf82c7c42e856832",2108615),
       "onnx/model_quantized.onnx":("sha256","046f7e4cc46b399558fa9b2de966f6b0d42c69e4b01f582bfb4099b01a0bb5d7",125905426)}


def main():
    folder=Path(__file__).resolve().parents[1]/".local/models/english-sentiment-f3ec4d0"
    folder.mkdir(parents=True,exist_ok=True)
    manifest={"repository":REPOSITORY,"revision":REVISION,"license":"cc-by-4.0 (base model)","attribution":"CardiffNLP TimeLMs / TweetNLP; ONNX conversion by Xenova", "source":"https://huggingface.co/cardiffnlp/twitter-roberta-base-sentiment-latest","files":{}}
    for name,(kind,digest,size) in FILES.items():
        path=folder/name
        path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists():
            value=path.read_bytes()
        else:
            with urlopen(f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}",timeout=60) as response:
                value=response.read(size+1)
        actual=hashlib.sha256(value).hexdigest() if kind=="sha256" else hashlib.sha1(f"blob {len(value)}\0".encode()+value).hexdigest()
        if len(value)!=size or actual!=digest:
            raise SystemExit("Model integrity check failed; existing files were not replaced.")
        if not path.exists():
            with path.open("xb") as stream:stream.write(value)
        manifest["files"][name]=hashlib.sha256(value).hexdigest()
        print(f"Verified {name} ({size} bytes)",flush=True)
    (folder/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf8")


if __name__=="__main__":main()
