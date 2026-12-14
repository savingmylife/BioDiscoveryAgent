---
name: literature-investigation
description: Decide when external evidence changes a hypothesis, compare competing explanations and audit novelty with public literature databases.
---

Start with a decision. Which plausible answer would change the next analysis or the wording of a claim? Reuse relevant L notes first. Stop when another search would leave the decision unchanged.

Combine public names for the phenomenon, population and measurement. Group synonyms with OR and intersect concepts with AND. Broaden one constraint if sparse. Look for null results, alternative mechanisms and measurement artifacts. Check primary work behind reviews and avoid counting overlapping cohorts twice. Never transmit private data.

Use search_literature for screening. Pass a returned paper_id to read_literature with section=contents for an open article. Select a returned section number and continue with next_offset if needed. Check design, biological unit, controls, effect direction, uncertainty and generalizability. An abstract may omit exclusions or subgroup definitions. Do not attribute unread results or assume an inaccessible study was negative.

Save a decision-relevant finding, method, contradiction or gap with write_research_notes. Give one returned source_id per extraction, kind, text with a precise locator, basis (reported or inference) and impact describing the changed decision or discriminating prediction. Separate a reported result from extrapolation. After receiving L IDs, use evidence_ids to link L and E in a comparison note.

For novelty compare the closest prior designs, settings and endpoints. State the narrow difference, search coverage, date and residual uncertainty. A search miss cannot establish priority. Verify citations against the retrieved pages and qualify any unresolved conflict.
