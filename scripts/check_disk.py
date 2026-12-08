"""Check free space on the project filesystem and report it to a separate check."""
import argparse
import shutil

from dotenv import load_dotenv

from app.config import PROJECT_DIR, heartbeat_url_from_env
from app.heartbeat import ping

BYTES_PER_MIB = 1024 * 1024


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-free-mib", type=int, default=1024,
                        help="minimum available disk space in MiB (default: 1024)")
    args = parser.parse_args(argv)
    if args.min_free_mib < 0:
        parser.error("--min-free-mib must be nonnegative")

    load_dotenv(PROJECT_DIR / ".env")
    try:
        url = heartbeat_url_from_env("DISK_HEARTBEAT_URL")
    except ValueError as error:
        parser.error(str(error))

    free_mib = shutil.disk_usage(PROJECT_DIR).free // BYTES_PER_MIB
    low_space = free_mib < args.min_free_mib
    status = "LOW DISK SPACE" if low_space else "Disk space OK"
    message = f"{status}: {free_mib} MiB free (minimum {args.min_free_mib} MiB)"
    print(message, flush=True)
    if url:
        ping(url, "/fail" if low_space else "", message)
    return 2 if low_space else 0


if __name__ == "__main__":
    raise SystemExit(main())
