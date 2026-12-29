# Brownout

**How low can the voltage go before an AI loses its mind?**

Brownout stores a real language model's weights in simulated low-voltage memory, then turns the voltage down. This is Gemma 3 1B answering "Explain why the sky is blue in two sentences."

| Memory voltage | What it said |
|---|---|
| 0.73 V | The sky appears blue to us because of a phenomenon called Rayleigh scattering. Sunlight, which is made up of all colors, enters Earth's atmosphere… |
| 0.71 V | I'm sorry, but I can't explain the sky is blue in two sentences, the sky is blue because the sky is not blue! |
| 0.70 V | Here, the sky is blue, because. This is a great example of why the sky is blue, because. |
| 0.68 V | `<unused1120> - - - -<unused972><unused972><unused972><unused972>` |
| **0.70 V, protecting 1 bit in 8** | The sky appears blue primarily due to a phenomenon called Rayleigh scattering. Sunlight is made of all colors, but blue light is scattered more than other colors, which is why you see blue everywhere. |

On this simulated chip the model scores 80% on a simple quiz at 0.72 V, 55% at 0.71 V and 0% at 0.70 V. Put error correction on just the top bit of each weight and it scores 83% at 0.70 V, the same as the undamaged model.

![Quiz score against memory voltage](site/chart.png)

**[Drag the voltage yourself](https://deana1125.github.io/play/brownout/)**, or open [`site/index.html`](site/index.html) from a clone.

## Why care

A lot of AI hardware is really a memory problem. Nvidia [licensed Groq's technology for $20 billion](https://spectrum.ieee.org/nvidia-groq-3) and now sells an inference chip built around 500 MB of on-chip SRAM. Moving weights out of memory costs energy on every token, and energy falls with the square of the voltage. SRAM is the part that breaks first when you lower it.

The usual fix is error correction on everything. But does a language model actually need every bit to be right? Flipping the lowest bit of a weight moves it by 1. Flipping the highest moves it by 128. Paying the same to protect both seems strange.

## Results

**Protecting half the bits did as well as protecting all of them.** Across four simulated chips, error correction on the top 4 bits of each weight kept the model working down to the same voltage as error correction on all 8, with half the extra memory. For the quiz alone, one or two bits got most of the way.

**One bit out of 8 billion can nearly double the model's error.** On one chip at the gentlest setting tested, 80,168 weights were damaged, and halving that set again and again traced almost the whole effect to a single flip. It turned one embedding value from -50 to 78, for a token named `<unused3707>` that the model should never say. Perplexity went from 31.6 to 59.4. The same kind of flip in 48 other places changed almost nothing, so which bits are dangerous is far from obvious. It may also explain why the broken model keeps printing `<unused1120>`, but that is a guess and still needs a test.

| Error correction covers | Extra memory | Quiz stays above 75% down to | Read energy | Perplexity stays within 25% down to | Read energy |
|---|---|---|---|---|---|
| Nothing | 0.0% | 0.74 V | +2% | above 0.81 V | at least +22% |
| 1 bit in 8 | 1.6% | 0.71 V | −6% | 0.73 V | same |
| 2 bits in 8 | 3.1% | 0.69 V | −9% | 0.73 V | same |
| 4 bits in 8 | 6.2% | 0.68 V | −9% | 0.69 V | −7% |
| Every bit | 12.5% | 0.69 V | reference | 0.70 V | reference |

Each limit is set by the worst of the four chips and interpolated between tested error rates. Read energy is relative to protecting every bit at its own lowest voltage. With four chips, treat differences of a few percent as a tie. Perplexity measures how surprised the model is by real text, so it notices damage the quiz misses.

Storing weights as sign and magnitude instead of two's complement is a known trick that costs no memory. It lowered the peak damage here but made the quiz fail earlier, so it is not a free replacement for error correction in this setup.

## How it works

```
SKY130 transistor models ─ ngspice Monte Carlo ─► bit error rate at each voltage
                                                          │
Gemma 3 1B ─ int8 weights ─► faulty SRAM ─► SECDED on the top k bits ─► perplexity, quiz, answers
                                                          ▲
                              SystemVerilog decoder, checked against the Python model
```

1. **The cell.** ngspice sweeps half of a six-transistor SRAM cell, with random threshold mismatch on every transistor, using SkyWater's open 130 nm models. A cell fails when its noise margin during a read goes below zero. ([`bitcell.py`](src/brownout/bitcell.py))
2. **The chip.** Each of the 8 billion simulated cells fails with that probability. A failed cell stays failed, and lowering the voltage only adds failures. One random seed is one chip. ([`faults.py`](src/brownout/faults.py))
3. **The model.** Every weight matrix, embeddings included, is stored as int8 and read back through those cells before the model runs. ([`lm.py`](src/brownout/lm.py))
4. **The fix.** A Hsiao (72,64) code covers only the top *k* bits of each weight, so one codeword stretches across 64/*k* weights. It repairs one error per codeword. When it sees two, it zeroes those weights, because a missing weight does less harm than a wildly wrong one.
5. **The hardware.** [`weight_guard.sv`](rtl/weight_guard.sv) is the read path in SystemVerilog. The decoder is checked on every single and double error, and the whole path must match the Python model exactly on 2,000 lines with up to four errors per codeword. Synthesized to SKY130 cells, protecting two bits takes 43% of the decoder logic needed for all eight, and protecting four takes 61%.

## Run it

The tests need no model or PDK:

```bash
pip install -e ".[dev]"
sudo apt-get install iverilog   # optional, for the hardware tests
pytest
```

To reproduce the results, get the [SKY130 device models](https://github.com/google/skywater-pdk-libs-sky130_fd_pr), the [standard cells](https://github.com/google/skywater-pdk-libs-sky130_fd_sc_hd), the [SciFact corpus](https://github.com/allenai/scifact) and Google's Gemma 3 1B checkpoint from `gs://gemma-data/checkpoints/gemma3-1b-it` (under the [Gemma terms](https://ai.google.dev/gemma/terms)). Then:

```bash
pip install -e ".[lm,convert]"
python scripts/01_bitcell.py --pdk path/to/sky130_fd_pr
python scripts/00_convert_gemma.py path/to/gemma3-1b-it data/gemma
python scripts/02_sweep.py --model data/gemma --tokenizer data/tokenizer_gemma3.model --scifact data/corpus.jsonl --chips 4
python scripts/03_synth.py --hd path/to/sky130_fd_sc_hd
python scripts/04_transcripts.py --model data/gemma --tokenizer data/tokenizer_gemma3.model
python scripts/05_site.py
```

It runs on a CPU with 16 GB of memory.

## What this does not show

- **No chip was measured.** The model runs are real. The voltages come from simulation.
- **130 nm is an old process.** It is the one with open models. Modern memory fails at other voltages, so the shape of the curve is more useful than the exact numbers.
- **Typical silicon only.** Real chips vary. The error rate that breaks the model arrives at 0.71 V on typical silicon, 0.70 V on fast and 0.76 V on slow. With slow NMOS and fast PMOS it arrives at 1.07 V, and with the opposite mix it stays away until below 0.5 V. Real parts tune the voltage chip by chip for this reason. The results above use the typical case at 25 °C.
- **Only read stability is modelled.** Slow reads, failed writes, aging and assist circuits are left out. Real designs meet some of these first.
- **Energy is a scaling estimate**, voltage squared times bits read. It leaves out the decoder, leakage and everything outside the array.
- **The quiz is a sanity check**: 60 easy questions, one small model, four simulated chips.

Tolerating bit errors in neural networks is a studied idea. [Stutz et al.](https://arxiv.org/abs/2006.13977) is a good place to start. This repository adds a path you can rerun with open tools, from transistor models all the way to what the language model says.

## License

MIT. Gemma, SKY130 and SciFact are not included here and keep their own terms.
