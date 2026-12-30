# The images that build, emulate and SBOM-scan the release container in publish.yml.
# This file is never built. Dependabot (docker ecosystem, 14-day cooldown) reads these
# FROM lines and proposes bumps; publish.yml reads the same lines by stage name, so a
# merged Dependabot PR is the whole bump. Keep every image pinned by index digest.

# QEMU user-mode emulation for the linux/arm64 half of the build.
FROM docker.io/tonistiigi/binfmt:qemu-v10.2.3@sha256:400a4873b838d1b89194d982c45e5fb3cda4593fbfd7e08a02e76b03b21166f0 AS binfmt

# The BuildKit daemon that buildx runs.
FROM docker.io/moby/buildkit:v0.35.2@sha256:806a47f64ca083ba5729962932a9a5221cce2caf09948e20e671161835091f0c AS buildkit

# The SBOM generator BuildKit attaches to the image.
FROM docker.io/docker/buildkit-syft-scanner:1.13.0@sha256:a190379321cf51fba8c284a1834555b55e7bf58d577d574db23370461defc430 AS sbom
