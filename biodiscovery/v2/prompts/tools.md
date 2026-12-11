# Tools

## independent

Set true only if this action can run safely without any earlier action in this response.

## set_question

Create a new scientific question with operation=create and omit question_id. For any change to an
existing question, including resolving it, use operation=update and its original UUID or Q reference.

## execute_r

Execute a cell in the persistent R kernel. obj is a Seurat object; design contains the declared
field names and groups. Inspect authorized data as needed. Choose any suitable R plotting method.
Inline plots and supported new or modified files in the working directory are archived automatically.
List files explicitly if needed. Eligible PNGs can be included in model feedback.
Variables persist after ordinary errors.

## recovery

Relate this execution to a failed analysis by execution reference. Use diagnose to investigate, validate
to check a repair, or resume to rerun the analysis or produce its result with an alternative method.
Use environment intent for environment checks with diagnose or validate. Use an analysis intent for resume.
Only a resumed analysis with new recorded evidence can close recovery as successful.

## abandon_recovery

Close recovery for a failed analysis and record why it was abandoned.

## read_artifact

Read a CSV/TSV page, text/JSON excerpt or actual PNG from an earlier execution. Identify the file by
name, artifact ID or short artifact reference using the name field. Use the parent evidence UUID or reference.
Offset, limit and columns may be omitted to read the first bounded page.

## search_literature

Search a bibliographic database for public scientific terms. Defaults to Europe PMC. For another
page reuse the same database and query with the returned next_cursor, including after a filtered
page. Never include individual identifiers or research measurements in queries.

## load_skill

Read an indexed methodological guide and list its reference materials and standalone scripts.

## read_skill_resource

Read a text resource from a loaded skill, including scripts, references or SKILL.md, without
executing it. Offset counts characters.

## read_execution_output

Page through a recorded R execution by X reference. Offset counts characters and defaults to zero. Original notebook_json MIME
blocks are local-only.

## propose_finish

Finish with an interpretation and limitations, or request optional scientific review. Cite existing evidence
UUIDs or E references. A completed result requires evidence.

## interpretation

Model-authored scientific interpretation. You may organize the report narrative with Markdown
subheadings in any order and include hypotheses and follow-up where supported.

## request_review

Request a later Critic assessment. Defaults to finishing with an unreviewed interpretation.

## review

Assess all material claims in the pending proposal. For each, quote a short passage verbatim
from the proposal, cite verified E references or UUIDs used in the check, and give a reason for
`supported`, `uncertain`, or `unsupported`. A supported claim requires evidence. Any unresolved
or unsupported material claim requires reanalysis or narrower wording. Use an empty claims list
when returning a proposal before a claim assessment, or when accepting an insufficient-data
proposal with no evidence and no material claim.

## read_memory

By default list a small index of questions and scientific notes. Select kind=analysis, evidence,
environment, or documentation to locate those records. Filters combine. Use Q, N, X, or E references.
Set detail=true for bounded excerpts. Use read_notebook for code and read_execution_output for R output.
Offset counts matching records.

## write_research_notes

Record or revise research notes independently of a question update, analysis, or conclusion. Use
this when an important finding, counterevidence, or new hypothesis is worth retaining.

## analysis_intent

Optional intent. Use environment for local inventories and documentation for installed software help.
These two intents record the execution and output without registering scientific evidence.

## notes

Optional model-authored notes. Cite evidence already available before this action. To revise a note,
reuse its note_id and kind, provide the replacement text, question and evidence links, and give a
reason. Status defaults to active.

## inspect_design

Summarize observed cell and experimental unit counts, replication and batch overlap.

## compare_yield

Describe the difference in mean captured cell counts per observed unit in two groups. Report
replication and batch limitations separately; the difference is descriptive.

## read_r_documentation

Read installed R help for an explicit package and topic. Use when the installed
signature, arguments, object classes, statistical semantics or return value are
unclear. See the local help preview, including the installed version and lookup
status. Continue with read_execution_output and the returned offset. The help
may include Usage, Arguments, Value, Details and Examples when supplied by the
package. Examples are displayed as text. Find prior queries with read_memory
using kind=documentation.

## methodology_notes

Use kind=methodology for an optional method rationale linked to question_id and
its current question_version. Record the estimand, experimental unit, method,
rationale, and any assumptions or alternatives. Use observation_ids for
environment executions, evidence_ids for computational evidence and
documentation_ids for documentation executions. An assumption marked verified or contradicted requires its own
observation or computational support. Read the full note by record ID.

## methodology_skill_sources

Use skill_resources to cite loaded Skill texts.

## hypothesis_notes

A hypothesis note may contain a structured hypothesis with the current
question_version, observation_ids, and predictions. Keep each prediction_id
stable within the note across revisions. Assign each prediction's evidence
relations explicitly as supports, contradicts, or inconclusive. A revision
replaces the structured content; include only judgments you intend to reaffirm.
Competing hypotheses can be separate notes for the same question version.

## discovery_notes

A finding note may include an optional discovery record for the current
question_version. Cite key data results in evidence_ids and related notes in
hypothesis_ids. Use literature_ids for retrieved bibliographic evidence behind
a possible increment. A search that returned no results cannot establish
novelty. Record novelty as unknown when the comparison remains unresolved.
Evidence may be insufficient, and validation may be unavailable in the current
data. Record the most consequential uncertainty and what a proposed validation
could change. Read the full note by record ID.
