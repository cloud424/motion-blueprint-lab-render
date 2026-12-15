"""Check a public vendor model cache before allowing isolated CPU QA to use it."""
import hashlib
import json
from pathlib import Path
import subprocess

MODEL_REPO="https://huggingface.co/Systran/faster-whisper-base.en"
REVISION="3d3d5dee26484f91867d81cb899cfcf72b96be6c"
LFS_SHA="2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef"
ANCILLARY={"config.json":100_000,"tokenizer.json":3_000_000,"vocabulary.txt":800_000}

def sha_file(p):
    digest=hashlib.sha256()
    with p.open("rb") as f:
        for buf in iter(lambda: f.read(1024*1024),b""):
            digest.update(buf)
    return digest.hexdigest()

def verify(vendor_git_cache, model_data_cache):
    repo=Path(vendor_git_cache).resolve(strict=True)
    model=Path(model_data_cache).resolve(strict=True)
    def git(*args):
        return subprocess.check_output(["git","-C",str(repo),*args],timeout=24)
    if git("rev-parse",REVISION).decode().strip()!=REVISION:
        raise ValueError("ASR_VENDOR_COMMIT_INVALID")
    if set(p.name for p in model.iterdir())!=set(ANCILLARY)|{"model.bin"}:
        raise ValueError("ASR_UNEXPECTED_WORKING_TREE")
    proof={}
    for name,limit in ANCILLARY.items():
        path=model/name
        if not path.is_file() or path.is_symlink() or not 0<path.stat().st_size<=limit:
            raise ValueError("ASR_INVALID_PUBLIC_AUX_FILE")
        cached=git("show",REVISION+":"+name)
        if len(cached)>limit or path.read_bytes()!=cached:
            raise ValueError("ASR_VENDOR_AUX_BYTES_MISMATCH")
        proof[name]=sha_file(path)
    binary=model/"model.bin"
    if not binary.is_file() or binary.is_symlink() or not 138_000_000<=binary.stat().st_size<=150_000_000:
        raise ValueError("ASR_BINARY_LENGTH_INVALID")
    pointer=git("show",REVISION+":model.bin").decode("ascii").splitlines()
    if pointer!=["version https://git-lfs.github.com/spec/v1","oid sha256:"+LFS_SHA,"size "+str(binary.stat().st_size)]:
        raise ValueError("ASR_VENDOR_LFS_POINTER_INVALID")
    if sha_file(binary)!=LFS_SHA:
        raise ValueError("ASR_FULL_WEIGHT_SHA_MISMATCH")
    return {"vendor":MODEL_REPO,"git_commit":REVISION,"assets":proof|{"model.bin":LFS_SHA},
            "verified":True,"publication_allowed":False}

if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vendor-git",required=True,type=Path)
    p.add_argument("--model-dir",required=True,type=Path)
    a=p.parse_args()
    print(json.dumps(verify(a.vendor_git,a.model_dir),sort_keys=True))
