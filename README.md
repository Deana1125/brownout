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

**One flipped bit can stop the model from finishing a sentence.** Take the undamaged model and flip only the top bit of one embedding value, from -4 to 124, for the token "и" (Russian for "and"):

> **What is the capital of France?** The и capital of и France и is и и и и и и и и и и и и и и и…

It still scores 83% on the quiz, where the answers are one or two words, but perplexity goes up 3.7 million times. [Yu et al.](https://arxiv.org/abs/2411.07191) found that removing a single weight can break a language model. This is the memory-fault version.

**Very few bits are that dangerous, and nearly all of them meet the same signal.** Of 2.4 billion bits checked in the embedding table, 7,832 can raise perplexity by 25% or more on their own. That is about one in 300,000. (The first one turned up by accident in the voltage sweep, where it nearly doubled perplexity.) 96% of them are in column 835 of 1,152. Gemma scores the next token by multiplying its hidden state with each row of this table, and a few columns of that state are [always very large](https://arxiv.org/abs/2402.17762). A top-bit flip that meets one of them adds a big number to one token's score almost everywhere. The map is predicted from a single run of the undamaged model, and 12 real flips, from the worst to the mildest, matched it to within 0.01%.

**That also explains `<unused1120>`.** On the chip above at 0.68 V, one flip in another loud column, 412, adds about 26 to that token's score. Repairing just that bit took the token from 282 of 944 generated tokens to none. The answers were still nonsense. The same flip in the undamaged model did nothing, because column 412 is about nine times quieter there, so it takes both the flip and the damage elsewhere.

**156 KB of error correction took one chip from 0% to 73%.** That is the chip above at 0.70 V, with the top bit protected in only 1% of its billion weights. Every column of every weight matrix is ranked by how much a flipped top bit there should hurt, using text that the test never sees, and only the worst ones get error correction on their top bit. Perplexity, as the geometric mean of four simulated chips (31.6 undamaged):

| Top bit protected in | 0.77 V | 0.74 V | 0.71 V | 0.69 V |
|---|---|---|---|---|
| No weights | 48 | 71 | 309 | 7,719 |
| 10% of weights, picked at random | not run | 69 | 241 | 5,619 |
| 0.1%, the worst columns | not run | 47 | 132 | 1,400 |
| **1%, the worst columns** | **33** | **41** | **98** | **1,412** |
| 10%, the worst columns | not run | 40 | 86 | 573 |
| Every weight | 32 | 34 | 46 | 126 |

At 0.77 V, 1% of the weights is enough to get nearly all of the benefit. It is not a replacement for covering every weight. At 0.71 V the quiz averages 73% with 1% covered and 85% with all of them, and at 0.69 V only full coverage still works, because by then the ordinary weights are failing in large numbers too. The ranking picked embedding columns 835 and 412 by itself, the two that caused trouble above.

| Error correction covers | Extra memory | Quiz stays above 75% down to | Read energy | Perplexity stays within 25% down to | Read energy |
|---|---|---|---|---|---|
| Nothing | 0.0% | 0.74 V | +2% | above 0.81 V | at least +22% |
| 1 bit in 8, for 1% of weights | 0.02% | 0.73 V | −1% | 0.76 V | +5% |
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
4. **The fix.** A Hsiao (72,64) code covers only the top *k* bits of each weight, so one codeword stretches across 64/*k* weights. It repairs one error per codeword. When it sees two, it zeroes those weights, because a missing weight does less harm than a wildly wrong one. Protection can also cover only chosen columns. ([`aim.py`](src/brownout/aim.py))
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
for part in map worst token; do
  python scripts/08_loud_channels.py --model data/gemma --tokenizer data/tokenizer_gemma3.model --scifact data/corpus.jsonl --part $part
done
python scripts/09_aim.py rank --model data/gemma --tokenizer data/tokenizer_gemma3.model --scifact data/corpus.jsonl
python scripts/09_aim.py sweep --model data/gemma --tokenizer data/tokenizer_gemma3.model --scifact data/corpus.jsonl \
  --plans random-0.1 best-0.001 best-0.01 best-0.1 --bers 3e-4 1e-3 2e-3
python scripts/09_aim.py sweep --model data/gemma --tokenizer data/tokenizer_gemma3.model --scifact data/corpus.jsonl \
  --plans best-0.01 --bers 1e-5 1e-4 3e-3
python scripts/04_transcripts.py --model data/gemma --tokenizer data/tokenizer_gemma3.model
python scripts/05_site.py
```

It runs on a CPU with 16 GB of memory. The voltage sweep used bfloat16. On CPUs without fast bfloat16 the model runs in float32, which gave the undamaged model the same quiz score and a perplexity of 31.60 instead of 31.65. The single-bit results and the "4 bits in 8" answers in the demo come from float32 runs.

## What this does not show

- **No chip was measured.** The model runs are real. The voltages come from simulation.
- **130 nm is an old process.** It is the one with open models. Modern memory fails at other voltages, so the shape of the curve is more useful than the exact numbers.
- **Typical silicon only.** Real chips vary. The error rate that breaks the model arrives at 0.71 V on typical silicon, 0.70 V on fast and 0.76 V on slow. With slow NMOS and fast PMOS it arrives at 1.07 V, and with the opposite mix it stays away until below 0.5 V. Real parts tune the voltage chip by chip for this reason. The results above use the typical case at 25 °C.
- **Only read stability is modelled.** Slow reads, failed writes, aging and assist circuits are left out. Real designs meet some of these first.
- **Energy is a scaling estimate**, voltage squared times bits read. It leaves out the decoder, leakage and everything outside the array.
- **The quiz is a sanity check**: 60 easy questions, one small model, four simulated chips.
- **The column ranking is an estimate.** Inside the layers it uses squared gradients, which are rough for a jump as big as a top-bit flip. A better ranking might need fewer columns. The random control is a single draw.
- **The bit map covers most of the embedding table, not the whole model.** Tokens that appear in the test text are left out, and so are the other weight matrices. Other text would give somewhat different counts.

Tolerating bit errors in neural networks is a studied idea. [Stutz et al.](https://arxiv.org/abs/2006.13977) is a good place to start. This repository adds a path you can rerun with open tools, from transistor models all the way to what the language model says.

## License

MIT. Gemma, SKY130 and SciFact are not included here and keep their own terms.
