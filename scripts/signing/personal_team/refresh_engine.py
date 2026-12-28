#!/usr/bin/env python3 -I
"""Personal Team auto-refresh scheduler & atomic re-sign state machine (mo-0qpeay, R5/R7).

Supports configurable ``refresh_before_expiry`` thresholds:
  - Production default: ``24h`` before the 7-day profile expiry
  - Layer A short-cycle override: ``6d 23h 55m`` (triggers 5 minutes after install)
  - Layer B deterministic test override: e.g. ``30s`` on a ``60s``-TTL mock profile

Guarantees:
  - Optional CMS profile signature verifier (``profile_verifier``) run before
    re-signing and replacement; fails closed on invalid or non-advancing expiry.
  - Atomic replacement preserving original ``.ipa`` file mode with rollback on
    failure so existing valid ``.ipa`` artifacts remain intact.
  - Record state commits strictly after ``os.replace`` succeeds; event callbacks
    always execute outside the rollback ``try:`` block.

Stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass
import datetime
import os
import stat
import tempfile
from typing import Callable, Mapping
import zipfile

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
ProfileVerifierFn = Callable[[bytes, datetime.datetime], datetime.datetime]
EventHandler = Callable[[RefreshEvent], None]
ClockFn = Callable[[], datetime.datetime]


def _default_clock() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _atomic_replace_bytes(target_path: str, payload: bytes, mode: int | None = None) -> None:
    parent = os.path.dirname(os.path.abspath(target_path))
    fd, tmp_path = tempfile.mkstemp(prefix=".inix-refresh-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def _normalize_utc(dt: datetime.datetime) -> datetime.datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt


class RefreshEngine:
    """Evaluates expiry thresholds, fetches fresh profiles, and re-signs atomically."""

    def __init__(
        self,
        *,
        anisette_client: AnisetteClient,
        devservices_factory: Callable[[Mapping[str, str]], DevServicesClient],
        resign_fn: ResignFn,
        profile_verifier: ProfileVerifierFn | None = None,
        refresh_before_expiry: datetime.timedelta = DEFAULT_REFRESH_BEFORE_EXPIRY,
        clock: ClockFn | None = None,
        event_handler: EventHandler | None = None,
    ) -> None:
        if refresh_before_expiry < datetime.timedelta(0):
            raise ValueError("refresh_before_expiry must be non-negative")
        self.anisette_client = anisette_client
        self.devservices_factory = devservices_factory
        self.resign_fn = resign_fn
        self.profile_verifier = profile_verifier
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
        ts = _normalize_utc(now or self.clock())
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
        original_mode: int | None = None
        if os.path.isfile(record.ipa_path):
            original_mode = stat.S_IMODE(os.stat(record.ipa_path).st_mode)
            with open(record.ipa_path, "rb") as fh:
                original_bytes = fh.read()

        parent = os.path.dirname(os.path.abspath(record.ipa_path))
        fd, staged_ipa = tempfile.mkstemp(prefix=".inix-resign-", suffix=".ipa", dir=parent)
        os.close(fd)

        events_to_emit: list[RefreshEvent] = []
        result_event: RefreshEvent

        try:
            anisette_bundle = self.anisette_client.fetch_headers()
            dev = self.devservices_factory(anisette_bundle.as_dict())
            profile_bytes = dev.download_team_provisioning_profile(
                record.team_id,
                record.app_id_id,
                device_ids=list(record.device_ids) if record.device_ids else None,
            )
            verified_expiry: datetime.datetime | None = None
            if self.profile_verifier is not None:
                verified_expiry = _normalize_utc(self.profile_verifier(profile_bytes, ts))

            resigned_expiry = _normalize_utc(self.resign_fn(record.ipa_path, profile_bytes, staged_ipa))
            new_expiration = verified_expiry if verified_expiry is not None else resigned_expiry

            if new_expiration <= ts:
                raise RuntimeError(
                    f"refreshed profile is already expired ({new_expiration.isoformat()} <= {ts.isoformat()})"
                )
            if new_expiration <= _normalize_utc(record.expiration_date):
                raise RuntimeError(
                    f"refreshed profile expiration did not advance "
                    f"({new_expiration.isoformat()} <= {record.expiration_date.isoformat()})"
                )
            if not os.path.isfile(staged_ipa) or os.path.getsize(staged_ipa) == 0:
                raise RuntimeError("re-sign callback did not produce a non-empty staged .ipa")

            if original_mode is not None:
                os.chmod(staged_ipa, original_mode)
            os.replace(staged_ipa, record.ipa_path)
        except (
            AnisetteError,
            DevServicesError,
            zipfile.BadZipFile,
            KeyError,
            OSError,
            RuntimeError,
            ValueError,
        ) as exc:
            # Atomic rollback: clean staged output and guarantee original bytes/mode remain intact.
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
                    _atomic_replace_bytes(record.ipa_path, original_bytes, mode=original_mode)

            reason = str(exc)
            record.last_error = reason
            warn = RefreshEvent(
                kind="expiry_warning",
                bundle_id=bundle_id,
                timestamp=ts,
                message=f"renewal failed; existing app preserved until {record.expiration_date.isoformat()}: {reason}",
                expiration_date=record.expiration_date,
            )
            result_event = RefreshEvent(
                kind="refresh_failed_rollback",
                bundle_id=bundle_id,
                timestamp=ts,
                message=reason,
                expiration_date=record.expiration_date,
            )
            events_to_emit.extend([warn, result_event])
        else:
            # Commit state only after os.replace has succeeded.
            record.expiration_date = new_expiration
            record.last_refresh_at = ts
            record.last_error = None
            result_event = RefreshEvent(
                kind="refresh_succeeded",
                bundle_id=bundle_id,
                timestamp=ts,
                message=f"refreshed profile; new expiration {new_expiration.isoformat()}",
                expiration_date=new_expiration,
            )
            events_to_emit.append(result_event)

        # Emit callbacks strictly outside the rollback try/except block.
        for ev in events_to_emit:
            self._emit(ev)
        return result_event

    def run_tick(self, now: datetime.datetime | None = None) -> list[RefreshEvent]:
        """Evaluate and refresh all due apps at ``now``."""
        ts = _normalize_utc(now or self.clock())
        return [self.refresh_app(bundle_id, now=ts) for bundle_id in list(self._apps)]
