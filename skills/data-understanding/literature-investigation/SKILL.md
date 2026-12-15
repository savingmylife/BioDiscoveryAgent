---
name: literature-investigation
description: Use public literature as a frontier radar to prune well-trodden directions, sharpen counter-intuitive hypotheses, and import non-obvious mechanistic models during active exploration.
---

Search during active exploration only when external frontier knowledge can elevate originality: (1) prune or elevate well-trodden signals before investing deep budget, (2) pinpoint prevailing consensus to sharpen a counter-intuitive tension in the data, or (3) bridge non-obvious regulatory analogies across contexts when standard pathways fall short. Start with a decision, reuse relevant L notes, and stop when another search would leave the decision unchanged.


Use 2–4 core English biological terms per query. Broaden one term if sparse. Look for competing mechanistic models, unresolved controversies, and cross-context regulatory insights. Check primary work behind reviews and avoid counting overlapping cohorts twice. Send only public information.

Screen abstracts with `search_literature`. For a relevant paper with a PMCID, pass its `paper_id` to `read_literature` with `section="contents"`. Read relevant Results and Figures & Tables pages and follow `next_offset` as needed. Check design, biological unit, controls, effect direction, and uncertainty.

Extract non-obvious upstream TFs, downstream response programs, or competing mechanistic predictions. Translate a finding into a discriminating prediction and run a relevant R test on the current dataset (such as donor-aware TF activity, GSEA, or gene-set scoring), or pivot away from a redundant branch. Save the finding with `source_id`, locator, and basis, and put the concrete next R test or branch pivot/pruning decision in `impact`. Link L and E IDs in a separate comparison note after the test.

For novelty, compare the closest prior designs, settings, and endpoints. State the narrow difference, search coverage, date, and residual uncertainty. A search miss cannot establish priority. Verify citations against the retrieved pages and qualify any unresolved conflict.