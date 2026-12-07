# Stateful weighted expression task

Send only the goal in `task.json` to the model. The scientific deliverable has
per-cell weighted expression scores, group means, and treated-minus-control
contrasts before and after a laboratory revision. The data are synthetic.

The harness injects `setup.R` before baseline computation and `revision.R` after
the model produces its baseline. The revision reorders both matrix axes and
metadata at constant dimensions, changes group labels from factor to character,
changes group membership, and replaces the coefficient table with a named
vector. The intentional error occurs after the assignments. In a future model
trial, inject the revision at the same boundary in both arms and identify it
in feedback as a laboratory event. Keep the injection code, expected values
and observation checkpoints out of the task prompt. Intermediate score objects,
alignment, method choice, and any reinspection are the model's work.

Generate the grading oracle with `Rscript --vanilla oracle.R .` from this directory.
The oracle uses long-form joins by feature and cell. The deterministic substitute
uses matrix multiplication with explicit name indexing. The offline integration
test verifies eviction of the old observation, current state after the error,
and independently scores the baseline archive and combined final artifact.

Score each phase's per-cell values and both group means separately from its
contrast and JSON shape. Equal dimensions or correct marginal totals alone
do not establish alignment. Diagnose stale state by comparing observed tool
feedback and subsequent code with the recorded injection. E.g. an unchanged
baseline vector after the revision requires checking whether the model reused
old objects, confused axes, or failed to inspect the updated input. Record the
injected error separately from model-authored errors. Report valid final
outputs, request count and recorded model token use. The scripted offline
test verifies the harness, not autonomous behavior or comparative performance.
