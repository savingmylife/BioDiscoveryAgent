---
name: literature-investigation
description: Decide when external evidence changes a hypothesis, compare competing explanations and audit novelty with public literature databases.
---

Search during exploration when a key state, contradictory finding, or technical confounder could change the next analysis. Start with a decision and reuse relevant L notes. Stop when another search would leave the decision unchanged.

Use 2–4 core English biological terms per query. Broaden one term if sparse. Look for null results, alternative mechanisms, and measurement artifacts. Check primary work behind reviews and avoid counting overlapping cohorts twice. Send only public information.

Screen abstracts with `search_literature`. For a relevant paper with a PMCID, pass its `paper_id` to `read_literature` with `section="contents"`. Read relevant Results and Figures & Tables pages and follow `next_offset` as needed. Check design, biological unit, controls, effect direction, and uncertainty.

Extract reported upstream TFs, downstream target sets, or technical confounder diagnostics. Translate a finding into a discriminating prediction and run a relevant R test on the current dataset, such as donor-aware TF activity, enrichment, gene-set scoring, or a contamination diagnostic. Save the finding with `source_id`, locator and basis, and put the concrete next R action in `impact`. Link L and E IDs in a separate comparison note after the test.

For novelty compare the closest prior designs, settings and endpoints. State the narrow difference, search coverage, date and residual uncertainty. A search miss cannot establish priority. Verify citations against the retrieved pages and qualify any unresolved conflict.
