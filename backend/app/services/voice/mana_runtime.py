"""Optional local-only GE2PE and Mana integration. No network or test data dependency."""
from pathlib import Path

from .local_reader import shared_phonemes
from .mana_phonemes import words
from .mana_trial import GE, MANA


def load_predictor(directory: Path):
    import torch
    from transformers import ByT5Tokenizer, T5ForConditionalGeneration

    # Loading a directory may consult extra tokenizer/model files. Accept only the pinned set.
    if {p.name for p in directory.iterdir()} != {f.name for f in GE.files} or GE.verify(directory) != "verified":
        raise ValueError("unverified GE assets")
    model = T5ForConditionalGeneration.from_pretrained(
        str(directory), local_files_only=True, use_safetensors=True,
    ).eval()
    tokenizer = ByT5Tokenizer.from_pretrained(str(directory), local_files_only=True)

    @torch.inference_mode()
    def predict(text: str) -> str:
        inputs = tokenizer(" ".join(words(text)), add_special_tokens=False, return_tensors="pt")
        ids = model.generate(
            input_ids=inputs.input_ids, attention_mask=inputs.attention_mask,
            num_beams=5, min_length=1, max_length=512, early_stopping=True, do_sample=False,
        )
        return tokenizer.decode(ids[0], skip_special_tokens=True).strip()

    return predict


def build_renderer(voice_dir: Path, ge_dir: Path):
    from .mana_audio import Reader, synth

    if MANA.verify(voice_dir) != "verified":
        raise ValueError("unverified voice assets")
    reader = Reader(*(voice_dir / f.name for f in MANA.files))
    predict = load_predictor(ge_dir)

    def render(sentence: str) -> bytes:
        return synth(reader, sentence, predict(sentence), shared_phonemes)

    return render
