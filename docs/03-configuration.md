# 03 — Environment and configuration

Settings are read by `app/config.py` using `python-dotenv`. All project-relative paths are resolved from the directory containing `main.py`, **not** the terminal's current working directory.

## First-time setup (Ubuntu WSL)

```bash
cd /path/to/de-project-2
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
curl --version
cp .env.example .env  # Only when .env does not exist
```

The Python dependencies are `pandas`, `beautifulsoup4`, and `python-dotenv`. The `curl` executable is an external program, not a pip package; it must be installed separately if missing.

**Never overwrite an existing `.env` just to update the code.** Never commit tokens or local credentials stored in `.env`.

## `.env` reference

```dotenv
API_URL=https://api.tiki.vn/product-detail/api/v1/products
CSV_FILE=data/product_ids.csv
BATCH_SIZE=1000
REQUEST_DELAY=1
REQUEST_TIMEOUT=15
CHECKPOINT_EVERY=50
SECURITY_RETRY_DELAY=120
MAX_SECURITY_RETRIES=2
MAX_NETWORK_RETRIES=2
RETRY_BASE_DELAY=2
HEARTBEAT_URL=
DISK_HEARTBEAT_URL=
```

The last two retry settings are supported by `config.py`; they may be absent from older `.env.example` files because they also have built-in defaults.

| Variable | Default | Explanation |
|---|---:|---|
| `API_URL` | product-detail endpoint | URL prefix for one product ID |
| `CSV_FILE` | `data/product_ids.csv` | File containing an `id` column; relative paths use project root |
| `BATCH_SIZE` | `1000` | Number of **input IDs** per output batch; do not change mid-run |
| `REQUEST_DELAY` | `1` | Minimum seconds between starts of cURL attempts |
| `REQUEST_TIMEOUT` | `15` | Per-request cURL maximum time, in seconds |
| `CHECKPOINT_EVERY` | `50` | Save partial state every N completed IDs within the batch |
| `SECURITY_RETRY_DELAY` | `120` | Seconds to wait after security challenge before retry |
| `MAX_SECURITY_RETRIES` | `2` | Additional security attempts after the first failure |
| `MAX_NETWORK_RETRIES` | `2` | Additional transient network/5xx attempts |
| `RETRY_BASE_DELAY` | `2` | Exponential backoff starts at 2 seconds, then 4 seconds |
| `HEARTBEAT_URL` | empty | Absolute HTTP(S) ping URL for ETL progress and outcomes. Blank disables requests. See [monitoring setup](09-monitoring.md). |
| `DISK_HEARTBEAT_URL` | empty | Absolute HTTP(S) ping URL for a separate disk check. Blank keeps the disk check local. See [disk monitoring](09-monitoring.md#phase-c--set-up-the-disk-timer). |

Settings validation applies both to `.env` loading and direct `Settings` construction. Batch size, checkpoint interval and request timeout must be positive integers; retry counts must be nonnegative integers. Delays must be finite and nonnegative. `API_URL` must be an absolute HTTP(S) URL and `CSV_FILE` cannot be blank.

When upgrading an existing checkout, update `CSV_FILE=product_ids.csv` in your local `.env` to `CSV_FILE=data/product_ids.csv`. Moving the file does not invalidate checkpoints: they identify the ordered IDs, not the file path. Do not change the IDs or batch size during this move.

## Input data rules

CSV example:

```csv
id
1391347
214008432
```

Keep the **same ordered list of IDs** for the lifetime of a checkpoint. Changing the order or modifying product IDs may cause the fingerprint integrity check to reject resume. IDs are not trimmed, reordered or deduplicated. Missing or whitespace-only IDs are rejected before checkpoint state is touched. A header-only CSV (`id` with no rows) completes without requests; an empty file or missing `id` column is invalid. A missing or malformed CSV stops execution; it is not treated as a transient HTTP failure.

## Git ignore recommendations

Ensure the project-root `.gitignore` includes:

```gitignore
.env
.venv/
__pycache__/
*.pyc
/output/
/logs/
/checkpoint.json
/checkpoint.json.tmp
/.pipeline.lock
/debug_response.html
```

If any such files were already tracked, removing them from the Git index (with `git rm --cached`) is separate from adding `.gitignore` and does not erase them locally.
