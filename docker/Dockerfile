# Translator image for the FRET-to-Event-B stage of the pipeline.
#
# The translator is pure Python with no third-party dependencies, so the image
# exists for reproducibility rather than for dependency management: it pins the
# interpreter version, so a run on any host produces byte-identical Rodin
# sources. The verification stage runs in a separate, upstream-published image
# (ghcr.io/eventb-rossi/rodin-headless), which carries Rodin, ProB, the SMT
# solvers and Atelier B.
FROM python:3.12-slim

LABEL org.opencontainers.image.title="fret2eventb" \
      org.opencontainers.image.description="FRETish to Event-B translator for Rodin" \
      org.opencontainers.image.licenses="MIT"

# Deterministic, unbuffered output: the pipeline reads this container's stdout.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONHASHSEED=0 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY src/ /app/src/

# Run as a non-root user so files written into the mounted output directory are
# not owned by root on the host.
RUN useradd --create-home --uid 1000 fret2eventb \
    && mkdir -p /work \
    && chown -R fret2eventb:fret2eventb /work
USER fret2eventb

WORKDIR /work

ENTRYPOINT ["python3", "-m", "fret2eventb"]
CMD ["--help"]
