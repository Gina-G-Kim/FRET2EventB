# Verification image: Rodin + ProB, installed from upstream, pinned.
#
# Earlier revisions of this project pulled a third party's prebuilt image
# (ghcr.io/eventb-rossi/rodin-headless:latest) at run time. That is a rolling
# tag maintained outside this project: it can change, or disappear, without
# this project's knowledge. For a formal-verification pipeline the image that
# produces the proof obligations should be something this project builds and
# pins itself, from upstream sources, not something it trusts sight unseen at
# every run.
#
# This Dockerfile does the same install eventb-rossi/rodin-headless's own
# image does - download the official Rodin Platform release from SourceForge
# (the Rodin project's own distribution channel: https://www.event-b.org/),
# download the official ProB CLI, and install the ProB/SMT/Atelier B Rodin
# plugins via Eclipse's p2 director - but runs it here, pinned to the exact
# versions this project was validated against (see VERSIONS below), so a
# build next year installs the same Rodin this project shipped with, not
# whatever "latest" has drifted to by then.
#
# The scripts in vendor/ are not this project's code: they are
# eventb-rossi/rodin-headless's installer and CLI wrapper, vendored under the
# MIT license (vendor/LICENSE.rodin-headless is the unmodified upstream
# license text; see vendor/PROVENANCE.md for exact commit and checksums).
# They are used unmodified - installing Rodin from its release tarball and
# ProB from its release archive is nontrivial (Eclipse plugin dependency
# resolution, p2 director invocation, macOS/Linux platform detection) and
# reimplementing it here would only add a second, untested copy of logic the
# upstream project already tests continuously against real Rodin releases.
FROM docker.io/eclipse-temurin:21-jdk-noble

LABEL description="Rodin Event-B IDE + ProB, headless, built and pinned by FRET2EventB"

# ── System dependencies ─────────────────────────────────────────────
# GTK3 + X11: SWT requires these even headless; xvfb: virtual framebuffer
# z3/cvc5: SMT solvers for theorem proving
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgtk-3-0 \
        libx11-6 \
        libxext6 \
        libxrender1 \
        libxtst6 \
        libxi6 \
        libxrandr2 \
        libxcomposite1 \
        libxcursor1 \
        libxdamage1 \
        libxfixes3 \
        libxinerama1 \
        libpango-1.0-0 \
        libpangocairo-1.0-0 \
        libcairo2 \
        libcairo-gobject2 \
        libgdk-pixbuf-2.0-0 \
        libatk1.0-0 \
        libatk-bridge2.0-0 \
        libglib2.0-0 \
        libdbus-1-3 \
        xvfb \
        fonts-dejavu-core \
        zip \
        unzip \
        curl \
        z3 \
        cvc5 \
    && rm -rf /var/lib/apt/lists/*

# ── Pinned versions ──────────────────────────────────────────────────
# Resolved once against "latest" (2026-08-06) and pinned here: this is the
# exact combination the FRET2EventB test suite and the bundled 73-requirement
# model were verified against (134/134 proof obligations discharged; see
# ../../out/reports/verification_report.md for a sample run). Bump
# deliberately, not by rebuilding against a moving "latest".
ARG RODIN_VERSION=3.10
ARG RODIN_TARBALL=rodin-3.10.0.202607010932-881664d81-linux.gtk.x86_64.tar.gz
ARG PROB_VERSION=1.15.1

# ── Install Rodin + ProB via the vendored installer ─────────────────
# Runs the exact same install eventb-rossi/rodin-headless's own image runs,
# with --prefix /opt. Two RUN layers keep the large Rodin download cached
# independently of the ProB layer.
COPY --chmod=755 vendor/rodin-headless-install vendor/rodin-version.sh vendor/rodin-headless-lib.sh \
    /tmp/install/

RUN /tmp/install/rodin-headless-install --prefix /opt --only rodin \
        --rodin-version "$RODIN_VERSION" \
        --rodin-tarball "$RODIN_TARBALL"

COPY --chmod=755 vendor/prob-version.sh /tmp/install/

RUN /tmp/install/rodin-headless-install --prefix /opt --only prob \
        --prob-version "$PROB_VERSION" \
    && ln -s /opt/prob/probcli /usr/local/bin/probcli \
    && rm -rf /tmp/install

# ── Runtime configuration ──────────────────────────────────────────
# Pre-create the X11 socket directory root-owned and sticky so Xvfb
# starts cleanly when the container runs as a non-root --user.
RUN install -d -m 1777 /tmp/.X11-unix

COPY --chmod=755 vendor/rodin-headless.sh vendor/rodin-headless-lib.sh vendor/entrypoint.sh \
    /usr/local/bin/
COPY --chmod=644 vendor/VERSION /usr/local/bin/

ENV RODIN_DIR=/opt/rodin
ENV MODELS_DIR=/models

WORKDIR /models
ENTRYPOINT ["entrypoint.sh"]

LABEL org.opencontainers.image.title="fret2eventb-rodin" \
      org.opencontainers.image.description="Rodin Event-B IDE + ProB headless builder, pinned for FRET2EventB" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.base.name="eclipse-temurin:21-jdk-noble"

# The installer and CLI wrapper are vendored from eventb-rossi/rodin-headless
# (MIT); see vendor/PROVENANCE.md for the exact commit and checksums.
LABEL com.fret2eventb.vendored-from="https://github.com/eventb-rossi/rodin-headless" \
      com.fret2eventb.vendored-license="MIT"

LABEL rodin.version="$RODIN_VERSION" \
      rodin.tarball="$RODIN_TARBALL" \
      prob.version="$PROB_VERSION"
