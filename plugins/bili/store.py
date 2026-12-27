"""Feature-owned durable records; never opens existing memory for writing."""
from hashlib import sha256
import json
from pathlib import Path
import re
import time
import unicodedata
import uuid
from .policy import BV, now


_CREDENTIAL = re.compile(r'(?i)SESSDATA|bili_jct')
_MEMORY_RESERVED = frozenset(('committing', 'written', 'uncertain'))
_SOURCE_KIND = {'简介': 'description', '公开字幕': 'subtitle', '画面': 'frames',
                '公开预览画面': 'frames', '评论区': 'comment'}

# 2026-11-17：字幕原文的换行压成空格后，跟引用里没有空格的样子算不出同一个指纹，
# 同一段话会被当成新的一段再记一遍。汉字和标点旁边的空白一律不算差异。
_QUOTE_EDGE = re.escape('，。、；：？！“”‘’（）《》【】〈〉·—…、,.;:?!()[]{}"\'')
_QUOTE_GAP = re.compile(rf'(?<=[\u2e80-\u9fff{_QUOTE_EDGE}])\s+|\s+(?=[\u2e80-\u9fff{_QUOTE_EDGE}])')


def memory_key(row):
    kind = _SOURCE_KIND.get(row.get('source'))
    quote = _QUOTE_GAP.sub('', unicodedata.normalize('NFKC', str(row.get('quote') or '')).casefold())
    quote = ' '.join(quote.split())
    if kind and quote and BV.fullmatch(str(row.get('bvid') or '')):
        return f"v2:{row['bvid']}:{kind}:{sha256(quote.encode()).hexdigest()}"
    return None


def _legacy_key(row):
    return str(row.get('bvid') or '') + ':' + str(row.get('content_hash') or '')


def _without_credentials(value):
    if isinstance(value, str) and _CREDENTIAL.search(value):
        return '[凭据内容已省略]'
    if isinstance(value, list):
        return [_without_credentials(item) for item in value]
    if isinstance(value, dict):
        return {key: _without_credentials(item) for key, item in value.items()
                if not _CREDENTIAL.search(key)}
    return value


from data.plugins import _jingjing_short as short


class Store:
    COMMENTS_PER_VIDEO = 3   # 2026-11-08：同一条视频最多评 3 次（原先只许一次）
    COMMENTS_PER_DAY = 9     # 2026-11-08：一天总共最多 9 条（主人定的）
    ROUNDS_PER_DAY = 20      # 2026-11-10：一天最多刷 20 轮（主人定的）
    ONCE_PER_VIDEO = ('like', 'toview')

    def __init__(self, root):
        self.root = Path(root)
        for name in ('rounds', 'logs', 'cache', 'tmp'):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        self.state = self.load(self.root / 'state.json', {'next_at': None, 'origin': None})
        self._legacy_memory = None
        self._migrate_actions()
        self._migrate_comment_targets()
        self.prune()

    def _migrate_actions(self):
        if self.state.get('action_ledger_version') == 1:
            return
        old = self.state.get('actions', {})
        once = self.state.setdefault('once_actions', {})
        for kind in self.ONCE_PER_VIDEO:
            seen = once.setdefault(kind, {})
            for bvid in old.get('seen', {}).get(kind, {}):
                if BV.fullmatch(bvid):
                    seen[bvid] = True
        for record in self.rounds():
            for item in record.get('interactions', []):
                kind, bvid = item.get('kind'), item.get('bvid')
                if kind in self.ONCE_PER_VIDEO and BV.fullmatch(bvid or ''):
                    once[kind][bvid] = True
        for path in (self.root / 'logs').glob('*.jsonl'):
            with path.open(encoding='utf8', errors='replace') as stream:
                for line in stream:
                    try:
                        item = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(item, dict) or item.get('kind') != 'interact_result':
                        continue
                    kind, bvid = item.get('action'), item.get('bvid')
                    if kind in self.ONCE_PER_VIDEO and BV.fullmatch(bvid or ''):
                        once[kind][bvid] = True
        # 旧账只记调用次数，不能知道每次投了 1 还是 2 枚。当天按 2 枚保守结转。
        if old.get('day') == now().date().isoformat() and 'coin' in old.get('counts', {}):
            old['counts']['coin'] = 2 * int(old['counts']['coin'] or 0)
        self.state['action_ledger_version'] = 1
        self.save_state()

    def _migrate_comment_targets(self):
        changed = False
        replied = self.state.setdefault('replied_comments', {})
        videos = self.state.setdefault('video_comments', {})
        mine = self.state.setdefault('my_comment_rpids', {})
        v_hist = self.state.setdefault('video_comment_history', {})
        r_hist = self.state.setdefault('reply_comment_history', {})

        if self.state.get('comment_ledger_version') != 2:
            # Upgrade legacy str values in my_comment_rpids to rich dicts
            for rpid, val in list(mine.items()):
                if isinstance(val, str):
                    mine[rpid] = {'bvid': val, 'text': '', 'at': ''}

            reply_counts = {}
            owner_contact_counts = {}

            def append_unique(bucket, key, entry):
                rows = bucket.setdefault(key, [])
                sig = (entry.get('rpid', ''), entry.get('text', ''), str(entry.get('at', ''))[:16])
                for existing in rows:
                    esig = (existing.get('rpid', ''), existing.get('text', ''), str(existing.get('at', ''))[:16])
                    if esig == sig or (entry.get('rpid') and existing.get('rpid') == entry.get('rpid')):
                        if entry.get('text') and not existing.get('text'):
                            existing['text'] = entry['text']
                        if entry.get('status') == 'ok':
                            existing['status'] = 'ok'
                        return
                rows.append(entry)

            for record in reversed(self.rounds()):
                c = record.get('comment')
                if isinstance(c, dict) and c.get('bvid'):
                    bvid = str(c['bvid'])
                    kind = c.get('kind')
                    root = str(c.get('root') or '').strip()
                    rpid = str(c.get('rpid') or '').strip()
                    text = str(c.get('text') or '').strip()
                    st = record.get('comment_status') or ''
                    at = record.get('updated_at') or record.get('started_at') or ''
                    mapped = (
                        'ok' if st == 'ok'
                        else 'uncertain' if st in ('posting', 'uncertain', 'delivery_uncertain_not_retried', 'failed')
                        else ''
                    )
                    if rpid.isdigit():
                        cur = mine.get(rpid)
                        if not isinstance(cur, dict) or (text and not cur.get('text')):
                            mine[rpid] = {'bvid': bvid, 'text': text, 'at': at}
                    if kind == 'reply' and root.isdigit() and mapped in ('ok', 'uncertain'):
                        reply_counts[bvid] = reply_counts.get(bvid, 0) + 1
                        append_unique(r_hist, root, {
                            'bvid': bvid, 'rpid': rpid if rpid.isdigit() else '',
                            'text': text, 'at': at, 'status': mapped,
                        })
                        if root not in replied or replied[root].get('status') != 'ok':
                            replied[root] = {
                                'bvid': bvid, 'status': mapped,
                                'rpid': rpid if rpid.isdigit() else '', 'at': at,
                            }
                    elif kind == 'comment' and mapped:
                        append_unique(v_hist, bvid, {
                            'rpid': rpid if rpid.isdigit() else '',
                            'text': text, 'at': at, 'status': mapped,
                        })
                        if bvid not in videos or videos[bvid].get('status') != 'ok':
                            videos[bvid] = {
                                'status': mapped, 'rpid': rpid if rpid.isdigit() else '', 'at': at,
                            }

                oc = record.get('owner_contact')
                if isinstance(oc, dict) and oc.get('action') == 'comment_at_owner':
                    rcpt = str(oc.get('receipt') or '').strip()
                    if rcpt.isdigit():
                        mine.setdefault(rcpt, {'bvid': str(oc.get('bvid') or ''), 'text': '', 'at': record.get('started_at') or ''})

            for row in self.state.get('owner_contact_deliveries', {}).values():
                if isinstance(row, dict) and row.get('action') == 'comment_at_owner':
                    bv = str(row.get('bvid') or '')
                    rcpt = str(row.get('receipt') or '').strip()
                    if rcpt.isdigit():
                        mine.setdefault(rcpt, {'bvid': bv, 'text': '', 'at': str(row.get('time') or '')})
                    if bv and row.get('status') in ('sent', 'submitting', 'uncertain'):
                        owner_contact_counts[bv] = owner_contact_counts.get(bv, 0) + 1

            inbox_data = self.load(self.root / 'inbox-replies.json', {})
            if isinstance(inbox_data, dict):
                for row in (inbox_data.get('deliveries') or {}).values():
                    if isinstance(row, dict) and row.get('kind') in ('at', 'reply'):
                        rcpt = str(row.get('receipt') or '').strip()
                        bv = str(row.get('bvid') or '')
                        at_str = str(row.get('at') or '')
                        if rcpt.isdigit():
                            mine.setdefault(rcpt, {'bvid': bv, 'text': str(row.get('text') or ''), 'at': at_str})
                        tr = str(row.get('target_rpid') or '').strip()
                        rst = (
                            'ok' if row.get('status') in ('sent', 'sent_unlogged')
                            else 'uncertain' if row.get('status') in ('submitting', 'uncertain')
                            else ''
                        )
                        if tr.isdigit() and rst:
                            append_unique(r_hist, tr, {
                                'bvid': bv, 'rpid': rcpt if rcpt.isdigit() else '',
                                'text': str(row.get('text') or ''), 'at': at_str, 'status': rst,
                            })
                            if tr not in replied or replied[tr].get('status') != 'ok':
                                replied[tr] = {
                                    'bvid': bv, 'status': rst,
                                    'rpid': rcpt if rcpt.isdigit() else '', 'at': at_str,
                                }

            for path in sorted((self.root / 'logs').glob('*.jsonl')):
                with path.open(encoding='utf8', errors='replace') as stream:
                    for line in stream:
                        try:
                            item = json.loads(line)
                        except ValueError:
                            continue
                        if not isinstance(item, dict) or item.get('kind') != 'comment_result':
                            continue
                        if item.get('status') != 'ok':
                            continue
                        bv = str(item.get('bvid') or '')
                        rpid = str(item.get('rpid') or '').strip()
                        root = str(item.get('root') or '').strip()
                        at_str = str(item.get('time') or '')
                        if rpid.isdigit():
                            mine.setdefault(rpid, {'bvid': bv, 'text': '', 'at': at_str})
                        if root.isdigit():
                            append_unique(r_hist, root, {
                                'bvid': bv, 'rpid': rpid if rpid.isdigit() else '',
                                'text': '', 'at': at_str, 'status': 'ok',
                            })
                            if root not in replied or replied[root].get('status') != 'ok':
                                replied[root] = {'bvid': bv, 'status': 'ok', 'rpid': rpid if rpid.isdigit() else '', 'at': at_str}
                        if bv and (item.get('origin') == 'chat' or item.get('action') == 'comment'):
                            append_unique(v_hist, bv, {
                                'rpid': rpid if rpid.isdigit() else '',
                                'text': '', 'at': at_str, 'status': 'ok',
                            })
                            if bv not in videos or videos[bv].get('status') != 'ok':
                                videos[bv] = {'status': 'ok', 'rpid': rpid if rpid.isdigit() else '', 'at': at_str}

            for bv, raw in (self.state.get('commented') or {}).items():
                total = raw if isinstance(raw, int) else (1 if isinstance(raw, str) and raw else 0)
                if BV.fullmatch(bv) and total > reply_counts.get(bv, 0) + owner_contact_counts.get(bv, 0):
                    if bv not in videos:
                        videos[bv] = {'status': 'ok', 'rpid': '', 'at': 'migrated'}
                    if bv not in v_hist:
                        v_hist[bv] = [{'rpid': '', 'text': '', 'at': 'migrated', 'status': 'ok'}]

            # Ensure all v1 entries have a corresponding history entry
            for bv, row in videos.items():
                if isinstance(row, dict) and row.get('status') in ('ok', 'uncertain') and bv not in v_hist:
                    v_hist[bv] = [{'rpid': str(row.get('rpid') or ''), 'text': '', 'at': str(row.get('at') or ''), 'status': row['status']}]
            for tr, row in replied.items():
                if isinstance(row, dict) and row.get('status') in ('ok', 'uncertain') and tr not in r_hist:
                    r_hist[tr] = [{'bvid': str(row.get('bvid') or ''), 'rpid': str(row.get('rpid') or ''), 'text': '', 'at': str(row.get('at') or ''), 'status': row['status']}]

            self.state['comment_ledger_version'] = 2
            changed = True

        for bucket in (replied, videos):
            for entry in bucket.values():
                if isinstance(entry, dict) and entry.get('status') == 'posting':
                    entry['status'] = 'uncertain'
                    changed = True
        for bucket in (v_hist, r_hist):
            for rows in bucket.values():
                if isinstance(rows, list):
                    for entry in rows:
                        if isinstance(entry, dict) and entry.get('status') == 'posting':
                            entry['status'] = 'uncertain'
                            changed = True

        if changed:
            self.save_state()

    @staticmethod
    def load(path, default=None):
        try:
            return json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return default

    @staticmethod
    def write(path, value):
        temporary = path.with_suffix(path.suffix + '.tmp')
        temporary.write_text(json.dumps(_without_credentials(value), ensure_ascii=False, indent=2), encoding='utf8')
        temporary.replace(path)

    def save_state(self):
        self.write(self.root / 'state.json', self.state)

    def save(self, record):
        record['updated_at'] = now().isoformat()
        self.write(self.root / 'rounds' / (record['id'] + '.json'), record)

    def rounds(self):
        return sorted([r for p in (self.root / 'rounds').glob('*.json') if (r := self.load(p))],
                      key=lambda r: r.get('started_at', ''), reverse=True)

    def new(self, origin, initial=None):
        record = {'id': now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8],
                  'started_at': now().isoformat(), 'origin': origin, 'status': 'pending',
                  'active_seconds': 0., 'calls': 0, 'candidates': [], 'reads': {}, 'keywords': [],
                  'candidate_count': 0, 'read_attempts': 0, 'read_results': [], 'stage': 'pending_reply',
                  'actions': [], 'usage': [], 'selected': [], 'memory_status': 'not_selected',
                  'initial': initial, 'share_status': 'not_selected'}
        if initial and initial.get('after_sample'):
            record['continued_from'] = initial['after_sample']
        self.save(record)
        return record

    def audit(self, kind, **fields):
        with (self.root / 'logs' / (now().strftime('%Y-%m-%d') + '.jsonl')).open('a', encoding='utf8') as f:
            row = {'time': now().isoformat(), 'kind': kind, **fields}
            f.write(json.dumps(_without_credentials(row), ensure_ascii=False) + '\n')

    def _legacy_receipts(self):
        # Old processing attempted selected rows in order and reserved one
        # slot per BV and content hash. Read the first corresponding row only.
        evidence, matched, unlocated = set(), set(), set()
        old = self.state.get('memory_keys', {})
        reservations = {key for key, status in old.items() if status in _MEMORY_RESERVED}
        for record in self.rounds():
            keys = {key for key in record.get('memory_written', []) if not key.startswith('v2:')}
            key = record.get('memory_key')
            if key and (record.get('memory_status') in _MEMORY_RESERVED or key in reservations):
                keys.add(key)
            for key in keys:
                row = next((row for row in record.get('selected', []) if _legacy_key(row) == key), None)
                if row is not None and (identity := memory_key(row)):
                    evidence.add(identity)
                    matched.add(key)
                else:
                    unlocated.add(key)
        return evidence, (reservations | unlocated) - matched

    def duplicate(self, row):
        key = memory_key(row)
        if key and self.state.get('evidence_memory_keys', {}).get(key) in _MEMORY_RESERVED:
            return True
        if self._legacy_memory is None:
            self._legacy_memory = self._legacy_receipts()
        evidence, unresolved = self._legacy_memory
        return key in evidence or _legacy_key(row) in unresolved

    def recall(self, day='', query='', limit=3):
        needle = query.strip().casefold()
        result = []
        for record in self.rounds():
            if day and not record['started_at'].startswith(day):
                continue
            included = set()
            origin = {'date': record['started_at'], 'round': record['id'],
                      'round_memory_status': record['memory_status'], 'memory_choice':record.get('memory_choice','unknown'),
                      'memory_status': 'not_selected'}
            for row in record.get('selected', []):
                if row['bvid'] in included or needle not in json.dumps(row, ensure_ascii=False).casefold():
                    continue
                included.add(row['bvid'])
                identity = memory_key(row)
                status = next((item['status'] for item in reversed(record.get('memory_items', []))
                               if item.get('selection_id') == row.get('selection_id')
                               and item.get('key') == identity), None)
                if any(item['status'] == 'written' and item.get('key') == identity
                       for item in record.get('memory_items', [])):
                    status = 'written'
                if not status and identity and identity in record.get('memory_written',[]):
                    status='written'
                if not status and not record.get('memory_choice') and record.get('memory_status') not in ('not_selected',None):
                    status='unverified'
                result.append({**origin, **row, 'selection_status': 'selected',
                               'memory_status': status or 'not_selected'})
                if len(result) >= limit:
                    return result
            sources = {'subtitle': '公开字幕', 'description': '简介', 'frames': '公开预览画面'}
            for bv, doc in record.get('reads', {}).items():
                if bv in included or not doc.get('readable'):
                    continue
                matched = needle in f"{bv} {doc.get('title') or ''}".casefold()
                evidence = next((e for kind in sources for e in doc.get('evidence', [])
                                 if e.get('kind') == kind and str(e.get('text') or '').strip()
                                 and (kind != 'description' or e.get('substantive') is not False)
                                 and (matched or needle in e['text'].casefold())), None)
                if not evidence:
                    continue
                raw = evidence['text']
                index = raw.casefold().find(needle) if needle and not matched else 0
                start = max(0, index - 24)
                result.append({**origin, 'bvid': bv, 'title': doc.get('title'), 'url': doc['url'],
                               'quote': raw[start:start + 110], 'source': sources[evidence['kind']],
                               'source_url': evidence['source_url'], 'selection_status': 'evidence_not_selected'})
                if len(result) >= limit:
                    return result
        return result

    def _claim_daily_comment(self, state, bvid, day):
        count = int(state.get('comment_count') or 0) if state.get('comment_day') == day else 0
        if count >= self.COMMENTS_PER_DAY:
            return False
        used = self.comment_used(bvid)
        state.update(comment_day=day, comment_count=count + 1,
                     commented={**state.get('commented', {}), bvid: used + 1})
        return True

    def _claim_comment(self, state, bvid, day):
        return self._claim_daily_comment(state, bvid, day)

    def reserve_comment(self, bvid):
        """在发请求前预留每日总额度。"""
        state = dict(self.state)
        if not self._claim_daily_comment(state, bvid, now().date().isoformat()):
            return False
        self.write(self.root / 'state.json', state)
        self.state.update(state)
        return True

    def is_my_comment(self, rpid) -> bool:
        key = str(rpid or '').strip()
        return bool(key and key in (self.state.get('my_comment_rpids') or {}))

    def video_history(self, bvid) -> list:
        rows = (self.state.get('video_comment_history') or {}).get(str(bvid or ''))
        return [dict(r) for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def reply_history(self, rpid) -> list:
        rows = (self.state.get('reply_comment_history') or {}).get(str(rpid or '').strip())
        return [dict(r) for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def video_reply_records(self, bvid) -> dict:
        bv = str(bvid or '')
        out = {}
        for target_rpid, rows in (self.state.get('reply_comment_history') or {}).items():
            if not isinstance(rows, list):
                continue
            matched = [dict(r) for r in rows if isinstance(r, dict) and r.get('bvid') == bv]
            if matched:
                out[target_rpid] = matched
        return out

    def comment_reply_status(self, rpid) -> str:
        hist = self.reply_history(rpid)
        if hist:
            return str(hist[-1].get('status') or '')
        key = str(rpid or '').strip()
        row = (self.state.get('replied_comments') or {}).get(key)
        return row.get('status', '') if isinstance(row, dict) else ''

    def video_comment_status(self, bvid) -> str:
        hist = self.video_history(bvid)
        if hist:
            return str(hist[-1].get('status') or '')
        row = (self.state.get('video_comments') or {}).get(str(bvid or ''))
        return row.get('status', '') if isinstance(row, dict) else ''

    def comment_inflight_or_uncertain(self, kind, key) -> bool:
        k = str(key or '').strip()
        hist = self.reply_history(k) if kind == 'reply' else self.video_history(k)
        if hist:
            return hist[-1].get('status') in ('posting', 'uncertain')
        st = self.comment_reply_status(k) if kind == 'reply' else self.video_comment_status(k)
        return st in ('posting', 'uncertain')

    def replied_rpids_for(self, bvid) -> list:
        bv = str(bvid or '')
        return list(self.video_reply_records(bv).keys())

    def record_my_comment(self, rpid, bvid='', text='', at=''):
        key = str(rpid or '').strip()
        if not key.isdigit():
            return
        mine = dict(self.state.get('my_comment_rpids') or {})
        mine[key] = {'bvid': bvid, 'text': text, 'at': at or now().isoformat()}
        state = {**self.state, 'my_comment_rpids': mine}
        self.write(self.root / 'state.json', state)
        self.state.update(state)

    def reserve_comment_target(self, bvid, *, kind='comment', target_rpid='', allow_repeat_video=True) -> str:
        target = str(target_rpid or '').strip()
        if kind == 'reply' and not target.isdigit():
            return 'invalid_target'
        key = target if kind == 'reply' else str(bvid or '')
        if self.comment_inflight_or_uncertain(kind, key):
            return 'uncertain'
        state = dict(self.state)
        if not self._claim_daily_comment(state, bvid, now().date().isoformat()):
            return 'daily_cap'
        at_str = now().isoformat()
        hist_name = 'reply_comment_history' if kind == 'reply' else 'video_comment_history'
        legacy_name = 'replied_comments' if kind == 'reply' else 'video_comments'
        hist_bucket = {k: list(v) for k, v in (state.get(hist_name) or {}).items() if isinstance(v, list)}
        rows = list(hist_bucket.get(key) or [])
        entry = {'rpid': '', 'text': '', 'at': at_str, 'status': 'posting'}
        if kind == 'reply':
            entry['bvid'] = bvid
        rows.append(entry)
        hist_bucket[key] = rows
        state[hist_name] = hist_bucket
        legacy_bucket = dict(state.get(legacy_name) or {})
        if (legacy_bucket.get(key) or {}).get('status') != 'ok':
            legacy_bucket[key] = {'bvid': bvid, 'status': 'posting', 'rpid': '', 'at': at_str} if kind == 'reply' else {'status': 'posting', 'rpid': '', 'at': at_str}
            state[legacy_name] = legacy_bucket
        self.write(self.root / 'state.json', state)
        self.state.update(state)
        return ''

    def finish_comment_target(self, bvid, *, kind='comment', target_rpid='', status='ok', sent_rpid='', text=''):
        state = dict(self.state)
        target = str(target_rpid or '').strip()
        srpid = str(sent_rpid or '').strip()
        key = target if kind == 'reply' else str(bvid or '')
        hist_name = 'reply_comment_history' if kind == 'reply' else 'video_comment_history'
        legacy_name = 'replied_comments' if kind == 'reply' else 'video_comments'
        hist_bucket = {k: list(v) for k, v in (state.get(hist_name) or {}).items() if isinstance(v, list)}
        rows = list(hist_bucket.get(key) or [])
        legacy_bucket = dict(state.get(legacy_name) or {})
        existing_legacy = legacy_bucket.get(key) if isinstance(legacy_bucket.get(key), dict) else {}
        at_str = now().isoformat()

        if status == 'ok':
            entry = {'rpid': srpid if srpid.isdigit() else '', 'text': text, 'at': at_str, 'status': 'ok'}
            if kind == 'reply':
                entry['bvid'] = bvid
            if rows and rows[-1].get('status') == 'posting':
                rows[-1] = entry
            else:
                rows.append(entry)
            hist_bucket[key] = rows
            legacy_bucket[key] = {'bvid': bvid, 'status': 'ok', 'rpid': srpid if srpid.isdigit() else '', 'at': at_str} if kind == 'reply' else {'status': 'ok', 'rpid': srpid if srpid.isdigit() else '', 'at': at_str}
            if srpid.isdigit():
                state['my_comment_rpids'] = {
                    **(state.get('my_comment_rpids') or {}),
                    srpid: {'bvid': bvid, 'text': text, 'at': at_str},
                }
        elif status in ('rejected', 'credential_missing'):
            if rows and rows[-1].get('status') == 'posting':
                rows.pop()
            if rows:
                hist_bucket[key] = rows
            else:
                hist_bucket.pop(key, None)
            if existing_legacy.get('status') != 'ok':
                legacy_bucket.pop(key, None)
        else:
            entry = {'rpid': '', 'text': text, 'at': at_str, 'status': 'uncertain'}
            if kind == 'reply':
                entry['bvid'] = bvid
            if rows and rows[-1].get('status') == 'posting':
                rows[-1] = entry
            else:
                rows.append(entry)
            hist_bucket[key] = rows
            if existing_legacy.get('status') != 'ok':
                legacy_bucket[key] = {'bvid': bvid, 'status': 'uncertain', 'rpid': '', 'at': at_str} if kind == 'reply' else {'status': 'uncertain', 'rpid': '', 'at': at_str}

        state[hist_name] = hist_bucket
        state[legacy_name] = legacy_bucket
        self.write(self.root / 'state.json', state)
        self.state.update(state)

    def reserve_owner_contact(self, key, pair, source, kind, entry, verify, bvid):
        """Share comment quota and deduplication across QQ and autonomous Bilibili."""
        at = now()
        day = at.date().isoformat()
        rows = self.state.get('owner_contact_deliveries', {})
        previous = rows.get(key, {})
        if previous.get('status') in ('submitting', 'uncertain'):
            return 'uncertain'
        if previous.get('status') == 'sent' and previous.get('day') == day:
            return 'duplicate'
        for row in rows.values():
            if row.get('pair') != pair:
                continue
            if (bvid and row.get('bvid') == bvid and row.get('status') in ('submitting', 'uncertain')):
                return 'uncertain'
            if row.get('source') == source:
                return 'already_attempted'
            if (verify and row.get('verify') and row.get('action') == kind
                    and row.get('status') in ('submitting', 'uncertain', 'sent')):
                return 'verification_pending'
        state = dict(self.state)
        if bvid and not self._claim_comment(state, bvid, day):
            return 'comment_quota'
        row = {'pair': pair, 'source': source, 'action': kind, 'entry': entry, 'status': 'submitting',
               'time': at.isoformat(), 'day': day, 'verify': verify, 'bvid': bvid}
        state['owner_contact_deliveries'] = {**rows, key: row}
        self.audit('owner_contact', phase='submit', entry=entry, action=kind, bvid=bvid, status='submitting')
        self.write(self.root / 'state.json', state)
        self.state.update(state)
        return ''

    def finish_owner_contact(self, key, status, receipt, code):
        rows = self.state['owner_contact_deliveries']
        row = {**rows[key], 'status': status, 'receipt': receipt, 'code': code}
        state = {**self.state, 'owner_contact_deliveries': {**rows, key: row}}
        rcpt = str(receipt or '').strip()
        if row.get('action') == 'comment_at_owner' and status == 'sent' and rcpt.isdigit():
            state['my_comment_rpids'] = {
                **(state.get('my_comment_rpids') or {}),
                rcpt: {'bvid': str(row.get('bvid') or ''), 'text': '', 'at': now().isoformat()},
            }
        self.write(self.root / 'state.json', state)
        self.state.update(state)
        short.emit('owner_contact', key, row, now())
        self.audit('owner_contact', phase='result', entry=row['entry'], action=row['action'],
                   bvid=row['bvid'], status=status, receipt=receipt, code=code)

    def reserve_round(self):
        """2026-11-10：每天最多 ROUNDS_PER_DAY 轮自主刷视频，按天重置。

        只在自己开新一轮的地方调用；续跑(resume)不算新轮。
        成功占到一次返回 True；额度用完返回 False。
        """
        day = now().date().isoformat()
        state = self.state
        if state.get('round_day') != day:
            state['round_day'] = day
            # 首次启用 / 跨天：按当天已经开过的轮次数起算。
            # 不这么做的话，今天已经刷掉的轮次会白算，能多刷一整份额度。
            state['round_count'] = self.rounds_started_on(day)
        used = int(state.get('round_count') or 0)
        if used >= self.ROUNDS_PER_DAY:
            return False
        state['round_count'] = used + 1
        self.save_state()
        return True

    def rounds_started_on(self, day):
        """Count new rounds; continuing a finished trial only adds a playback receipt."""
        prefix = day.replace('-', '') + '-'
        return sum(not (self.load(path, {}) or {}).get('continued_from')
                   for path in (self.root / 'rounds').glob(prefix + '*.json'))

    def rounds_used_today(self):
        day = now().date().isoformat()
        if self.state.get('round_day') != day:
            return 0
        return int(self.state.get('round_count') or 0)

    def read_bvid(self, bvid):
        """2026-11-24：记下今天读过的视频，跨段也不重复推。

        以前只靠 exclude_bvids（只管相邻一轮），隔一段她就忘了自己看过，
        同一篇鲸落一天读了七回。这里按天记，第二天自动清空。
        """
        if not isinstance(bvid, str) or not bvid:
            return
        day = now().date().isoformat()
        if self.state.get('read_day') != day:
            self.state['read_day'] = day
            self.state['read_bvids'] = {}
        counts = self.state.setdefault('read_bvids', {})
        counts[bvid] = int(counts.get(bvid) or 0) + 1
        self.save_state()

    def read_today(self):
        """今天读过的 bvid 及次数（跨天自动作废）。"""
        day = now().date().isoformat()
        if self.state.get('read_day') != day:
            return {}
        return dict(self.state.get('read_bvids') or {})

    def comment_used(self, bvid):
        raw = self.state.get('commented', {}).get(bvid)
        if isinstance(raw, int):
            return raw
        return 1 if isinstance(raw, str) and raw else 0

    def reserve_action(self, kind, key='', per_day=None, units=1):
        """点赞和稍后再看按视频永久去重，其余操作沿用当日去重。"""
        if not isinstance(units, int) or units < 1:
            return False
        day = now().date().isoformat()
        bucket = self.state.setdefault('actions', {})
        if bucket.get('day') != day:
            bucket.clear()
            bucket['day'] = day
        seen = bucket.setdefault('seen', {})
        counts = bucket.setdefault('counts', {})
        kind_seen = seen.setdefault(kind, {})
        once = None
        if kind in self.ONCE_PER_VIDEO:
            once = self.state.setdefault('once_actions', {}).setdefault(kind, {})
            if not BV.fullmatch(key) or key in once:
                return False
        if key and key in kind_seen:
            return False
        total = int(counts.get(kind) or 0) + units
        if per_day is not None and total > per_day:
            return False
        if key:
            kind_seen[key] = day
        if once is not None:
            once[key] = True
        counts[kind] = total
        self.save_state()
        return True

    def prune(self):
        for directory, days in (('rounds', 90), ('logs', 30), ('cache', 1)):
            for path in (self.root / directory).glob('*.json*'):
                if path.is_file() and path.stat().st_mtime < time.time() - days * 86400:
                    path.unlink()
