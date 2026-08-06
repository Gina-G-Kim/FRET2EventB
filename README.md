# FRET2EventB

Translate FRETish requirements into a Rodin Event-B model and check that model
with Rodin and ProB, headless, in one command.

The input is a [FRET](https://github.com/NASA-SW-VnV/fret) JSON export produced
by the CC2FRET pipeline, which converts Korean Common Criteria (CC) security
requirement documents into FRETish. This project takes that export the rest of
the way: FRETish -> Event-B -> machine-checked verdicts, with a traceability
trail from every Common Criteria element to the proof obligations that discharge
it.

```
 data/input/*.json                      your FRET JSON export (see data/input/README.md)
              |
              |  stage 1: fret2eventb translate       [image: fret2eventb, built here]
              v
 out/eventb/CC2FRET_EventB/             Rodin project (.bum / .buc / .project)
 out/eventb/CC2FRET_EventB.zip          the archive the verification image consumes
 out/reports/                           traceability matrix + translation report
              |
              |  stage 2: rodin-headless    [image: fret2eventb-rodin, built here from
              v                              Rodin + ProB's own upstream releases]
 out/logs/                              raw Rodin / ProB logs
 out/reports/verification_report.md     static check, proof obligations, ProB verdicts
```

Both images are built by this project, not pulled from a third-party registry:
`docker/Dockerfile` is pure Python with no dependencies; `docker/rodin/Dockerfile`
installs Rodin and ProB directly from their own upstream release channels,
pinned to fixed versions. See "The verification image" below.

`run.sh` runs Rodin headlessly - there is nothing to look at. To actually open
the result in a real Rodin window (macOS or Ubuntu), see `./rodin-gui.sh` under
"Opening the result in the Rodin IDE" below.

## Quick start

```sh
cp your-fret-export.json data/input/
./run.sh all
```

That builds both images, translates your FRET export, runs Rodin's static
checker and auto-prover plus ProB's constraint-based checks, and writes the
reports. `./run.sh` with no command prints the usage and does nothing. See
`data/input/README.md` for the expected file.

### Prerequisites

- Docker, with the daemon running, and network access for the first run. The
  verification image is `linux/amd64` only; on other architectures Docker
  Desktop runs it under emulation.
- `python3` (3.9 or newer) only if you want to run stage 1 natively with
  `--native`. The translator has no third-party dependencies.

The first run builds `fret2eventb-rodin:local` from `docker/rodin/Dockerfile`,
which downloads Rodin (~600 MB) from its official SourceForge release and ProB
from its official release host, then installs the ProB/SMT/Atelier B Rodin
plugins - this takes 10-20 minutes depending on the network. Docker's layer
cache makes every build after that near-instant as long as the Dockerfile and
the vendored install scripts are unchanged, so `run.sh` builds unconditionally
on every invocation rather than trying to detect staleness itself; pass
`--no-build` to skip the check outright once you know the image is current.

On Docker Desktop the output directory must be under a path the daemon is
allowed to share, which is why generated files stay inside the project tree.

## The verification image

Rodin is an Eclipse RCP application with no distributable that just drops into
a Dockerfile: installing it means fetching the official release archive and
wiring the ProB, SMT and Atelier B Rodin plugins into it through Eclipse's own
plugin installer. `docker/rodin/Dockerfile` does exactly that, itself, using
scripts vendored (MIT license) from
[`eventb-rossi/rodin-headless`](https://github.com/eventb-rossi/rodin-headless) -
that project's installer already implements and tests this, so vendoring the
tested logic and pinning it is preferable to a second, unproven reimplementation
here. `docker/rodin/vendor/PROVENANCE.md` records the exact upstream commit,
per-file checksums and the reasoning; `docker/rodin/vendor/LICENSE.rodin-headless`
is that project's unmodified license text.

What changes from the upstream project's own image:

- **Pinned versions, not a rolling tag.** `docker/rodin/Dockerfile` fixes
  `RODIN_VERSION=3.10`, `RODIN_TARBALL=rodin-3.10.0.202607010932-881664d81-linux.gtk.x86_64.tar.gz`
  and `PROB_VERSION=1.15.1` - the exact combination this project's test suite
  was verified against. A build a year from now installs the same Rodin this
  project shipped with, not whatever the upstream "latest" has drifted to by
  then.
- **Built here, not pulled from a registry.** The image that produces proof
  obligations for a Common Criteria verification pipeline should be something
  this project builds and can audit end to end, not a third party's prebuilt
  tag trusted sight unseen on every run.

Both sources still come from upstream: Rodin from its own
[SourceForge release channel](https://www.event-b.org/) and ProB from its own
release host, exactly as the vendored installer fetches them - nothing here
redistributes Rodin or ProB itself, only the small installer scripts that fetch
and wire them together.

To use the upstream prebuilt image instead of building locally (faster, but
back to trusting a rolling tag):

```sh
RODIN_IMAGE=ghcr.io/eventb-rossi/rodin-headless:latest ./run.sh all
```

To move to a newer Rodin or ProB release, see the "Upgrading" section of
`docker/rodin/vendor/PROVENANCE.md`.

## Repository layout

```
FRET2EventB/
├── run.sh                          Verification pipeline driver (headless, no window)
├── rodin-gui.sh                    Opens a real Rodin window natively (macOS / Ubuntu)
├── docker/
│   ├── Dockerfile                  Stage 1 image: the translator
│   └── rodin/
│       ├── Dockerfile              Stage 2 image: Rodin + ProB, installed and pinned here
│       └── vendor/                 Vendored installer scripts (MIT, eventb-rossi/rodin-headless)
│           └── PROVENANCE.md       Exact upstream commit, checksums, upgrade instructions
├── data/input/                     Put your FRET JSON export here (gitignored)
├── src/fret2eventb/
│   ├── cli.py                      Subcommands: translate, verify-report
│   ├── fretish/
│   │   ├── ast.py                  FRETish abstract syntax
│   │   └── parser.py               Tokeniser and recursive-descent parser
│   ├── eventb/
│   │   ├── model.py                Event-B model: contexts, machines, events
│   │   ├── formula.py              FRETish expression -> Event-B / ProB syntax
│   │   ├── translator.py           The encoding (see "Translation" below)
│   │   └── rodin_writer.py         Event-B model -> Rodin .bum/.buc/.project/.zip
│   ├── analysis/
│   │   ├── satcheck.py             Propositional consistency pre-check
│   │   └── rodin_log.py            rodin-headless log -> structured verdicts
│   └── report/
│       ├── traceability.py         Requirement-to-Event-B matrices (CSV, LTL)
│       └── summary.py              Markdown reports
├── tests/                          Unit tests (standard library only)
└── out/                            Generated; safe to delete
```

## Input format

A FRET JSON export:

```json
{
  "requirements": [
    {
      "reqid": "EX_A.1.1",
      "parent_reqid": "",
      "project": "example",
      "rationale": "the original source sentence this requirement was translated from",
      "fulltext": "when Input_detected TSF shall immediately satisfy Alarm_raised",
      "status": ""
    }
  ],
  "variables": []
}
```

`fulltext` is the FRETish sentence and is what gets translated. `rationale`
carries the original source sentence (in CC2FRET's case, the Korean Common
Criteria wording); it is preserved verbatim as an Event-B comment on the
generated invariant and as a column in the traceability matrix, so a reviewer
reading the formal model can see the original text next to the formula
derived from it.

`variables` is left empty by FRET, which repopulates it from the requirement
text on import. Event-B needs the vocabulary declared explicitly, so the
translator recovers it from the parsed requirements and publishes it in
`signal_inventory.csv` for review.

### Supported FRETish fragment

```
requirement := [scope] [condition] COMPONENT "shall" timing "satisfy" response
scope       := "In" MODE "mode"
condition   := ("upon" | "when" | "whenever" | "if" | "where") expression
timing      := "immediately" | "eventually" | "always" | "never"
response    := expression

expression  := IDENT | "!" expression | "(" expression ")"
             | expression ("&" | "|" | "->" | "<->") expression
```

Precedence, tightest first: `!`, `&`, `|`, `->` (right associative), `<->`.

The parser is strict on purpose. A requirement that does not match this shape
aborts the run naming the offending `reqid`, rather than being approximated:
an Event-B model that silently means something other than the requirement is
worse than no model.

## Translation

Every FRETish signal becomes a `BOOL` machine variable and every FRETish mode a
constant of the carrier set `MODE`. A single `step` event represents one
observation point: its parameters carry the next value of every signal, its
guards restrict those values to what the requirements permit, and its actions
commit them.

Each requirement therefore appears twice, which is deliberate:

- as a machine **invariant**, so Rodin generates a proof obligation per
  requirement per event and the requirement becomes a checkable property of the
  model rather than a comment;
- as a **guard** on `step`, so the model only admits behaviour the requirements
  allow. Without the guards an unconstrained environment would violate every
  invariant and the proof obligations would carry no information.

### Per-timing encoding

`S` is the mode scope, `T` the condition, `R` the response.

| timing | condition | Event-B encoding |
|---|---|---|
| `immediately` | yes | invariant `S ∧ T ⇒ R` |
| `immediately`, `always` | no | invariant `S ⇒ R` |
| `never` | no | invariant `S ⇒ ¬R` |
| `always` | yes | latch `L`; invariant `S ∧ L ⇒ R` |
| `never` | yes | latch `L`; invariant `S ∧ L ⇒ ¬R` |
| `eventually` | any | obligation flag `P`; exported as an LTL property |

A **latch** records that a condition has fired and stays set until the scope is
left, which is what "always, from the trigger onwards" means. Compare the two
readings of `when C ... always R`: the direct implication `C ⇒ R` would only
constrain the instants where `C` holds, which is not what the requirement says.

**Liveness** is not a state predicate, so `eventually` gets no invariant. It is
emitted as a ProB LTL formula in `reports/liveness_properties.ltl`, and an
obligation flag `pend_*` makes the outstanding response visible in the state
space. See "Limitations" for what this does and does not buy you.

### Worked examples

Synthetic (not from any real input), one per encoding case, each verified
against the translator directly:

```
EX_A.1.1   TSF shall always satisfy Sensor_ready
           -> Sensor_ready = TRUE

EX_B.1.1   In active mode TSF shall never satisfy Actuator_fault
           -> (mode = active ⇒ ¬(Actuator_fault = TRUE))

EX_C.1.1   when Input_detected TSF shall immediately satisfy Alarm_raised
           -> (Input_detected = TRUE ⇒ Alarm_raised = TRUE)

EX_D.1.1   when Fault_detected TSF shall always satisfy
                (!Output_enabled & !Actuator_engaged)
           -> (latch_EX_D_1_1 = TRUE
               ⇒ (¬(Output_enabled = TRUE) ∧ ¬(Actuator_engaged = TRUE)))
              with latch_EX_D_1_1 ≔ bool(latch_EX_D_1_1 = TRUE ∨ p_Fault_detected = TRUE)

EX_E.1.1   upon (Request_received & Access_granted)
                TSF shall eventually satisfy Response_sent
           -> G({Request_received = TRUE & Access_granted = TRUE}
                => F({Response_sent = TRUE}))
```

### Condition semantics: `holding` vs `edge`

FRET reads a condition as a trigger, and whether "trigger" means *the condition
holds* or *the condition has just become true* changes what the model asserts.
Both readings are implemented, selected with `--trigger-semantics`:

- `holding` (default): the requirement applies at every point where the
  condition holds.
- `edge`: the requirement applies only where the condition holds and did not
  hold at the previous point. This adds one `pre_<signal>` variable per signal
  used in a condition, so that invariants can still see the previous value.

`holding` is the stronger reading: it constrains a superset of the points that
`edge` constrains, so a model that checks under `holding` also checks under
`edge`. It is the default for that reason, and because the Common Criteria
sentences behind these requirements read as standing obligations ("when a
violation is detected, the TSF shall ...") rather than as edge-triggered ones.
Running both and comparing is a cheap way to see whether a verdict depends on
that choice.

`edge` adds one `pre_<signal>` variable per conditioned signal, which grows the
machine and has been observed to make ProB's constraint-based deadlock check
crash `probcli` on larger requirement sets, ending the `validate` mode with a
tool error rather than a verdict (the pipeline reports that as a failure,
never as a pass; see "How to read the verdicts" below). If you need `edge`
verified and hit this, run `--rodin-modes "autoprove prove"`, which skips the
deadlock check.

### Initialisation and the consistency question

"Can all these requirements hold at once?" is answered twice, on purpose.

First, a propositional consistency pre-check (`analysis/satcheck.py`) runs
in-process before Rodin is involved: a DPLL-style backtracking search over
three-valued evaluation of the requirement predicates. It runs per mode, since a
requirement scoped to one mode says nothing about states in another and folding
every mode into one query would report a contradiction the model does not have.

Then, by default (`--initialisation witness`), the witness state it found
becomes the initial state of the machine. Rodin re-proves it, one requirement at
a time, through the `INITIALISATION/req_*/INV` obligations. The result is a
constructive satisfiability proof that is machine-checked and attributed per
requirement, and every proof obligation discharges.

The alternative (`--initialisation nondeterministic`) writes the initial state
as `v :∣ P(v')` over the conjunction of the safety predicates. That is the more
general statement, any conforming state may be the initial one, and Rodin's
feasibility obligation for it *is* the satisfiability question. It is also an
existential over every signal at once, which the default auto-tactic is not
expected to discharge (observed to leave that one obligation open on a real
requirement set, everything else still discharging normally). Both are
supported; the default trades generality for a fully discharged model.

### Naming and traceability

| Requirement id | Event-B label | Proof obligation |
|---|---|---|
| `EX_D.2.1[a]` | `req_EX_D_2_1_a` | `step/req_EX_D_2_1_a/INV` |
| `EX_C.1(3).2` | `req_EX_C_1_3_2` | `INITIALISATION/req_EX_C_1_3_2/INV` |

`reports/requirements_trace.csv` is the join table: requirement id, Event-B
label, scope, condition, timing, encoding, the generated invariant, the LTL
property where applicable, the FRETish sentence and the original source text
(`rationale`).

## Verification

`rodin-headless` is driven in one or more modes; every mode re-runs the static
check first.

| mode | what it does | what a failure means |
|---|---|---|
| `build` | Static check, then generate proof obligations | The generated Event-B is not well formed or not well typed. That is a translator bug, not a requirements finding. |
| `autoprove` | `build`, then discharge obligations with SMT and Atelier B tactics | An undischarged obligation means the model does not provably preserve that requirement, or the tactic was not strong enough. |
| `validate` | `build`, then ProB constraint-based invariant, deadlock and assertion checks | A violation is a genuine requirements finding: `step` can move to a state that breaks a requirement, or the requirements admit a state with no legal successor. |
| `check` | `build`, then bounded ProB state-space search (1000 states) | A reachable violation, with a counterexample trace in the log. |
| `prove` | `build`, then ProB constraint-based invariant checking only | As `validate`, minus deadlock and assertions. |

Default: `--rodin-modes "autoprove validate"`.

### How to read the verdicts

- **Static check `OK`** means the translation produced well-formed, well-typed
  Event-B. It says nothing about the requirements themselves.
- **`n/n` obligations discharged** means Rodin proved that `INITIALISATION`
  establishes and `step` preserves every requirement invariant. Because the
  guards mirror the invariants by construction, most of these are structural;
  their value is that a mistake in the guard-to-invariant correspondence would
  show up here as an undischarged obligation.
- **ProB `NO_VIOLATION_FOUND` (constraint-based)** is the load-bearing result.
  It is symbolic, not bounded by state-space size: it asks whether any state
  satisfying the invariants has a `step` successor that breaks one.
- **`INTERRUPTED`, `TIMEOUT`, `UNKNOWN`** mean the search ran out of budget
  without deciding. The reports label these "inconclusive" and never count them
  as a pass.
- **Bounded model checking** explores at most 1000 states. Finding no violation
  there is evidence, not proof.

A mode is reported as `PASSED` only when the static check succeeded, no tool
crashed, no ProB check found a violation, no proof obligation was left
undischarged and `rodin-headless` exited zero. Every reason a mode failed is
listed by name in `verification_report.md`. In particular, a tool that crashed
part way through counts as a failure even when the checks it did finish were
clean: a run that stopped asking questions has not answered them.

## Output artefacts

```
out/
├── eventb/
│   ├── CC2FRET_EventB/             Open this directory as a project in the Rodin IDE
│   │   ├── .project
│   │   ├── ctx_modes.buc           MODE carrier set and its constants
│   │   └── mch_requirements.bum    Variables, invariants, INITIALISATION, step
│   └── CC2FRET_EventB.zip          Same project, plus the .bcm/.bpo/.bps Rodin produced
├── logs/
│   └── rodin-<mode>.log            Full rodin-headless output, kept verbatim
└── reports/
    ├── translation_report.md       What was translated, and the consistency verdict
    ├── verification_report.md      Static check, proof obligations, ProB verdicts
    ├── requirements_trace.csv      Common Criteria element -> Event-B -> proof obligation
    ├── signal_inventory.csv        Signal vocabulary and which requirements use each signal
    ├── consistency_witness.csv     A conforming state per mode
    └── liveness_properties.ltl     The liveness requirements as ProB LTL formulas
```

The repackaged `.zip` contains everything Rodin produced (`.bcm`, `.bcc`,
`.bpo`, `.bpr`, `.bps`), so proof status can be inspected without re-running the
build. To work with the model interactively, import the archive into the Rodin
IDE.

## Command reference

```sh
./run.sh all                          # translate + verify + report
./run.sh translate                    # stage 1 only
./run.sh verify                       # stage 2 only, against an existing project
./run.sh report                       # rebuild the report from existing logs
./run.sh clean                        # remove generated output
./run.sh help
```

| Option | Default | Meaning |
|---|---|---|
| `--input PATH` | the single `.json` in `data/input/` | FRET JSON export |
| `--outdir PATH` | `out` | Output directory |
| `--project-name NAME` | `CC2FRET_EventB` | Rodin project name |
| `--trigger-semantics S` | `holding` | `holding` or `edge` |
| `--initialisation S` | `witness` | `witness` or `nondeterministic` |
| `--initial-mode MODE` | `operational` if present | Mode the machine starts in |
| `--rodin-modes "A B"` | `"autoprove validate"` | Rodin stages to run |
| `--native` | off | Run stage 1 with the host `python3` |
| `--no-build` | off | Do not (re)build the translator or Rodin+ProB images |

| Environment variable | Default | Meaning |
|---|---|---|
| `RODIN_IMAGE` | `fret2eventb-rodin:local` | Verification image. Point it at `ghcr.io/eventb-rossi/rodin-headless:latest` to use the upstream prebuilt image and skip the local Rodin/ProB build. |
| `RODIN_PLATFORM` | `linux/amd64` | Platform for both the Rodin build and run |
| `TRANSLATOR_IMAGE` | `fret2eventb:latest` | Stage 1 image name |

The translator can also be called directly:

```sh
PYTHONPATH=src python3 -m fret2eventb translate \
    --input data/input/your-export.json --outdir out
PYTHONPATH=src python3 -m fret2eventb verify-report \
    --outdir out --log validate=out/logs/rodin-validate.log
```

Exit codes: `0` success, `1` a check failed, `2` bad input or environment.

`rodin-gui.sh` (separate from `run.sh`; see "Opening the result in the Rodin
IDE" below for the full explanation - macOS and Ubuntu only; Windows has no
native tier here):

```sh
./rodin-gui.sh                                        # install (once) + open
./rodin-gui.sh --project out/eventb/CC2FRET_EventB.zip # open something else
```

| Option | Default | Meaning |
|---|---|---|
| `--project PATH` | last `run.sh` output | Directory or `.zip` to open |
| `--workspace PATH` | under `.rodin-gui/` | Eclipse workspace directory |
| `--no-prob` | off | Skip installing the ProB plug-in (faster first install) |
| `--reinstall` | off | Reinstall even if already present |

## Opening the result in the Rodin IDE

`run.sh` runs the real Rodin, headlessly: a throwaway OSGi application drives
the same Java API the IDE itself uses for building, proving and ProB, so
nothing here reimplements it - there just is no window. `out/logs/` has the
raw output.

To actually *look* at the result - browse the model, re-run the prover by
hand, animate it with ProB - a real window is what you want, and that is what
`rodin-gui.sh` is for:

```sh
./rodin-gui.sh
```

**macOS / Ubuntu**: this installs Rodin's own native build for your machine
once (cached after; same pins as the Docker image - see `--reinstall` /
`--no-prob` below), then launches it directly as a normal window. It needs a
real local graphical session: a logged-in desktop on macOS, an X11 display on
Linux. Run it from a normal Terminal on the machine you actually want the
window to appear on - not over a plain SSH session, which has nowhere local to
render into.

**Windows**: there is no native tier for it here. Install Rodin's own build
directly from its
[SourceForge release page](https://sourceforge.net/projects/rodin-b-sharp/files/Core_Rodin_Platform/)
(the `win32.win32.x86_64` archive), then open `out/eventb/CC2FRET_EventB.zip`
in it yourself: `File > Import > General > Existing Projects into Workspace >
Select archive file`.

Either way, what you get depends on which artefact you open:

| Opened | Contents | What Rodin shows |
|---|---|---|
| `out/eventb/CC2FRET_EventB.zip` | Sources plus `.bcm`, `.bcc`, `.bpo`, `.bpr`, `.bps` | Proof obligations already discharged; no rebuild needed |
| `out/eventb/CC2FRET_EventB/` | Sources only (`.project`, `.buc`, `.bum`) | Rodin rebuilds and re-proves from source; same result, after a short build |

`rodin-gui.sh` opens the zip by default (falling back to the directory), and
prints the exact workspace path to import - Eclipse's own `-import`
command-line flag is accepted but (verified 2026-08) has no effect on Rodin's
product, so import once via `File > Import > General > Existing Projects into
Workspace`; it stays registered in that workspace on every later launch. The
Event-B Explorer then lists `ctx_modes` and `mch_requirements`; the Pretty
Print tab renders the model in Event-B notation; the Proof Obligations view
lists the obligations per requirement label; each invariant carries its
original Common Criteria sentence as a comment; and animating the model with
ProB works directly from the IDE, since the ProB plug-in installs by default
(`--no-prob` skips it for a faster first install).

If you are working over SSH with no local display at all (for example a Mac
reached from Windows over VS Code Remote-SSH), none of the above has anywhere
to render a window into; `rodin-gui.sh` detects this and tells you so rather
than hanging. That situation needs its own remote-display setup (VNC, X11
forwarding, or similar) for the machine you are actually looking at - outside
the scope of what this repository ships, since it depends entirely on your own
client-side setup.

## Limitations

**Liveness is exported, not checked.** Your `eventually` requirements become
ProB LTL formulas in `reports/liveness_properties.ltl`. They are not verified by
the pipeline: `rodin-headless` loads the model into ProB from inside the Rodin
plug-in, which offers no way to inject a custom LTL formula. Checking them means
loading the model into ProB separately and passing `-ltlformula`. The `pend_*`
obligation flags make the outstanding response observable in the state space,
which is a prerequisite for that check, not a substitute for it.

**The deadlock check may not conclude on a large set.** ProB's constraint-based
deadlock search is symbolic, but its budget is still finite against a state
space exponential in the number of signals; on a large enough requirement set
it can exhaust that budget without deciding. Whether the requirement set can
paint the system into a corner is then open; the invariant and assertion
checks, which do conclude, cover the safety side regardless.

**Bounded state-space search is not a proof.** The `check` mode stops at 1000
states.

**Trigger semantics is a modelling choice, not a derivation.** FRET's own
temporal-logic generation distinguishes condition keywords in ways this
translator does not; `upon`, `when`, `whenever`, `if` and `where` are all read
as one trigger. `--trigger-semantics` exposes the one distinction that changes
the resulting model. If a verdict differs between `holding` and `edge`, the
requirement text is ambiguous and should be resolved upstream in CC2FRET rather
than here.

**Only the modes the requirements name are modelled.** `MODE` is exactly the
set of mode names your requirements' `In <mode> mode` scopes mention,
partitioned by an axiom. A mode the requirements never scope to does not exist
in the model.

**The model is a requirements monitor, not a design.** It has one event and
makes no claim about how a TOE would implement these requirements. It answers
whether the requirement set is consistent and self-preserving, which is a
property of the requirements, not of an implementation.

## Development

```sh
./tests/run.sh              # 74 tests, standard library only
./tests/run.sh -v
```

The suite covers the FRETish grammar and its error cases, each encoding rule,
both trigger semantics, both initialisation strategies, the consistency check
against hand-built consistent and contradictory sets, the Rodin XML shape
(element types, sibling-name uniqueness, archive layout) and the log parser,
including the difference between an inconclusive check, a violation and a
crashed tool.

Adding a FRETish construct means touching three places: the grammar in
`fretish/parser.py`, the encoding in `eventb/translator.py`, and a test.

## References

- [Rodin platform](https://www.event-b.org/) and the
  [Event-B mathematical language](https://wiki.event-b.org/index.php/Event-B_Mathematical_Language)
- [`eventb-rossi/rodin-headless`](https://github.com/eventb-rossi/rodin-headless),
  the headless toolchain used for stage 2 (MIT)
- [`systerel/RodinCore`](https://github.com/systerel/RodinCore), whose
  `org.eventb.core` plug-in declares the element and attribute identifiers the
  `.bum`/`.buc` writer emits
- [ProB](https://prob.hhu.de/) for constraint-based checking and LTL
- [NASA FRET](https://github.com/NASA-SW-VnV/fret) for FRETish and the JSON
  export format
