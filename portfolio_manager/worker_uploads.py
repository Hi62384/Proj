"""Bind managed worker upload proposals to the standard owner approval lease."""
from hashlib import sha256
import json
import re

from business_portfolio.tools.project_ownership import account_owner

from .coordinator import _safe_path


ACTION = 'Upload project artifact to its account'
TOOL_NAME = 'portfolio_request_upload'
TOOL = {'name': TOOL_NAME, 'type': 'function',
        'description': 'Propose an upload of a verified file from this task to an open account form. '
                       'The owner must separately approve. This tool never sends the file.',
        'inputSchema': {'type': 'object', 'properties': {
            key: {'type': 'string'} for key in ('path', 'form', 'reason')},
            'required': ['path', 'form', 'reason'], 'additionalProperties': False}}


class WorkerUploads:
    def __init__(self, coordinator, browsers, drafts):
        self.coordinator = coordinator
        self.browsers = browsers
        self.drafts = drafts

    def owner(self, claim):
        records, _ = self.coordinator._catalog()
        record = records.get(claim['project_id'])
        return account_owner(record, records) if record else None

    def available_account(self, claim):
        if self.coordinator.db_path.is_relative_to(self.coordinator.repo):
            return None
        account = self.owner(claim)
        return account if account and self.browsers.status(account) == 'open' else None

    def propose(self, account, workspace, args, forms):
        keys = {'path', 'form', 'reason'}
        if (not isinstance(args, dict) or set(args) != keys
                or not all(isinstance(value, str) for value in args.values())
                or args['path'] not in self.drafts or args['form'] not in forms
                or not 1 <= len(args['reason'].strip()) <= 500):
            raise ValueError('Choose this task’s staged artifact and the exact account upload form.')
        destination, field = forms[args['form']]
        evidence = workspace.evidence(args['path'])
        review = self.browsers.stage_worker_upload(account, destination=destination,
                                                   field=field, path=evidence['path'],
                                                   preview=True).result(timeout=30)
        if review['sha256'] != evidence['sha256']:
            raise ValueError('The staged project file changed. Verify it again.')
        scope = {key: review[key] for key in ('destination', 'field', 'file', 'bytes', 'sha256', 'csrf')}
        scope.update(account=account, method='POST')
        binding = {**scope, 'source': args['path'], 'run': workspace.run_dir.name}
        return json.dumps(scope, indent=2), binding

    def resume(self, worker_id, claim, cancelled):
        response = next((item for item in claim['human_responses']
                         if item['action'] == ACTION and item['status'] == 'approved'), None)
        if not response:
            with self.coordinator._database() as db:
                previous = db.execute("""SELECT evidence FROM effects WHERE project_id=? AND task_id=?
                    AND action=? AND state IN ('verified','failed_verified') ORDER BY updated_at DESC LIMIT 1""",
                                      (claim['project_id'], claim['task_id'], ACTION)).fetchone()
            return previous['evidence'] if previous else None
        with self.coordinator._database() as db:
            has_table = db.execute("SELECT 1 FROM sqlite_master WHERE name='worker_upload_proposals'").fetchone()
            row = db.execute('SELECT binding FROM worker_upload_proposals WHERE request_id=?',
                             (response['id'],)).fetchone() if has_table else None
        if not row:
            raise ValueError('This approval has no host-verified upload proposal.')
        binding = json.loads(row['binding'])
        account = self.owner(claim)
        if cancelled.is_set() or account is None or binding['account'] != account:
            raise ValueError('The upload was stopped or the account ownership changed.')
        if binding['source'] not in self.drafts or not re.fullmatch(r'[a-f0-9]{32}', binding['run']):
            raise ValueError('The staged upload source is unavailable.')
        private = self.coordinator.db_path.parent
        path = _safe_path(private, private / 'worker-runs' / claim['project_id'] / binding['run']
                          / 'workspace' / binding['source'])
        review = self.browsers.stage_worker_upload(account, destination=binding['destination'],
                                                   field=binding['field'], path=str(path)).result(timeout=30)
        if any(review[key] != binding[key] for key in ('destination', 'field', 'file', 'bytes', 'sha256', 'csrf')):
            raise ValueError('The approved file or upload form changed. A new approval is required.')
        effect = None

        def authorize():
            nonlocal effect
            if cancelled.is_set():
                raise ValueError('The project worker was stopped before uploading.')
            if self.owner(claim) != account:
                raise ValueError('The project’s owning account changed before uploading.')
            key = sha256(json.dumps([account, binding['destination'], binding['field'], binding['sha256']]).encode())
            effect = self.coordinator.begin_effect(
                worker_id, claim['lease_token'], approval_id=response['id'], action=ACTION,
                scope=response['scope'], dedup_key='account-upload:' + key.hexdigest())

        result = self.browsers.send_upload(account, review['upload_review'], authorize=authorize).result(timeout=35)
        evidence = (f"The owning account endpoint acknowledged the exact reviewed file {result['upload_acknowledged']} "
                    f"with HTTP {result['http_status']}. SHA-256 {binding['sha256']}.")
        self.coordinator.reconcile_effect(effect['id'], status='verified', evidence=evidence)
        return evidence
