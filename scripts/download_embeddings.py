"""Download public E5 weights once. Never send input text to the model host."""
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests
import truststore

MODEL_DIR = Path(__file__).resolve().parents[1] / ".models" / "multilingual-e5-small"
REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
BASE_URL = f"https://huggingface.co/Xenova/multilingual-e5-small/resolve/{REVISION}"
FILES = {
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    "onnx/model_quantized.onnx": "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
}


def download():
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = MODEL_DIR / Path(name).name
        if target.exists():
            with target.open("rb") as current:
                if hashlib.file_digest(current, "sha256").hexdigest() == expected:
                    continue
        print(f"Downloading {name}", flush=True)
        with NamedTemporaryFile(dir=MODEL_DIR, delete=False) as temp:
            path = Path(temp.name)
        try:
            digest = hashlib.sha256()
            with requests.get(f"{BASE_URL}/{name}", stream=True, timeout=(15, 90)) as response:
                response.raise_for_status()
                with path.open("wb") as out:
                    for block in response.iter_content(1024 * 1024):
                        digest.update(block)
                        out.write(block)
            if digest.hexdigest() != expected:
                raise RuntimeError(f"Checksum mismatch for {name}")
            path.replace(target)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    truststore.inject_into_ssl()
    download()
    print("Local embedding model verified.")
