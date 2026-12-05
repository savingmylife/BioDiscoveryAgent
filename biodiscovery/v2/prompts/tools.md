# Tools

## independent

Set true only if this action can run safely without any earlier action in this response.

## set_question

Create a new scientific question with operation=create and omit question_id. For any change to an
existing question, including resolving it, use operation=update and its original UUID or Q reference.

## execute_r

Execute a cell in the persistent R kernel. obj is a Seurat object; design contains the declared
field names and groups. Inspect authorized data as needed. Choose any suitable R plotting method.
Inline plots are archived, and you can optionally list files saved in the working directory. The first
eligible PNG is attached; use read_artifact to view others. Variables persist even after ordinary
errors.

## read_artifact

Read a CSV/TSV page, text/JSON excerpt or actual PNG from an earlier execution. Identify the file by
name, artifact ID or short artifact reference using the name field. Use the parent evidence UUID or reference.
Offset, limit and columns may be omitted to read the first bounded page.

## search_literature

Search a bibliographic database for public scientific terms. Defaults to Europe PMC. For another
page reuse the same database and query with the returned next_cursor, including after a filtered
page. Never include individual identifiers or research measurements in queries.

## load_skill

Read an indexed methodological guide.

## read_skill_resource

Read a text resource from a loaded skill, including scripts, references or SKILL.md, without
executing it. Offset counts characters.

## read_execution_output

Page through a recorded R execution by ID. Offset counts characters and defaults to zero. Original notebook_json MIME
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

Assess the pending proposal against the goal, verified facts and design.

## read_memory

Search this run. Filters combine. A record ID selects its revisions, newest first. Without an ID,
search the latest version of each record. Offset counts matching records.

## write_research_notes

Record or revise research notes independently of a question update, analysis, or conclusion. Use
this when an important finding, counterevidence, or new hypothesis is worth retaining.

## analysis_intent

Optional analysis intent. A question ID is optional for either intent.

## notes

Optional model-authored notes. Cite evidence already available before this action. To revise a note,
reuse its note_id and kind, provide the replacement text, question and evidence links, and give a
reason. Status defaults to active.

## inspect_design

Summarize observed cell and experimental unit counts, replication and batch overlap.

## compare_yield

Describe the difference in mean captured cell counts per observed unit in two groups. Report
replication and batch limitations separately; the difference is descriptive.
