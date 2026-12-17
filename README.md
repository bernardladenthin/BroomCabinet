<!--
SPDX-FileCopyrightText: 2016 Bernard Ladenthin <bernard.ladenthin@gmail.com>

SPDX-License-Identifier: Apache-2.0
-->

# BroomCabinet

[![CodeRabbit Pull Request Reviews](https://img.shields.io/coderabbit/prs/github/bernardladenthin/BroomCabinet?utm_source=oss&utm_medium=github&utm_campaign=bernardladenthin%2FBroomCabinet&labelColor=171717&color=FF570A&label=CodeRabbit+Reviews)](https://coderabbit.ai)

Some useful stuff and work in progress.

## Layout

| Directory | Contents |
|-----------|----------|
| [`Platforms/`](Platforms/) | OS-specific helpers, scripts and notes — [`Windows/`](Platforms/Windows/), [`Linux/`](Platforms/Linux/), [`macOS/`](Platforms/macOS/). |
| [`Topics/`](Topics/) | Cross-platform topics clustered by subject — ECC memory, file-ending lists, trailing-space checks. |
| [`Snippets/`](Snippets/) | Small reusable code snippets, organized by programming language. |
| [`Java/`](Java/) | Standalone Java/Maven projects (built by CI) plus Java reference notes. |
| [`Python/`](Python/) | Standalone Python projects (built by CI) — listed below. |

## Python projects

Each is self-contained and standard-library only unless its own README says otherwise.

| Project | What it does |
|---------|--------------|
| [`PyMirror/`](Python/PyMirror/README.md) | Mirrors whole HTTP archives and rsync modules, keeps a checksum index current as a side effect, and answers questions about what the copy actually holds. |
| [`PySweeper/`](Python/PySweeper/README.md) | Empties a working directory from a per-file inventory that records *why*, and refuses anything the inventory no longer describes. |
| [`PyFixity/`](Python/PyFixity/README.md) | Checksums for a directory tree in one read — SHA-256, SHA-1, MD5, CRC32 — kept current in an index, written as the manifests OpenHashTab and `sha256sum -c` read, and re-read later to catch silent damage. |
| [`PyB2Verify/`](Python/PyB2Verify/README.md) | Proves that local directories and their Backblaze B2 buckets hold the same bytes, and re-reads either side against its own checksums to catch silent damage. Read-only towards B2; needs `b2sdk` and `boto3`. |
| [`PyMsTodoExport/`](Python/PyMsTodoExport/README.md) | Takes a whole Microsoft To Do account out of the browser's own database into one Markdown file per list, including completed tasks and every attachment, and checks the result against the raw data. |
| [`PyDateCheck/`](Python/PyDateCheck/README.md) | Finds photos whose capture date is wrong by comparing it with folder names, file names, camera periods and picture numbers. What is known about the cameras lives in a JSON file. Corrects dates in two steps, from a plan, and proves each photo before writing it. Needs ExifTool. |
| [`PyImageResizer/`](Python/PyImageResizer/README.md) | Image-processing toolkit with three subcommands; every one previews by default and needs `--execute` to touch a file. |
| [`PyWebcamRecorder/`](Python/PyWebcamRecorder/README.md) | Screenshots one element of a webcam page at intervals to build a time-lapse. |
| [`PyPrimeBitLab/`](Python/PyPrimeBitLab/README.md) | Primes as bit vectors, bit fields and residue vectors, plus a test bench that measures every idea of predicting the next prime against the sieve with the same divisors — with controls, two metrics and one comparison table. |
| [`PyDDRescueRelais/`](Python/PyDDRescueRelais/) | Runs `ddrescue` against a drive that hangs almost immediately, power-cycling it through a USB relay between short attempts. |
| [`PyImageSequencer/`](Python/PyImageSequencer/) | Turns a directory tree of images into a sequentially numbered copy, and optionally encodes that sequence to video with ffmpeg. |
| [`PyJcmdGcRun/`](Python/PyJcmdGcRun/) | Triggers `jcmd GC.run` against every locally running JVM. |
| [`PyTaxDE/`](Python/PyTaxDE/README.md) | A German income tax return as one YAML file per year, single or joint: works out what goes into which ELSTER line, replays the tax office's calculation step by step (checked against real notices to the euro), keeps all results in one file as a self-test, and shows every year against its caps in a viewer. Needs PyYAML. |
| [`PyShellyGpuPowerManager/`](Python/PyShellyGpuPowerManager/) | Throttles an NVIDIA GPU's power limit from a Shelly plug's live meter reading, so the circuit keeps a set headroom and is never overdrawn. |
