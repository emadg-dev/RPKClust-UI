# RPKClust-UI

**Region-Partitioned Keywords Inference for Binary Protocol Reverse Engineering**

A research tool and interactive dashboard for automatically inferring protocol keyword fields from binary network protocol captures (PCAP files) without requiring global multiple sequence alignment (MSA).

Published in *The Computer Journal* (2025).

## Overview

RPKClust infers keyword fields from binary protocol messages through a multi-stage pipeline:

1. **FOR-NFOR Boundary Detection** — identifies the maximal boundary between the Fixed-Offset Region (FOR) and Non-Fixed-Offset Region (NFOR) using semantic detectors.
2. **Candidate Generation** — generates keyword field candidates from FOR (sliding windows) and NFOR (TLV pattern detection).
3. **Two-Stage Probability Inference** — Stage 1 evaluates clustering constraints (similarity, coupling, structure, dimension) via a star factor graph; Stage 2 evaluates self-constraints (bit-use, position) and combines them into a final posterior.
4. **Message Clustering** — groups protocol messages by inferred keyword values.
5. **Evaluation** — computes Homogeneity, Completeness, and V-measure against ground truth.

The dashboard opens one Modbus sample and lets you explore messages, pairs, candidate rankings, cluster quality and stage timings. It supports the NetPlier, ICS Real and BinaryInferno collections as well as file uploads and pasted hex. See the [Persian dashboard guide](docs/dashboard-v2-fa.md).

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python >=3.10, numpy, scipy, scikit-learn, scapy |
| Frontend | React 19, TypeScript, Vite 8, Tailwind CSS 4 |
| Icons | lucide-react |

## Project Structure

```
├── src/                        # React/TypeScript frontend
│   ├── main.tsx                # React entry point
│   ├── App.tsx                 # Main application UI
│   ├── components/             # Overview, explorers, benchmarks and dialogs
│   ├── workspace.ts            # Run state types, streaming client and exports
│   └── index.css               # Tailwind CSS entry
├── rpkclust/                   # Python backend package
│   ├── model.py                # Core dataclasses
│   ├── config.py               # Hyperparameter configuration
│   ├── pipeline.py             # End-to-end pipeline orchestration
│   ├── boundary.py             # FOR-NFOR boundary detection
│   ├── candidates/             # Candidate generation (FOR + NFOR TLV)
│   ├── constraints/            # Two-stage probability inference
│   ├── detectors/              # Semantic field detectors
│   ├── io/                     # PCAP parsing & session tracking
│   ├── eval/                   # Ground truth & benchmark runner
│   ├── cluster.py              # Message clustering
│   ├── metrics.py              # H/C/V-measure metrics
│   ├── catalog.py              # Dataset catalog
│   ├── cli.py                  # CLI commands
│   └── api_runner.py           # JSON stdin/stdout API for frontend
├── tests/                      # Pytest test suite
├── data/                       # Bundled datasets (5 collections)
│   ├── netplier/              #   7 NetPlier benchmark PCAPs
│   ├── icsreal/               #   7 ICS Real PCAPs
│   ├── iti/                   #   HART-IP and two Modbus TCP test PCAPs
│   ├── linklayer/             #   19 link-layer PCAP views and verified GT CSVs
│   └── binaryinferno/         #   24 hex traces across three sizes
├── docs/
│   ├── V2-DECISIONS.md         # Historical decisions
│   └── audit-fa/               # Audit, acceptance results and local measurements
├── ASSUMPTIONS.md              # Mathematical assumptions & defaults
├── BENCHMARKS.md               # Multi-source evaluation results
├── pyproject.toml              # Python package config
├── vite.config.ts              # Vite build config + API middleware
└── tsconfig.json               # TypeScript configuration
```

## Installation

### Python Backend

```bash
pip install -e .              # editable install
pip install -e ".[test]"      # with test dependencies
```

### Frontend

```bash
npm install
```

## Usage

### CLI

```bash
# Run pipeline on a PCAP file
rpkclust run <input.pcap> --out out/ --config config.json --explain

# Evaluate against index,label CSV using zero-based message IDs after selection.
# Empty labels are skipped. The reference class includes message direction.
rpkclust eval <input.pcap> --truth labels.csv

# Run benchmarks
rpkclust bench <dataset_dir> --sizes 100 500 1000 --out-csv results.csv
```

### Web Dashboard

```bash
npm run dev        # Vite dev server on port 3000
npm run build      # Production build
npm run preview    # Preview production build
```

Both the Vite dev and preview servers provide `POST /api/run`. A static copy of `dist/` also needs this endpoint. Set `PYTHON_CMD` to an interpreter path if the server cannot find your Python environment.

Use **Import** for PCAP, PCAPNG, hex text or CSV files up to 16 MiB. For CSV supply `direction,hex` and an optional `type` column. A direction of 0 means client and 1 means server with default settings. The limit applies after cleaning. **Export** downloads JSON reports, reusable settings and CSV tables. Enable payloads explicitly to re-import a message CSV.

**Benchmarks** runs the selected datasets sequentially. Stop keeps completed rows available for download. The dashboard requests newline-delimited progress events with `Accept: application/x-ndjson`. Other clients continue to receive a single JSON response.

**Import → Choose folder** adds a local collection for the current browser tab. Browse nested paths or run the collection in Benchmarks. Only files selected for analysis are sent to the server.

**Pipeline** streams each step's status, time and output, including separate rankings for each direction. Select a step to pin its results during a run. **Rules** compares dataset-wide detector hits with per-message diagnostic checks. Filter by message IDs such as `0, 3, 6-9`, inspect overlapping fields or export counts to CSV. The aligned byte map extends through the last fired field or inferred keyword.

### Cloudflare Pages

The [hosted dashboard](https://rpkclust.pages.dev/) runs the Python pipeline in a dedicated browser worker using Pyodide and NumPy. Captures selected by a visitor stay in that tab. The first visit downloads the runtime and sample catalog. Large jobs depend on the device's memory and CPU. The normal Vite build still uses the Python endpoint.

Build from the repository root with Node, Python and Git installed. The Pages build downloads the NumPy wheel matching the pinned Pyodide version and verifies its checksum. It packages the tracked Python modules, DLI catalog and built-in sample files. These assets are public. Keep personal captures outside the built-in catalog.

```powershell
npm ci --legacy-peer-deps
npm run build:cloudflare
wrangler pages deploy dist-cloudflare --project-name rpkclust --branch v2
```

Only the last command publishes to the production Pages project. Upload only `dist-cloudflare`. The hosting build has no server-side `/api/run` endpoint.

### DLI Packet Builder

Open **Import → DLI**, select the preset and frame variant used for generation, then choose the downloaded `.bin` or a complete packet result JSON. **Add preset** accepts pasted or uploaded protocol 1.0, project 1 and Standards Library 2.0 JSON. Custom definitions stay in this browser. Check the suggested reference field or skip evaluation.

Try the [Aurora preset](tests/fixtures/aurora.protocol.json) with its [51 packets](tests/fixtures/aurora.bin) in the dashboard or run the same example locally.

```bash
python -m rpkclust.cli run tests/fixtures/aurora.bin --dli-preset tests/fixtures/aurora.protocol.json --dli-field Opcode --limit 51 --out out/aurora
```

The [DLI import guide in Persian](docs/dli-import-fa.md) covers the 24 presets, 56 frame layouts, folder benchmarks, bit lengths and evaluation limits.

### Comparing inference methods

New analyses default to **Improved**. In Settings → Inference choose **Audit v2** (`method=paper`) to reproduce the previous cluster-level scoring, or **Historical rules** (`method=legacy`) to include the earlier detectors. Changing the method resets Stage 1 normalization to that method's default. Saved settings with an explicit normalization value keep that value.

**Improved** combines the available cluster observations of each constraint into a single size-weighted mean. A failed dimension check limits each contribution to 0.20. Min–max normalization is off by default. Joint request/response field selection, message preparation and labels follow the audit implementation. The [experiment report in Persian](docs/audit-fa/05-stage1-reversions.md) includes per-file regressions, keyword accuracy and the ablation results.

**Settings → Keyword scoring** controls the field capacity check, minimum cluster entropy, similarity coverage, shortlist diversity and Bit-use weight. Improved defaults to checking capacity and an entropy floor of 0.10. Bit-use stays active at full weight by default. Choose **Use previous scoring** to reproduce the earlier Improved settings.

Use **Benchmarks → Dataset scoring → Customize** to override scoring for a dataset in the current tab. Run 1, 5, 10 or 20 consecutive seeds and export the CSV to keep each run's settings. The [runtime tuning guide in Persian](docs/audit-fa/08-runtime-tuning.md) includes before-and-after scores, limitations and reproduction steps.

The new [ITI collection](data/iti/README.md) contains a filtered HART-IP capture and two Modbus TCP test captures from [ITI / ICS-Security-Tools contributors](https://github.com/ITI/ICS-Security-Tools) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). It is available in both Import and Benchmarks.

### Link-layer captures and ground truth v4

Choose **Import → Datasets → Link layer** or **Benchmarks → Link layer**. For uploaded captures, select the protocol under Ground truth to read the corresponding link-layer messages. The default capture path still extracts TCP and UDP payloads. Link-layer PCAPs use unknown direction and no request/response pairing. Raw hex and CSV rows must already start at the selected protocol header.

The [capture inventory and label files](data/linklayer/README.md) include source hashes, TShark verification and instructions for both EtherCAT message units. The [Persian evaluation](docs/audit-fa/11-linklayer.md) reports full-trace results and the differences between clustering and field recovery. Run `python bench_catalog.py` to reproduce the measurements without the dashboard message limit.

### Keyword recovery in v4

Open **Settings → Keyword scoring → Keyword recovery** under **Improved** and choose **Conservative**. Save settings and run the analysis again. **Rankings** shows the original field, the selected field and the evidence for the change. The posterior belongs to the original ranking. The default **Off** preserves v3 selection. **Extended** also allows shortening the winning prefix. **Expand candidate windows** and **Infer bit masks** are independent experiments that can reduce accuracy.

The [conservative settings](docs/v4-conservative.json) work in both the dashboard and the CLI.

```bash
python -m rpkclust.cli run data/binaryinferno/100/bgp.txt.input --protocol bgp --config docs/v4-conservative.json --out build/v4-bgp
python bench_v4.py
```

The [v4 evaluation in Persian](docs/audit-fa/14-v4-results.md) compares six configurations and reports regressions. The [original offline experiment](docs/audit-fa/12-keyword-repair.md) remains available through `python bench_repair.py`.

### Ground truth v3

The [keyword offset audit in Persian](docs/audit-fa/09-keyword-offsets.md) maps each reference to its header and compares the extracted values with TShark and pymavlink. It covers the network catalog and the logical bit positions in all DLI presets.

The [v3 report in Persian](docs/audit-fa/10-ground-truth-v3.md) includes the before-and-after results and reproduction steps. Under **Settings → Input, labels & detectors**, the default `frame` mode preserves the previous input selection. Choose `application` to reassemble DNP3 transport segments, split Modbus and BGP messages, normalize SMB headers and separate SMB2 commands. Set the limit high enough to include the expanded sample.

Use `reference_validation=strict` to exclude flagged labels from evaluation while keeping their bytes for inference. For HART-IP, `hartip_label=command` scores the embedded command where present. The default `outer` scores message type and ID. **Field locations** compares the inferred bytes with each message's own reference. A high V-measure alone does not establish an exact field match. The CLI manifest and dashboard exports include the match counts.

### Audit v2

The [implementation report in Persian](docs/audit-fa/04-implementation.md) documents the measurement protocol and the remaining Figure 1 mismatch. Plain hex defaults to unknown direction. Set `hex_mode` to `alternate` for synthetic examples.

```bash
python bench_table.py improved --repeats 2
python bench_table.py control_v2 16 --dataset netplier/modbus --dataset binaryinferno/bgp_100 --dataset netplier/dnp3 --compare --repeats 3 --memory
python bench_factors.py
python -m rpkclust.cli run data/netplier/dnp3_100.pcap --protocol dnp3 --limit 100 --out out
```

The benchmark writes `bench_<label>.csv`. Its default row uses Improved. Add `--compare` for Audit v2, historical rules and audit controls. It counts each file digest once and uses the BinaryInferno file size unless an explicit limit is supplied. The CLI writes source coordinates, label provenance and the sample digest to `manifest.json`. Scores exclude missing labels. A missing prediction stays in the denominator as unclassified.

### API Mode

```bash
echo '{"cmd":"get_sources"}' | python -m rpkclust.api_runner
```

## Testing

```bash
pytest tests/
```

Run `python -m pytest tests/test_dashboard.py` for upload, labeling, pairing, message limits and trace API checks.

## Environment Variables

| Variable | Purpose |
|---|---|
| `PYTHON_CMD` | Optional path to the Python executable |
| `DISABLE_HMR` | Set to `true` to disable Hot Module Replacement |

See `.env.example` for the template.

## Documentation

- [ASSUMPTIONS.md](ASSUMPTIONS.md) — Mathematical assumptions and defaults
- [BENCHMARKS.md](BENCHMARKS.md) — Multi-source evaluation results and dataset catalog
- [docs/V2-DECISIONS.md](docs/V2-DECISIONS.md) — Historical design decisions
