# Third-party notices

## Sedi's Persian voice model (R-187)
- **Persian VITS TTS**, created by Ali Fathi (https://github.com/alifthi), https://huggingface.co/alifthi/persian-TTS, revision
  `6187d7638c4f22ec8b1ab79a07f7f369ffd94661`, files `onnx/model.onnx` and `onnx/model.onnx.json`, licence **CC BY 4.0**
  (https://creativecommons.org/licenses/by/4.0/). Used unmodified (local inference, fixed noise, peak normalisation, reading cues).
  Training data named by the author: LibriTTS-R (Zen et al., Koizumi et al.) and FLEURS (Conneau et al., Google).
- **eSpeak NG** (GPL-3.0) through the `espeakng-loader` 0.2.4 package, loaded as a separate shared library for phonemes.

## Optional Mana pilot

Model origins and upstream attribution are recorded in [scripts/mana-pilot-notices.txt](scripts/mana-pilot-notices.txt), which is included in the CI image. The pilot package contains the pinned voice model and only the GE2PE inference files.
