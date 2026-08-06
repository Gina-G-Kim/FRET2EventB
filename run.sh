#!/usr/bin/env bash
#
# FRET2EventB pipeline driver.
#
# Stage 1 (translate) turns a FRET JSON export into a Rodin Event-B project.
# Stage 2 (verify) runs that project through Rodin's static checker, Rodin's
# auto-prover and ProB, all headless, and turns the logs into a report.
#
# Both stages run in containers by default so a run does not depend on what is
# installed on the host. Stage 1 can also run natively (--native): it is pure
# Python with no third-party dependencies.
#
# An invocation with no command prints this usage and does nothing.

set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# --- defaults ---------------------------------------------------------------

# The verification image is built by this project (docker/rodin/Dockerfile),
# from Rodin and ProB installed straight from their own upstream release
# channels, pinned to the versions this project was validated against - see
# docker/rodin/vendor/PROVENANCE.md. Nothing about verification depends on a
# third party's prebuilt registry image. Rodin is linux/amd64 only, so the
# platform is requested explicitly rather than left to the daemon (Docker
# Desktop transparently emulates it on Apple Silicon).
#
# RODIN_IMAGE can still be pointed at a different, already-built image (for
# example ghcr.io/eventb-rossi/rodin-headless:latest, the upstream prebuilt
# image this project's image is built from the same recipe as) to skip the
# local build entirely; doing so is a deliberate opt-out of the pinning above.
readonly RODIN_IMAGE_DEFAULT="fret2eventb-rodin:local"
readonly RODIN_IMAGE="${RODIN_IMAGE:-$RODIN_IMAGE_DEFAULT}"
readonly RODIN_PLATFORM="${RODIN_PLATFORM:-linux/amd64}"
readonly TRANSLATOR_IMAGE="${TRANSLATOR_IMAGE:-fret2eventb:latest}"

readonly INPUT_DIR="${SCRIPT_DIR}/data/input"
INPUT=""
OUTDIR="${SCRIPT_DIR}/out"
PROJECT_NAME="CC2FRET_EventB"
TRIGGER_SEMANTICS="holding"
INITIALISATION="witness"
INITIAL_MODE=""
# Rodin stages to run, in order. "build" is the static check and proof
# obligation generation; the others each re-run it first.
RODIN_MODES="autoprove validate"
USE_DOCKER=1
BUILD_IMAGE=1
COMMAND=""

usage() {
    cat <<'EOF'
Usage: ./run.sh <command> [options]

Commands:
  all         Translate the FRET export and verify the result with Rodin/ProB
  translate   Stage 1 only: FRET JSON -> Rodin Event-B project + reports
  verify      Stage 2 only: run Rodin/ProB against an already generated project
  report      Re-generate the verification report from existing logs
  clean       Remove generated output
  help        Show this message

Options:
  --input PATH            FRET JSON export
                          (default: the single .json file in data/input/ -
                          see data/input/README.md)
  --outdir PATH           Output directory (default: out)
  --project-name NAME     Rodin project name (default: CC2FRET_EventB)
  --trigger-semantics S   holding | edge (default: holding)
                          holding: a requirement applies wherever its condition
                                   holds
                          edge:    only where the condition has just become true
  --initialisation S      witness | nondeterministic (default: witness)
                          witness:         start from the state found by the
                                           consistency pre-check, so Rodin
                                           re-proves it requirement by
                                           requirement
                          nondeterministic: characterise the initial state by a
                                           predicate and leave one large
                                           feasibility obligation instead
  --initial-mode MODE     Mode the machine starts in
                          (default: operational when the requirements name it)
  --rodin-modes "A B"     Rodin stages to run (default: "autoprove validate")
                          build     static check + proof obligation generation
                          autoprove build + discharge POs with SMT/Atelier B
                          validate  build + ProB constraint-based invariant,
                                    deadlock and assertion checks
                          check     build + bounded ProB state-space search
  --native                Run stage 1 with the host python3 instead of Docker
  --no-build              Do not (re)build the translator or Rodin+ProB images
  -h, --help              Show this message

Environment:
  RODIN_IMAGE      Verification image to use (default: fret2eventb-rodin:local,
                    built by this project from docker/rodin/Dockerfile - see
                    docker/rodin/vendor/PROVENANCE.md). Point this at
                    ghcr.io/eventb-rossi/rodin-headless:latest to use the
                    upstream prebuilt image instead and skip the local build.
  RODIN_PLATFORM    Platform for the Rodin build and run (default: linux/amd64;
                    Rodin ships no other platform inside Linux containers)
  TRANSLATOR_IMAGE  Stage 1 image name (default: fret2eventb:latest)

Examples:
  ./run.sh all
  ./run.sh all --trigger-semantics edge
  ./run.sh translate --native
  ./run.sh verify --rodin-modes "build autoprove validate check"
  RODIN_IMAGE=ghcr.io/eventb-rossi/rodin-headless:latest ./run.sh all
EOF
}

log()  { printf '%s\n' "$*"; }
step() { printf '\n== %s\n' "$*"; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 2; }

# --- argument parsing -------------------------------------------------------

if [ $# -eq 0 ]; then
    usage
    exit 0
fi

COMMAND="$1"; shift

while [ $# -gt 0 ]; do
    case "$1" in
        --input)             INPUT="$2"; shift 2 ;;
        --outdir)            OUTDIR="$2"; shift 2 ;;
        --project-name)      PROJECT_NAME="$2"; shift 2 ;;
        --trigger-semantics) TRIGGER_SEMANTICS="$2"; shift 2 ;;
        --initialisation)    INITIALISATION="$2"; shift 2 ;;
        --initial-mode)      INITIAL_MODE="$2"; shift 2 ;;
        --rodin-modes)       RODIN_MODES="$2"; shift 2 ;;
        --native)            USE_DOCKER=0; shift ;;
        --no-build)          BUILD_IMAGE=0; shift ;;
        -h|--help)           usage; exit 0 ;;
        *)                   die "unknown option '$1' (try ./run.sh help)" ;;
    esac
done

readonly EVENTB_DIR="${OUTDIR}/eventb"
readonly LOGS_DIR="${OUTDIR}/logs"
readonly REPORTS_DIR="${OUTDIR}/reports"
readonly ARCHIVE="${PROJECT_NAME}.zip"

require_docker() {
    command -v docker >/dev/null 2>&1 || die "docker is not installed or not on PATH"
    docker info >/dev/null 2>&1 || die "the docker daemon is not reachable"
}

# --- stage 1: translation ---------------------------------------------------

build_translator_image() {
    [ "$BUILD_IMAGE" -eq 1 ] || return 0
    step "Building the translator image (${TRANSLATOR_IMAGE})"
    docker build -q -f "${SCRIPT_DIR}/docker/Dockerfile" -t "${TRANSLATOR_IMAGE}" "${SCRIPT_DIR}"
}

# Picks up whatever FRET export the caller placed in data/input/ rather than
# a fixed name, so no filename needs to be hardcoded (or shared) anywhere in
# this project - see data/input/README.md. Only called when --input was not
# given explicitly.
resolve_input() {
    local matches=()
    if [ -d "$INPUT_DIR" ]; then
        while IFS= read -r -d '' f; do matches+=("$f"); done \
            < <(find "$INPUT_DIR" -maxdepth 1 -name '*.json' -print0 | sort -z)
    fi
    case "${#matches[@]}" in
        1) INPUT="${matches[0]}" ;;
        0) die "no .json file in data/input/ - place your FRET export there (see data/input/README.md), or pass --input PATH" ;;
        *) die "multiple .json files in data/input/ - pass --input PATH to pick one" ;;
    esac
}

translate() {
    [ -n "$INPUT" ] || resolve_input
    [ -f "$INPUT" ] || die "input file not found: $INPUT"
    mkdir -p "$OUTDIR"

    local args=(
        translate
        --outdir /work/out
        --project-name "$PROJECT_NAME"
        --trigger-semantics "$TRIGGER_SEMANTICS"
        --initialisation "$INITIALISATION"
    )
    [ -n "$INITIAL_MODE" ] && args+=(--initial-mode "$INITIAL_MODE")

    if [ "$USE_DOCKER" -eq 1 ]; then
        require_docker
        build_translator_image
        step "Stage 1: translating FRETish to Event-B (container)"
        # The input is mounted read-only under a fixed name so the container
        # never depends on where the file lives on the host.
        docker run --rm \
            -v "$(cd "$(dirname "$INPUT")" && pwd)/$(basename "$INPUT"):/work/input.json:ro" \
            -v "$(cd "$OUTDIR" && pwd):/work/out" \
            "${TRANSLATOR_IMAGE}" \
            "${args[@]}" --input /work/input.json --source-label "${INPUT}"
    else
        step "Stage 1: translating FRETish to Event-B (native)"
        command -v python3 >/dev/null 2>&1 || die "python3 is not installed or not on PATH"
        PYTHONPATH="${SCRIPT_DIR}/src" python3 -m fret2eventb \
            translate --input "$INPUT" --outdir "$OUTDIR" \
            --project-name "$PROJECT_NAME" \
            --trigger-semantics "$TRIGGER_SEMANTICS" \
            --initialisation "$INITIALISATION" \
            ${INITIAL_MODE:+--initial-mode "$INITIAL_MODE"}
    fi
}

# --- stage 2: verification --------------------------------------------------

# Builds this project's own Rodin+ProB image from docker/rodin/Dockerfile,
# which installs Rodin and ProB from their own upstream release channels,
# pinned to fixed versions (docker/rodin/vendor/PROVENANCE.md has the exact
# commit this was vendored from and the checksums). Only runs against the
# default local tag: if RODIN_IMAGE was pointed elsewhere (e.g. the upstream
# prebuilt image), there is nothing of ours to build.
#
# The first build downloads the Rodin platform and ProB and installs the
# ProB/SMT/Atelier B plugins via Eclipse's p2 director - it can take 10-20
# minutes depending on the network. Docker's layer cache makes every build
# after that near-instant as long as the Dockerfile and vendored scripts are
# unchanged, so this runs unconditionally on every invocation rather than
# only once.
build_rodin_image() {
    [ "$BUILD_IMAGE" -eq 1 ] || return 0
    [ "$RODIN_IMAGE" = "$RODIN_IMAGE_DEFAULT" ] || return 0
    step "Building the Rodin + ProB image (${RODIN_IMAGE})"
    log "First build installs Rodin and ProB from upstream; can take 10-20 minutes."
    log "Cached on every build after that."
    docker build -q \
        --platform "${RODIN_PLATFORM}" \
        -f "${SCRIPT_DIR}/docker/rodin/Dockerfile" \
        -t "${RODIN_IMAGE}" \
        "${SCRIPT_DIR}/docker/rodin"
}

# Runs one rodin-headless mode against the generated archive, keeping the full
# log for the report. The exit code is captured rather than propagated: a mode
# that reports undischarged obligations is a result to record, not a reason to
# abandon the remaining modes.
run_rodin_mode() {
    local mode="$1"
    local log_file="${LOGS_DIR}/rodin-${mode}.log"
    local status=0

    step "Stage 2: rodin-headless ${mode}"
    docker run --rm \
        --platform "${RODIN_PLATFORM}" \
        -v "$(cd "$EVENTB_DIR" && pwd):/models" \
        "${RODIN_IMAGE}" "${mode}" "${ARCHIVE}" \
        >"${log_file}" 2>&1 || status=$?

    # The X server the image starts for SWT is noisy on stderr and says nothing
    # about the model; keep it out of the console but leave it in the log.
    grep -E '^(  |Static check:|Auto-prover:|ProB validation:|=== )' "${log_file}" \
        | grep -v -E 'xkbcomp|keysym|Warning:' || true
    log "exit code: ${status} (full log: ${log_file})"
    RODIN_EXIT_CODES+=("${mode}=${status}")
    RODIN_LOGS+=("${mode}=${log_file}")
}

verify() {
    require_docker
    [ -f "${EVENTB_DIR}/${ARCHIVE}" ] \
        || die "no archive at ${EVENTB_DIR}/${ARCHIVE}; run './run.sh translate' first"
    mkdir -p "$LOGS_DIR"
    build_rodin_image

    for mode in $RODIN_MODES; do
        case "$mode" in
            build|check|prove|validate|autoprove) run_rodin_mode "$mode" ;;
            *) die "unknown Rodin mode '$mode'" ;;
        esac
    done
}

# --- reporting --------------------------------------------------------------

report() {
    local log_args=() code_args=()
    if [ "${#RODIN_LOGS[@]}" -eq 0 ]; then
        # Called standalone: pick up whatever logs a previous run left behind.
        shopt -s nullglob
        for log_file in "${LOGS_DIR}"/rodin-*.log; do
            local mode
            mode="$(basename "$log_file" .log)"
            mode="${mode#rodin-}"
            RODIN_LOGS+=("${mode}=${log_file}")
        done
        shopt -u nullglob
    fi
    [ "${#RODIN_LOGS[@]}" -gt 0 ] || die "no Rodin logs found in ${LOGS_DIR}"

    for entry in "${RODIN_LOGS[@]}"; do log_args+=(--log "$entry"); done
    for entry in "${RODIN_EXIT_CODES[@]}"; do code_args+=(--exit-code "$entry"); done

    step "Verification report"
    if [ "$USE_DOCKER" -eq 1 ] && docker image inspect "${TRANSLATOR_IMAGE}" >/dev/null 2>&1; then
        # Rewrite host paths to their in-container equivalents.
        local mapped=()
        for entry in "${RODIN_LOGS[@]}"; do
            mapped+=(--log "${entry%%=*}=/work/out/logs/$(basename "${entry#*=}")")
        done
        docker run --rm -v "$(cd "$OUTDIR" && pwd):/work/out" "${TRANSLATOR_IMAGE}" \
            verify-report --outdir /work/out "${mapped[@]}" "${code_args[@]}"
    else
        PYTHONPATH="${SCRIPT_DIR}/src" python3 -m fret2eventb \
            verify-report --outdir "$OUTDIR" "${log_args[@]}" "${code_args[@]}"
    fi
}

clean() {
    step "Removing ${OUTDIR}"
    rm -rf "${EVENTB_DIR}" "${LOGS_DIR}" "${REPORTS_DIR}"
    rmdir "${OUTDIR}" 2>/dev/null || true
}

# --- dispatch ---------------------------------------------------------------

RODIN_LOGS=()
RODIN_EXIT_CODES=()

case "$COMMAND" in
    all)
        translate
        verify
        report
        ;;
    translate) translate ;;
    verify)
        verify
        report
        ;;
    report) report ;;
    clean)  clean ;;
    help|-h|--help) usage ;;
    *) die "unknown command '$COMMAND' (try ./run.sh help)" ;;
esac

if [ "$COMMAND" != "help" ] && [ "$COMMAND" != "clean" ]; then
    log ""
    log "Artefacts:"
    [ -d "$EVENTB_DIR" ]  && log "  Event-B project : ${EVENTB_DIR}/${PROJECT_NAME}"
    [ -f "${EVENTB_DIR}/${ARCHIVE}" ] && log "  Rodin archive   : ${EVENTB_DIR}/${ARCHIVE}"
    [ -d "$REPORTS_DIR" ] && log "  Reports         : ${REPORTS_DIR}"
    [ -d "$LOGS_DIR" ]    && log "  Logs            : ${LOGS_DIR}"
fi
