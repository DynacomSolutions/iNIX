#!/usr/bin/env python3 -I
"""Personal Team auto-refresh scheduler & atomic re-sign state machine (mo-0qpeay, R5/R7).

Supports configurable ``refresh_before_expiry`` thresholds:
  - Production default: ``24h`` before the 7-day profile expiry
  - Layer A short-cycle override: ``6d 23h 55m`` (triggers 5 minutes after install)
  - Layer B deterministic test override: e.g. ``30s`` on a ``60s``-TTL mock profile

Guarantees atomic replacement with rollback on Anisette / developerservices2 /
re-signing failure so existing valid ``.ipa`` artifacts remain intact.

Stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass
import datetime
import os
import tempfile
from typing import Callable, Mapping

from .anisette import AnisetteClient, AnisetteError
from .devservices import DevServicesClient, DevServicesError


DEFAULT_REFRESH_BEFORE_EXPIRY = datetime.timedelta(hours=24)


@dataclass(frozen=True)
class RefreshEvent:
    """Structured event emitted by the refresh engine."""

    kind: str  # "refresh_succeeded" | "refresh_failed_rollback" | "expiry_warning" | "skipped_not_due"
    bundle_id: str
    timestamp: datetime.datetime
    message: str
    expiration_date: datetime.datetime | None = None


@dataclass
class AppRecord:
    """Tracked signed app managed by ``RefreshEngine``."""

    bundle_id: str
    team_id: str
    app_id_id: str
    ipa_path: str
    expiration_date: datetime.datetime
    profile_uuid: str = ""
    device_ids: tuple[str, ...] = ()
    last_refresh_at: datetime.datetime | None = None
    last_error: str | None = None


ResignFn = Callable[[str, bytes, str], datetime.datetime]
EventHandler = Callable[[RefreshEvent], None]
ClockFn = Callable[[], datetime.datetime]


def _default_clock() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _atomic_replace_bytes(target_path: str, payload: bytes) -> None:
    parent = os.path.dirname(os.path.abspath(target_path))
    fd, tmp_path = tempfile.mkstemp(prefix=".inix-refresh-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


class RefreshEngine:
    """Evaluates expiry thresholds, fetches fresh profiles, and re-signs atomically."""

    def __init__(
        self,
        *,
        anisette_client: AnisetteClient,
        devservices_factory: Callable[[Mapping[str, str]], DevServicesClient],
        resign_fn: ResignFn,
        refresh_before_expiry: datetime.timedelta = DEFAULT_REFRESH_BEFORE_EXPIRY,
        clock: ClockFn | None = None,
        event_handler: EventHandler | None = None,
    ) -> None:
        if refresh_before_expiry < datetime.timedelta(0):
            raise ValueError("refresh_before_expiry must be non-negative")
        self.anisette_client = anisette_client
        self.devservices_factory = devservices_factory
        self.resign_fn = resign_fn
        self.refresh_before_expiry = refresh_before_expiry
        self.clock = clock or _default_clock
        self.event_handler = event_handler
        self.events: list[RefreshEvent] = []
        self._apps: dict[str, AppRecord] = {}

    def register_app(self, record: AppRecord) -> None:
        self._apps[record.bundle_id] = record

    def get_app(self, bundle_id: str) -> AppRecord:
        return self._apps[bundle_id]

    def _emit(self, event: RefreshEvent) -> None:
        self.events.append(event)
        if self.event_handler is not None:
            self.event_handler(event)

    def should_refresh(self, record: AppRecord, now: datetime.datetime) -> bool:
        """Return True when ``now`` is within ``refresh_before_expiry`` of expiration."""
        return (record.expiration_date - now) <= self.refresh_before_expiry

    def refresh_app(self, bundle_id: str, now: datetime.datetime | None = None) -> RefreshEvent:
        """Attempt an atomic refresh for a single registered app."""
        ts = now or self.clock()
        record = self._apps[bundle_id]
        if not self.should_refresh(record, ts):
            ev = RefreshEvent(
                kind="skipped_not_due",
                bundle_id=bundle_id,
                timestamp=ts,
                message=f"profile valid until {record.expiration_date.isoformat()}",
                expiration_date=record.expiration_date,
            )
            self._emit(ev)
            return ev

        original_bytes: bytes | None = None
        if os.path.isfile(record.ipa_path):
            with open(record.ipa_path, "rb") as fh:
                original_bytes = fh.read()

        parent = os.path.dirname(os.path.abspath(record.ipa_path))
        fd, staged_ipa = tempfile.mkstemp(prefix=".inix-resign-", suffix=".ipa", dir=parent)
        os.close(fd)
        try:
            anisette_bundle = self.anisette_client.fetch_headers()
            dev = self.devservices_factory(anisette_bundle.as_dict())
            profile_bytes = dev.download_team_provisioning_profile(
                record.team_id,
                record.app_id_id,
                device_ids=list(record.device_ids) if record.device_ids else None,
            )
            new_expiration = self.resign_fn(record.ipa_path, profile_bytes, staged_ipa)
            if not os.path.isfile(staged_ipa) or os.path.getsize(staged_ipa) == 0:
                raise RuntimeError("re-sign callback did not produce a non-empty staged .ipa")
            os.replace(staged_ipa, record.ipa_path)
            record.expiration_date = new_expiration
            record.last_refresh_at = ts
            record.last_error = None
            ev = RefreshEvent(
                kind="refresh_succeeded",
                bundle_id=bundle_id,
                timestamp=ts,
                message=f"refreshed profile; new expiration {new_expiration.isoformat()}",
                expiration_date=new_expiration,
            )
            self._emit(ev)
            return ev
        except (AnisetteError, DevServicesError, OSError, RuntimeError) as exc:
            # Atomic rollback: clean staged output and guarantee original bytes remain intact.
            if os.path.exists(staged_ipa):
                try:
                    os.unlink(staged_ipa)
                except OSError:
                    pass
            if original_bytes is not None:
                try:
                    with open(record.ipa_path, "rb") as fh:
                        current = fh.read()
                except OSError:
                    current = b""
                if current != original_bytes:
                    _atomic_replace_bytes(record.ipa_path, original_bytes)

            reason = str(exc)
            record.last_error = reason
            warn = RefreshEvent(
                kind="expiry_warning",
                bundle_id=bundle_id,
                timestamp=ts,
                message=f"renewal failed; existing app preserved until {record.expiration_date.isoformat()}: {reason}",
                expiration_date=record.expiration_date,
            )
            self._emit(warn)
            fail = RefreshEvent(
                kind="refresh_failed_rollback",
                bundle_id=bundle_id,
                timestamp=ts,
                message=reason,
                expiration_date=record.expiration_date,
            )
            self._emit(fail)
            return fail

    def run_tick(self, now: datetime.datetime | None = None) -> list[RefreshEvent]:
        """Evaluate and refresh all due apps at ``now``."""
        ts = now or self.clock()
        return [self.refresh_app(bundle_id, now=ts) for bundle_id in list(self._apps)]
