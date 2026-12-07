# Object-inspection capability comparison

Four independent tasks use the same small synthetic Seurat RDS. The model goal
asks for a concrete computation and an archived JSON answer without specifying
which inspection method to use. The expected values in `tasks.json` are kept
outside the run's model inputs.

Create the shared RDS in a fresh local directory using the R environment
associated with the selected IRkernel.

```bash
Rscript --vanilla benchmarks/v2/object_inspection/make_fixture.R /tmp/object-inspection.rds
```

For each task, use only its `goal` as the research goal. The same absolute input
path, model configuration, kernel, task order, budget, output limits and CLI
options apply in both conditions. Compare the C1.2 working tree to a separate
checkout at `7784066`, with a fresh run directory for every trial. The C1.2
version makes the helpers available in R. Each trial starts a new kernel.
Keep task goals, golden answers and score output in separate files.

After an authorized model run, score its archived answer and usage with the
script from the C1.2 checkout.

```bash
python benchmarks/v2/object_inspection/score.py vector_index /path/to/run
```

Average `first_correct` and `final_correct` across the same tasks and trials.
They require both correct values and schema. The `first`, `final`, and
`submissions` entries separate numeric and format checks. Only registered
answer artifacts are submissions. Reading an existing answer or rewriting
identical bytes does not generate another submission. The scorer checks
the artifact hash and reports code errors, helper cells and token fields.

The [stateful trial](stateful/README.md) uses separate fixture, task and oracle files.

## Engineering measurements

The on-demand helpers produce one JSON line per observation. With synthetic
10,000-entry vectors and 200 warmed local R calls, the structure and key
summaries measured 442 and 445 bytes. Mean elapsed time was 1.31 and 2.18 ms
per call, including text serialization and capture. These measurements
exclude IRkernel transport and model processing. Each summary is limited to
6,144 bytes, and exact identifier statistics are capped at 1,000,000 entries
per vector. Cell-level capture limits still apply when requesting multiple
summaries in one execution.

Key match fractions use all entries on the relevant side as the denominator.
Set equality compares distinct nonmissing values. Order equality also
requires complete keys. A one-to-one alignment can be possible even when the
input order differs. The helpers report these facts without returning key
values or changing their order.
