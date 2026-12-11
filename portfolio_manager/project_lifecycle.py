"""Persistent project-phase transitions and independent completion receipts.

Use through normal Codex chats, not automatic background execution. This CLI
changes local files only. It never publishes, pays, advertises or pushes to GitHub.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
from urllib.parse import urlsplit

from business_portfolio.tools.build_browser import parse_project, project_record_path, linked_input
from business_portfolio.tools.income_models import income_model, PRODUCT, CONTENT
from .workspace import context_path

from business_portfolio.tools.project_workflow import (
    VERSION, PHASE_1, PHASE_2, PHASE_3, PHASE_4, COMPLETE, PHASES,
    RESEARCH_KEYS, phase_of, upgrade_record,
)

PHASE_LABELS = {PHASE_1: "Research", PHASE_2: "Build & Test",
                PHASE_3: "Release", PHASE_4: "Marketing", COMPLETE: "Complete"}


def project_phase(metadata: dict) -> str:
    return phase_of(metadata)


def record_path(repo: Path, selection: str | Path) -> Path:
    repo = Path(repo).resolve(strict=True)
    candidate = context_path(repo, selection)
    if candidate.is_dir():
        candidate = context_path(repo, candidate / "project.md")
    if not candidate.is_file() or not project_record_path(candidate):
        raise ValueError("Select a canonical project.md or legacy projects/*.md record.")
    if not candidate.is_relative_to(repo / "business_portfolio" / "niches"):
        raise ValueError("Project record must be inside the active business niches.")
    return candidate


def _url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() for c in value):
        raise ValueError("Links must be public HTTP(S) URLs without whitespace.")
    parts = urlsplit(value)
    if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password:
        raise ValueError("Links must use HTTP(S) without embedded credentials.")
    return value


def _urls(values) -> list[str]:
    result = []
    for value in values:
        cleaned = _url(value)
        if cleaned not in result:
            result.append(cleaned)
    return result


@contextmanager
def _single_writer(folder: Path):
    lock = folder / ".project-phase.lock"
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise ValueError("Project phase is being updated by another chat.") from error
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    candidate = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n",
                                         dir=path.parent, delete=False) as stream:
            candidate = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(candidate, path)
    finally:
        if candidate is not None:
            candidate.unlink(missing_ok=True)


def read_completions(repo: Path) -> list[dict]:
    """Snapshots are independent of the original project directory."""
    base = Path(repo).resolve() / "business_portfolio" / "completed_projects"
    results = []
    if not base.is_dir() or linked_input(base):
        return results
    for path in sorted(base.glob("*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or data.get("id") != path.stem or
                    data.get("project_phase") != COMPLETE or not isinstance(data.get("title"), str)):
                continue
            results.append({**data, "path": path.as_posix()})
        except (OSError, ValueError, TypeError):
            continue
    return results


def recover_completion(repo: Path, selection: str | Path) -> dict:
    """Reconcile an interrupted standalone completion or reopen using exact hashes.

    The durable completion receipt is also the prepared-write journal. Recovery
    never repeats publication or guesses whether a changed record is complete.
    """
    repo = Path(repo).resolve(strict=True)
    path = record_path(repo, selection)
    with _single_writer(repo / 'business_portfolio'):
        current = path.read_bytes()
        meta, _ = parse_project(current.decode('utf-8'), str(path))
        ident = meta.get('id')
        if not isinstance(ident, str) or not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', ident):
            raise ValueError('Invalid project ID.')
        receipt_path = context_path(repo, repo / 'business_portfolio/completed_projects' / (ident + '.json'))
        raw_receipt = receipt_path.read_bytes()
        receipt = json.loads(raw_receipt.decode('utf-8'))
        if (receipt.get('id') != ident or receipt.get('project_phase') != COMPLETE or
                receipt.get('source_project') != path.relative_to(repo).as_posix()):
            raise ValueError('Completion receipt does not match the selected project.')
        snapshot = receipt.get('completed_record')
        if isinstance(snapshot, str):
            prepared = snapshot.encode('utf-8')
            if hashlib.sha256(prepared).hexdigest() != receipt.get('completed_record_sha256'):
                raise ValueError('The prepared completion snapshot changed; review it before recovery.')
            prepared_meta, _ = parse_project(snapshot)
            if prepared_meta.get('id') != ident or project_phase(prepared_meta) != COMPLETE:
                raise ValueError('Invalid prepared completion record.')
            if current == prepared:
                return {'id': ident, 'project_phase': COMPLETE, 'snapshot': str(receipt_path), 'recovered': False}
            if hashlib.sha256(current).hexdigest() == receipt.get('original_record_sha256'):
                from business_portfolio.tools import build_browser
                records = build_browser.load_portfolio(repo / 'business_portfolio')['records']
                if any(record.get('parent_project') == ident and project_phase(record) != COMPLETE
                       and record.get('continues_after_parent') is not True for record in records):
                    raise ValueError('Finish nested projects before recovering this completion.')
                _atomic_text(path, snapshot)
                return {'id': ident, 'project_phase': COMPLETE, 'snapshot': str(receipt_path), 'recovered': True}
        # Reopening preserves the old receipt before writing the new record. If
        # interrupted before unlink, the exact archived receipt proves the intent.
        digest = hashlib.sha256(raw_receipt).hexdigest()
        archive_relative = f'business_portfolio/completed_projects/history/{ident}/{digest}.json'
        history = meta.get('completion_history', [])
        if project_phase(meta) != COMPLETE and isinstance(history, list) and any(
                isinstance(item, dict) and item.get('path') == archive_relative and item.get('sha256') == digest
                for item in history):
            archived = context_path(repo, archive_relative)
            if archived.read_bytes() != raw_receipt:
                raise ValueError('The archived completion changed; review it before recovery.')
            receipt_path.unlink()
            return {'id': ident, 'project_phase': project_phase(meta), 'snapshot': None, 'recovered': True}
        raise ValueError('The project changed after the completion snapshot; recovery will not overwrite it.')


def _archive_completion(repo: Path, ident: str, original: bytes, receipt: dict) -> dict:
    """Retain an immutable previous completion when finite work is reopened."""
    directory = repo / 'business_portfolio'
    for part in ('completed_projects', 'history', ident):
        directory = directory / part
        if directory.exists() or directory.is_symlink():
            if not directory.is_dir() or linked_input(directory):
                raise ValueError('Completion history storage is unsafe.')
        else:
            directory.mkdir()
    digest = hashlib.sha256(original).hexdigest()
    target = directory / (digest + '.json')
    if target.exists() or target.is_symlink():
        if linked_input(target) or not target.is_file() or target.read_bytes() != original:
            raise ValueError('A retained completion snapshot changed. Review it before reopening.')
    else:
        with target.open('xb') as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
    return {'path': target.relative_to(repo).as_posix(), 'sha256': digest,
            'completed_at': receipt.get('completed_at')}


def _outcome_evidence(repo: Path, record: Path, value: str) -> dict:
    """Verify a sanitized local evidence reference, not the external claim.

    Keep only a safe relative path and hash in the durable receipt. No raw
    statements, private account links, or personal data belong in this file.
    """
    if not isinstance(value, str) or "\\" in value or not value.strip():
        raise ValueError("Non-product completion requires a sanitized work/ outcome evidence file.")
    rel = PurePosixPath(value)
    if rel.is_absolute() or len(rel.parts) < 2 or rel.parts[0] != "work" or ".." in rel.parts:
        raise ValueError("Outcome evidence must be a project-owned relative work/ file.")
    target = record.parent
    for part in rel.parts:
        target = target / part
        if not target.exists() or linked_input(target):
            raise ValueError("Outcome evidence is missing or linked.")
    if (not target.is_file() or target.suffix.lower() not in {".md", ".txt"} or
            target.stat().st_size > 1_000_000 or not target.resolve().is_relative_to(record.parent.resolve() / "work")):
        raise ValueError("Outcome evidence must be a regular sanitized Markdown/text file under work/.")
    raw = target.read_bytes()
    try:
        if not raw.decode("utf-8").strip():
            raise ValueError("Outcome evidence cannot be empty.")
    except UnicodeDecodeError as exc:
        raise ValueError("Outcome evidence must be UTF-8 text.") from exc
    return {"path": target.relative_to(repo).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest()}


def set_phase(repo: Path, selection: str | Path, phase: str, *,
              description: str | None = None, sale_urls=(),
              marketing_urls=(), other_urls=(), actor: str = "user",
              evidence: str | None = None, title: str | None = None,
              outcome_evidence: str | None = None, accounts=None,
              expected_sha256: str | None = None, verified_public_results=None,
              verified_adaptive_results=None) -> dict:
    """Apply one handoff; execution transitions belong to the Codex work prompt.

    ``actor`` identifies the caller for the audit trail, not an authorization
    credential. Normal tool permissions still apply. Evidence is a factual
    checkpoint reference/summary, not a substitute for inspecting the work.
    """
    if phase not in PHASES:
        raise ValueError("Choose working_phase_1 through working_phase_4, or complete.")
    if actor not in {"user", "codex"}:
        raise ValueError("Phase actor must be user or codex.")
    repo = Path(repo).resolve(strict=True)
    path = record_path(repo, selection)
    with _single_writer(repo / "business_portfolio"):
        original_bytes = path.read_bytes()
        if expected_sha256 is not None and hashlib.sha256(original_bytes).hexdigest() != expected_sha256:
            raise ValueError("Project record changed before the verified phase handoff.")
        raw = original_bytes.decode("utf-8").replace("\r\n", "\n")
        meta, body = parse_project(raw, str(path))
        ident = meta.get("id")
        if not isinstance(ident, str) or not re.fullmatch(r"[A-Z][A-Z0-9_-]*-[0-9]{3,}", ident):
            raise ValueError("Invalid project ID.")
        pending = repo / "business_portfolio/.local/account_completions" / ident / "completion.json"
        if pending.is_file():
            raise ValueError("Resume the pending handoff with recover-account-completion.")
        meta, body = upgrade_record(meta, body)
        old = project_phase(meta)
        model = income_model(meta)
        old_number, new_number = PHASES.index(old), PHASES.index(phase)
        if new_number > old_number + 1:
            raise ValueError(f"Invalid phase transition from {old} to {phase}.")
        advancing = new_number > old_number
        if advancing and old == PHASE_1:
            raise ValueError("Paste a verified Phase 1b project record to advance to Phase 2.")
        if advancing and old in {PHASE_2, PHASE_3, PHASE_4}:
            if actor == "codex":
                if not isinstance(evidence, str) or not evidence.strip():
                    raise ValueError("Execution handoff requires factual completion evidence in --evidence.")
            elif old in {PHASE_2, PHASE_3} and new_number == old_number + 1:
                evidence = ("MANUAL OVERRIDE — previous phase NOT VERIFIED. "
                            "Preserve outstanding tasks, artifacts, URLs and blockers; "
                            "reconcile prerequisites before new release/marketing actions."
                            + (" Owner note: " + evidence.strip() if isinstance(evidence, str) and evidence.strip() else ""))
            else:
                raise ValueError("Only Codex can verify Phase 4 completion.")
        if title is not None:
            if actor != "codex" or old != PHASE_2:
                raise ValueError("Codex may assign the finished product name during Phase 2.")
            if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
                raise ValueError("The project title must contain 1 to 200 characters.")
            if title.strip().lower() == "empty project":
                raise ValueError("Choose an appropriate product name, not Empty project.")
            meta["title"] = title.strip()
        if advancing and old == PHASE_2 and (
                not str(meta.get("title", "")).strip() or
                str(meta.get("title", "")).strip().lower() == "empty project"):
            raise ValueError("Phase 2 must assign an appropriate product name before release." if model == PRODUCT else
                             "Phase 2 must assign an appropriate opportunity name before execution.")
        if verified_public_results is not None:
            from .public_execution import validate_targets, PHASE_KEYS, public_url
            if actor != 'codex' or not advancing or old not in PHASE_KEYS:
                raise ValueError('Public result records require a verified execution handoff.')
            targets = validate_targets(meta.get('execution_targets'))[PHASE_KEYS[old]]
            if len(targets) != len(verified_public_results):
                raise ValueError('Every accepted target requires a verified result.')
            for target, result in zip(targets, verified_public_results):
                if result.get('platform') != target['platform'] or not re.fullmatch(r'[0-9a-f]{64}', result.get('sha256', '')):
                    raise ValueError('Public result does not match the approved target.')
                public_url(result['url'], target)
            meta.setdefault('verified_public_results', {})[PHASE_KEYS[old]] = verified_public_results
        if verified_adaptive_results is not None:
            from .adaptive_plan import plans_for, PHASES as ADAPTIVE_PHASES
            from .public_execution import public_url
            if actor != 'codex' or not advancing or old not in ADAPTIVE_PHASES:
                raise ValueError('Adaptive receipts require a verified execution phase handoff.')
            plans = plans_for(meta, old, hashlib.sha256(original_bytes).hexdigest())
            if len(plans) != len(verified_adaptive_results):
                raise ValueError('Every approved milestone needs a verified result.')
            for plan, result in zip(plans, verified_adaptive_results):
                spec = plan['verification']['spec']
                if (result.get('id') != plan['id'] or result.get('kind') != spec['kind']
                        or not re.fullmatch(r'[0-9a-f]{64}',result.get('sha256',''))
                        or set(result.get('manifest',{})) != set(spec.get('outputs',[]))
                        or any(not re.fullmatch(r'[0-9a-f]{64}',sha) for sha in result['manifest'].values())):
                    raise ValueError('Adaptive result does not match the approved milestone.')
                if spec['kind'] == 'delivery' and spec['target']['mode'] == 'public':
                    public_url(result.get('url'), spec['target'])
                elif 'url' in result:
                    raise ValueError('Private delivery URLs must remain outside public records.')
            meta.setdefault('verified_adaptive_results', {})[old] = verified_adaptive_results
        completion = repo / "business_portfolio" / "completed_projects" / (meta["id"] + ".json")
        if completion.parent.exists() and (not completion.parent.is_dir() or linked_input(completion.parent)):
            raise ValueError('Completion storage is unsafe.')
        if old == COMPLETE and phase != COMPLETE:
            # A demoted project must no longer appear in Completed Projects.
            # Only revoke a receipt that belongs to the exact canonical record.
            if not completion.is_file() or completion.is_symlink():
                raise ValueError("Completion receipt is missing or unsafe; cannot demote.")
            previous_completion = completion.read_bytes()
            existing = json.loads(previous_completion.decode('utf-8'))
            if (existing.get("id") != meta["id"] or
                    existing.get("source_project") != path.relative_to(repo).as_posix() or
                    existing.get("project_phase") != COMPLETE):
                raise ValueError("Completion receipt does not match the selected project.")
            snapshots = meta.setdefault('completion_history', [])
            if not isinstance(snapshots, list):
                raise ValueError('Completion history is invalid; review it before reopening.')
            snapshot = _archive_completion(repo, ident, previous_completion, existing)
            if snapshot not in snapshots:
                snapshots.append(snapshot)
        if phase == COMPLETE:
            if old not in {PHASE_4, COMPLETE}:
                raise ValueError("Completion requires verified Phase 4 initial review.")
            if actor != "codex":
                raise ValueError("Codex marks Complete after verifying applicable execution and review evidence.")
            if not isinstance(description, str) or not description.strip():
                raise ValueError("Completion requires a short, factual project description.")
            sale = _urls(sale_urls)
            marketing = _urls(marketing_urls)
            other = _urls(other_urls)
            proof = None
            if model == PRODUCT:
                if not sale and not other:
                    raise ValueError("Completion requires at least one verified sale, download or delivery link.")
                if not marketing:
                    raise ValueError("Completion requires at least one verified marketing link.")
            else:
                if not isinstance(evidence, str) or not evidence.strip():
                    raise ValueError("Non-product completion requires factual execution and initial review evidence.")
                proof = _outcome_evidence(repo, path, outcome_evidence)
                if model == CONTENT and not sale and not other:
                    raise ValueError("Content completion requires a verified public content/access link.")
            if completion.exists():
                raise ValueError("Completed project already has a snapshot. Use recover-completion if the handoff was interrupted.")
            receipt = {
                "schema_version": 1,
                "id": meta["id"],
                "title": meta["title"],
                "description": description.strip()[:2000],
                "project_phase": COMPLETE,
                "completed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "sale_links": sale,
                "marketing_links": marketing,
                "other_links": other,
                "source_project": path.relative_to(repo).as_posix(),
                "niche_id": meta['niche_id'],
                "niche_path": meta['niche_path'],
                "parent_id": meta.get('parent_id', meta.get('parent_project') or meta.get('account_id')),
                "parent_project": meta.get("parent_project"),
                "income_model": model,
                "artifact_directory": (path.parent / 'work').relative_to(repo).as_posix(),
                "original_record_sha256": hashlib.sha256(original_bytes).hexdigest(),
            }
            for field in ('created_date', 'due_date', 'deadline_timezone', 'priority',
                          'estimated_effort_hours', 'effort_estimate_source', 'completion_history'):
                if field in meta:
                    receipt[field] = meta[field]
            for field in ("platform_tags", "platforms_proposed", "platforms_approved",
                          "platforms_supported", "platforms_verified"):
                if isinstance(meta.get(field), list):
                    receipt[field] = [tag for tag in meta[field] if isinstance(tag, str)]
            if isinstance(meta.get("discovery_key"), str):
                receipt["discovery_key"] = meta["discovery_key"]
            if proof is not None:
                receipt["outcome_evidence"] = proof
                receipt["completion_scope"] = "Verified initial execution and review only; future returns are not verified."
        else:
            receipt = None
        meta["project_phase"] = phase
        meta["workflow_version"] = VERSION
        if phase == PHASE_1 and old != PHASE_1:
            meta["research_verification"] = {key: "unreviewed" for key in RESEARCH_KEYS}
        if old != phase:
            history = meta.setdefault("phase_history", [])
            if not isinstance(history, list):
                raise ValueError("Project phase_history must be a list.")
            history.append({"from": old, "to": phase, "actor": actor, "workflow_version": VERSION,
                            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            "evidence": evidence.strip() if isinstance(evidence, str) else
                            "Phase reopened for review."})
        updated = "---\n" + json.dumps(meta, ensure_ascii=False, indent=2) + "\n---\n\n" + body.rstrip() + "\n"
        if receipt is not None:
            # The public record already excludes private account data. Preserve its
            # research, evidence and decisions even if the original is later removed.
            receipt['completed_record'] = updated
            receipt['completed_record_sha256'] = hashlib.sha256(updated.encode('utf-8')).hexdigest()
        if path.read_bytes() != original_bytes:
            raise ValueError("Project was edited by another chat; reload before changing phase.")
        if receipt is not None:
            from business_portfolio.tools import build_browser
            from business_portfolio.tools.project_ownership import account_owner
            catalog = build_browser.load_portfolio(repo / "business_portfolio")
            records = {item["id"]: item for item in catalog["records"]}
            owner = account_owner(meta, records)
            children = [item["id"] for item in records.values()
                        if item.get("parent_project") == meta["id"] and project_phase(item) != COMPLETE
                        and item.get("continues_after_parent") is not True]
            if children:
                raise ValueError("Finish nested projects before completing this project: " + ", ".join(children))
            if owner:
                from .account_completion import complete_locked, installed_accounts
                accounts = accounts if accounts is not None else installed_accounts(repo)
                prior_receipts = accounts.completed_projects(owner)
            else:
                prior_receipts = read_completions(repo)
            direct_children = [item for item in prior_receipts if item.get('parent_project') == ident]
            if direct_children:
                receipt['completed_children'] = [
                    {key: item[key] for key in ('id', 'title', 'description', 'completed_at',
                                                'sale_links', 'marketing_links', 'other_links',
                                                'outcome_evidence') if key in item}
                    for item in direct_children]
            if owner:
                expected = hashlib.sha256(original_bytes).hexdigest()
                return complete_locked(repo, path, meta, owner, receipt, updated, accounts,
                                       expected_sha256=expected)
        if receipt is not None:
            # Create snapshot first, never overwrite an existing completed receipt.
            completion.parent.mkdir(parents=True, exist_ok=True)
            with completion.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        try:
            _atomic_text(path, updated)
            if old == COMPLETE and phase != COMPLETE:
                try:
                    completion.unlink()
                except OSError:
                    _atomic_text(path, raw)
                    raise
        except BaseException:
            if receipt is not None:
                completion.unlink(missing_ok=True)
            raise
        return {"id": meta["id"], "project_phase": phase, "snapshot": str(completion) if receipt else None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("set-phase", "list-completed", "recover-account-completion", "recover-completion"))
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--project", help="project.md path (or its project folder) relative to the checkout")
    parser.add_argument("--phase", choices=PHASES)
    parser.add_argument("--actor", choices=("user", "codex"), default="user")
    parser.add_argument("--workflow-version", type=int, choices=(VERSION,), help="Required for set-phase; prevents obsolete prompts changing a new phase.")
    parser.add_argument("--evidence", help="Factual checkpoint/evidence summary required for Codex handoffs")
    parser.add_argument("--title", help="Appropriate product name assigned by Codex during Phase 2")
    parser.add_argument("--description", help="Required factual description when completing")
    parser.add_argument("--sale-url", action="append", default=[], help="Public store or purchase URL")
    parser.add_argument("--marketing-url", action="append", default=[], help="Public promotion URL")
    parser.add_argument("--other-url", action="append", default=[], help="Other relevant public URL")
    parser.add_argument("--outcome-evidence", help="Sanitized non-product execution/review report, relative to project work/")
    parser.add_argument("--project-id", help="Stable project ID of an interrupted account completion")
    parser.add_argument("--account-state", type=Path, help="Alternate Portfolio Manager state directory")
    args = parser.parse_args(argv)
    try:
        if args.command == "list-completed":
            result = read_completions(args.repo)
        elif args.command == 'recover-completion':
            if not args.project:
                parser.error('recover-completion requires --project')
            result = recover_completion(args.repo, args.project)
        elif args.command == "recover-account-completion":
            from .account_completion import finish_locked, installed_accounts
            repo = args.repo.resolve(strict=True)
            with _single_writer(repo / "business_portfolio"):
                result = finish_locked(repo, args.project_id, installed_accounts(repo, args.account_state))
        elif not args.project or not args.phase:
            parser.error("set-phase requires --project and --phase")
        elif args.workflow_version != VERSION:
            parser.error("Copy the current execution prompt: set-phase requires --workflow-version 3.")
        else:
            accounts = None
            if args.account_state is not None and args.phase == COMPLETE:
                from .account_completion import installed_accounts
                accounts = installed_accounts(args.repo, args.account_state)
            result = set_phase(args.repo, args.project, args.phase,
                               description=args.description, sale_urls=args.sale_url,
                               marketing_urls=args.marketing_url, other_urls=args.other_url,
                               actor=args.actor, evidence=args.evidence, title=args.title,
                               outcome_evidence=args.outcome_evidence, accounts=accounts)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as error:
        parser.exit(1, f"Project phase update failed: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
