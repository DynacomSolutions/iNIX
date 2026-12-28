#!/usr/bin/env python3 -I
"""Personal Team auto-refresh scheduler & atomic re-sign state machine (mo-0qpeay, R5/R7).

Supports configurable ``refresh_before_expiry`` thresholds:
  - Production default: ``24h`` before the 7-day profile expiry
  - Layer A short-cycle override: ``6d 23h 55m`` (triggers 5 minutes after install)
  - Layer B deterministic test override: e.g. ``30s`` on a ``60s``-TTL mock profile

Guarantees:
  - Required CMS profile signature verifier (``profile_verifier``) run before
    re-signing and replacement (unless ``allow_unverified_profile=True`` is
    explicitly passed); fails closed on invalid, mismatched, or non-advancing expiry.
  - Production ``verify_provisioning_profile`` helper verifies CMS signature via
    ``openssl cms -verify`` (against ``ca_file``) and checks team ID, bundle ID,
    UDID, UUID, and non-expired ``ExpirationDate``.
  - Atomic replacement preserving original ``.ipa`` file mode with rollback on
    any exception so existing valid ``.ipa`` artifacts remain intact.
  - Record state commits strictly after ``os.replace`` succeeds; event callbacks
    execute outside the rollback ``try:`` block and swallow callback errors so a
    faulty observer never aborts ``run_tick``.

Stdlib only (plus ``openssl`` CLI when ``verify_provisioning_profile`` checks CMS signatures).
"""
from __future__ import annotations

from dataclasses import dataclass
import datetime
import os
import plistlib
import stat
import subprocess
import tempfile
from typing import Callable, Mapping

from .anisette import AnisetteClient
from .devservices import DevServicesClient


DEFAULT_REFRESH_BEFORE_EXPIRY = datetime.timedelta(hours=24)


class RefreshError(RuntimeError):
    """Raised on refresh configuration, verification, or expiry validation failures."""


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


def _extract_embedded_plist_bytes(profile_bytes: bytes) -> bytes:
    start = profile_bytes.find(b"<plist")
    end = profile_bytes.rfind(b"</plist>")
    if start == -1 or end == -1 or end < start:
        raise RefreshError("Provisioning profile does not contain an XML plist payload")
    xml_start = profile_bytes.rfind(b"<?xml", 0, start)
    begin = xml_start if xml_start != -1 else start
    return profile_bytes[begin : end + len(b"</plist>")]


def verify_provisioning_profile(
    profile_bytes: bytes,
    now: datetime.datetime,
    *,
    expected_team_id: str | None = None,
    expected_bundle_id: str | None = None,
    expected_udid: str | None = None,
    expected_uuid: str | None = None,
    ca_file: str | None = None,
    allow_metadata_only: bool = False,
    openssl_bin: str = "openssl",
) -> datetime.datetime:
    """Verify a DER PKCS#7/CMS ``.mobileprovision`` blob and return its UTC expiry.

    Cryptographic verification mode:
      - When ``ca_file`` is supplied, this verifies the CMS signature using
        ``openssl cms -verify -inform DER -CAfile <ca_file> -purpose any``
        (never ``-noverify``) and parses the verified output plist.
      - When ``ca_file`` is ``None``, this fails closed unless
        ``allow_metadata_only=True`` is explicitly passed. Metadata-only mode
        extracts and checks plist fields WITHOUT cryptographic signature
        verification and must not be used to trust untrusted profile bytes.

    Metadata checks enforced in both modes:
      - Non-expired ``ExpirationDate`` (``ExpirationDate > now``)
      - Non-empty ``UUID`` (matching ``expected_uuid`` if supplied)
      - ``TeamIdentifier`` containing ``expected_team_id`` (if supplied)
      - ``Entitlements['application-identifier']`` matching ``expected_bundle_id``
        (exact ``<team>.<bundle_id>`` when ``expected_team_id`` is also set,
        otherwise exact suffix ``.<bundle_id>`` or wildcard ``.*``)
      - ``ProvisionedDevices`` containing ``expected_udid`` (if supplied)
    """
    ts = _normalize_utc(now)
    if not profile_bytes:
        raise RefreshError("Provisioning profile payload is empty")

    if ca_file is not None:
        with tempfile.TemporaryDirectory(prefix="inix-cms-") as tmp:
            in_cms = os.path.join(tmp, "embedded.mobileprovision")
            out_plist = os.path.join(tmp, "verified.plist")
            with open(in_cms, "wb") as fh:
                fh.write(profile_bytes)
            try:
                proc = subprocess.run(
                    [
                        openssl_bin, "cms", "-verify", "-inform", "DER",
                        "-in", in_cms, "-out", out_plist,
                        "-CAfile", ca_file, "-no-CApath", "-no-CAstore",
                        "-purpose", "any",
                    ],
                    capture_output=True,
                    check=False,
                    timeout=30,
                )
            except subprocess.TimeoutExpired as exc:
                raise RefreshError("ERR_CMS_VERIFY_TIMEOUT: openssl cms -verify timed out") from exc
            if proc.returncode != 0:
                stderr = proc.stderr.decode("utf-8", errors="replace").strip()
                raise RefreshError(f"ERR_INVALID_CMS_SIGNATURE: {stderr or 'CMS verification failed'}")
            with open(out_plist, "rb") as fh:
                raw_plist = fh.read()
    elif allow_metadata_only:
        raw_plist = _extract_embedded_plist_bytes(profile_bytes)
    else:
        raise RefreshError(
            "ca_file is required for CMS cryptographic signature verification "
            "(pass allow_metadata_only=True only for explicit metadata-only inspection)"
        )

    try:
        plist = plistlib.loads(raw_plist)
    except Exception as exc:
        raise RefreshError(f"Provisioning profile plist is invalid: {exc}") from exc
    if not isinstance(plist, dict):
        raise RefreshError("Provisioning profile plist root must be a dict")

    uuid_val = plist.get("UUID")
    if not isinstance(uuid_val, str) or not uuid_val.strip():
        raise RefreshError("Provisioning profile missing required UUID")
    if expected_uuid is not None and uuid_val.strip() != expected_uuid:
        raise RefreshError(f"Provisioning profile UUID mismatch: got {uuid_val!r}, expected {expected_uuid!r}")

    team_ids = plist.get("TeamIdentifier")
    if not isinstance(team_ids, list) or not all(isinstance(t, str) and t.strip() for t in team_ids) or not team_ids:
        raise RefreshError("Provisioning profile missing required TeamIdentifier")
    if expected_team_id is not None and expected_team_id not in team_ids:
        raise RefreshError(
            f"Provisioning profile TeamIdentifier mismatch: {team_ids!r} does not contain {expected_team_id!r}"
        )

    if expected_bundle_id is not None:
        entitlements = plist.get("Entitlements")
        app_id = entitlements.get("application-identifier") if isinstance(entitlements, dict) else None
        if not isinstance(app_id, str) or not app_id.strip():
            raise RefreshError("Provisioning profile missing Entitlements.application-identifier")
        prefix_ok = False
        if expected_team_id is not None:
            prefix_ok = app_id in (f"{expected_team_id}.{expected_bundle_id}", f"{expected_team_id}.*")
        else:
            prefix_ok = app_id.endswith(f".{expected_bundle_id}") or app_id.endswith(".*")
        if not prefix_ok:
            raise RefreshError(
                f"Provisioning profile application-identifier mismatch: got {app_id!r} for bundle {expected_bundle_id!r}"
            )

    if expected_udid is not None:
        devices = plist.get("ProvisionedDevices")
        if not isinstance(devices, list) or expected_udid not in devices:
            raise RefreshError(
                f"Provisioning profile ProvisionedDevices does not include UDID {expected_udid!r}"
            )

    exp = plist.get("ExpirationDate")
    if not isinstance(exp, datetime.datetime):
        raise RefreshError("Provisioning profile missing valid ExpirationDate")
    exp_utc = _normalize_utc(exp)
    if ts >= exp_utc:
        raise RefreshError(
            f"ERR_PROFILE_EXPIRED: profile expired at {exp_utc.isoformat()} (now={ts.isoformat()})"
        )
    return exp_utc


class RefreshEngine:
    """Evaluates expiry thresholds, fetches fresh profiles, and re-signs atomically."""

    def __init__(
        self,
        *,
        anisette_client: AnisetteClient,
        devservices_factory: Callable[[Mapping[str, str]], DevServicesClient],
        resign_fn: ResignFn,
        profile_verifier: ProfileVerifierFn | None = None,
        allow_unverified_profile: bool = False,
        refresh_before_expiry: datetime.timedelta = DEFAULT_REFRESH_BEFORE_EXPIRY,
        clock: ClockFn | None = None,
        event_handler: EventHandler | None = None,
    ) -> None:
        if refresh_before_expiry < datetime.timedelta(0):
            raise ValueError("refresh_before_expiry must be non-negative")
        if profile_verifier is None and not allow_unverified_profile:
            raise RefreshError(
                "profile_verifier is required by default (pass allow_unverified_profile=True only to opt out explicitly)"
            )
        self.anisette_client = anisette_client
        self.devservices_factory = devservices_factory
        self.resign_fn = resign_fn
        self.profile_verifier = profile_verifier
        self.allow_unverified_profile = allow_unverified_profile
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
            try:
                self.event_handler(event)
            except Exception:
                pass

    def should_refresh(self, record: AppRecord, now: datetime.datetime) -> bool:
        """Return True when ``now`` is within ``refresh_before_expiry`` of expiration."""
        return (_normalize_utc(record.expiration_date) - _normalize_utc(now)) <= self.refresh_before_expiry

    def refresh_app(self, bundle_id: str, now: datetime.datetime | None = None) -> RefreshEvent:
        """Attempt an atomic refresh for a single registered app."""
        ts = _normalize_utc(now or self.clock())
        record = self._apps[bundle_id]
        current_expiry = _normalize_utc(record.expiration_date)
        if not self.should_refresh(record, ts):
            ev = RefreshEvent(
                kind="skipped_not_due",
                bundle_id=bundle_id,
                timestamp=ts,
                message=f"profile valid until {current_expiry.isoformat()}",
                expiration_date=current_expiry,
            )
            self._emit(ev)
            return ev

        original_bytes: bytes | None = None
        original_mode: int | None = None
        staged_ipa: str | None = None

        events_to_emit: list[RefreshEvent] = []
        result_event: RefreshEvent

        try:
            if os.path.isfile(record.ipa_path):
                original_mode = stat.S_IMODE(os.stat(record.ipa_path).st_mode)
                with open(record.ipa_path, "rb") as fh:
                    original_bytes = fh.read()

            parent = os.path.dirname(os.path.abspath(record.ipa_path))
            fd, staged_ipa = tempfile.mkstemp(prefix=".inix-resign-", suffix=".ipa", dir=parent)
            os.close(fd)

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
            if verified_expiry is not None:
                if resigned_expiry != verified_expiry:
                    raise RefreshError(
                        f"verified profile expiry ({verified_expiry.isoformat()}) does not match "
                        f"re-signer reported expiry ({resigned_expiry.isoformat()})"
                    )
                new_expiration = verified_expiry
            else:
                new_expiration = resigned_expiry

            if new_expiration <= ts:
                raise RefreshError(
                    f"refreshed profile is already expired ({new_expiration.isoformat()} <= {ts.isoformat()})"
                )
            if new_expiration <= current_expiry:
                raise RefreshError(
                    f"refreshed profile expiration did not advance "
                    f"({new_expiration.isoformat()} <= {current_expiry.isoformat()})"
                )
            if not os.path.isfile(staged_ipa) or os.path.getsize(staged_ipa) == 0:
                raise RefreshError("re-sign callback did not produce a non-empty staged .ipa")

            if original_mode is not None:
                os.chmod(staged_ipa, original_mode)
            os.replace(staged_ipa, record.ipa_path)
        except Exception as exc:
            # Atomic rollback: clean staged output and guarantee original bytes/mode remain intact.
            if staged_ipa is not None and os.path.exists(staged_ipa):
                try:
                    os.unlink(staged_ipa)
                except OSError:
                    pass
            restore_err: str | None = None
            if original_bytes is not None:
                try:
                    with open(record.ipa_path, "rb") as fh:
                        current = fh.read()
                except OSError:
                    current = b""
                if current != original_bytes:
                    try:
                        _atomic_replace_bytes(record.ipa_path, original_bytes, mode=original_mode)
                    except OSError as r_exc:
                        restore_err = str(r_exc)

            reason = str(exc) if restore_err is None else f"{exc} (rollback restore failed: {restore_err})"
            record.last_error = reason
            warn = RefreshEvent(
                kind="expiry_warning",
                bundle_id=bundle_id,
                timestamp=ts,
                message=f"renewal failed; existing app preserved until {current_expiry.isoformat()}: {reason}",
                expiration_date=current_expiry,
            )
            result_event = RefreshEvent(
                kind="refresh_failed_rollback",
                bundle_id=bundle_id,
                timestamp=ts,
                message=reason,
                expiration_date=current_expiry,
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
