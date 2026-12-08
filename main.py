"""Process entry point for the ETL service and manual runs.

Exit 0: finished or stopped with Ctrl+C.
Exit 69: paused by an access/security challenge; systemd does not restart.
Exit 75: temporary network/server failure; supervisor may restart later.
Exit 78: permanent configuration/state problem; fix before restarting.
Exit 143: SIGTERM; progress saved, systemd treats this as a clean exit.
"""
import json
import signal
import sys

from app.config import heartbeat_url_from_env, load_settings
from app.heartbeat import Heartbeat
from app.pipeline import PipelineResult, run_pipeline
from app.runtime import AlreadyRunningError, pipeline_lock

_sigterm_requested = False


def _handle_sigterm(signum, frame):
    """Reuse pipeline's Ctrl+C handling to checkpoint before exiting."""
    global _sigterm_requested
    _sigterm_requested = True
    raise KeyboardInterrupt


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_sigterm)
    heartbeat = None

    try:
        settings = load_settings()
        heartbeat = Heartbeat(settings.heartbeat_url)
        with pipeline_lock(settings.root):
            outcome = run_pipeline(settings, heartbeat)
            if _sigterm_requested:
                return 143
            if outcome == PipelineResult.SECURITY_PAUSED:
                if heartbeat.url:
                    try:
                        state = json.loads(settings.checkpoint_file.read_text(encoding="utf-8"))
                        next_index = state["next_index"]
                    except (OSError, ValueError, KeyError, TypeError):
                        next_index = "unknown"
                    heartbeat.finish("/fail", f"security pause at next_index={next_index}")
                return 69
            if outcome == PipelineResult.TRANSIENT_EXHAUSTED:
                return 75
            if outcome == PipelineResult.COMPLETED:
                heartbeat.finish("", "completed")
            return 0

    except KeyboardInterrupt:
        return 143 if _sigterm_requested else 0
    except AlreadyRunningError as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return 78
    except (ValueError, FileNotFoundError, KeyError) as exc:
        message = f"Fatal configuration/checkpoint/data error: {exc}"
        print(message, file=sys.stderr, flush=True)
        if heartbeat is None:
            # load_settings reads .env before validating the rest of the configuration.
            try:
                heartbeat = Heartbeat(heartbeat_url_from_env())
            except ValueError:
                return 78
        heartbeat.finish("/fail", message)
        return 78


if __name__ == "__main__":
    sys.exit(main())
