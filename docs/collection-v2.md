# PhotoSpruce · baseline and revised selector

**23 December 2026 · 42 photos · 84 successful new processing decisions**

Four saved images changed. The remaining 38 matched the baseline byte-for-byte.
Five photos now need review, down from 28. Both revised modes selected the
same methods and produced identical files.

| Outcome | Baseline | Revised |
| --- | ---: | ---: |
| Edited | 18 | 21 |
| Original copied | 24 | 21 |
| Flagged for review | 28 (66.7%) | 5 (11.9%) |
| Examples flagged | 21 of 30 | 3 of 30 |
| Scans flagged | 7 of 12 | 2 of 12 |
| Candidate trials | 129 | 134 |
| Trials skipped by grouping | 0 | 0 |

## What changed

- **Colour.** The new selector measured tints across three luminance bands. It chose balance on one magenta example and two green scans. A fourth image received both blue correction and a shadow lift. The noisy example kept its SCUNet treatment. Warm and strongly saturated scenes can still be ambiguous.
- **Grouping.** Two similarly tinted scans with different crop dimensions now matched visually. The group never reached three independent wins, so neither photo skipped any trials. In a separate controlled 24-frame shoot, grouped processing used 33 trials versus 71 independently. All 24 outputs matched.
- **Review.** Twenty-three flags cleared and no new flags appeared. Four remaining cases had visibly different, closely ranked alternatives. In the fifth, the full-size edit was too weak and the original was retained. There are no human preference labels, so fewer prompts alone cannot establish better judgement.

## Measured cost

| Run | Wall seconds | CPU seconds | Peak sampled RSS (MiB) |
| --- | ---: | ---: | ---: |
| Baseline grouped | 15.671 | 15.24 | 1,410.0 |
| Revised grouped | 15.070 | 15.89 | 1,420.2 |
| Baseline independent | 15.474 | 15.50 | 1,440.9 |
| Revised independent | 14.660 | 15.56 | 1,430.9 |

The single runs show similar costs. CPU time rose slightly and the additional balance tests increased candidate count. There is no evidence of a grouping speedup on this mixed collection.

## Method and limits

We checked SHA-256 hashes of all 30 examples and 12 scans against the original
manifest, preserving processing order and baseline destinations. Each new mode
used a fresh directory on the same 12-core Mac with 16 GiB of shared memory
and Apple Metal. All outputs decoded at the oriented source dimensions and
retained the input ICC profile where present. The same sample informed tuning
and evaluation. These findings need confirmation on unseen photographs.

[Original validation](collection-validation.md) · [Validation index](README.md)
