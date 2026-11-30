# QisDebug on the LintQ programs

[LintQ](https://github.com/sola-st/LintQ) (Paltenghi and Pradel, FSE 2024)
is a static checker for Qiskit. Its authors collected 7,568 Qiskit
programs from GitHub, ran LintQ on them and labelled 345 of its warnings by
hand. This folder runs QisDebug on the same programs, so the two tools can
be compared on code neither was written for, and so QisDebug's findings on
real code can be labelled the same way.

The results and what they led to are in
[docs/evaluation.md](../../docs/evaluation.md#lintq-programs). In short:
653 programs ran a circuit with at least one check run, and QisDebug
reported 33 findings on them, of which 11 point at a real bug, 13 are true
but harmless and 9 are wrong.

## What is here

| File | What it is |
| --- | --- |
| `run.py` | Chooses the programs, runs each one under QisDebug in a sandbox, and summarises the results |
| `compat/sitecustomize.py` | Maps the Qiskit 0.x names the programs use onto Qiskit 2 and Qiskit Aer |
| `programs.json` | The programs chosen: file name in the dataset, GitHub URL and SHA-256 |
| `results.jsonl` | What QisDebug reported on each program in the run the docs describe |
| `labels.json` | A hand label for every finding in `results.jsonl` |

The programs themselves are not copied here. Each one belongs to its own
GitHub repository under its own licence; `programs.json` names them so the
same set can be fetched again. The LintQ dataset is on
[figshare](https://figshare.com/articles/dataset/LintQ_Dataset/22350592)
(`artifact_lintq_dataset.tar`, 2.5 GB); LintQ itself is MIT-licensed.

## Re-running it

The sandbox uses macOS `sandbox-exec`, so this runs on macOS only. From the
repository root, with QisDebug and Qiskit Aer installed:

```bash
tar -xf artifact_lintq_dataset.tar          # gives .../exp_v08
python bench/lintq/run.py select PATH/TO/exp_v08    # rewrites programs.json
python bench/lintq/run.py run PATH/TO/exp_v08 OUT --workers 5
python bench/lintq/run.py summary OUT
```

`run` appends to `OUT/results.jsonl` and skips programs already in it, so
it can be stopped and started again. A full run takes about 45 minutes on
five workers. `summary` prints how the programs ended, the findings by
rule, and, when `labels.json` is present, the hand labels by rule and any
finding that has no label.

## How the programs are chosen

`select` keeps a program when it:

- parses as Python 3,
- calls `execute(` or `.run(`, so it runs a circuit,
- names no IBM account or service (`IBMQ`, `QiskitRuntimeService`,
  `enable_account`, ...), since nothing may contact hardware, and
- is not a test file (`unittest`, `def test_`).

That leaves 2,730 of the 7,568 programs.

## How each program runs

Each program runs as `qisdebug run --json PROGRAM` in a fresh scratch
folder, under a `sandbox-exec` profile that denies network access and
allows writes only inside that folder. `HOME` and `TMPDIR` point at the
folder too, and the program is killed after 60 seconds. These are other
people's scripts, downloaded, so they get no more access than that.

Most programs were written for Qiskit 0.x. `compat/` is put on
`PYTHONPATH`, so Python imports `sitecustomize.py` at start-up, and it
adds back the removed names the programs use most: `execute`, `Aer`,
`BasicAer`, `assemble`, `qiskit.tools`, and the old gate methods (`cnot`,
`u1`, `u3`, `cu1`, ...). Each is a thin call into Qiskit 2 that leaves the
program's circuits as they are. `execute` transpiles for the backend and
runs with a fixed seed, passing on a noise model if one is given.
`QISDEBUG_EXCLUDE` covers `compat/`, so a gate added through an old method
name is attributed to the program's own line.

Many programs still fail: they import packages that no longer exist (Qiskit
Aqua, `qiskit.providers.ibmq`), read files that are not in the dataset, or
wait for input. A program counts as checked when it ran at least one
circuit and at least one check ran on it, even if it raised later; the
checks then see what ran before the error.

## Labels

Each finding in `labels.json` has one of three labels:

- **bug**: the program does something its author would want to know about;
  the result is wrong or misleading, or the code does not do what its
  comments and output say.
- **harmless**: the finding's statement is true, but nothing the program
  prints or plots is affected (a gate after the last measurement that
  only tidies up, say).
- **wrong**: the finding's statement is false, or it reports something the
  program clearly means to do.

Each label has a one-line reason. They were assigned by reading the
program around the finding.
