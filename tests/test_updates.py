"""Applied code, rather than downloaded files or a hidden offer, resolves updates."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import asyncio
import importlib
import importlib.util
import json

import pytest


NOW = datetime(2026, 11, 8, 18, tzinfo=timezone.utc)
ENTITY_ID = "update.test_water_treatment"
REPOSITORY = "NikaSir/ha-water-treatment"
OFFERED_REF = "abc1234"
FINGERPRINT = "492c3117972aa48147a3b34f35ad3b1890afabd446da7fb315997b72529375a2"


def api():
    name = "custom_components.nikas_notifications.updates"
    assert importlib.util.find_spec(name) is not None, "Update adapter is not implemented"
    return importlib.import_module(name)


def manifest(**changes):
    result = {
        "schema_version": 1,
        "version": "0.2.0-beta008",
        "fingerprint": FINGERPRINT,
        "files": {"__init__.py": "a" * 64, "manifest.json": "b" * 64},
        "offered_ref": OFFERED_REF,
        "repository": REPOSITORY,
    }
    result.update(changes)
    return result


def runtime(**changes):
    result = {
        "domain": "water_treatment", "instance_id": "test-source",
        "process_session": "this-process", "load_generation": "this-load",
        "version": "0.2.0-beta008", "fingerprint": FINGERPRINT,
        "verified": True, "loaded_at": (NOW - timedelta(minutes=1)).isoformat(),
    }
    result.update(changes)
    return result


def evaluate(state="on", *, previous=None, loaded=None, expected=None,
             entry_loaded=True, now=NOW, entity_id=ENTITY_ID, **attrs):
    attributes = {
        "installed_version": "def5678", "latest_version": OFFERED_REF,
        "in_progress": False, "provider": "marketplace",
    }
    attributes.update(attrs)
    return api().evaluate_update(
        entity_id, state, attributes, previous, loaded, expected,
        process_session="this-process", entry_loaded=entry_loaded, now=now,
    )


def offered():
    return evaluate()["target"]


def test_known_on_opens_an_offer_without_claiming_it_is_applied():
    result = evaluate()
    observation = result["observation"]
    assert observation["state"] == "active"
    assert observation["quality"] == "verified"
    assert observation["object_key"] == ENTITY_ID
    assert observation["condition_key"] == "update_available"
    assert "resolution" not in observation
    assert result["target"]["offered_ref"] == OFFERED_REF
    assert result["needs_manifest"] is True
    importlib.import_module("custom_components.nikas_notifications.protocol").validate_observation(observation)


@pytest.mark.parametrize("state,attrs", [
    ("off", {}), ("unknown", {}), ("unavailable", {}),
    ("on", {"latest_version": None}),
    ("on", {"installed_version": "unknown"}),
    ("on", {"installed_version": OFFERED_REF}),
])
def test_no_prior_offer_is_not_invented_from_hidden_or_incomplete_state(state, attrs):
    result = evaluate(state, **attrs)
    assert result["observation"]["state"] != "active"
    assert result["target"] is None
    assert "resolution" not in result["observation"]


@pytest.mark.parametrize("state,attrs", [
    ("off", {}),
    ("off", {"skipped_version": OFFERED_REF}),
    ("unknown", {}), ("unavailable", {}),
    ("on", {"latest_version": None}),
    ("off", {"latest_version": "withdrawn-ref"}),
    ("on", {"in_progress": False}),
])
def test_skip_disappearance_or_ended_progress_never_resolves(state, attrs):
    previous = offered()
    before = deepcopy(previous)
    result = evaluate(state, previous=previous, **attrs)
    assert result["target"]["offered_ref"] == OFFERED_REF
    assert result["target"]["resolved"] is False
    assert "resolution" not in result["observation"]
    assert previous == before


def test_downloaded_version_equality_without_live_runtime_stays_unresolved():
    result = evaluate("off", previous=offered(), expected=manifest(),
                      installed_version=OFFERED_REF)
    assert result["target"]["resolved"] is False
    assert "resolution" not in result["observation"]
    assert result["reason"] == "runtime_unavailable"


def test_exact_loaded_build_resolves_with_stable_auditable_evidence():
    result = evaluate("off", previous=offered(), loaded=runtime(), expected=manifest(),
                      installed_version=OFFERED_REF)
    observation = result["observation"]
    evidence = observation["resolution"]
    assert observation["state"] == "inactive"
    assert observation["quality"] == "verified"
    assert evidence["kind"] == "update_applied"
    assert evidence["subject_id"] == ENTITY_ID
    assert evidence["details"]["fingerprint"] == FINGERPRINT
    assert evidence["details"]["process_session"] == "this-process"
    assert result["target"]["resolved"] is True
    again = evaluate("off", previous=result["target"], loaded=runtime(), expected=manifest(),
                     installed_version=OFFERED_REF, now=NOW + timedelta(minutes=1))
    assert again["observation"]["resolution"]["evidence_id"] == evidence["evidence_id"]
    assert again["observation"]["condition_revision"] == observation["condition_revision"]
    importlib.import_module("custom_components.nikas_notifications.protocol").validate_observation(observation)


@pytest.mark.parametrize("change", [
    {"domain": "unrelated"}, {"instance_id": ""},
    {"process_session": "previous-process"}, {"load_generation": ""},
    {"verified": False}, {"verified": 1},
    {"version": "0.2.0-beta007"}, {"fingerprint": "f" * 64},
    {"loaded_at": None}, {"loaded_at": "2026-11-08T17:00:00"},
    {"loaded_at": (NOW + timedelta(minutes=1)).isoformat()},
])
def test_stale_or_unverified_runtime_cannot_close(change):
    result = evaluate("off", previous=offered(), loaded=runtime(**change),
                      expected=manifest(), installed_version=OFFERED_REF)
    assert "resolution" not in result["observation"]
    assert result["target"]["resolved"] is False


def test_runtime_of_an_entry_not_loaded_cannot_close():
    result = evaluate("off", previous=offered(), loaded=runtime(),
                      expected=manifest(), entry_loaded=False,
                      installed_version=OFFERED_REF)
    assert "resolution" not in result["observation"]
    assert result["reason"] == "entry_not_loaded"


@pytest.mark.parametrize("progress", [True, 0, 100, None, "false"])
def test_only_explicit_false_progress_permits_resolution(progress):
    result = evaluate("off", previous=offered(), loaded=runtime(), expected=manifest(),
                      installed_version=OFFERED_REF, in_progress=progress)
    assert "resolution" not in result["observation"]


@pytest.mark.parametrize("expected", [
    None,
    manifest(fingerprint="f" * 64),
    manifest(offered_ref="unrelated-ref"),
    manifest(schema_version=True),
    manifest(files={}),
])
def test_unknown_or_wrong_manifest_mapping_cannot_close(expected):
    result = evaluate("off", previous=offered(), loaded=runtime(), expected=expected,
                      installed_version=OFFERED_REF)
    assert "resolution" not in result["observation"]
    assert result["target"]["resolved"] is False
    assert result["needs_manifest"] is True


def test_new_target_is_processed_before_old_target_could_close():
    previous = offered()
    result = evaluate(previous=previous, loaded=runtime(), expected=manifest(),
                      installed_version=OFFERED_REF, latest_version="fed9876")
    assert result["observation"]["state"] == "active"
    assert result["target"]["offered_ref"] == "fed9876"
    assert result["target"]["condition_revision"] == previous["condition_revision"] + 1
    assert "resolution" not in result["observation"]
    assert result["needs_manifest"] is True


def test_entity_rename_and_regular_refresh_preserve_offer_and_ack_revision():
    previous = offered()
    result = evaluate(previous=previous, entity_id="update.renamed_water_treatment",
                      now=NOW + timedelta(hours=1), in_progress=True)
    assert result["target"]["offered_ref"] == previous["offered_ref"]
    assert result["target"]["identity"] == previous["identity"]
    assert result["target"]["generation"] == previous["generation"]
    assert result["observation"]["condition_revision"] == previous["condition_revision"]


def test_a_new_occurrence_after_resolution_cannot_reuse_old_evidence():
    applied = evaluate("off", previous=offered(), loaded=runtime(), expected=manifest(),
                       installed_version=OFFERED_REF)
    reopened = evaluate(previous=applied["target"], now=NOW + timedelta(hours=1))
    assert reopened["target"]["resolved"] is False
    assert reopened["target"]["generation"] > applied["target"]["generation"]
    reapplied = evaluate("off", previous=reopened["target"], loaded=runtime(),
                         expected=manifest(), installed_version=OFFERED_REF,
                         now=NOW + timedelta(hours=2))
    assert reapplied["observation"]["resolution"]["evidence_id"] != applied["observation"]["resolution"]["evidence_id"]


def test_hacs_restart_text_neither_supplies_nor_blocks_runtime_evidence():
    attrs = {"installed_version": OFFERED_REF, "release_summary": "Restart pending"}
    pending = evaluate("off", previous=offered(), expected=manifest(), **attrs)
    assert "resolution" not in pending["observation"]
    applied = evaluate("off", previous=offered(), loaded=runtime(), expected=manifest(), **attrs)
    assert applied["observation"]["resolution"]["kind"] == "update_applied"


class HttpBody:
    def __init__(self, payload):
        self.payload = payload
        self.bytes_read = 0

    async def iter_chunked(self, size):
        for position in range(0, len(self.payload), size):
            chunk = self.payload[position:position + size]
            self.bytes_read += len(chunk)
            yield chunk


class HttpResponse:
    def __init__(self, payload=b"", *, status=200, headers=None, error=None):
        self.content = HttpBody(payload)
        self.status = status
        self.headers = headers or {}
        self.error = error

    async def __aenter__(self):
        if self.error:
            raise self.error
        return self

    async def __aexit__(self, *_):
        return False


class HttpSession:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []

    def get(self, url, **kwargs):
        self.requests.append((url, kwargs))
        return next(self.responses)


def raw_manifest(**changes):
    value = manifest(**changes)
    value.pop("offered_ref")
    value.pop("repository")
    return json.dumps(value, ensure_ascii=False).encode()


def resolver(monkeypatch, *responses):
    module = api()
    assert hasattr(module, "ManifestResolver"), "Manifest lookup is not implemented"
    session = HttpSession(*responses)
    monkeypatch.setattr(module, "async_get_clientsession", lambda hass: session)
    return module.ManifestResolver(object()), session


async def test_manifest_lookup_binds_an_exact_ref_and_caches_isolated_copies(monkeypatch):
    lookup, session = resolver(monkeypatch, HttpResponse(raw_manifest()))
    result = await lookup.async_get(REPOSITORY, OFFERED_REF)
    assert result["fingerprint"] == FINGERPRINT
    assert result["offered_ref"] == OFFERED_REF
    assert result["repository"] == REPOSITORY
    assert lookup.last_error is None
    request_url, options = session.requests[0]
    assert request_url == "https://api.github.com/repos/NikaSir/ha-water-treatment/contents/custom_components/water_treatment/notification_build.json?ref=abc1234"
    assert options["allow_redirects"] is False
    assert options["headers"]["Accept"] == "application/vnd.github.raw+json"
    assert 0 < options["timeout"].total <= 15
    assert "Authorization" not in options["headers"]
    result["files"]["__init__.py"] = "mutated by a caller"
    again = await lookup.async_get(REPOSITORY, OFFERED_REF)
    assert again["files"]["__init__.py"] == "a" * 64
    assert len(session.requests) == 1


async def test_git_branch_ref_is_encoded_as_one_query_value(monkeypatch):
    lookup, session = resolver(monkeypatch, HttpResponse(raw_manifest()))
    result = await lookup.async_get(REPOSITORY, "release/beta008")
    assert result["offered_ref"] == "release/beta008"
    assert session.requests[0][0].endswith("?ref=release%2Fbeta008")


@pytest.mark.parametrize("repository,ref", [
    ("https://other.example/repo", OFFERED_REF),
    ("owner/../repo", OFFERED_REF),
    ("owner/repo?token=secret", OFFERED_REF),
    (REPOSITORY, ""), (REPOSITORY, "../../secret"),
    (REPOSITORY, "main#fragment"), (REPOSITORY, "main\nsecret"),
])
async def test_invalid_target_never_makes_a_network_request(monkeypatch, repository, ref):
    lookup, session = resolver(monkeypatch)
    assert await lookup.async_get(repository, ref) is None
    assert session.requests == []
    assert lookup.last_error
    assert "secret" not in lookup.last_error


async def test_redirect_is_not_followed_or_treated_as_manifest(monkeypatch):
    response = HttpResponse(raw_manifest(), status=302, headers={"Location": "http://private.example/secret"})
    lookup, session = resolver(monkeypatch, response)
    assert await lookup.async_get(REPOSITORY, OFFERED_REF) is None
    assert len(session.requests) == 1
    assert "private" not in lookup.last_error
    assert response.content.bytes_read == 0


@pytest.mark.parametrize("response", [
    HttpResponse(b"not-json"),
    HttpResponse(raw_manifest(fingerprint="f" * 64)),
    HttpResponse(raw_manifest(files={})),
    HttpResponse(raw_manifest(schema_version=True)),
    HttpResponse(b'{"schema_version":1,"schema_version":2}'),
    HttpResponse(b"{" + b'"files":' + b"[" * 2000 + b"0" + b"]" * 2000 + b"}"),
    HttpResponse(error=TimeoutError("a private URL should not leak")),
    HttpResponse(status=403), HttpResponse(status=404),
])
async def test_invalid_or_failed_manifest_never_supplies_proof(monkeypatch, response):
    lookup, _ = resolver(monkeypatch, response)
    assert await lookup.async_get(REPOSITORY, OFFERED_REF) is None
    assert lookup.last_error
    assert "private" not in lookup.last_error


async def test_oversized_content_is_stopped_before_unbounded_read(monkeypatch):
    response = HttpResponse(b"x" * 2_000_000)
    lookup, _ = resolver(monkeypatch, response)
    assert await lookup.async_get(REPOSITORY, OFFERED_REF) is None
    assert response.content.bytes_read < 1_200_000
    assert lookup.last_error


async def test_oversized_content_length_is_rejected_without_read(monkeypatch):
    response = HttpResponse(b"unused", headers={"Content-Length": "2000000"})
    lookup, _ = resolver(monkeypatch, response)
    assert await lookup.async_get(REPOSITORY, OFFERED_REF) is None
    assert response.content.bytes_read == 0


async def test_failed_lookup_has_a_bounded_retry_interval(monkeypatch):
    lookup, session = resolver(monkeypatch, HttpResponse(status=404), HttpResponse(raw_manifest()))
    now = [1000.0]
    monkeypatch.setattr(api(), "monotonic", lambda: now[0])
    assert await lookup.async_get(REPOSITORY, OFFERED_REF) is None
    now[0] += 10
    assert await lookup.async_get(REPOSITORY, OFFERED_REF) is None
    assert len(session.requests) == 1
    now[0] += 60
    result = await lookup.async_get(REPOSITORY, OFFERED_REF)
    assert result["fingerprint"] == FINGERPRINT
    assert len(session.requests) == 2


async def test_cached_success_expires_and_cannot_mask_a_withdrawn_manifest(monkeypatch):
    lookup, session = resolver(monkeypatch, HttpResponse(raw_manifest()), HttpResponse(status=404))
    now = [1000.0]
    monkeypatch.setattr(api(), "monotonic", lambda: now[0])
    assert await lookup.async_get(REPOSITORY, OFFERED_REF) is not None
    now[0] += 3600
    assert await lookup.async_get(REPOSITORY, OFFERED_REF) is None
    assert len(session.requests) == 2


async def test_concurrent_reconciliations_share_one_manifest_request(monkeypatch):
    lookup, session = resolver(monkeypatch, HttpResponse(raw_manifest()))
    first, second = await asyncio.gather(
        lookup.async_get(REPOSITORY, OFFERED_REF), lookup.async_get(REPOSITORY, OFFERED_REF),
    )
    assert first["fingerprint"] == second["fingerprint"] == FINGERPRINT
    assert len(session.requests) == 1
